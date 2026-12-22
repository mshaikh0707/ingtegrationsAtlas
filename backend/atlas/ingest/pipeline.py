"""Run ingestion: fetch, discover, read, resolve, store (plan.md section 6.10)."""

import contextvars
import json
import logging
import time
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from pydantic import BaseModel
from sqlalchemy import Connection, text

from atlas import trace
from atlas.config.loader import Config, get_config, profile_hash
from atlas.config.models import ProductsConfig, SourceProfile
from atlas.derive import priority
from atlas.ingest import (
    available,
    chronology,
    heuristics,
    licence_rules,
    licensing,
    rules,
    writer,
)
from atlas.ingest.discover import Unit, discover
from atlas.ingest.extract import deep_extract
from atlas.ingest.fetch import FetchedSource, fetch
from atlas.ingest.fingerprint import fingerprint
from atlas.ingest.normalise.products import joined, norm_name, relink
from atlas.ingest.prompts import PROMPT_VERSION
from atlas.ingest.readers import read
from atlas.ingest.records import IntegrationRecord, Scalar
from atlas.llm.gateway import LLMUnavailable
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
    needed |= set(profile.licence_roles)
    reads: rules.Reads = {
        path: read(unit.unit_dir / path, profile.max_file_bytes)
        for role in sorted(needed)
        for path in unit.files.get(role, [])
    }
    rules.apply(profile, unit, reads, rec)
    heuristics.apply(profile, unit, reads, rec)
    licence_rules.apply(profile, unit, reads, rec)
    rec.changelog = chronology.changelog(profile, unit, reads)
    if "version" not in rec.scalars and rec.changelog:
        latest = max(rec.changelog, key=lambda e: chronology.version_key(e.version))
        rec.scalars["version"] = Scalar(value=latest.version, ev=latest.ev, via="heuristic")
    return rec


def _date(profile: SourceProfile, unit: Unit, rec: IntegrationRecord) -> None:
    """Date the use cases, after the deep read has added its own."""
    root = unit.root
    added = chronology.first_added(
        root.git_dir, root.commit_or_version, chronology.pathspecs(profile)
    )
    chronology.date_use_cases(rec, unit, added)


class Outcome(BaseModel):
    """What reading one unit gave: a record, nothing new, or an error; plus the deep read."""

    model_config = {"arbitrary_types_allowed": True}
    record: IntegrationRecord | None = None
    error: Exception | None = None
    deep: dict[str, int] | None = None  # the deep read's counts, when one was made
    deep_error: str | None = None  # why a wanted deep read did not happen


def _process(
    cfg: Config, profile: SourceProfile, unit: Unit, phash: str, known: str | None, deep: bool
) -> Outcome:
    try:
        role = get_settings().extract_role
        # The model and prompt are part of a deep fingerprint: another model reads it again.
        deep_hash = f"{phash}|{cfg.models.roles[role].model}|{PROMPT_VERSION}"
        fp = fingerprint(unit, deep_hash, "deep") if deep else fingerprint(unit, phash, "catalog")
        if fp == known:
            return Outcome()
        rec = extract(profile, unit)
        if not deep:
            rec.fingerprint = fp
            _date(profile, unit, rec)
            return Outcome(record=rec)
        try:
            stats = deep_extract(cfg, profile, unit, rec, role)
        except LLMUnavailable as e:
            # Keep what the rules found; the unit stays catalog and is tried again next run.
            rec.fingerprint = fingerprint(unit, phash, "catalog")
            _date(profile, unit, rec)
            return Outcome(record=rec, deep_error=str(e))
        rec.layer, rec.fingerprint = "deep", fp
        _date(profile, unit, rec)
        return Outcome(record=rec, deep=dict(stats))
    except Exception as e:
        log.exception("%s: %s could not be read", unit.source_id, unit.unit_key)
        return Outcome(error=e)


def _deep_units(c: Connection, profile: SourceProfile) -> set[str] | None:
    """Unit keys to read in depth; None means every unit (plan.md section 6.5)."""
    rule = profile.depth.deep_if
    if rule == "all":
        return None
    if rule == "none":
        return set()
    if rule == "selected":
        sql = "SELECT unit_key FROM deep_selection WHERE source_id = :s"
    elif rule == "focus_product":
        sql = (
            "SELECT i.unit_key FROM integration i JOIN integration_product ip "
            "ON ip.integration_id = i.id JOIN product p ON p.id = ip.product_id "
            "WHERE i.source_id = :s AND p.is_focus"
        )
    else:
        names = [x.lower() for x in rule]
        sql = "SELECT unit_key FROM integration WHERE source_id = :s AND lower(name) = ANY(:n)"
        return set(rule) | set(c.execute(text(sql), {"s": profile.id, "n": names}).scalars())
    return set(c.execute(text(sql), {"s": profile.id}).scalars())


def _note_deep(unit: Unit, outcome: Outcome) -> None:
    """Record how the deep read of a chosen unit went, for the app to show."""
    with writer_engine().begin() as c:
        c.execute(
            text(
                "UPDATE deep_selection SET parsed_at = CASE WHEN CAST(:err AS text) IS NULL "
                "THEN now() ELSE parsed_at END, last_error = CAST(:err AS text), "
                "last_counts = CAST(:counts AS jsonb) WHERE source_id = :s AND unit_key = :u"
            ),
            {
                "s": unit.source_id,
                "u": unit.unit_key,
                "err": outcome.deep_error,
                "counts": None if outcome.deep is None else json.dumps(outcome.deep),
            },
        )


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


def _first(c: Connection, products: ProductsConfig, units: list[Unit], limit: int) -> list[Unit]:
    """The units a limited ingest reads: those indexed already, so a run with the same limit adds
    nothing, then those chosen for a deep read, the focus products, and the rest by folder."""

    def key(raw: str) -> str:
        return joined(norm_name(raw, products.strip_words))

    source = {"s": units[0].source_id if units else ""}
    stored = text("SELECT unit_key FROM integration WHERE source_id = :s AND status <> 'removed'")
    indexed = set(c.execute(stored, source).scalars())
    chosen = set(
        c.execute(
            text("SELECT unit_key FROM deep_selection WHERE source_id = :s"), source
        ).scalars()
    )
    focus = {key(n) for p in products.focus for n in (p.name, *p.aliases)}

    def rank(u: Unit) -> tuple[bool, bool, bool]:
        return u.unit_key not in indexed, u.unit_key not in chosen, key(u.name_guess) not in focus

    return sorted(units, key=rank)[:limit]


def _ingest_source(
    run: trace.Run,
    cfg: Config,
    profile: SourceProfile,
    fetched: FetchedSource,
    reextract: bool,
    limit: int | None,
    only: set[str] | None = None,
) -> Counter[str]:
    counts: Counter[str] = Counter()
    units = discover(profile, fetched)
    todo = units
    if only is not None:
        todo = [u for u in units if u.unit_key in only]
        if missing := len(only - {u.unit_key for u in todo}):
            counts["not_found"] = missing
    elif limit:
        with writer_engine().connect() as c:
            todo = _first(c, cfg.products, units, limit)
    phash = profile_hash(profile)
    known: dict[str, str] = {}
    with writer_engine().begin() as c:
        commit = fetched.roots[0].commit_or_version if len(fetched.roots) == 1 else None
        writer.upsert_source(c, profile, phash, commit)
        deep_keys = _deep_units(c, profile)
        if not reextract:
            stored = c.execute(
                text(
                    "SELECT unit_key, fingerprint FROM integration "
                    "WHERE source_id = :s AND status = 'ok'"
                ),
                {"s": profile.id},
            )
            known = {r.unit_key: r.fingerprint for r in stored}

    def task(u: Unit, ctx: contextvars.Context) -> Outcome:
        deep = deep_keys is None or u.unit_key in deep_keys
        # Each worker runs in a copy of this run's context, so its model calls are traced.
        return ctx.run(_process, cfg, profile, u, phash, known.get(u.unit_key), deep)

    contexts = [contextvars.copy_context() for _ in todo]
    with ThreadPoolExecutor(WORKERS) as pool:
        for unit, out in zip(todo, pool.map(task, todo, contexts), strict=True):
            if out.deep is not None:
                counts.update({k: v for k, v in out.deep.items() if v})
            if out.deep_error:
                counts["deep_unavailable"] += 1
            if out.record is None and out.error is None:
                counts["skipped"] += 1
                continue
            error = out.error
            if out.record is not None:
                try:
                    with writer_engine().begin() as c:
                        outcome = writer.write(c, run.id, cfg, profile, unit, out.record)
                    counts[outcome] += 1
                    counts[out.record.layer] += 1
                    if out.deep is not None or out.deep_error:
                        _note_deep(unit, out)
                    continue
                except Exception as e:
                    log.exception("%s: %s could not be stored", profile.id, unit.unit_key)
                    error = e
            counts["failed"] += 1
            with writer_engine().begin() as c:
                writer.mark_failed(c, unit, f"{type(error).__name__}: {error}")

    # A partial or empty listing must not make the rest look deleted.
    if units and not limit and only is None:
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


def read_licences(cfg: Config, profile: SourceProfile) -> Counter[str]:
    """Read the saved licence pages of every focus product into its licence rows."""
    with writer_engine().begin() as c:
        writer.upsert_source(c, profile, profile_hash(profile), None)
        return licensing.run(c, cfg, profile, get_settings().data_dir, get_settings().licence_role)


def parse_units(cfg: Config, specs: list[str]) -> dict[str, set[str]]:
    """Unit keys by source from `SOURCE:KEY` strings. Raises ValueError on a bad one."""
    units: dict[str, set[str]] = {}
    for spec in specs:
        source, sep, key = spec.partition(":")
        source, key = source.strip(), key.strip().strip("/")
        if not sep or not source or not key:
            raise ValueError(
                f"{spec!r} is not SOURCE:KEY: a source id, a colon and the integration's folder"
            )
        if source not in cfg.profiles:
            raise ValueError(f"unknown source in {spec!r}: {source}")
        units.setdefault(source, set()).add(key)
    return units


def _derive(cfg: Config, profiles: list[SourceProfile], total: Counter[str]) -> None:
    """Link products, then read licences and compute priorities, which depend on the links."""
    with writer_engine().begin() as c:
        total["relinked"] = relink(c, cfg.products)
    # Licence pages are read once the use cases are linked to their products.
    for profile in profiles:
        if profile.fetch.urls_from == "licensing":
            total.update(read_licences(cfg, profile))
    with writer_engine().begin() as c:
        total.update(licensing.from_connector_docs(c, cfg))
    # Priorities depend on every product's rows, so they follow the links.
    with writer_engine().begin() as c:
        total.update({f"priority_{k}": n for k, n in priority.derive(c, cfg.priority).items()})


def ingest(
    source_ids: list[str] | None = None,
    *,
    reextract: bool = False,
    limit: int | None = None,
    selected_only: bool = False,
    offline: bool = False,
    units: list[str] | None = None,
    deep: bool = False,
    list_only: bool = False,
    on_start: Callable[[str], None] | None = None,
) -> RunSummary:
    """Ingest the sources, or all of them. Raises IngestBusy if another ingest is running.

    `selected_only` reads just the integrations in deep_selection, nothing else.
    `units` reads just these `SOURCE:KEY` integrations, nothing else; with `deep` they are
    first added to deep_selection, so they are also read in depth.
    `limit` reads at most that many integrations of each source (see `_first`); the others are
    left as they are.
    `offline` reads the clones and files fetched before, with no network; documentation
    pages are then left as they are.
    `list_only` downloads the sources and lists what they offer (see `available`), but reads
    no integration, so people can choose from the list.
    `on_start` gets the run id as soon as the run exists.
    """
    cfg = get_config()
    unknown = set(source_ids or []) - cfg.profiles.keys()
    if unknown:
        raise ValueError(f"unknown source: {', '.join(sorted(unknown))}")
    profiles = [p for i, p in cfg.profiles.items() if not source_ids or i in source_ids]
    chosen: dict[str, set[str]] = {}
    if deep and not units:
        raise ValueError("a deep read needs the integrations named (--unit)")
    if list_only and (units or selected_only or limit or offline or reextract):
        raise ValueError("--list-only cannot be combined with other options than --source")
    if units:
        if selected_only or limit:
            raise ValueError("--unit cannot be combined with --selected or --limit")
        chosen = parse_units(cfg, units)
        outside = set(chosen) - {p.id for p in profiles}
        if outside:
            raise ValueError(f"--unit names a source not in --source: {', '.join(sorted(outside))}")
        profiles = [p for p in profiles if p.id in chosen]
        if deep:
            with writer_engine().begin() as c:
                for sid, keys in chosen.items():
                    for key in keys:
                        c.execute(
                            text(
                                "INSERT INTO deep_selection (source_id, unit_key) "
                                "VALUES (:s, :u) ON CONFLICT DO NOTHING"
                            ),
                            {"s": sid, "u": key},
                        )
    if selected_only:
        with writer_engine().connect() as c:
            for sid, key in c.execute(text("SELECT source_id, unit_key FROM deep_selection")):
                chosen.setdefault(sid, set()).add(key)
        profiles = [p for p in profiles if p.id in chosen]
    total: Counter[str] = Counter(new=0, changed=0, skipped=0, failed=0, removed=0)
    sources: dict[str, dict] = {}
    request = {
        "source_ids": source_ids,
        "reextract": reextract,
        "limit": limit,
        "selected_only": selected_only,
        "offline": offline,
        "units": units,
        "deep": deep,
        "list_only": list_only,
    }
    with _alone(), trace.run("ingest", request) as run:
        if on_start:
            on_start(run.id)
        for profile in profiles:
            started = time.perf_counter()
            if list_only and profile.fetch.mode == "http_docs":
                continue
            if offline and profile.fetch.mode == "http_docs":
                sources[profile.id] = {"offline": 1}
                continue
            try:
                args = (profile, get_settings().data_dir, chosen.get(profile.id))
                fetched = fetch(*args, offline=True) if offline else fetch(*args)
                fetched_s = time.perf_counter() - started
                # Documentation pages back up facts; they are not integrations themselves.
                if list_only:
                    listed = available.catalogue(profile, get_settings().data_dir)
                    counts = Counter(available=len(listed.units))
                elif profile.fetch.mode == "http_docs":
                    counts = Counter(pages=len(profile.fetch.urls) - len(fetched.failures))
                else:
                    counts = _ingest_source(
                        run, cfg, profile, fetched, reextract, limit, chosen.get(profile.id)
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
        if not list_only:
            _derive(cfg, profiles, total)
        run.counts = {**total, "sources": sources}
    return RunSummary(run_id=run.id, counts=dict(total), sources=sources)
