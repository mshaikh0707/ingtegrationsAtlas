"""Fill fields from the profile's declarative selectors."""

import re
from collections.abc import Iterator
from functools import lru_cache
from typing import Any

import jmespath

from atlas.config.models import Selector, SourceProfile
from atlas.ingest import globs
from atlas.ingest.discover import Unit
from atlas.ingest.readers import ReadResult, kql
from atlas.ingest.readers.base import squash
from atlas.ingest.readers.locate import locate, locate_record, locate_written
from atlas.ingest.records import (
    EndpointRec,
    Ev,
    IntegrationRecord,
    MappingRec,
    PermissionRec,
    Scalar,
    UseCaseRec,
)

Reads = dict[str, ReadResult]  # path inside the unit -> file
SCALARS = ("name", "version", "publisher", "description", "categories", "product_hint")

# {{field}} or {{{field}}}; not {{#field}}…{{/field}}, which only tests whether it is there
TEMPLATE = re.compile(r"\{\{\{?\s*([^{}#^/!>\s][^{}]*?)\s*\}?\}\}")

_jmes = lru_cache(maxsize=512)(jmespath.compile)


@lru_cache(maxsize=512)
def _regex(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.MULTILINE)


def _last_names(expr: str) -> list[str]:
    """Key names an expression ends on: "a.b || c" gives b, c."""
    return [m[-1] for part in expr.split("||") if (m := re.findall(r"[A-Za-z_][\w$-]*", part))]


def _flat(value: Any) -> str | list[str] | None:
    if isinstance(value, str | int | float) and not isinstance(value, bool):
        return str(value).strip() or None
    if isinstance(value, list):
        return [str(v).strip() for v in value if isinstance(v, str | int | float)] or None
    return None


def _select_tree(s: Selector, rr: ReadResult) -> Iterator[tuple[dict, tuple[int, int, str]]]:
    if rr.data is None:
        return
    found = _jmes(s.jmespath).search(rr.data)
    if found is None or found is False:
        return
    for item in found if s.many and isinstance(found, list) else [found]:
        keys: list[tuple[str | None, str]] = []  # (key, value) pairs, for finding the evidence
        if s.fields:
            record = {}
            for field, expr in s.fields.items():
                value = record[field] = _flat(_jmes(expr).search(item))
                if isinstance(value, str) and len(value) < 200:
                    keys.append((_last_names(expr)[0], value))
                elif isinstance(value, list):
                    keys += [(None, v) for v in value if len(v) < 200]
        elif isinstance(item, dict):
            record = {k: _flat(v) for k, v in item.items()}
        else:
            record = {"value": _flat(item)}
        record = {k: v for k, v in record.items() if v is not None}
        if not record:
            continue
        if keys:
            where = locate_record(rr, keys)
        else:
            first = next(iter(record.values()))
            text = first if isinstance(first, str) else first[0]
            names = _last_names(s.jmespath)
            near = next((n for n in names if any(n in x and text in x for x in rr.squashed)), None)
            where = locate(rr, text, near)
        yield record, where


def _select_kql(s: Selector, rr: ReadResult) -> Iterator[tuple[dict, tuple[int, int, str]]]:
    queries: Any = rr.text
    if s.jmespath and rr.data is not None:
        queries = _jmes(s.jmespath).search(rr.data)
    for query in queries if isinstance(queries, list) else [queries]:
        for a in kql.assignments(query) if isinstance(query, str) else []:
            if where := locate_written(rr, a.text):
                record = {"target_field": a.target, "transform": a.expression}
                yield {**record, "source_field": a.sources}, where


def _select(s: Selector, rr: ReadResult) -> Iterator[tuple[dict, tuple[int, int, str]]]:
    if s.kql:
        yield from _select_kql(s, rr)
    elif s.jmespath:
        yield from _select_tree(s, rr)
    elif s.regex:
        for m in _regex(s.regex).finditer(rr.text):
            start = rr.text.count("\n", 0, m.start()) + 1
            end = start + m[0].rstrip("\n").count("\n")
            groups = {k: v.strip() for k, v in m.groupdict().items() if v and v.strip()}
            quote = rr.quote(start, end, squash(m[0]))
            yield groups or {"value": m[0].strip()}, (start, end, quote)
    elif s.conf:
        for stanza in rr.stanzas:
            if not re.search(s.conf.stanza, stanza.name):
                continue
            for key, value, line in stanza.entries:
                if not re.search(s.conf.key, key):
                    continue
                record = {"raw_name": stanza.name, "key": key, "value": value}
                where = (line, line, rr.quote(line, line))
                if s.conf.value is None:
                    yield record, where
                    continue
                for m in re.finditer(s.conf.value, value):
                    yield {**record, **{k: v for k, v in m.groupdict().items() if v}}, where
    elif s.table:
        for table in rr.tables:
            if s.table.heading and not re.search(s.table.heading, table.heading or ""):
                continue
            for cells, line in table.rows:
                record = {f: cells[i] for f, i in s.table.columns.items() if i < len(cells)}
                if any(record.values()):
                    yield record, (line, line, rr.quote(line, line))


def _add(rec: IntegrationRecord, field: str, s: Selector, r: dict, ev: Ev, folder: str | None):
    first = next((v for v in r.values() if isinstance(v, str)), None)
    if field == "use_cases":
        raw = folder or r.get("raw_name") or r.get("name") or r.get("value") or first
        if not raw or any(u.raw_name == raw for u in rec.use_cases):
            return
        name = r.get("name") or (r.get("value") if s.conf is None else None) or raw
        rec.use_cases.append(
            UseCaseRec(
                raw_name=raw,
                name=name if " " in name else name.replace("_", " "),
                description=r.get("description"),
                type=r.get("type") or s.type,
                action=r.get("action") or s.action,
                category=s.category,
                ev=ev,
                via="rule",
            )
        )
    elif field == "endpoints" and (url := r.get("url_or_path") or r.get("value")):
        extra = {k: r[k] for k in ("method", "auth", "pagination", "rate_limit") if k in r}
        rec.endpoints.append(EndpointRec(url_or_path=url, ev=ev, via="rule", **extra))
    elif field == "permissions" and (scope := r.get("scope_or_role") or r.get("value")):
        rec.permissions.append(PermissionRec(scope_or_role=scope, ev=ev, via="rule"))


def _source_fields(value: str | list[str] | None) -> Iterator[tuple[str, str | None]]:
    """The fields a mapping reads, each with the text template it is put in, if any."""
    for v in [value] if isinstance(value, str) else value or []:
        if named := TEMPLATE.findall(v):
            yield from ((field, None if TEMPLATE.fullmatch(v) else v) for field in named)
        elif "{{" not in v:
            yield v, None


def _add_mappings(
    rec: IntegrationRecord, seen: set[tuple], s: Selector, r: dict, ev: Ev, use_case: str | None
) -> None:
    target = r.get("target_field")
    for source, template in _source_fields(r.get("source_field")) if target else []:
        key = (use_case, source, target)
        if source == target or key in seen:
            continue
        seen.add(key)
        rec.field_mappings.append(
            MappingRec(
                source_field=source,
                target_field=target,
                target_schema=s.target_schema or "custom",
                transform=r.get("transform") or template,
                use_case_raw_name=use_case,
                ev=ev,
                via="rule",
            )
        )


def apply(profile: SourceProfile, unit: Unit, reads: Reads, rec: IntegrationRecord) -> None:
    seen: set[tuple] = set()
    for field, selectors in profile.rules.items():
        for s in selectors:
            if field in SCALARS and field in rec.scalars:
                break
            for path in unit.files.get(s.role, []):
                if s.file and not globs.matches(path, s.file):
                    continue
                parts = path.split("/")
                folder = parts[s.name_from_path] if s.name_from_path is not None else None
                for record, (start, end, quote) in _select(s, reads[path]):
                    ev = Ev(
                        path=unit.source_path(path), line_start=start, line_end=end, quote=quote
                    )
                    if field == "field_mappings":
                        _add_mappings(rec, seen, s, record, ev, folder)
                        continue
                    if field not in SCALARS:
                        _add(rec, field, s, record, ev, folder)
                        continue
                    value = record.get("value") or next(iter(record.values()))
                    rec.scalars[field] = Scalar(value=value, ev=ev, via="rule")
                    break
                if field in SCALARS and field in rec.scalars:
                    break
