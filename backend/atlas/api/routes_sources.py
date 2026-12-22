"""Configured sources: GET /sources, GET /sources/{id}/products, GET /sources/{id}/available
(what can be ingested), and POST /sources/check, which validates a new profile."""

import re
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from atlas.api.routes_runs import SUMMARY
from atlas.api.schemas import (
    AvailableIntegration,
    AvailableIntegrations,
    ProfileCheck,
    ProfileCheckRequest,
    RunSummary,
    SourceProduct,
    SourceProducts,
    SourceRow,
    SourceRun,
    SourcesResponse,
)
from atlas.config.loader import ConfigError, _validate, check_profile, get_config, profile_hash
from atlas.config.models import SourceProfile
from atlas.ingest.available import catalogue, focus_names, focus_product
from atlas.ingest.fetch.archive import SUFFIXES
from atlas.settings import get_settings
from atlas.store.db import agent_engine, writer_engine

router = APIRouter()

RECENT_INGESTS = 200  # runs searched for each source's last ingest
SOURCE_ID = re.compile(r"[a-z][a-z0-9_]{1,40}")


def _locations(p: SourceProfile, data_dir: Path) -> list[str]:
    f = p.fetch
    if f.mode == "archive_dir":
        return [(data_dir / (f.path or "")).as_posix()]
    if f.mode == "http_docs":
        return [u.url for u in f.urls]
    return [x for x in [f.repo, *f.repos, f.org] if x]


def _packages(p: SourceProfile, data_dir: Path) -> int | None:
    if p.fetch.mode != "archive_dir":
        return None
    inbox = data_dir / (p.fetch.path or "")
    return sum(1 for x in inbox.glob("*") if x.name.endswith(SUFFIXES)) if inbox.is_dir() else 0


def _profile_text(source_id: str) -> str:
    path = get_settings().config_dir / "sources" / f"{source_id}.yaml"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _last_runs(ids: list[str], runs: list[Any]) -> dict[str, SourceRun]:
    """The newest finished ingest that read each source."""
    out: dict[str, SourceRun] = {}
    for r in runs:
        if r.status == "running":
            continue
        asked = (r.input or {}).get("source_ids") or ids
        for sid in ids:
            if sid in out or sid not in asked:
                continue
            counts = ((r.counts or {}).get("sources") or {}).get(sid) or {}
            out[sid] = SourceRun(
                run_id=r.id,
                status=r.status,
                started_at=r.started_at,
                ended_at=r.ended_at,
                error=r.error,
                counts={k: v for k, v in counts.items() if isinstance(v, int | float)},
            )
    return out


@router.get("/sources")
def sources() -> SourcesResponse:
    """Every configured source, what the last ingests found in it, and any ingest running now."""
    config = get_config()
    data_dir = get_settings().data_dir
    ids = sorted(config.profiles)
    with writer_engine().connect() as c:
        stored = {
            r.id: r
            for r in c.execute(text("SELECT id, last_commit, profile_hash, updated_at FROM source"))
        }
        counted = {
            r.source_id: r
            for r in c.execute(
                text(
                    "SELECT source_id, count(*) FILTER (WHERE status = 'ok') AS ok, "
                    "count(*) FILTER (WHERE status = 'ok' AND layer = 'deep') AS deep, "
                    "count(*) FILTER (WHERE status = 'removed') AS removed, "
                    "count(*) FILTER (WHERE status = 'failed') AS failed "
                    "FROM integration GROUP BY source_id"
                )
            )
        }
        runs = c.execute(
            text(
                f"SELECT {SUMMARY} FROM run WHERE kind = 'ingest' ORDER BY started_at DESC LIMIT :n"
            ),
            {"n": RECENT_INGESTS},
        ).all()
    last = _last_runs(ids, runs)
    running = next((r for r in runs if r.status == "running"), None)
    rows = []
    for sid in ids:
        p = config.profiles[sid]
        s, n = stored.get(sid), counted.get(sid)
        rows.append(
            SourceRow(
                id=sid,
                platform=p.platform,
                categories=list(p.default_categories),
                fetch_mode=p.fetch.mode,
                locations=_locations(p, data_dir),
                ref=p.fetch.ref,
                unit_glob=p.unit.glob,
                unit_require=p.unit.require,
                roles=list(p.roles),
                rules=list(p.rules),
                llm_hint=p.llm.hint,
                deep_if=p.depth.deep_if,
                profile=_profile_text(sid),
                indexed=s is not None,
                integrations=n.ok if n else 0,
                deep=n.deep if n else 0,
                removed=n.removed if n else 0,
                failed=n.failed if n else 0,
                last_commit=s.last_commit if s else None,
                fetched_at=s.updated_at if s else None,
                profile_changed=bool(s and s.profile_hash != profile_hash(p)),
                packages=_packages(p, data_dir),
                last_run=last.get(sid),
            )
        )
    return SourcesResponse(
        sources=rows, running=RunSummary(**running._mapping) if running else None
    )


SOURCE_PRODUCTS = """
WITH i AS (
  SELECT integration_id, layer, unnest(products) AS product
  FROM v_integration WHERE source_id = :source
)
SELECT i.product,
       coalesce((SELECT bool_or(a.is_focus) FROM v_alias a WHERE a.product = i.product), false)
         AS is_focus,
       count(DISTINCT i.integration_id) AS integrations,
       count(DISTINCT i.integration_id) FILTER (WHERE i.layer = 'deep') AS deep,
       count(DISTINCT u.use_case_id) AS use_cases,
       coalesce(array_agg(DISTINCT u.category) FILTER (WHERE u.category IS NOT NULL), '{}')
         AS categories
FROM i
LEFT JOIN v_use_case u ON u.integration_id = i.integration_id AND u.product = i.product
GROUP BY i.product
"""


@router.get("/sources/{source_id}/products")
def source_products(source_id: str) -> SourceProducts:
    """The products a source's integrations are for, with counts, to browse it by product."""
    profile = get_config().profiles.get(source_id)
    if profile is None:
        raise HTTPException(404, f"No source named {source_id}. See GET /sources for the ids.")
    with agent_engine().connect() as c:
        total = c.execute(
            text("SELECT count(*) FROM v_integration WHERE source_id = :source"),
            {"source": source_id},
        ).scalar_one()
        rows = c.execute(text(SOURCE_PRODUCTS), {"source": source_id}).all()
    products = [SourceProduct(**r._mapping) for r in rows]
    products.sort(key=lambda p: (not p.is_focus, -p.integrations, p.product.lower()))
    return SourceProducts(
        source_id=source_id, platform=profile.platform, integrations=total, products=products
    )


@router.get("/sources/{source_id}/available")
def available(source_id: str) -> AvailableIntegrations:
    """Every integration in the source's saved files and whether it is indexed. No network."""
    config = get_config()
    profile = config.profiles.get(source_id)
    if profile is None:
        raise HTTPException(404, f"No source named {source_id}. See GET /sources for the ids.")
    if profile.fetch.mode == "http_docs":
        raise HTTPException(422, f"{source_id} holds documentation pages, not integrations.")
    listed = catalogue(profile, get_settings().data_dir)
    with writer_engine().connect() as c:
        stored = {
            r.unit_key: r
            for r in c.execute(
                text(
                    "SELECT id, unit_key, status, layer FROM integration "
                    "WHERE source_id = :source AND status <> 'removed'"
                ),
                {"source": source_id},
            )
        }
    names = focus_names(config.products)
    rows = []
    for u in listed.units:
        s = stored.get(u.unit_key)
        ok = s is not None and s.status == "ok"
        rows.append(
            AvailableIntegration(
                **u.model_dump(),
                focus_product=focus_product(u, config.products, names),
                status=("deep" if s.layer == "deep" else "indexed")
                if ok
                else ("failed" if s else "available"),
                integration_id=s.id if ok else None,
            )
        )
    return AvailableIntegrations(
        source_id=source_id, platform=profile.platform, fetched_at=listed.fetched_at, rows=rows
    )


def _plain_yaml(document: str) -> Any:
    """Parse YAML without anchors or aliases, which can make a small file expand enormously."""
    for token in yaml.scan(document):
        if isinstance(token, yaml.AnchorToken | yaml.AliasToken):
            raise ConfigError("anchors and aliases (& and *) are not allowed here")
    return yaml.safe_load(document)


@router.post("/sources/check")
def check(body: ProfileCheckRequest) -> ProfileCheck:
    """Validate one source profile as `atlas config check` would. Nothing is saved."""
    config = get_config()
    problems: list[str] = []
    try:
        data = _plain_yaml(body.profile)
    except (yaml.YAMLError, ConfigError) as e:
        return ProfileCheck(ok=False, id=None, exists=False, problems=[f"Invalid YAML: {e}"])
    if not isinstance(data, dict):
        return ProfileCheck(
            ok=False, id=None, exists=False, problems=["The profile must be a mapping of keys."]
        )
    sid = data.get("id") if isinstance(data.get("id"), str) else None
    if sid and not SOURCE_ID.fullmatch(sid):
        problems.append(
            "id: use 2 to 41 lowercase letters, digits or underscores, starting with a letter"
        )
    try:
        profile = _validate(SourceProfile, data, "profile")
        problems += check_profile(profile, config.taxonomy)
    except ConfigError as e:
        problems += str(e).splitlines()
    return ProfileCheck(ok=not problems, id=sid, exists=sid in config.profiles, problems=problems)
