"""Read-only tools for the agent (plan.md section 7.2). Every row carries its evidence ids."""

import json
import logging
import re
import time
from collections import Counter
from collections.abc import Callable
from datetime import date
from typing import Any, get_args

from pydantic import BaseModel, ValidationError
from rapidfuzz import fuzz, process
from sqlalchemy import Connection, text

from atlas import trace
from atlas.agent.args import (
    Args,
    Category,
    CoverageArgs,
    FindIntegrationsArgs,
    GetIntegrationArgs,
    ResolveArgs,
)
from atlas.config.loader import Config, get_config
from atlas.ingest.normalise.products import joined, norm_name, squeeze
from atlas.ingest.normalise.taxonomy import find_action, words
from atlas.store.db import agent_engine

log = logging.getLogger(__name__)

FUZZY_FROM = 80
PER_KIND = 10  # rows of each kind in get_integration
EXAMPLES = 3
FILLERS = {"", "null", "none", "all", "any", "unknown", "n/a"}  # "no filter", in models' words


class ToolError(Exception):
    """A request that cannot be answered as asked; the message tells the model why."""


class NothingFound(Exception):
    """The name is not in the index: a valid, empty answer."""


class ToolResult(BaseModel):
    tool: str = ""
    rows: list[dict[str, Any]] = []
    total: int = 0
    truncated: bool = False
    counts: dict[str, int] = {}  # exact totals per platform, category or kind
    note: str | None = None
    query_id: str | None = None
    error: str | None = None

    def for_model(self, max_chars: int) -> str:
        """Compact JSON. Rows that do not fit are left out, and the result says so."""
        out = self.model_dump(exclude_none=True, exclude_defaults=True, exclude={"tool"})
        out["total"] = self.total
        rows = [{**r, "evidence_ids": [f"E{e}" for e in r["evidence_ids"]]} for r in self.rows]
        while True:
            out["rows"] = rows
            rendered = json.dumps(out, ensure_ascii=False, default=str, separators=(",", ":"))
            if len(rendered) <= max_chars or not rows:
                return rendered
            rows = rows[: len(rows) * 3 // 4]
            out["truncated"] = True


# --- names ---------------------------------------------------------------------------------


class Names:
    """Turns any spelling into the names used in the index."""

    def __init__(self, c: Connection, cfg: Config) -> None:
        self.cfg = cfg
        rows = c.execute(text("SELECT alias, product, is_focus FROM v_alias")).all()
        self.aliases = {r.alias: r.product for r in rows}
        self.focus = {r.alias for r in rows if r.is_focus}
        self.by_joined = {joined(a): p for a, p in self.aliases.items()}
        self.platforms = sorted({p.platform for p in cfg.profiles.values() if p.roles})

    def product(self, raw: str) -> tuple[str | None, list[str]]:
        """The canonical product (or None), and other products with a similar name."""
        plain, short = squeeze(raw), norm_name(raw, self.cfg.products.strip_words)
        hit = self.aliases.get(plain) or self.aliases.get(short)
        hit = hit or self.by_joined.get(joined(short))
        close = process.extract(
            short, list(self.aliases), scorer=fuzz.token_set_ratio, score_cutoff=90, limit=40
        )
        similar = [p for p in dict.fromkeys(self.aliases[a] for a, _, _ in close) if p != hit]
        if hit is None:
            best = process.extractOne(
                short, list(self.aliases), scorer=fuzz.ratio, score_cutoff=FUZZY_FROM
            )
            if best:
                name = self.aliases[best[0]]
                similar = [name, *(p for p in similar if p != name)]
        return hit, similar[:8]

    def platform(self, raw: str) -> str | None:
        asked = words(raw)
        exact = [p for p in self.platforms if words(p) == asked]
        part = [p for p in self.platforms if asked and set(asked) <= set(words(p))]
        found = exact or part
        return found[0] if len(found) == 1 else None

    def use_case_type(self, raw: str) -> str | None:
        key = "_".join(words(raw))
        return next((t for t in self.cfg.taxonomy.types if "_".join(words(t)) == key), None)

    def action(self, raw: str) -> str | None:
        return find_action(self.cfg.taxonomy, raw)

    def mentioned(self, question: str) -> dict[str, list[str]]:
        """Products, platforms and actions named in a question, longest names first."""
        spans: list[tuple[int, int]] = []
        found: dict[str, list[str]] = {}

        def take(kind: str, value: str, pattern: str, flags: int) -> None:
            for m in re.finditer(rf"(?<!\w){pattern}(?!\w)", question, flags):
                if not any(a < m.end() and m.start() < b for a, b in spans):
                    spans.append(m.span())
                    if value not in found.setdefault(kind, []):
                        found[kind].append(value)

        # Many products have everyday names, so beyond the focus ones the case must match too.
        names = [("platform", p, p, re.IGNORECASE) for p in self.platforms]
        names += [("product", self.aliases[a], a, re.IGNORECASE) for a in self.focus]
        names += [("product", p, p, 0) for p in set(self.aliases.values()) if len(p) > 3]
        names += [("category", x, x, re.IGNORECASE) for x in get_args(Category)]
        for kind, value, spelling, flags in sorted(names, key=lambda n: -len(n[2])):
            take(kind, value, re.escape(spelling).replace(r"\ ", r"[\s-]+"), flags)
        if action := self.action(re.sub(r"\b(an?|the)\b", " ", question, flags=re.IGNORECASE)):
            found["action"] = [action]
        return found

    def need_product(self, raw: str) -> tuple[str, str | None]:
        """The product, and a note naming look-alikes that are separate products."""
        name, similar = self.product(raw)
        if name is None:
            hint = f" Similar names: {', '.join(similar)}." if similar else ""
            raise NothingFound(f"No product named '{raw}' is in the index.{hint}")
        note = f"Separate products, not included: {', '.join(similar)}." if similar else None
        return name, note

    def need_platform(self, raw: str) -> str:
        if name := self.platform(raw):
            return name
        raise ToolError(f"'{raw}' is not a platform. Platforms: {', '.join(self.platforms)}.")

    def need_type(self, raw: str) -> str:
        if name := self.use_case_type(raw):
            return name
        known = ", ".join(self.cfg.taxonomy.types)
        raise ToolError(f"'{raw}' is not a use-case type. Types: {known}.")

    def need_action(self, raw: str) -> str:
        if name := self.action(raw):
            return name
        known = ", ".join(self.cfg.taxonomy.actions)
        raise ToolError(f"'{raw}' is not a known action. Actions: {known}.")


# --- tools ---------------------------------------------------------------------------------


def resolve(c: Connection, names: Names, args: ResolveArgs, limit: int) -> ToolResult:
    rows: list[dict] = []
    product, similar = names.product(args.text)
    if product:
        rows.append({"kind": "product", "value": product, "match": "known name"})
    if platform := names.platform(args.text):
        rows.append({"kind": "platform", "value": platform, "match": "known name"})
    if kind := names.use_case_type(args.text):
        rows.append({"kind": "use_case_type", "value": kind, "match": "known name"})
    if action := names.action(args.text):
        rows.append({"kind": "action", "value": action, "match": "synonym"})
    rows += [{"kind": "product", "value": p, "match": "similar, separate product"} for p in similar]
    note = None if rows else f"Nothing in the index is named '{args.text}'."
    return _result([{**r, "evidence_ids": []} for r in rows], limit, note=note)


def _filters(args: FindIntegrationsArgs, names: Names) -> tuple[dict, list, list, dict, list]:
    """(use-case conditions, endpoint conditions, integration conditions, values, notes)."""
    use_case, endpoint, main, values, notes = {}, [], [], {}, []
    if args.product:
        values["product"], note = names.need_product(args.product)
        main.append(":product = ANY(i.products)")
        notes.append(note)
    if args.platform:
        values["platform"] = names.need_platform(args.platform)
        main.append("i.platform = :platform")
    if args.layer:
        values["layer"] = args.layer
        main.append("i.layer = :layer")
    if args.target_schema:
        values["schema"] = args.target_schema
        main.append(
            "EXISTS (SELECT 1 FROM v_field_mapping m WHERE m.platform = i.platform "
            "AND m.integration = i.name AND m.target_schema ILIKE :schema)"
        )
    if args.category:
        values["category"], use_case["category"] = args.category, "u.category = :category"
    if args.use_case_type:
        values["type"], use_case["type"] = names.need_type(args.use_case_type), "u.type = :type"
    if args.action:
        values["action"], use_case["action"] = names.need_action(args.action), "u.action = :action"
    if args.added_after:
        try:
            values["after"] = date.fromisoformat(args.added_after)
        except ValueError:
            raise ToolError("added_after must be a date such as 2025-01-31.") from None
        use_case["after"] = "u.date_added > :after"
        notes.append("Use cases without a known date are not included.")
    if args.auth:
        values["auth"] = args.auth
        endpoint.append("e.auth = :auth")
    if args.pagination:
        values["pagination"] = args.pagination
        endpoint.append("e.pagination = :pagination")
    if args.path_contains:
        values["path"] = args.path_contains
        endpoint.append("position(lower(:path) IN lower(e.path_template)) > 0")
    if args.has_retry is not None:
        endpoint.append(f"e.has_retry IS {'' if args.has_retry else 'NOT '}TRUE")
    return use_case, endpoint, main, values, [n for n in notes if n]


def find_integrations(
    c: Connection, names: Names, args: FindIntegrationsArgs, limit: int
) -> ToolResult:
    use_case, endpoint, main, values, notes = _filters(args, names)
    if use_case:
        main.append(
            "EXISTS (SELECT 1 FROM v_use_case u WHERE u.integration_id = i.integration_id AND "
            + " AND ".join(use_case.values())
            + ")"
        )
    if endpoint:
        matching = "FROM v_endpoint e WHERE e.integration_id = i.integration_id AND " + (
            " AND ".join(endpoint)
        )
        main.append(f"EXISTS (SELECT 1 {matching})")
    if not main and args.group_by == "none":
        # Thousands of rows would say nothing about the question.
        sizes = index_size(c)
        note = "No filter was given, so this counts the whole index and lists nothing."
        return ToolResult(total=sum(sizes.values()), counts=sizes, note=note)
    where = " AND ".join(main) or "true"
    found = c.execute(
        text(
            "SELECT i.integration_id, i.name, i.platform, i.version, i.layer, i.products, "
            "i.evidence_id, (i.field_evidence->>'version')::bigint AS version_evidence "
            f"FROM v_integration i WHERE {where} ORDER BY i.platform, i.name"
        ),
        values,
    ).all()
    counts = dict(sorted(Counter(r.platform for r in found).items()))
    if args.has_retry is False and found:
        unknown = c.execute(
            text(
                f"SELECT count(*) FROM v_integration i WHERE {where} AND NOT EXISTS (SELECT 1 "
                "FROM v_endpoint e WHERE e.integration_id = i.integration_id "
                "AND e.has_retry IS NOT NULL)"
            ),
            values,
        ).scalar_one()
        notes.append(f"For {unknown} of these it is unknown whether they retry.")
    if not found:
        notes.insert(0, _searched(c, values))

    if args.group_by != "none":
        groups: dict[str, list] = {}
        for r in found:
            for key in [r.platform] if args.group_by == "platform" else r.products or ["unknown"]:
                groups.setdefault(key, []).append(r)
        rows = [
            {
                args.group_by: key,
                "integrations": len(members),
                "examples": [m.name for m in members[:EXAMPLES]],
                "evidence_ids": [m.evidence_id for m in members[:EXAMPLES] if m.evidence_id],
            }
            for key, members in sorted(groups.items(), key=lambda g: (-len(g[1]), g[0]))
        ]
        result = _result(rows, limit, counts=counts, note=" ".join(notes))
        result.total = len(found)  # integrations, not groups
        return result

    if 0 < len(found) <= PER_KIND:
        notes.append("get_integration lists the use cases, API calls and mappings of one row.")
    shown = found[:limit]
    ids = [r.integration_id for r in shown]
    matched = _examples(c, use_case, values, ids) if use_case else {}
    calls = _example_calls(c, endpoint, values, ids) if endpoint else {}
    rows = []
    for r in shown:
        row = {
            "integration_id": r.integration_id,
            "name": r.name,
            "platform": r.platform,
            "version": r.version or "unknown",
            "products": r.products,
            "layer": r.layer,
        }
        evidence = [r.evidence_id, r.version_evidence]
        for field, examples in (("use_cases", matched), ("api_calls", calls)):
            if hits := examples.get(r.integration_id):
                row[field] = [label for label, _ in hits]
                evidence = [r.evidence_id, *(e for _, e in hits)]
        rows.append({**row, "evidence_ids": list(dict.fromkeys(filter(None, evidence)))})
    result = _result(rows, limit, counts=counts, note=" ".join(notes))
    result.total, result.truncated = len(found), len(found) > limit
    return result


def _examples(c: Connection, conditions: dict, values: dict, ids: list[int]) -> dict:
    rows = c.execute(
        text(
            "SELECT integration_id, raw_name, evidence_id FROM (SELECT d.*, row_number() OVER "
            "(PARTITION BY integration_id ORDER BY raw_name) AS n FROM (SELECT DISTINCT "
            "u.integration_id, u.raw_name, u.evidence_id FROM v_use_case u WHERE "
            f"u.integration_id = ANY(:ids) AND {' AND '.join(conditions.values())}) d) x "
            f"WHERE n <= {EXAMPLES}"
        ),
        {**values, "ids": ids},
    )
    out: dict[int, list] = {}
    for r in rows:
        out.setdefault(r.integration_id, []).append((r.raw_name, r.evidence_id))
    return out


def _example_calls(c: Connection, conditions: list[str], values: dict, ids: list[int]) -> dict:
    rows = c.execute(
        text(
            "SELECT e.integration_id, e.method, e.path_template, e.evidence_id FROM v_endpoint e "
            f"WHERE e.integration_id = ANY(:ids) AND {' AND '.join(conditions)} "
            "ORDER BY e.path_template"
        ),
        {**values, "ids": ids},
    )
    out: dict[int, list] = {}
    for r in rows:
        calls = out.setdefault(r.integration_id, [])
        if len(calls) < EXAMPLES:
            calls.append((f"{r.method or ''} {r.path_template}".strip(), r.evidence_id))
    return out


def _searched(c: Connection, values: dict) -> str:
    """What an empty result covered, so the answer can say so."""
    platform = values.get("platform")
    sizes = index_size(c)
    if platform and platform not in sizes:
        return f"No {platform} integrations have been indexed yet, so this is unknown."
    scope = f"{sizes[platform]} {platform}" if platform else f"all {sum(sizes.values())} indexed"
    return f"None found. Searched {scope} integrations."


def get_integration(
    c: Connection, names: Names, args: GetIntegrationArgs, limit: int
) -> ToolResult:
    p = {"i": args.integration_id}
    main = c.execute(text("SELECT * FROM v_integration WHERE integration_id = :i"), p).one_or_none()
    if main is None:
        raise ToolError(f"No integration has id {args.integration_id}.")
    fields = main.field_evidence
    rows = [
        {
            "kind": "integration",
            "name": main.name,
            "platform": main.platform,
            "version": main.version or "unknown",
            "publisher": main.publisher or "unknown",
            "products": main.products,
            "layer": main.layer,
            "evidence_ids": list(
                dict.fromkeys(
                    e
                    for e in (main.evidence_id, fields.get("version"), fields.get("publisher"))
                    if e
                )
            ),
        }
    ]
    counts: dict[str, int] = {}
    by_name = {"p": main.platform, "n": main.name}
    queries = {
        "use_case": (
            "SELECT DISTINCT raw_name, type, action, category, evidence_id FROM v_use_case "
            "WHERE integration_id = :i ORDER BY raw_name",
            p,
        ),
        "api_call": (
            "SELECT method, host, path_template AS path, auth, pagination, rate_limit, "
            "evidence_id FROM v_endpoint WHERE integration_id = :i ORDER BY path_template",
            p,
        ),
        "field_mapping": (
            "SELECT DISTINCT source_field, target_field, target_schema, evidence_id "
            "FROM v_field_mapping WHERE platform = :p AND integration = :n ORDER BY source_field",
            by_name,
        ),
        "permission": (
            "SELECT DISTINCT scope_or_role, evidence_id FROM v_permission "
            "WHERE platform = :p AND integration = :n ORDER BY scope_or_role",
            by_name,
        ),
    }
    for kind, (sql, params) in queries.items():
        found = c.execute(text(sql), params).mappings().all()
        counts[kind] = len(found)
        for r in found[:PER_KIND]:
            row = {k: v for k, v in r.items() if k != "evidence_id" and v not in (None, "unknown")}
            rows.append({"kind": kind, **row, "evidence_ids": [r["evidence_id"]]})
    missing = [k for k, n in counts.items() if n == 0]
    note = None
    if missing and main.layer == "catalog":
        note = f"Not read yet, so unknown rather than absent: {', '.join(missing)}."
    result = _result(rows, limit, counts=counts, note=note)
    result.truncated |= any(n > PER_KIND for n in counts.values())
    result.total = 1 + sum(counts.values())
    return result


def coverage(c: Connection, names: Names, args: CoverageArgs, limit: int) -> ToolResult:
    where, values, notes = [], {}, []
    if args.product:
        values["product"], note = names.need_product(args.product)
        where.append("product = :product")
        notes.append(note)
    if args.platform:
        values["platform"] = names.need_platform(args.platform)
        where.append("platform = :platform")
    if args.focus_only:
        where.append("is_focus")
    cells = c.execute(
        text(f"SELECT * FROM v_coverage WHERE {' AND '.join(where) or 'true'}"), values
    ).all()
    products: dict[str, dict] = {}
    for cell in cells:
        entry = products.setdefault(
            cell.product, {"focus": cell.is_focus, "size": 0, "by": {}, "evidence": []}
        )
        entry["size"] += cell.integrations
        if cell.category:
            entry["by"].setdefault(cell.category, []).append(cell.platform)
        if cell.evidence_id:
            entry["evidence"].append(cell.evidence_id)
    kept = {
        name: e
        for name, e in products.items()
        if (not args.have or args.have in e["by"]) and args.missing not in e["by"]
    }
    counts = Counter(category for e in kept.values() for category in e["by"])
    order = sorted(kept.items(), key=lambda x: (not x[1]["focus"], -x[1]["size"], x[0]))
    rows = [
        {
            "product": name,
            **{category: sorted(platforms) for category, platforms in sorted(e["by"].items())},
            "evidence_ids": e["evidence"][:EXAMPLES],
        }
        for name, e in order
    ]
    if not rows:
        notes.insert(0, _searched(c, values))
    if any(not e["by"] for e in kept.values()):
        notes.append("Products without a category have integrations whose use cases are unknown.")
    return _result(rows, limit, counts=dict(counts), note=" ".join(n for n in notes if n))


def index_size(c: Connection) -> dict[str, int]:
    """Integrations per platform."""
    rows = c.execute(text("SELECT platform, count(*) FROM v_integration GROUP BY 1 ORDER BY 1"))
    return {platform: n for platform, n in rows}


def _result(
    rows: list[dict], limit: int, *, counts: dict | None = None, note: str | None = None
) -> ToolResult:
    return ToolResult(
        rows=rows[:limit],
        total=len(rows),
        truncated=len(rows) > limit,
        counts=counts or {},
        note=note or None,
    )


# --- running -------------------------------------------------------------------------------

TOOLS: dict[str, tuple[type[Args], Callable[..., ToolResult]]] = {
    "resolve": (ResolveArgs, resolve),
    "find_integrations": (FindIntegrationsArgs, find_integrations),
    "get_integration": (GetIntegrationArgs, get_integration),
    "coverage": (CoverageArgs, coverage),
}


def _schema(args: type[Args]) -> dict:
    """The arguments' JSON schema in its shortest form: small models lose track of long ones."""
    schema = args.model_json_schema()
    properties = {}
    for name, p in schema["properties"].items():
        kind = next((k for k in p.get("anyOf", []) if k.get("type") != "null"), p)
        keep = ("type", "enum", "description")
        properties[name] = {k: v for k, v in {**p, **kind}.items() if k in keep}
    return {"type": "object", "properties": properties, "required": schema.get("required", [])}


TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": " ".join((args.__doc__ or "").split()),
            "parameters": _schema(args),
        },
    }
    for name, (args, _) in TOOLS.items()
]


def _message(e: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())


def run_tool(name: str, raw_args: dict) -> ToolResult:
    """Run one tool and trace it. Mistakes in the request come back as `error`."""
    started = time.perf_counter()
    cfg = get_config()
    given = {k: v for k, v in raw_args.items() if v is not None and str(v).lower() not in FILLERS}
    categories = {x.lower(): x for x in get_args(Category)}
    if name == "find_integrations" and str(given.get("product")).lower() in categories:
        # "SIEM integrations" asks for a category, not for a product of that name.
        category = categories[str(given.pop("product")).lower()]
        given.setdefault("category", category)
    try:
        if name not in TOOLS:
            raise ToolError(f"There is no tool named '{name}'.")
        model, function = TOOLS[name]
        args = model.model_validate(given)
        with agent_engine().connect() as c:
            result = function(c, Names(c, cfg), args, cfg.models.limits.tool_max_rows)
    except ValidationError as e:
        result = ToolResult(error=f"Wrong arguments: {_message(e)}")
    except NothingFound as e:
        result = ToolResult(note=str(e))
    except ToolError as e:
        result = ToolResult(error=str(e))
    seq = trace.tool_call(
        tool=name,
        args=raw_args,
        row_count=result.total,
        evidence_ids=[e for row in result.rows for e in row["evidence_ids"]],
        latency_ms=int((time.perf_counter() - started) * 1000),
        error=result.error,
    )
    result.tool = name
    result.query_id = f"Q{seq}" if seq else None
    return result
