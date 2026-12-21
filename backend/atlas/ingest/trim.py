"""The lines of an integration's files that a model reads (plan.md section 6.6)."""

import logging
import re

from pydantic import BaseModel

from atlas.ingest.heuristics import CODE_SIGNALS
from atlas.ingest.readers.base import ReadResult

log = logging.getLogger(__name__)

ORDER = ["connector", "playbook", "mapping", "code", "docs", "manifest", "metrics"]

WHOLE = {"connector": 300, "playbook": 300, "mapping": 200, "manifest": 150, "metrics": 150}
PAD = {"connector": 8, "playbook": 8, "mapping": 6, "code": 20}
MAX_SECTION_LINES = 120
MAX_WINDOW_LINES = 60  # longer code windows are split, so one cannot take the whole budget
COMMENT = re.compile(r"^\s*(#|//|\*|/\*|<!--|--)")
# What a code line is worth to a model: calls and paths most, paging least.
WEIGHTS = {"http": 3, "path": 3, "url": 2, "retry": 2, "paging": 1}
MAX_LINE_CHARS = 400  # a minified file is one huge line

CONFIG_KEYS = re.compile(
    r"https?://|\b(url|uri|endpoint|path|method|scope|permission|auth\w*)\b"
    r"|\b(GET|POST|PUT|PATCH|DELETE)\b",
    re.IGNORECASE,
)
MAPPING_KEYS = re.compile(
    r"rename|alias|FIELDALIAS|EVAL-|extend|project-rename|target_field|\bmap", re.IGNORECASE
)
DOC_HEADINGS = re.compile(
    r"permission|prerequisite|requirement|licen[cs]e|setup|configur|scope|role|data collected"
    r"|supported|overview",
    re.IGNORECASE,
)


class Excerpt(BaseModel):
    path: str  # inside the unit
    line_start: int
    line_end: int
    text: str  # each line prefixed "N| "


def _merge(hits: list[int], pad: int, n: int) -> list[tuple[int, int]]:
    """Windows of `pad` lines around each hit (1-based), overlapping ones merged."""
    out: list[tuple[int, int]] = []
    for h in sorted(hits):
        a, b = max(1, h - pad), min(n, h + pad)
        if out and a <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _hits(rr: ReadResult, pattern: re.Pattern[str]) -> list[int]:
    return [i for i, line in enumerate(rr.lines, 1) if pattern.search(line)]


def code_weight(line: str) -> int:
    """How much a code line says about API calls, retries or paging.

    A URL in a comment is usually a licence or a link to docs, so comments count only for
    retry and paging words.
    """
    names = {n for n, pattern in CODE_SIGNALS.items() if pattern.search(line)}
    if COMMENT.match(line):
        names &= {"retry", "paging"}
    return sum(WEIGHTS[n] for n in names)


def _split(windows: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for a, b in windows:
        while b - a + 1 > MAX_WINDOW_LINES:
            out.append((a, a + MAX_WINDOW_LINES - 1))
            a += MAX_WINDOW_LINES
        out.append((a, b))
    return out


def spans(role: str, rr: ReadResult) -> list[tuple[int, int]]:
    """The line ranges of one file worth showing, for its role."""
    n = len(rr.lines)
    if n == 0:
        return []
    if role in WHOLE and n <= WHOLE[role]:
        return [(1, n)]
    if role in ("connector", "playbook"):
        return _merge(_hits(rr, CONFIG_KEYS), PAD[role], n)
    if role == "mapping":
        return _merge(_hits(rr, MAPPING_KEYS), PAD[role], n)
    if role == "code":
        hits = [i for i, line in enumerate(rr.lines, 1) if code_weight(line)]
        return _split(_merge(hits, PAD[role], n))
    if role == "docs":
        return [
            (s.line_start, min(s.line_end, s.line_start + MAX_SECTION_LINES - 1))
            for s in rr.sections
            if DOC_HEADINGS.search(s.heading)
        ]
    return [(1, min(n, WHOLE.get(role, MAX_SECTION_LINES)))]


def _density(ex: Excerpt, rr: ReadResult) -> float:
    weight = sum(code_weight(rr.lines[i - 1]) for i in range(ex.line_start, ex.line_end + 1))
    return weight / max(1, len(ex.text))


def excerpt(path: str, rr: ReadResult, a: int, b: int) -> Excerpt:
    text = "\n".join(f"{i}| {rr.lines[i - 1][:MAX_LINE_CHARS]}" for i in range(a, b + 1))
    return Excerpt(path=path, line_start=a, line_end=b, text=text)


def build_excerpts(
    files: dict[str, list[str]],
    reads: dict[str, ReadResult],
    roles: list[str],
    budget_chars: int,
) -> tuple[list[Excerpt], list[str]]:
    """Excerpts in role order until the budget is spent, and what did not fit.

    Within the code role the densest windows go first, then all are shown in file order.
    """
    out: list[Excerpt] = []
    dropped: list[str] = []
    used = 0
    seen: set[str] = set()
    for role in [r for r in ORDER if r in roles]:
        candidates: list[Excerpt] = []
        for path in files.get(role, []):
            if path in seen or path not in reads:
                continue
            seen.add(path)
            candidates += [excerpt(path, reads[path], a, b) for a, b in spans(role, reads[path])]
        if role == "code":
            candidates.sort(key=lambda e: -_density(e, reads[e.path]))
        chosen: list[Excerpt] = []
        for ex in candidates:
            if used + len(ex.text) > budget_chars:
                dropped.append(f"{ex.path}:{ex.line_start}-{ex.line_end}")
                continue
            chosen.append(ex)
            used += len(ex.text)
        order = {e.path: i for i, e in enumerate(candidates)} if role != "code" else {}
        out += sorted(chosen, key=lambda e: (order.get(e.path, 0), e.path, e.line_start))
    if dropped:
        log.info("excerpt budget of %d characters left out %d ranges", budget_chars, len(dropped))
    return out, dropped
