"""Platform-neutral defaults for fields the rules left empty."""

import re

from atlas.config.models import SourceProfile
from atlas.ingest.discover import Unit
from atlas.ingest.readers.locate import locate
from atlas.ingest.records import Ev, IntegrationRecord, Scalar
from atlas.ingest.rules import Reads, _flat

MANIFEST_KEYS = {
    "name": ("title", "display_name", "displayName", "name", "Name"),
    "version": ("version", "Version", "app_version"),
    "description": ("description", "Description"),
    "categories": ("categories", "category", "Categories"),
    "publisher": ("publisher", "author", "vendor", "publisherId", "Author"),
}

# Hints for choosing which code to show a model; never stored as facts.
CODE_SIGNALS = {
    "url": re.compile(r"https?://[^\s'\"<>)]+"),
    "path": re.compile(r"[\"'](/[A-Za-z0-9_\-{}./:]{3,})[\"']"),
    "http": re.compile(
        r"\b(get|post|put|patch|delete|request)\s*\("
        r"|method\s*[=:]\s*[\"'](GET|POST|PUT|PATCH|DELETE)",
    ),
    "retry": re.compile(r"retry|backoff|sleep|\b429\b|rate.?limit", re.IGNORECASE),
    "paging": re.compile(
        r"\bnext(_page|Link|Token)?\b|\b(cursor|offset|page(_?size)?|limit)\b", re.IGNORECASE
    ),
}


def code_signals(line: str) -> set[str]:
    return {name for name, pattern in CODE_SIGNALS.items() if pattern.search(line)}


def apply(profile: SourceProfile, unit: Unit, reads: Reads, rec: IntegrationRecord) -> None:
    for field, keys in MANIFEST_KEYS.items():
        if field in rec.scalars:
            continue
        for path in unit.files.get("manifest", []):
            data = reads[path].data
            if not isinstance(data, dict):
                continue
            hit = next(((k, v) for k in keys if (v := _flat(data.get(k)))), None)
            if hit:
                key, value = hit
                first = value if isinstance(value, str) else value[0]
                start, end, quote = locate(reads[path], first, key)
                ev = Ev(path=unit.source_path(path), line_start=start, line_end=end, quote=quote)
                rec.scalars[field] = Scalar(value=value, ev=ev, via="heuristic")
                break
    if hint := rec.text("product_hint") or rec.text("name") or unit.name_guess:
        rec.product_hints = [hint]
