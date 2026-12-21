"""Run ingestion: fetch, discover, read, resolve, store (plan.md section 6.10)."""

import logging
import time
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from pydantic import BaseModel
from sqlalchemy import text

from atlas import trace
from atlas.config.loader import Config, get_config, profile_hash
from atlas.config.models import SourceProfile
from atlas.ingest import chronology, heuristics, rules, writer
from atlas.ingest.discover import Unit, discover
from atlas.ingest.fetch import FetchedSource, fetch
from atlas.ingest.fingerprint import fingerprint
from atlas.ingest.normalise.products import relink
from atlas.ingest.readers import read
from atlas.ingest.records import IntegrationRecord, Scalar
from atlas.settings import get_settings
from atlas.store.db import writer_engine

log = logging.getLogger(__name__)

WORKERS = 4
LOCK_KEY = 7_316_020  # Postgres advisory lock held while an ingest runs


class IngestBusy(Exception):
    """Another ingest is running, in this process or another one."""


class RunSummary(BaseModel):
    run_id: str
    counts: dict[str, int]
    sources: dict[str, dict]


def extract(profile: SourceProfile, unit: Unit) -> IntegrationRecord:
    """Everything that can be read without a model."""
    rec = IntegrationRecord(
        source_id=unit.source_id,
        unit_key=unit.unit_key,
        unit_path=unit.path,
        commit_or_version=unit.root.commit_or_version,
    )
    needed = {s.role for selectors in profile.rules.values() for s in selectors}
    needed |= {"manifest", profile.changelog.role if profile.changelog else "changelog"}
    reads: rules.Reads = {
        path: read(unit.unit_dir / path, profile.max_file_bytes)
        for role in sorted(needed)
        for path in unit.files.get(role, [])
    }
    rules.apply(profile, unit, reads, rec)
    heuristics.apply(profile, unit, reads, rec)
    rec.changelog = chronology.changelog(profile, unit, reads)
    if "version" not in rec.scalars and rec.changelog:
        latest = max(rec.changelog, key=lambda e: chronology.version_key(e.version))
        rec.scalars["version"] = Scalar(value=latest.version, ev=latest.ev, via="heuristic")
    return rec


def _process(
    profile: SourceProfile, unit: Unit, phash: str, known: str | None
) -> IntegrationRecord | Exception | None:
    """The record, None when nothing changed, or the error."""
    try:
        # Deep extraction arrives in T19; until then every unit is read as catalog.
        fp = fingerprint(unit, phash, "catalog")
        if fp == known:
            return None
        rec = extract(profile, unit)
        rec.fingerprint = fp
        return rec
    except Exception as e:
        log.exception("%s: %s could not be read", unit.source_id, unit.unit_key)
        return e


def _unfetched_units(source_id: str, fetched: FetchedSource) -> set[str]:
    """Known units under a root that failed to download: absent now, but not deleted."""
    out: set[str] = set()
    with writer_engine().connect() as c:
        keys = c.execute(
            text("SELECT unit_key FROM integration WHERE source_id = :s"), {"s": source_id}
        ).scalars()
        for key in keys:
            if key.split("/", 1)[0] in fetched.failures:
                out.add(key)
    return out


def _ingest_source(
    run: trace.Run,
    cfg: Config,
    profile: SourceProfile,
    fetched: FetchedSource,
    reextract: bool,
    limit: int | None,
) -> Counter[str]:
    counts: Counter[str] = Counter()
    units = discover(profile, fetched)
    todo = units[:limit] if limit else units
    phash = profile_hash(profile)
    known: dict[str, str] = {}
    with writer_engine().begin() as c:
        commit = fetched.roots[0].commit_or_version if len(fetched.roots) == 1 else None
        writer.upsert_source(c, profile, phash, commit)
        if not reextract:
            stored = c.execute(
                text(
                    "SELECT unit_key, fingerprint FROM integration "
                    "WHERE source_id = :s AND status = 'ok'"
                ),
                {"s": profile.id},
            )
            known = {r.unit_key: r.fingerprint for r in stored}

    with ThreadPoolExecutor(WORKERS) as pool:
        results = pool.map(lambda u: _process(profile, u, phash, known.get(u.unit_key)), todo)
        for unit, result in zip(todo, results, strict=True):
            if result is None:
                counts["skipped"] += 1
                continue
            if isinstance(result, IntegrationRecord):
                try:
                    with writer_engine().begin() as c:
                        outcome = writer.write(c, run.id, cfg, profile, unit, result)
                    counts[outcome] += 1
                    counts[result.layer] += 1
                    continue
                except Exception as e:
                    log.exception("%s: %s could not be stored", profile.id, unit.unit_key)
                    result = e
            counts["failed"] += 1
            with writer_engine().begin() as c:
                writer.mark_failed(c, unit, f"{type(result).__name__}: {result}")

    # A partial or empty listing must not make the rest look deleted.
    if units and not limit:
        present = {u.unit_key for u in units} | _unfetched_units(profile.id, fetched)
        with writer_engine().begin() as c:
            counts["removed"] = writer.mark_removed(c, run.id, profile.id, present)
    return counts


@contextmanager
def _alone() -> Iterator[None]:
    """Hold the ingest lock; ingest runs still marked running were left by a stopped process."""
    with writer_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        if not c.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar():
            raise IngestBusy("Another ingest is running. Try again when it has finished.")
        try:
            stale = c.execute(
                text(
                    "UPDATE run SET status = 'failed', ended_at = now(), "
                    "error = 'stopped before it finished' "
                    "WHERE kind = 'ingest' AND status = 'running'"
                )
            ).rowcount
            if stale:
                log.warning("marked %d unfinished ingest runs as failed", stale)
            yield
        finally:
            c.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})


def ingest(
    source_ids: list[str] | None = None,
    *,
    reextract: bool = False,
    limit: int | None = None,
    on_start: Callable[[str], None] | None = None,
) -> RunSummary:
    """Ingest the sources, or all of them. Raises IngestBusy if another ingest is running.

    `on_start` gets the run id as soon as the run exists.
    """
    cfg = get_config()
    unknown = set(source_ids or []) - cfg.profiles.keys()
    if unknown:
        raise ValueError(f"unknown source: {', '.join(sorted(unknown))}")
    profiles = [p for i, p in cfg.profiles.items() if not source_ids or i in source_ids]
    total: Counter[str] = Counter(new=0, changed=0, skipped=0, failed=0, removed=0)
    sources: dict[str, dict] = {}
    request = {"source_ids": source_ids, "reextract": reextract, "limit": limit}
    with _alone(), trace.run("ingest", request) as run:
        if on_start:
            on_start(run.id)
        for profile in profiles:
            started = time.perf_counter()
            try:
                fetched = fetch(profile, get_settings().data_dir)
                fetched_s = time.perf_counter() - started
                # Documentation pages back up facts; they are not integrations themselves.
                counts = (
                    Counter(pages=len(profile.fetch.urls) - len(fetched.failures))
                    if profile.fetch.mode == "http_docs"
                    else _ingest_source(run, cfg, profile, fetched, reextract, limit)
                )
            except Exception as e:
                log.exception("%s could not be ingested", profile.id)
                sources[profile.id] = {"error": f"{type(e).__name__}: {e}"}
                total["failed_sources"] += 1
                continue
            total.update(counts)
            sources[profile.id] = {
                **counts,
                "fetch_s": round(fetched_s),
                "total_s": round(time.perf_counter() - started),
            }
            if fetched.failures:
                sources[profile.id]["fetch_failures"] = fetched.failures
            roots = fetched.roots
            run.sources_read.append(
                {
                    "source": profile.id,
                    "roots": len(roots),
                    "commit": roots[0].commit_or_version if len(roots) == 1 else None,
                }
            )
        with writer_engine().begin() as c:
            total["relinked"] = relink(c, cfg.products)
        run.counts = {**total, "sources": sources}
    return RunSummary(run_id=run.id, counts=dict(total), sources=sources)
