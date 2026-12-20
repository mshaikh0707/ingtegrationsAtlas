"""Changelog parsers, one per format. Entries come back newest first, as files list them."""

import re
from datetime import datetime

from atlas.config.models import ChangelogSpec, SourceProfile
from atlas.ingest.discover import Unit
from atlas.ingest.readers import ReadResult
from atlas.ingest.records import ChangelogEntry, Ev
from atlas.ingest.rules import Reads

VERSION_HEADING = re.compile(
    r"\[?v?(\d+(?:\.\d+){1,3})\]?(?:\s*(?:[-–/(]|\s)\s*(\d{4}-\d{2}-\d{2}))?(?![\w.])"
)
VERSION = re.compile(r"v?(\d+(?:\.\d+){1,3}\S*)")


def _iso(text: str | None, fmt: str | None) -> str | None:
    """An ISO date, or None. Without a declared format only ISO dates are accepted."""
    if not text:
        return None
    try:
        return datetime.strptime(text.strip(), fmt or "%Y-%m-%d").date().isoformat()
    except ValueError:
        return None


def _entry(rr: ReadResult, path: str, version: str, date: str | None, notes: str, a: int, b: int):
    ev = Ev(path=path, line_start=a, line_end=b, quote=rr.quote(a, b))
    return ChangelogEntry(version=version, date=date, notes=notes.strip(), ev=ev)


def _markdown_table(spec: ChangelogSpec, rr: ReadResult, path: str) -> list[ChangelogEntry]:
    col = {"version": 0, "date": 1, "notes": 2, **spec.columns}
    out = []
    for table in rr.tables:
        for cells, line in table.rows:
            found = VERSION.match(cells[col["version"]]) if len(cells) > col["version"] else None
            if not found:
                continue
            date = cells[col["date"]] if len(cells) > col["date"] else None
            notes = cells[col["notes"]] if len(cells) > col["notes"] else ""
            out.append(_entry(rr, path, found[1], _iso(date, spec.date_format), notes, line, line))
    return out


def _markdown_headings(spec: ChangelogSpec, rr: ReadResult, path: str) -> list[ChangelogEntry]:
    out = []
    for s in rr.sections:
        if s.level > 3 or not (found := VERSION_HEADING.match(s.heading)):
            continue
        notes = "\n".join(rr.lines[s.line_start : s.line_end])
        end = max(s.line_start, s.line_end)
        out.append(_entry(rr, path, found[1], _iso(found[2], None), notes, s.line_start, end))
    return out


def _yaml_list(spec: ChangelogSpec, rr: ReadResult, path: str) -> list[ChangelogEntry]:
    out = []
    cursor = 0
    for item in rr.data if isinstance(rr.data, list) else []:
        if not isinstance(item, dict) or not item.get(spec.version_key):
            continue
        version = str(item[spec.version_key])
        changes = item.get(spec.notes_key) or []
        if isinstance(changes, list):
            notes = "\n".join(
                str(c.get("description", "")) if isinstance(c, dict) else str(c) for c in changes
            )
        else:
            notes = str(changes)
        line = next(
            (
                i + 1
                for i in range(cursor, len(rr.lines))
                if spec.version_key in rr.lines[i] and version in rr.lines[i]
            ),
            cursor + 1,
        )
        cursor = line
        date = _iso(str(item.get(spec.date_key) or ""), spec.date_format)
        out.append(_entry(rr, path, version, date, notes, line, line))
    for this, following in zip(out, out[1:], strict=False):
        this.ev.line_end = max(this.ev.line_start, following.ev.line_start - 1)
        this.ev.quote = rr.quote(this.ev.line_start, this.ev.line_end)
    if out:
        out[-1].ev.line_end = len(rr.lines)
        out[-1].ev.quote = rr.quote(out[-1].ev.line_start, len(rr.lines))
    return out


def _release_note_file(spec: ChangelogSpec, rr: ReadResult, path: str) -> list[ChangelogEntry]:
    found = re.search(spec.filename_version or r"(?P<version>\d+(?:\.\d+)+)", path.split("/")[-1])
    if not found:
        return []
    end = max(1, len(rr.lines))
    return [_entry(rr, path, found["version"], None, rr.text, 1, end)]


PARSERS = {
    "markdown_table": _markdown_table,
    "markdown_headings": _markdown_headings,
    "keep_a_changelog": _markdown_headings,
    "yaml_list": _yaml_list,
    "release_notes_dir": _release_note_file,
}


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def changelog(profile: SourceProfile, unit: Unit, reads: Reads) -> list[ChangelogEntry]:
    spec = profile.changelog or ChangelogSpec(format="markdown_headings")
    out: list[ChangelogEntry] = []
    for path in unit.files.get(spec.role, []):
        out += PARSERS[spec.format](spec, reads[path], unit.source_path(path))
    if spec.format == "release_notes_dir":
        out.sort(key=lambda e: version_key(e.version), reverse=True)
    return out
