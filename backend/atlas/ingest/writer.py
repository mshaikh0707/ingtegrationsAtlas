"""Store one integration's facts, replacing what was there. The caller owns the transaction."""

import json
from urllib.parse import quote as url_quote

from sqlalchemy import Connection, text

from atlas.config.loader import Config
from atlas.config.models import SourceProfile, TaxonomyConfig
from atlas.ingest.discover import Unit
from atlas.ingest.normalise.endpoints import normalise_endpoint, vocab_value
from atlas.ingest.normalise.taxonomy import classify
from atlas.ingest.records import Ev, IntegrationRecord, MappingRec

FACT_TABLES = (
    "chunk",
    "permission",
    "licence_note",
    "field_mapping",
    "error_handling",
    "use_case",
    "api_endpoint",
)


def file_url(unit: Unit, source_path: str, start: int | None = None, end: int | None = None) -> str:
    """A link to the cited lines (or the unit's folder) at the indexed commit."""
    path = source_path.removeprefix(unit.root.prefix) if source_path != unit.unit_key else unit.path
    if unit.root.web_base:
        view = "blob" if start else "tree"
        url = f"{unit.root.web_base}/{view}/{unit.root.commit_or_version}/{url_quote(path)}"
    else:
        url = f"/files/{unit.source_id}/{url_quote(source_path)}"
    return f"{url}#L{start}-L{end}" if start else url.rstrip("/")


def upsert_source(
    c: Connection, profile: SourceProfile, profile_hash: str, commit: str | None
) -> None:
    f = profile.fetch
    c.execute(
        text(
            "INSERT INTO source (id, platform, default_categories, fetch_mode, location, ref, "
            "last_commit, profile_hash) VALUES (:id, :platform, :cats, :mode, :location, :ref, "
            ":commit, :hash) ON CONFLICT (id) DO UPDATE SET platform = :platform, "
            "default_categories = :cats, fetch_mode = :mode, location = :location, ref = :ref, "
            "last_commit = :commit, profile_hash = :hash, updated_at = now()"
        ),
        {
            "id": profile.id,
            "platform": profile.platform,
            "cats": profile.default_categories,
            "mode": f.mode,
            "location": f.repo or f.org or f.path or ", ".join(f.repos) or "documentation pages",
            "ref": f.ref,
            "commit": commit,
            "hash": profile_hash,
        },
    )


def _key(e: Ev) -> tuple[str, int, int, str]:
    return e.path, e.line_start, e.line_end, e.quote


def _store_evidence(c: Connection, unit: Unit, evs: list[Ev]) -> dict[tuple, int]:
    """Insert each distinct piece of evidence once; returns ids by `_key`."""
    rows = [
        {"p": p, "a": a, "b": b, "q": q, "u": file_url(unit, p, a, b)}
        for p, a, b, q in dict.fromkeys(map(_key, evs))
    ]
    if not rows:
        return {}
    stored = c.execute(
        text(
            "INSERT INTO evidence (source_id, path, line_start, line_end, commit_or_version, "
            "url, quote) SELECT :s, r.p, r.a, r.b, :v, r.u, r.q "
            "FROM jsonb_to_recordset(CAST(:rows AS jsonb)) "
            "AS r(p text, a int, b int, q text, u text) "
            "RETURNING id, path, line_start, line_end, quote"
        ),
        {"s": unit.source_id, "v": unit.root.commit_or_version, "rows": json.dumps(rows)},
    )
    return {(r.path, r.line_start, r.line_end, r.quote): r.id for r in stored}


def _clear(c: Connection, integration_id: int) -> None:
    p = {"i": integration_id}
    selects = [f"SELECT evidence_id FROM {t} WHERE integration_id = :i" for t in FACT_TABLES]
    selects.append("SELECT evidence_id FROM integration WHERE id = :i")
    selects.append("SELECT date_evidence_id FROM use_case WHERE integration_id = :i")
    old = [e for e in c.execute(text(" UNION ".join(selects)), p).scalars() if e is not None]
    fields = text("SELECT field_evidence FROM integration WHERE id = :i")
    old += c.execute(fields, p).scalar_one().values()
    c.execute(
        text("UPDATE integration SET evidence_id = NULL, field_evidence = '{}' WHERE id = :i"), p
    )
    for table in FACT_TABLES:
        c.execute(text(f"DELETE FROM {table} WHERE integration_id = :i"), p)
    # Requirements read from this integration's docs cite its evidence; the pipeline makes them
    # again from the new notes (licensing.from_connector_docs).
    c.execute(
        text(
            "DELETE FROM licence_requirement WHERE basis = 'connector_doc' "
            "AND evidence_id = ANY(:ids)"
        ),
        {"ids": old},
    )
    c.execute(text("DELETE FROM evidence WHERE id = ANY(:ids)"), {"ids": old})


def _change(
    c: Connection, run_id: str, integration_id: int, change: str, detail: dict | None = None
) -> None:
    c.execute(
        text(
            "INSERT INTO integration_change (run_id, integration_id, change, detail) "
            "VALUES (:r, :i, :c, CAST(:d AS jsonb))"
        ),
        {
            "r": run_id,
            "i": integration_id,
            "c": change,
            "d": json.dumps(detail) if detail else None,
        },
    )


def _insert(c: Connection, sql: str, rows: list[dict]) -> None:
    if rows:
        c.execute(text(sql), rows)


def _use_case_rows(
    profile: SourceProfile, taxonomy: TaxonomyConfig, rec: IntegrationRecord, categories: list[str]
) -> list[dict]:
    default = profile.default_categories[0] if profile.default_categories else None
    mapped = {profile.category_map[c] for c in categories if c in profile.category_map}
    log_category = mapped.pop() if len(mapped) == 1 else None
    rows = []
    for u in rec.use_cases:
        kind, action, category = classify(
            taxonomy,
            raw_name=u.raw_name,
            name=u.name,
            description=u.description,
            type_hint=u.type,
            action_hint=u.action,
            category_hint=u.category,
            default_category=default,
        )
        if u.category is None and kind == "log_ingestion" and log_category:
            category = log_category
        rows.append(
            {
                "raw": u.raw_name,
                "name": u.name,
                "description": u.description,
                "type": kind,
                "action": action,
                "category": category,
                "objects": u.data_objects,
                "via": u.via,
                "ev": _key(u.ev),
                "version_added": u.version_added,
                "date_added": u.date_added,
                "date_source": u.date_source,
                "date_ev": _key(u.date_ev) if u.date_ev else None,
            }
        )
    return rows


def _endpoint_rows(taxonomy: TaxonomyConfig, rec: IntegrationRecord) -> list[tuple[dict, Ev]]:
    """Distinct API calls with their evidence; the first mention of a call wins."""
    vocab = taxonomy.vocab
    rows: dict[tuple, tuple[dict, Ev]] = {}
    for e in rec.endpoints:
        method, host, path = normalise_endpoint(e.method, e.url_or_path)
        if host is None and not path.replace("{id}", "").strip("/"):
            continue  # only variables: says nothing about the API
        row = {
            "method": method,
            "host": host,
            "path": path,
            "auth": vocab_value(e.auth, vocab["auth"]),
            "pagination": vocab_value(e.pagination, vocab["pagination"]),
            "rate_limit": vocab_value(e.rate_limit, vocab["rate_limit"]),
            "via": e.via,
        }
        rows.setdefault((method, host, path), (row, e.ev))
    return list(rows.values())


def _schema(cfg: Config, m: MappingRec) -> str:
    """A target that is not in the schema's official field list is the integration's own field."""
    official = cfg.schemas.get(m.target_schema)
    return m.target_schema if official is None or m.target_field in official else "custom"


def write(
    c: Connection,
    run_id: str,
    cfg: Config,
    profile: SourceProfile,
    unit: Unit,
    rec: IntegrationRecord,
) -> str:
    """Write the facts and return "new" or "changed". Product links follow in `relink`."""
    found = rec.scalars["categories"].value if "categories" in rec.scalars else []
    categories = [found] if isinstance(found, str) else found

    before = c.execute(
        text("SELECT id, fingerprint FROM integration WHERE source_id = :s AND unit_key = :k"),
        {"s": unit.source_id, "k": unit.unit_key},
    ).one_or_none()
    old_names: set[str] = set()
    if before:
        names = text("SELECT raw_name FROM use_case WHERE integration_id = :i")
        old_names = set(c.execute(names, {"i": before.id}).scalars())
        _clear(c, before.id)

    endpoints = _endpoint_rows(cfg.taxonomy, rec)
    facts = [*rec.use_cases, *rec.field_mappings, *rec.permissions, *rec.licence_notes]
    dates = [u.date_ev for u in rec.use_cases if u.date_ev]
    ids = _store_evidence(
        c,
        unit,
        [x.ev for x in (*rec.scalars.values(), *facts)] + [ev for _, ev in endpoints] + dates,
    )
    main = rec.scalars.get("name") or next(iter(rec.scalars.values()), None)

    iid = c.execute(
        text(
            "INSERT INTO integration (source_id, unit_key, name, raw_name, version, publisher, "
            "description, categories, layer, path, url, commit_or_version, fingerprint, "
            "product_hints, evidence_id, field_evidence) "
            "VALUES (:s, :k, :name, :raw, :version, :publisher, "
            ":description, :cats, :layer, :path, :url, :commit, :fp, :hints, :ev, "
            "CAST(:fields AS jsonb)) "
            "ON CONFLICT (source_id, unit_key) DO UPDATE SET name = :name, raw_name = :raw, "
            "version = :version, publisher = :publisher, description = :description, "
            "categories = :cats, layer = :layer, path = :path, url = :url, "
            "commit_or_version = :commit, fingerprint = :fp, product_hints = :hints, "
            "evidence_id = :ev, field_evidence = CAST(:fields AS jsonb), status = 'ok', "
            "error = NULL, updated_at = now() RETURNING id"
        ),
        {
            "s": unit.source_id,
            "k": unit.unit_key,
            "name": rec.text("name") or unit.name_guess,
            "raw": unit.name_guess,
            "version": rec.text("version"),
            "publisher": rec.text("publisher"),
            "description": rec.text("description"),
            "cats": categories,
            "layer": rec.layer,
            "path": rec.unit_path,
            "url": file_url(unit, unit.unit_key),
            "commit": rec.commit_or_version,
            "fp": rec.fingerprint,
            "hints": rec.product_hints,
            "ev": ids[_key(main.ev)] if main else None,
            "fields": json.dumps({k: ids[_key(s.ev)] for k, s in rec.scalars.items()}),
        },
    ).scalar_one()

    use_cases = _use_case_rows(profile, cfg.taxonomy, rec, categories)
    _insert(
        c,
        "INSERT INTO use_case (integration_id, raw_name, name, description, type, action, "
        "category, data_objects, via, evidence_id, version_added, date_added, date_source, "
        "date_evidence_id) VALUES (:i, :raw, :name, :description, :type, :action, :category, "
        ":objects, :via, :ev, :version_added, CAST(:date_added AS date), :date_source, "
        ":date_ev) ON CONFLICT DO NOTHING",
        [
            {**row, "i": iid, "ev": ids[row["ev"]], "date_ev": ids.get(row["date_ev"])}
            for row in use_cases
        ],
    )
    stored = c.execute(
        text("SELECT raw_name, id FROM use_case WHERE integration_id = :i"), {"i": iid}
    )
    use_case_ids = {raw_name: use_case_id for raw_name, use_case_id in stored}

    _insert(
        c,
        "INSERT INTO api_endpoint (integration_id, method, host, path_template, auth, "
        "pagination, rate_limit, via, evidence_id) VALUES (:i, :method, :host, :path, :auth, "
        ":pagination, :rate_limit, :via, :ev)",
        [{**row, "i": iid, "ev": ids[_key(ev)]} for row, ev in endpoints],
    )
    _insert(
        c,
        "INSERT INTO field_mapping (integration_id, use_case_id, source_field, target_field, "
        "target_schema, transform, via, evidence_id) VALUES (:i, :use_case, :source, :target, "
        ":schema, :transform, :via, :ev)",
        [
            {
                "i": iid,
                "use_case": use_case_ids.get(m.use_case_raw_name),
                "source": m.source_field,
                "target": m.target_field,
                "schema": _schema(cfg, m),
                "transform": m.transform,
                "via": m.via,
                "ev": ids[_key(m.ev)],
            }
            for m in rec.field_mappings
        ],
    )
    _insert(
        c,
        "INSERT INTO permission (integration_id, use_case_id, scope_or_role, via, evidence_id) "
        "VALUES (:i, :use_case, :scope, :via, :ev)",
        [
            {
                "i": iid,
                "use_case": use_case_ids.get(p.use_case_raw_name),
                "scope": p.scope_or_role,
                "via": p.via,
                "ev": ids[_key(p.ev)],
            }
            for p in rec.permissions
        ],
    )
    _insert(
        c,
        "INSERT INTO licence_note (integration_id, use_case_id, statement, tier, access, via, "
        "evidence_id) VALUES (:i, :use_case, :statement, :tier, :access, :via, :ev)",
        [
            {
                "i": iid,
                "use_case": use_case_ids.get(n.use_case_raw_name),
                "statement": n.statement,
                "tier": n.tier,
                "access": n.access,
                "via": n.via,
                "ev": ids[_key(n.ev)],
            }
            for n in rec.licence_notes
        ],
    )

    if before is None:
        _change(c, run_id, iid, "new")
        return "new"
    names = {row["raw"] for row in use_cases}
    detail = {"added": sorted(names - old_names), "removed": sorted(old_names - names)}
    _change(c, run_id, iid, "changed", detail)
    return "changed"


def mark_failed(c: Connection, unit: Unit, error: str) -> None:
    """List the unit with its error. The empty fingerprint makes the next run retry it."""
    c.execute(
        text(
            "INSERT INTO integration (source_id, unit_key, name, raw_name, layer, path, "
            "commit_or_version, fingerprint, status, error) VALUES (:s, :k, :n, :n, 'catalog', "
            ":p, :v, '', 'failed', :e) ON CONFLICT (source_id, unit_key) DO UPDATE SET "
            "status = 'failed', error = :e, fingerprint = '', updated_at = now()"
        ),
        {
            "s": unit.source_id,
            "k": unit.unit_key,
            "n": unit.name_guess,
            "p": unit.path,
            "v": unit.root.commit_or_version,
            "e": error[:1000],
        },
    )


def mark_removed(c: Connection, run_id: str, source_id: str, present: set[str]) -> int:
    gone = list(
        c.execute(
            text(
                "UPDATE integration SET status = 'removed', updated_at = now() "
                "WHERE source_id = :s AND status <> 'removed' AND NOT unit_key = ANY(:keys) "
                "RETURNING id"
            ),
            {"s": source_id, "keys": list(present)},
        ).scalars()
    )
    for iid in gone:
        _change(c, run_id, iid, "removed")
    return len(gone)
