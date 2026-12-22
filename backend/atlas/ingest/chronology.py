"""Changelogs and dates (plan.md section 6.9).

Changelog parsers, one per format, return entries newest first, as files list them.
`first_added` reads when each file entered a repository from its Git history, and
`date_use_cases` dates each use case from those two.
"""

import logging
import re
import threading
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from atlas.config.models import ChangelogSpec, SourceProfile
from atlas.ingest.discover import Unit
from atlas.ingest.fetch.base import FetchError
from atlas.ingest.fetch.git import git
from atlas.ingest.readers import ReadResult
from atlas.ingest.records import ChangelogEntry, Ev, IntegrationRecord
from atlas.ingest.rules import Reads

log = logging.getLogger(__name__)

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


# --- dates ----------------------------------------------------------------------------------

_first_added: dict[tuple[str, str], dict[str, str]] = {}
_lock = threading.Lock()


def first_added(git_dir: Path | None, commit: str, pathspecs: list[str] = ()) -> dict[str, str]:
    """Repo path -> the ISO date of the commit that added it, from history up to `commit`.

    Read once per repo and commit; empty without a clone, or when Git fails.
    """
    if git_dir is None:
        return {}
    key = (str(git_dir), commit)
    with _lock:
        if key in _first_added:
            return _first_added[key]
        try:
            out = git(
                git_dir,
                *("log", "--diff-filter=A", "--name-only", "--no-renames", "--reverse"),
                *("--format=%x00%as", commit, "--", *pathspecs),
            )
        except FetchError as e:
            log.warning("no Git dates for %s: %s", git_dir.name, e)
            out = b""
        dates: dict[str, str] = {}
        for block in out.decode(errors="replace").split("\0"):
            date, _, names = block.partition("\n")
            for name in names.split("\n"):
                if name.strip():
                    dates.setdefault(name.strip(), date.strip())
        _first_added[key] = dates
        return dates


def pathspecs(profile: SourceProfile) -> list[str]:
    """The profile's sparse paths as Git pathspecs, so history is read only where it matters."""
    return [p.lstrip("/") for p in profile.fetch.sparse_paths if not p.startswith("!")]


def _words(text: str) -> str:
    return " " + " ".join(re.findall(r"[a-z0-9]+", text.lower())) + " "


def _mentions(notes: str, names: list[str], longer: Sequence[str] = ()) -> bool:
    """Whether the notes name one of `names` as whole words. Mentions of `longer` names
    (sibling use cases whose names contain this one, "get user groups" for "get user")
    are taken out first, so they do not count for the shorter name."""
    plain = _words(notes)
    for n in sorted({_words(n) for n in longer if n}, key=len, reverse=True):
        plain = plain.replace(n, " | ")
    return any(len(w) >= 4 and w in plain for w in (_words(n) for n in names if n))


def _oldest(entries: list[ChangelogEntry]) -> ChangelogEntry:
    """By version; entries whose version cannot be compared go last."""
    return min(entries, key=lambda e: (version_key(e.version) or (10**9,), e.date or "9999"))


MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
WRITTEN_DATE = re.compile(rf"\b({MONTHS})\s+(\d{{1,2}}),?\s+(\d{{4}})\b")


def written_date(notes: str) -> str | None:
    """A date written out near the top of release notes: "Published ... February 24, 2021"."""
    head = "\n".join(notes.splitlines()[:3])
    if found := WRITTEN_DATE.search(head):
        try:
            return datetime.strptime(" ".join(found.groups()), "%B %d %Y").date().isoformat()
        except ValueError:
            return None
    return None


def date_use_cases(rec: IntegrationRecord, unit: Unit, added: dict[str, str]) -> None:
    """Set when each use case first appeared, earliest evidence first:
    the oldest changelog entry naming it (`changelog`), else the Git date its file was
    added (`git`), else the integration's oldest changelog entry (`inferred`).

    An entry's date is its own, else one written at the top of its notes, else, when the
    entry has a file to itself (release-note folders), that file's Git date. An entry in a
    shared changelog without dates gives the version only: the date is then the Git date of
    the use case's own file, with `date_source='git'`, or none, with `date_source='changelog'`.
    """

    def repo_path(source_path: str) -> str:
        prefix = f"{unit.unit_key}/" if unit.unit_key else ""
        return unit.repo_path(source_path.removeprefix(prefix))

    per_file: dict[str, int] = {}
    for e in rec.changelog:
        per_file[e.ev.path] = per_file.get(e.ev.path, 0) + 1

    def dated(e: ChangelogEntry) -> str | None:
        if day := e.date or written_date(e.notes):
            return day
        return added.get(repo_path(e.ev.path)) if per_file[e.ev.path] == 1 else None

    oldest = _oldest(rec.changelog) if rec.changelog else None
    names = {_words(n) for u in rec.use_cases for n in (u.raw_name, u.name) if n}
    for u in rec.use_cases:
        own = added.get(repo_path(u.ev.path))
        mine = [u.raw_name, u.name or ""]
        longer = [
            n for n in names if any(len(m) < len(n) and m in n for m in map(_words, mine) if m)
        ]
        named = [e for e in rec.changelog if _mentions(e.notes, mine, longer)]
        if named:
            e = _oldest(named)
            day = dated(e)
            u.version_added, u.date_ev = e.version, e.ev
            u.date_added, u.date_source = (
                # Without a date, the version still comes from the changelog.
                (own, "git") if own and not day else (day, "changelog")
            )
        elif own:
            u.date_added, u.date_source = own, "git"
        elif oldest:
            u.version_added, u.date_added, u.date_ev = oldest.version, dated(oldest), oldest.ev
            u.date_source = "inferred"
