"""Read-only tools for the agent (plan.md section 7.2). Every row carries its evidence ids."""

import json
import logging
import re
import time
from collections import Counter
from collections.abc import Callable, Collection
from datetime import date
from decimal import Decimal
from itertools import zip_longest
from typing import Any, get_args

import psycopg
from pydantic import BaseModel, ValidationError
from rapidfuzz import fuzz, process
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from atlas import trace
from atlas.agent.args import (
    Args,
    Category,
    ChronologyArgs,
    CompareMappingsArgs,
    CoverageArgs,
    FindIntegrationsArgs,
    GetIntegrationArgs,
    LicensingArgs,
    PrioritiesArgs,
    ReadSourceArgs,
    ResolveArgs,
    SqlArgs,
)
from atlas.agent.sql import QueryRefused, is_evidence
from atlas.agent.sql import check as check_query
from atlas.config.loader import Config, get_config
from atlas.ingest.fetch.base import stored_file
from atlas.ingest.normalise.products import joined, norm_name, squeeze
from atlas.ingest.normalise.taxonomy import find_action, words
from atlas.settings import get_settings
from atlas.store.db import agent_engine

log = logging.getLogger(__name__)

FUZZY_FROM = 80
LISTED = 10  # find_integrations shows examples of the filters for this many integrations or less
# Rows of each kind in get_integration. Nearly every integration's use cases and calls fit; field
# mappings run into hundreds, and compare_mappings reads those.
PER_KIND = {"use_case": 60, "api_call": 30, "permission": 30, "field_mapping": 10}
EXAMPLES = 3
FIELDS = 12  # compared side by side when no field is named
PER_FIELD = 3  # targets listed for one field on one platform when no field is named
SQL_ROWS = 200
SQL_LIST = 30  # items of an array shown in one cell
CELL = 500  # characters of one cell
PER_ROW = 8  # evidence ids of one sql row
AROUND = 5  # lines shown before and after the evidence
SOURCE_LINES = 60  # of a file at a time
LINE = 300  # characters of one line
MAX_HOPS = 4  # mappings followed from a raw field to its last name
# actor.id, src_ip; not "e.g."
FIELD_NAME = re.compile(r"(?<![\w./@])[A-Za-z]\w+(?:[._][A-Za-z]\w*)+(?![\w/])")
TIERS = ("P1", "P2", "P3")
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
        self.noise: dict[str, list[str]] = {}  # platform -> what it adds to field names
        for p in cfg.profiles.values():
            if p.field_noise:
                self.noise.setdefault(p.platform, []).append(p.field_noise)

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

    def field(self, raw: str, platform: str | None = None, owners: tuple[str, ...] = ()) -> str:
        """A field as the product itself calls it, without what platforms add around it.

        `owners`: the integration and its use case, whose names may come first, as in
        `my_app.audit.actor` for the `actor` field of the audit logs of "My App".
        """
        added = self.noise.get(platform, []) if platform else sum(self.noise.values(), [])
        for pattern in added:
            raw = re.sub(pattern, "", raw) or raw
        parts = raw.split(".")
        for name in owners:
            if len(parts) < 2 or not name or _key(parts[0]) != _key(name):
                break
            parts = parts[1:]
        return ".".join(parts)

    def mentioned(self, question: str) -> dict[str, list[str]]:
        """Products, platforms, actions and fields named in a question, longest names first."""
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
        names += [("platform", p, short, re.IGNORECASE) for short, p in self.short_names().items()]
        names += [("product", self.aliases[a], a, re.IGNORECASE) for a in self.focus]
        names += [("product", p, p, 0) for p in set(self.aliases.values()) if len(p) > 3]
        names += [("category", x, x, re.IGNORECASE) for x in get_args(Category)]
        # A category wins over a product of the same name: "SOAR" is one of each.
        for kind, value, spelling, flags in sorted(
            names, key=lambda n: (-len(n[2]), n[0] != "category")
        ):
            take(kind, value, re.escape(spelling).replace(r"\ ", r"[\s-]+"), flags)
        if action := self.action(re.sub(r"\b(an?|the)\b", " ", question, flags=re.IGNORECASE)):
            found["action"] = [action]
        actions = self.cfg.taxonomy.actions
        named = [f for f in FIELD_NAME.findall(question) if f not in actions]
        if fields := [f for f in named if not self.product(f)[0]]:
            found["source_field"] = list(dict.fromkeys(fields))
        return found

    def short_names(self) -> dict[str, str]:
        """A platform's last word, if it is in no other name: "Beta" for "Alpha Beta"."""
        out = {}
        for p in self.platforms:
            *rest, last = p.split()
            taken = {w for q in self.platforms if q != p for w in words(q)}
            taken |= {w for x in get_args(Category) for w in words(x)}  # "SOAR" is a category
            if rest and not set(words(last)) & taken:
                out[last] = p
        return out

    def need_product(self, raw: str) -> tuple[str, str | None]:
        """The product, and a note naming look-alikes that are separate products."""
        name, similar = self.product(raw)
        if name is None:
            hint = f" Similar names: {', '.join(similar)}." if similar else ""
            raise NothingFound(f"No product named '{raw}' is in the index.{hint}")
        note = f"Separate products, not included: {', '.join(similar)}." if similar else None
        return name, note

    def fits(self, raw: str) -> dict[str, str]:
        """The arguments a value is a valid name for, with that name."""
        kinds = {
            "platform": self.platform(raw),
            "use_case_type": self.use_case_type(raw),
            "action": self.action(raw),
            "product": self.product(raw)[0],
            "tier": raw.strip().upper() if raw.strip().upper() in TIERS else None,
        }
        return {kind: name for kind, name in kinds.items() if name}

    def placed(self, given: dict, allowed: Collection[str]) -> tuple[dict, str | None]:
        """The arguments with misplaced names moved, and a note saying which.

        Small models give a product as `platform`, or an action as `use_case_type`. A value moves
        only if it is wrong where it is, fits one other argument, and that one is free or wrong.
        One that repeats the argument it fits is dropped, and so is the name of an argument or a
        view's column ("version_added") given as a value: neither filters anything.
        """
        slots = ("platform", "missing_on", "use_case_type", "action")
        slots = [k for k in slots if k in allowed and isinstance(given.get(k), str)]
        fits = {k: self.fits(given[k]) for k in slots}
        if "missing_on" in fits and "platform" in fits["missing_on"]:
            fits["missing_on"]["missing_on"] = fits["missing_on"].pop("platform")
        own_words = ARGUMENTS | {c for v in self.cfg.views.values() for c in v.columns}
        out, notes = dict(given), []
        for slot, found in fits.items():
            if out.get(slot) != given[slot]:
                continue  # a value moved here has replaced it
            others = [k for k in found if k in allowed]
            if not found and given[slot].strip().lower() in own_words:
                del out[slot]
                notes.append(f"Ignored {slot} '{given[slot]}', which is not one.")
                continue
            if slot in found or len(others) != 1:
                continue
            new = others[0]
            if new in given and self.fits(str(given[new])).get(new) == found[new]:
                del out[slot]
                notes.append(f"Ignored {slot} '{given[slot]}', which is the {new}.")
                continue
            if new in out and (new not in fits or new in fits[new]):
                continue
            if new in out:
                notes.append(f"Ignored {new} '{out[new]}', which is not one.")
            del out[slot]
            out[new] = found[new]
            notes.append(f"Read {slot} '{given[slot]}' as {new} '{found[new]}'.")
        return out, " ".join(notes) or None

    def need_platform(self, raw: str) -> str:
        if name := self.platform(raw):
            return name
        known = ", ".join(self.platforms)
        raise ToolError(f"'{raw}' is not a platform. Platforms: {known}.")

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
            "EXISTS (SELECT 1 FROM v_field_mapping m WHERE m.integration_id = i.integration_id "
            "AND m.target_schema ILIKE :schema)"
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

    if 0 < len(found) <= LISTED:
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
    queries = {
        "use_case": (
            "SELECT DISTINCT raw_name, type, action, category, evidence_id FROM v_use_case "
            "WHERE integration_id = :i ORDER BY raw_name"
        ),
        "api_call": (
            "SELECT method, host, path_template AS path, auth, pagination, rate_limit, "
            "evidence_id FROM v_endpoint WHERE integration_id = :i ORDER BY path_template"
        ),
        "permission": (
            "SELECT DISTINCT scope_or_role, evidence_id FROM v_permission "
            "WHERE integration_id = :i ORDER BY scope_or_role"
        ),
        "field_mapping": (  # last, so these go first when the result is cut to fit the model
            "SELECT DISTINCT source_field, target_field, target_schema, evidence_id "
            "FROM v_field_mapping WHERE integration_id = :i ORDER BY source_field"
        ),
    }
    for kind, sql in queries.items():
        found = c.execute(text(sql), p).mappings().all()
        counts[kind] = len(found)
        for r in found[: PER_KIND[kind]]:
            row = {k: v for k, v in r.items() if k != "evidence_id" and v not in (None, "unknown")}
            rows.append({"kind": kind, **row, "evidence_ids": [r["evidence_id"]]})
    missing = [k for k, n in counts.items() if n == 0]
    note = None
    if missing and main.layer == "catalog":
        note = f"Not read yet, so unknown rather than absent: {', '.join(missing)}."
    result = _result(rows, max(limit, len(rows)), counts=counts, note=note)
    result.truncated = any(n > PER_KIND[kind] for kind, n in counts.items())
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


def _key(field: str) -> str:
    return re.sub(r"[^a-z0-9]", "", field.lower())


def _chains(mappings: dict[str, list], source: str) -> list[list]:
    """Where a field ends up, as the mappings that lead there.

    Integrations often rename a raw field first and copy it to a standard one later. A name in
    between is only shown on the way (`via`), unless it is a standard one itself.
    """
    out: list[list] = []

    def follow(field: str, path: list) -> bool:
        """Whether any mapping leads on from `field`."""
        went = False
        for m in mappings.get(field, []) if len(path) < MAX_HOPS else []:
            if any(m.target_field == step.source_field for step in path):
                continue  # back to a name already passed
            went = True
            if not follow(m.target_field, [*path, m]) or m.target_schema != "custom":
                out.append([*path, m])
        return went

    follow(source, [])
    return out


def _mapping_rows(names: Names, found: list) -> dict[str, dict[tuple, dict]]:
    """Rows per product field, whatever each platform calls it: `actor.id`, `actor_id_s`…"""
    owners: dict[tuple, dict[str, list]] = {}
    for m in found:
        by_source = owners.setdefault((m.platform, m.integration_id, m.use_case or ""), {})
        by_source.setdefault(m.source_field, []).append(m)
    fields: dict[str, dict[tuple, dict]] = {}
    for (platform, *_), by_source in sorted(owners.items()):
        derived = {m.target_field for ms in by_source.values() for m in ms}
        for source, ms in by_source.items():
            if source in derived:
                continue
            plain = names.field(source, platform, (ms[0].integration, ms[0].use_case))
            rows = fields.setdefault(_key(plain), {})
            for chain in _chains(by_source, source):
                last = chain[-1]
                row = {
                    "field": plain,
                    "platform": platform,
                    "integration": last.integration,
                    "source_field": source,
                    "target_field": last.target_field,
                    "target_schema": last.target_schema,
                    "via": ", ".join(m.target_field for m in chain[:-1]),
                    "transform": next((m.transform for m in chain if m.transform), ""),
                    "evidence_ids": list(dict.fromkeys(m.evidence_id for m in chain)),
                }
                # One row per target: `Action_s` and `Action` are the same field in two tables.
                key = (platform, last.target_field)
                rows.setdefault(key, {k: v for k, v in row.items() if v})
    return fields


def _without_mappings(c: Connection, names: Names, product: str, platforms: list[str]) -> list[str]:
    """Why these platforms have no mappings to show."""
    sizes = index_size(c)
    covered = set(
        c.execute(
            text("SELECT platform FROM v_integration WHERE :product = ANY(products)"),
            {"product": product},
        ).scalars()
    )
    unindexed = [p for p in platforms if p not in sizes]
    without = [f"{p} ({sizes[p]})" for p in platforms if p in sizes.keys() - covered]
    unread = [p for p in platforms if p in covered]
    reasons = (
        ("No {} integrations have been indexed yet.", unindexed),
        (f"None of the indexed {{}} integrations is for {product}.", without),
        (f"The {product} integrations on {{}} have no field mappings that could be read.", unread),
    )
    return [reason.format(" or ".join(ps)) for reason, ps in reasons if ps]


def compare_mappings(
    c: Connection, names: Names, args: CompareMappingsArgs, limit: int
) -> ToolResult:
    product, lookalikes = names.need_product(args.product)
    given = [p for p in args.platforms if p.strip().lower() not in FILLERS]
    asked = list(dict.fromkeys(names.need_platform(p) for p in given))
    found = c.execute(
        text(
            "SELECT platform, integration_id, integration, use_case, source_field, target_field, "
            "target_schema, transform, evidence_id FROM v_field_mapping WHERE product = :product "
            f"{'AND platform = ANY(:platforms)' if asked else ''} ORDER BY mapping_id"
        ),
        {"product": product, "platforms": asked},
    ).all()
    fields = _mapping_rows(names, found)
    on = {key: sorted({platform for platform, *_ in rows}) for key, rows in fields.items()}
    counts = dict(sorted(Counter(p for platforms in on.values() for p in platforms).items()))
    notes = _without_mappings(
        c, names, product, [p for p in asked or names.platforms if p not in counts]
    )

    shared: list[str] = []
    if args.source_field:
        wanted = _key(names.field(args.source_field))
        # The product's name for the field, then one a platform uses, then part of a name.
        chosen = [k for k in fields if k == wanted] or [
            k
            for k, rows in fields.items()
            if any(
                wanted in (_key(r["source_field"]), _key(r["target_field"])) for r in rows.values()
            )
        ]
        partly = not chosen
        chosen = chosen or [k for k in fields if wanted in k]
        if partly and chosen:
            notes.append(
                f"No mapping of {product} uses a field named exactly '{args.source_field}'. "
                "These fields have it in their names."
            )
        if not chosen and fields:
            near = process.extract(wanted, list(fields), scorer=fuzz.WRatio, limit=5)
            known = ", ".join(next(iter(fields[k].values()))["field"] for k, *_ in near)
            raise NothingFound(
                f"No mapping of {product} uses a field named '{args.source_field}'. "
                f"Similar fields: {known}."
            )
        per_field = limit
    else:
        shared = [k for k in fields if len(on[k]) > 1]
        if len(counts) > 1:
            counts["fields mapped on several platforms"] = len(shared)

        def rank(key: str) -> tuple:
            standard = {
                r["platform"] for r in fields[key].values() if r["target_schema"] != "custom"
            }
            return -len(on[key]), -len(standard), key

        chosen, per_field = sorted(shared or fields, key=rank), PER_FIELD
        if not shared:  # each platform in turn, so that the list still shows them all
            turns: dict[str, list[str]] = {}
            for key in chosen:
                turns.setdefault(on[key][0], []).append(key)
            chosen = [k for keys in zip_longest(*turns.values()) for k in keys if k]
    rows: list[dict] = []
    cut = False  # targets left out
    for key in sorted(chosen, key=len) if args.source_field else chosen[:FIELDS]:
        for platform in on[key]:
            mine = [r for (p, *_), r in fields[key].items() if p == platform]
            mine.sort(key=lambda r: (r["target_schema"] == "custom", len(r.get("via", ""))))
            cut |= len(mine) > per_field
            rows += mine[:per_field]
    if not args.source_field and (cut or len(chosen) > FIELDS):
        what = "fields mapped on several platforms" if shared else "mapped fields"
        notes.append(
            f"Listed: {min(FIELDS, len(chosen))} of the {len(chosen)} {what}, with at most "
            f"{PER_FIELD} targets per platform each. Name a field to see all its mappings."
        )
    notes = [n for n in (lookalikes, *notes) if n]
    result = _result(rows, limit, counts=counts, note=" ".join(notes))
    result.total = len(chosen)
    result.truncated |= not args.source_field and (cut or len(chosen) > FIELDS)
    return result


PRIORITY_SQL = """
WITH uc AS (
  SELECT product, type, coalesce(action, '') AS action, platform, min(evidence_id) AS evidence_id
  FROM v_use_case WHERE product IS NOT NULL {uc_where} GROUP BY 1, 2, 3, 4
), per AS (
  SELECT product, type, action, array_agg(platform ORDER BY platform) AS platforms,
         array_agg(evidence_id ORDER BY platform) AS evidence
  FROM uc GROUP BY 1, 2, 3
)
SELECT p.product, p.use_case_type, nullif(p.action, '') AS action, p.score, p.tier,
       p.components, coalesce(a.platforms, '{{}}') AS platforms,
       coalesce(a.evidence, '{{}}') AS evidence
FROM v_priority p
LEFT JOIN per a ON a.product = p.product AND a.type = p.use_case_type
                AND a.action = coalesce(p.action, '')
WHERE {where}
ORDER BY p.score DESC, (p.components->>'C')::float DESC, p.product, p.use_case_type, p.action
"""
PARTS = {"C": "coverage", "M": "maturity", "L": "licence", "D": "depth"}


def priorities(c: Connection, names: Names, args: PrioritiesArgs, limit: int) -> ToolResult:
    where, uc_where, values, notes = ["true"], "", {}, []
    if args.product:
        values["product"], note = names.need_product(args.product)
        where.append("p.product = :product")
        uc_where = "AND product = :product"
        notes.append(note)
    if args.platform:
        values["platform"] = names.need_platform(args.platform)
        where.append(":platform = ANY(a.platforms)")
    if args.missing_on:
        values["missing_on"] = names.need_platform(args.missing_on)
        where.append("NOT (:missing_on = ANY(coalesce(a.platforms, '{}')))")
    if args.tier:
        values["tier"] = args.tier
        where.append("p.tier = :tier")
    if args.use_case_type:
        values["type"] = names.need_type(args.use_case_type)
        where.append("p.use_case_type = :type")
    if args.action:
        values["action"] = names.need_action(args.action)
        where.append("p.action = :action")
    found = c.execute(
        text(PRIORITY_SQL.format(uc_where=uc_where, where=" AND ".join(where))), values
    ).all()
    rows = []
    for r in found:
        parts = r.components or {}
        rows.append(
            {
                "product": r.product,
                "use_case_type": r.use_case_type,
                "action": r.action,
                "tier": r.tier,
                "score": round(float(r.score), 3),
                **{name: parts[key] for key, name in PARTS.items() if key in parts},
                "licence_basis": parts.get("licence_basis"),
                "platforms": list(r.platforms),
                "evidence_ids": [e for e in r.evidence if e is not None],
            }
        )
    rows = [{k: v for k, v in row.items() if v is not None} for row in rows]
    counts = dict(sorted(Counter(r["tier"] for r in rows).items()))
    if not rows:
        notes.insert(0, "No priorities match. Priorities exist for use cases of resolved products.")
        if args.platform:
            notes.insert(
                1,
                f"None of the matching use cases exists on {values['platform']}. To list what "
                f"{values['platform']} lacks, call priorities with missing_on instead of platform.",
            )
    else:
        weights = (found[0].components or {}).get("weights")
        notes.append(
            "Score = weighted coverage (share of platforms that have it), maturity (how early it "
            "was added), licence (how easy the licence is to get; 0.5 when unknown) and depth "
            f"(API calls and mappings behind it). Weights: {weights}. Each product's use cases "
            "are tiered separately: the top third P1, the next third P2."
        )
    return _result(rows, limit, counts=counts, note=" ".join(n for n in notes if n))


def _matches(names: Names, args: LicensingArgs) -> tuple[str | None, str | None]:
    use_case_type = names.need_type(args.use_case_type) if args.use_case_type else None
    action = names.need_action(args.action) if args.action else None
    return use_case_type, action


def licensing(c: Connection, names: Names, args: LicensingArgs, limit: int) -> ToolResult:
    product, note = names.need_product(args.product)
    use_case_type, action = _matches(names, args)
    p = {"product": product, "type": use_case_type, "action": action}
    # A use-case filter keeps rows about it and rows about the whole product or type.
    fits = (
        "(CAST(:type AS text) IS NULL OR {t} IS NULL OR {t} = :type) AND "
        "(CAST(:action AS text) IS NULL OR {a} IS NULL OR {a} = :action)"
    )
    requirements = c.execute(
        text(
            "SELECT use_case_type, action, min_tier, tier_kind, access, basis, notes, evidence_id "
            "FROM v_licence WHERE product = :product AND kind = 'requirement' AND "
            + fits.format(t="use_case_type", a="action")
            + " ORDER BY use_case_type, action NULLS FIRST"
        ),
        p,
    ).all()
    tiers = c.execute(
        text(
            "SELECT name, tier_kind, tier_rank, evidence_id FROM v_licence "
            "WHERE product = :product AND kind = 'tier' ORDER BY tier_rank NULLS LAST, name"
        ),
        p,
    ).all()
    features = c.execute(
        text(
            "SELECT name, min_tier, free_trial, nfr, licensed, evidence_id FROM v_licence "
            "WHERE product = :product AND kind = 'feature' ORDER BY name"
        ),
        p,
    ).all()
    statements = c.execute(
        text(
            "SELECT platform, integration, use_case, type, action, statement, tier, access, "
            "evidence_id FROM v_licence_note WHERE product = :product AND "
            + fits.format(t="type", a="action")
            + " ORDER BY platform, integration"
        ),
        p,
    ).all()
    scopes = c.execute(
        text(
            "SELECT DISTINCT p.platform, p.integration, p.use_case, p.scope_or_role, p.evidence_id "
            "FROM v_permission p LEFT JOIN v_use_case u ON u.integration_id = p.integration_id "
            "AND u.raw_name = p.use_case WHERE p.product = :product AND "
            + fits.format(t="u.type", a="u.action")
            + " ORDER BY 1, 2, 4"
        ),
        p,
    ).all()
    rows: list[dict] = []
    for r in requirements:
        rows.append({"kind": "requirement", **r._mapping})
    for r in tiers:
        rows.append({"kind": "tier", **r._mapping})
    for r in features:
        rows.append({"kind": "feature", **r._mapping})
    for r in statements:
        rows.append({"kind": "doc_statement", **r._mapping})
    for r in scopes:
        rows.append({"kind": "scope", **r._mapping})
    rows = [
        {
            **{k: v for k, v in row.items() if v is not None and k != "evidence_id"},
            "evidence_ids": [row["evidence_id"]] if row.get("evidence_id") else [],
        }
        for row in rows
    ]
    counts = dict(Counter(r["kind"] for r in rows))
    notes = [note]
    unknown = sum(1 for r in requirements if r.basis == "unknown")
    if unknown:
        notes.append(
            f"{unknown} requirement(s) have basis 'unknown': no vendor page or integration doc "
            "says what they need. Say unknown; do not infer it from the editions."
        )
    if not rows:
        notes.append(
            f"No licence facts for {product} in the index: its vendor licence pages are not "
            "configured or were not read, and no integration doc states a licence."
        )
    notes.append(
        "requirement.basis: doc_statement and scope_match come from the vendor's pages, "
        "connector_doc from an integration's own docs."
    )
    return _result(rows, limit, counts=counts, note=" ".join(n for n in notes if n))


DATE_SOURCES = {
    "changelog": "the oldest changelog entry that names it",
    "git": "when its file first appeared in the repository",
    "package": "the date of the package",
    "inferred": "not known itself, the integration's oldest release is used",
}


def chronology(c: Connection, names: Names, args: ChronologyArgs, limit: int) -> ToolResult:
    where, values, notes = ["true"], {}, []
    if args.product:
        values["product"], note = names.need_product(args.product)
        where.append("product = :product")
        notes.append(note)
    if args.platform:
        values["platform"] = names.need_platform(args.platform)
        where.append("platform = :platform")
    if args.use_case_type:
        values["type"] = names.need_type(args.use_case_type)
        where.append("type = :type")
    if args.action:
        values["action"] = names.need_action(args.action)
        where.append("action = :action")
    # The view has a row per linked product; an integration for two products is one row here.
    found = c.execute(
        text(
            "SELECT array_agg(DISTINCT product) FILTER (WHERE product IS NOT NULL) AS products, "
            "platform, integration, name, type, action, version_added, date_added, date_source, "
            "date_evidence_id, evidence_id FROM v_chronology "
            f"WHERE {' AND '.join(where)} "
            "GROUP BY platform, integration, raw_name, name, type, action, version_added, "
            "date_added, date_source, date_evidence_id, evidence_id "
            f"ORDER BY date_added {'DESC' if args.newest_first else 'ASC'} NULLS LAST, "
            "platform, integration, name"
        ),
        values,
    ).all()
    rows = []
    for r in found:
        products = r.products or []
        row = {
            "product": products[0] if len(products) == 1 else None,
            "products": products if len(products) > 1 else None,
            "platform": r.platform,
            "integration": r.integration,
            "name": r.name,
            "type": r.type,
            "action": r.action,
            "date_added": r.date_added.isoformat() if r.date_added else "unknown",
            "version_added": r.version_added,
            "date_source": r.date_source if r.date_added else None,
        }
        # The line that gives the date first, then the use case itself.
        ids = dict.fromkeys(e for e in (r.date_evidence_id, r.evidence_id) if e is not None)
        rows.append({**{k: v for k, v in row.items() if v is not None}, "evidence_ids": list(ids)})
    if not rows:
        notes.insert(0, f"No use cases match. {_searched(c, values)}")
        return _result(rows, limit, note=" ".join(n for n in notes if n))
    dated = [r for r in found if r.date_added]
    first: dict[str, list] = {}
    for r in sorted(dated, key=lambda r: r.date_added):
        same = first.setdefault(r.platform, [])
        if not same or same[0].date_added == r.date_added:
            same.append(r)
    if first:
        listed = "; ".join(
            f"{p} {rs[0].date_added} ({rs[0].name}{f' and {len(rs) - 1} more' if rs[1:] else ''})"
            for p, rs in first.items()
        )
        used = "; ".join(
            f"{k} = {what}"
            for k, what in DATE_SOURCES.items()
            if any(r.date_source == k for r in dated)
        )
        # A changelog may first name something that was there before, and files get moved.
        notes.append(
            f"Earliest known date on each platform: {listed}. A date is the latest a use case can "
            f"have been added, not proof that it was new then: say 'by' that date ({used})."
        )
    if undated := len(found) - len(dated):
        notes.append(f"{undated} without a known date.")
    counts = dict(sorted(Counter(r.platform for r in found).items()))
    return _result(rows, limit, counts=counts, note=" ".join(n for n in notes if n))


def _plain_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else round(float(value), 4)
    if isinstance(value, str) and len(value) > CELL:
        return value[:CELL] + "…"
    if isinstance(value, list | tuple):
        return [_plain_value(v) for v in value[:SQL_LIST]]
    return value


def _database_error(e: DBAPIError, query: str, cfg: Config) -> str:
    """Postgres's own message, with the columns to choose from when one does not exist."""
    message = str(e.orig).splitlines()[0]
    if isinstance(e.orig, psycopg.errors.QueryCanceled):
        return "The query took too long. Filter it more, or join fewer views."
    if isinstance(e.orig, psycopg.errors.UndefinedColumn):
        used = [v for v in cfg.views if re.search(rf"\b{v}\b", query)]
        message += " Columns: " + "; ".join(f"{v}({', '.join(cfg.views[v].columns)})" for v in used)
    return message


def sql(c: Connection, names: Names, args: SqlArgs, limit: int) -> ToolResult:
    try:
        query, citable = check_query(args.query, set(names.cfg.views))
    except QueryRefused as e:
        raise ToolError(str(e)) from e
    try:
        c.execute(text("SET LOCAL transaction_read_only = on"))
        # No parameters: a "%" or ":x" in the query is part of it.
        run = c.execution_options(no_parameters=True).exec_driver_sql
        found = run(f"SELECT * FROM ({query}) AS q LIMIT {SQL_ROWS + 1}")
        columns, data = list(found.keys()), found.all()
        total = len(data)
        if total > SQL_ROWS:
            total = run(f"SELECT count(*) FROM ({query}) AS q").scalar_one()
    except DBAPIError as e:
        raise ToolError(_database_error(e, query, names.cfg)) from e
    rows = []
    for values in data[:SQL_ROWS]:
        row: dict[str, Any] = {}
        ids: list[int] = []
        for name, value in zip(columns, values, strict=True):
            if is_evidence(name):
                ids += [v for v in (value if isinstance(value, list) else [value]) if v is not None]
                continue
            key, n = name, 2
            while key in row:
                key, n = f"{name}_{n}", n + 1
            row[key] = _plain_value(value)
        rows.append({**row, "evidence_ids": list(dict.fromkeys(ids))[:PER_ROW] if citable else []})
    result = _result(rows, limit)
    result.total, result.truncated = total, total > len(result.rows)
    if not rows:
        result.note = f"The query returned no rows. {_searched(c, {})}"
    elif result.truncated:
        result.note = f"The first {len(result.rows)} of {total} rows. Use count(*) to count."
    elif not any(r["evidence_ids"] for r in rows):
        result.note = "No evidence ids were selected, so cite this result's query_id."
    return result


def _numbered(lines: list[str], start: int) -> str:
    return "\n".join(f"{n}: {line[:LINE]}" for n, line in enumerate(lines, start))


def read_source(c: Connection, names: Names, args: ReadSourceArgs, limit: int) -> ToolResult:
    fact = None
    if args.evidence_id is not None:
        fact = c.execute(
            text("SELECT * FROM evidence WHERE id = :id"), {"id": args.evidence_id}
        ).one_or_none()
        if fact is None:
            raise NothingFound(f"There is no evidence E{args.evidence_id} in the index.")
        source_id, path = fact.source_id, fact.path
        first, last = max(1, fact.line_start - AROUND), fact.line_end + AROUND
    else:
        source_id, path = args.source_id, args.path
        first = args.line_start or 1
        last = args.line_end or first + SOURCE_LINES - 1
        # Files stay on disk after their integration leaves the index; only indexed ones are read.
        known = (
            source_id in names.cfg.profiles
            and c.execute(
                text("SELECT EXISTS (SELECT 1 FROM evidence WHERE source_id = :s AND path = :p)"),
                {"s": source_id, "p": path},
            ).scalar_one()
        )
        if not known:
            raise NothingFound(
                f"No indexed fact comes from '{path}' in source '{source_id}'. Use the source_id "
                "and path of a read_source row."
            )
    notes = []
    if last - first >= SOURCE_LINES:
        last = first + SOURCE_LINES - 1
        notes.append(f"Only {SOURCE_LINES} lines are shown at a time.")
    try:
        stored = stored_file(source_id, path, get_settings().data_dir)
    except ValueError as e:
        raise ToolError(str(e)) from e
    lines: list[str] = []
    if stored:
        lines = stored.read_bytes().decode("utf-8-sig", "replace").splitlines()
        if first > len(lines):
            raise ToolError(f"'{path}' has {len(lines)} lines.")
        last = min(last, len(lines))
    row: dict[str, Any] = {"source_id": source_id, "path": path}
    platform = names.cfg.profiles[source_id].platform if source_id in names.cfg.profiles else None
    row["platform"] = platform
    if fact:
        row |= {"line_start": fact.line_start, "line_end": fact.line_end, "quote": fact.quote}
        row |= {"url": fact.url, "commit_or_version": fact.commit_or_version}
        ids = [fact.id]
    else:
        overlapping = text(
            "SELECT id FROM evidence WHERE source_id = :s AND path = :p "
            "AND line_start <= :b AND line_end >= :a ORDER BY line_end - line_start, id LIMIT :n"
        )
        p = {"s": source_id, "p": path, "a": first, "b": last, "n": EXAMPLES}
        ids = list(c.execute(overlapping, p).scalars())
        if not ids:
            notes.append("No indexed fact comes from these lines: cite this result's query_id.")
    if stored:
        row["lines"] = _numbered(lines[first - 1 : last], first)
        row["file_lines"] = len(lines)
        if fact and squeeze(fact.quote.splitlines()[0]) not in squeeze(
            "\n".join(lines[first - 1 : last])
        ):
            notes.append("The stored file has changed since this was indexed; trust the quote.")
    else:
        notes.append("The file is not stored on this server, so only the quote is known.")
    row = {k: v for k, v in row.items() if v is not None}
    return _result([{**row, "evidence_ids": ids}], limit, note=" ".join(notes))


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
    "compare_mappings": (CompareMappingsArgs, compare_mappings),
    "coverage": (CoverageArgs, coverage),
    "priorities": (PrioritiesArgs, priorities),
    "licensing": (LicensingArgs, licensing),
    "chronology": (ChronologyArgs, chronology),
    "read_source": (ReadSourceArgs, read_source),
    "sql": (SqlArgs, sql),
}
ARGUMENTS = {name for args, _ in TOOLS.values() for name in args.model_fields}


def _schema(args: type[Args]) -> dict:
    """The arguments' JSON schema in its shortest form: small models lose track of long ones."""
    schema = args.model_json_schema()
    properties = {}
    for name, p in schema["properties"].items():
        kind = next((k for k in p.get("anyOf", []) if k.get("type") != "null"), p)
        keep = ("type", "enum", "items", "description")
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
        with agent_engine().connect() as c:
            names = Names(c, cfg)
            given, moved = names.placed(given, model.model_fields)
            args = model.model_validate(given)
            result = function(c, names, args, cfg.models.limits.tool_max_rows)
            result.note = " ".join(filter(None, [result.note, moved])) or None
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
