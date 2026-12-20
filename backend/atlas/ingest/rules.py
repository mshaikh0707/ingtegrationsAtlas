"""Fill fields from the profile's declarative selectors."""

import re
from collections.abc import Iterator
from functools import lru_cache
from typing import Any

import jmespath

from atlas.config.models import Selector, SourceProfile
from atlas.ingest import globs
from atlas.ingest.discover import Unit
from atlas.ingest.readers import ReadResult
from atlas.ingest.readers.locate import locate, locate_record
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
        keys: dict[str, str] = {}  # key in the file -> value, for finding the evidence
        if s.fields:
            record = {}
            for field, expr in s.fields.items():
                record[field] = _flat(_jmes(expr).search(item))
                if isinstance(record[field], str) and len(record[field]) < 200:
                    keys[_last_names(expr)[-1]] = record[field]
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


def _select(s: Selector, rr: ReadResult) -> Iterator[tuple[dict, tuple[int, int, str]]]:
    if s.jmespath:
        yield from _select_tree(s, rr)
    elif s.regex:
        for m in _regex(s.regex).finditer(rr.text):
            start = rr.text.count("\n", 0, m.start()) + 1
            end = start + m[0].rstrip("\n").count("\n")
            groups = {k: v.strip() for k, v in m.groupdict().items() if v and v.strip()}
            yield groups or {"value": m[0].strip()}, (start, end, rr.quote(start, end))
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
    elif field == "field_mappings" and r.get("source_field") and r.get("target_field"):
        rec.field_mappings.append(
            MappingRec(
                source_field=r["source_field"],
                target_field=r["target_field"],
                target_schema=s.target_schema or "custom",
                transform=r.get("transform"),
                ev=ev,
                via="rule",
            )
        )
    elif field == "permissions" and (scope := r.get("scope_or_role") or r.get("value")):
        rec.permissions.append(PermissionRec(scope_or_role=scope, ev=ev, via="rule"))


def apply(profile: SourceProfile, unit: Unit, reads: Reads, rec: IntegrationRecord) -> None:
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
                    if field not in SCALARS:
                        _add(rec, field, s, record, ev, folder)
                        continue
                    value = record.get("value") or next(iter(record.values()))
                    rec.scalars[field] = Scalar(value=value, ev=ev, via="rule")
                    break
                if field in SCALARS and field in rec.scalars:
                    break
