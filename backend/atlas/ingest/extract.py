"""Read an integration in depth with a model; keep only what its files really say (§6.7)."""

import hashlib
import logging
import re
from collections import Counter

from atlas.config.loader import Config
from atlas.config.models import SourceProfile
from atlas.ingest import prompts
from atlas.ingest.discover import Unit
from atlas.ingest.prompts import ExEv, ExtractionOutput
from atlas.ingest.readers import read
from atlas.ingest.readers.base import ReadResult, squash
from atlas.ingest.readers.locate import quote_ok
from atlas.ingest.records import (
    EndpointRec,
    ErrorHandlingRec,
    Ev,
    IntegrationRecord,
    MappingRec,
    PermissionRec,
    UseCaseRec,
)
from atlas.ingest.trim import build_excerpts
from atlas.llm.gateway import LLMOutputError, complete

log = logging.getLogger(__name__)

MIN_QUOTE_CHARS = 8  # a shorter quote, such as "GET", is found almost anywhere
MAX_FILES_PER_ROLE = 60
VAR = re.compile(r"\{\{?[^}]*\}\}?|\$\{[^}]*\}|<[^>]+>|:\w+|%s")


def _reads(
    profile: SourceProfile, unit: Unit
) -> tuple[dict[str, list[str]], dict[str, ReadResult]]:
    files = {role: unit.files.get(role, [])[:MAX_FILES_PER_ROLE] for role in profile.llm.roles}
    reads: dict[str, ReadResult] = {}
    for paths in files.values():
        for path in paths:
            if path not in reads:
                try:
                    reads[path] = read(unit.unit_dir / path, profile.max_file_bytes)
                except OSError:
                    log.warning("%s: %s could not be read", unit.unit_key, path)
    return files, reads


def _path(ev: ExEv, reads: dict[str, ReadResult]) -> str | None:
    """The cited file, also when the model kept a folder prefix or a stray separator."""
    path = ev.path.strip().strip("=").strip().replace("\\", "/")
    if path in reads:
        return path
    matches = [p for p in reads if path.endswith(f"/{p}") or p.endswith(f"/{path}")]
    return matches[0] if len(matches) == 1 else None


def _lines(rr: ReadResult, a: int, b: int, pad: int = 2) -> str:
    text = " ".join(rr.lines[max(0, a - 1 - pad) : b + pad]).replace("_", " ")
    return squash(text).lower()


def _core(url_or_path: str) -> str:
    """The longest literal part of a URL or path, which its evidence must show."""
    parts = [p for p in VAR.split(url_or_path.split("?")[0]) if p.strip("/")]
    return max(parts, key=len, default="").strip("/").lower()


class Checker:
    """Turns the model's evidence into stored evidence, or refuses it."""

    def __init__(self, unit: Unit, reads: dict[str, ReadResult], stats: Counter[str]) -> None:
        self.unit, self.reads, self.stats = unit, reads, stats

    def ev(self, ev: ExEv, *must_show: str) -> Ev | None:
        path = _path(ev, self.reads)
        needle = squash(ev.quote)
        found = None
        if path and len(needle) >= MIN_QUOTE_CHARS:
            rr = self.reads[path]
            found = quote_ok(rr.lines, ev.line_start, ev.line_end, ev.quote)
            if found:
                shown = _lines(rr, *found)
                if any(v and squash(v.replace("_", " ")).lower() not in shown for v in must_show):
                    found = None
        if not found or not path:
            self.stats["dropped_unverified"] += 1
            return None
        a, b = found
        quote = self.reads[path].quote(a, b, around=needle[:60])
        return Ev(path=self.unit.source_path(path), line_start=a, line_end=b, quote=quote)


def _merge(out: ExtractionOutput, rec: IntegrationRecord, check: Checker, stats: Counter[str]):
    names = {u.raw_name.lower() for u in rec.use_cases}
    for u in out.use_cases:
        said = u.raw_name.replace("_", " ")
        if u.raw_name.lower() in names or not (ev := check.ev(u.ev, said)):
            continue
        names.add(u.raw_name.lower())
        rec.use_cases.append(
            UseCaseRec(
                raw_name=u.raw_name,
                name=u.name,
                type=u.type,
                action=u.action,
                category=u.category,
                data_objects=u.data_objects,
                endpoint_refs=u.endpoints,
                ev=ev,
                via="llm",
            )
        )
        stats["llm_use_cases"] += 1

    seen = {((e.method or "").upper(), e.url_or_path) for e in rec.endpoints}
    for e in out.endpoints:
        key = ((e.method or "").upper(), e.url_or_path)
        if key in seen or not (ev := check.ev(e.ev, _core(e.url_or_path))):
            continue
        seen.add(key)
        rec.endpoints.append(
            EndpointRec(
                method=e.method,
                url_or_path=e.url_or_path,
                auth=e.auth,
                pagination=e.pagination,
                rate_limit=e.rate_limit,
                ev=ev,
                via="llm",
            )
        )
        stats["llm_endpoints"] += 1

    pairs = {(m.source_field, m.target_field) for m in rec.field_mappings}
    for m in out.field_mappings:
        pair = (m.source_field, m.target_field)
        if pair in pairs or not (ev := check.ev(m.ev, m.source_field, m.target_field)):
            continue
        pairs.add(pair)
        rec.field_mappings.append(
            MappingRec(
                source_field=m.source_field,
                target_field=m.target_field,
                target_schema=m.target_schema,
                transform=m.transform,
                use_case_raw_name=m.use_case_raw_name,
                ev=ev,
                via="llm",
            )
        )
        stats["llm_mappings"] += 1

    h = out.error_handling
    known = h and any(v is not None for v in (h.has_retry, h.backoff, h.handles_429, h.logs_errors))
    if h and known and rec.error_handling is None and (ev := check.ev(h.ev)):
        rec.error_handling = ErrorHandlingRec(
            has_retry=h.has_retry,
            backoff=h.backoff,
            max_retries=h.max_retries,
            handles_429=h.handles_429,
            logs_errors=h.logs_errors,
            ev=ev,
            via="llm",
        )
        stats["llm_error_handling"] += 1

    scopes = {p.scope_or_role.lower() for p in rec.permissions}
    for p in out.permissions:
        if p.scope_or_role.lower() in scopes or not (ev := check.ev(p.ev, p.scope_or_role)):
            continue
        scopes.add(p.scope_or_role.lower())
        rec.permissions.append(
            PermissionRec(
                scope_or_role=p.scope_or_role,
                use_case_raw_name=p.use_case_raw_name,
                ev=ev,
                via="llm",
            )
        )
        stats["llm_permissions"] += 1


def deep_extract(
    cfg: Config, profile: SourceProfile, unit: Unit, rec: IntegrationRecord, role: str
) -> Counter[str]:
    """Add what a model finds in the unit's files to `rec`; every item is quote-checked.

    Raises LLMUnavailable when the model cannot be reached; an unusable answer is counted.
    """
    stats: Counter[str] = Counter()
    spec = cfg.models.roles[role]
    budget = spec.max_input_chars or cfg.models.limits.extract_input_chars
    files, reads = _reads(profile, unit)
    excerpts, dropped = build_excerpts(files, reads, profile.llm.roles, budget)
    stats["excerpts_dropped"] += len(dropped)
    if not excerpts:
        stats["no_excerpts"] += 1
        return stats
    messages = [
        {"role": "system", "content": prompts.system(cfg.taxonomy)},
        {"role": "user", "content": prompts.user(profile, rec, excerpts)},
    ]
    key = hashlib.sha256(
        "\0".join([spec.model, prompts.PROMPT_VERSION, *(m["content"] for m in messages)]).encode()
    ).hexdigest()
    try:
        result = complete(role, messages, json_schema=ExtractionOutput, cache_key=key)
    except LLMOutputError as e:
        log.warning("%s: %s gave no usable answer: %s", unit.unit_key, spec.model, e)
        stats["failed_extraction"] += 1
        return stats
    out = ExtractionOutput.model_validate(result.data or {})
    _merge(out, rec, Checker(unit, reads, stats), stats)
    return stats
