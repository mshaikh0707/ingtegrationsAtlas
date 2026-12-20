"""Find the lines that prove a value."""

import re

from atlas.ingest.readers.base import TEMPLATE_VAR, ReadResult, json_escaped, squash

RECORD_SPAN = 12  # fields of one record sit within this many lines of each other


def _needles(value: str) -> list[str]:
    plain = squash(value)
    return [n for n in dict.fromkeys((plain, squash(json_escaped(value)))) if n]


def _contains(line: str, needle: str) -> bool:
    if TEMPLATE_VAR not in needle:
        return needle in line
    # Variables were replaced while parsing, so match the text around them.
    pieces = [re.escape(p) for p in needle.split(TEMPLATE_VAR)]
    return any(pieces) and re.search(r"\{\{.*?\}\}".join(pieces), line) is not None


def _find(lines: list[str], needles: list[str], near_key: str | None) -> int | None:
    for i, line in enumerate(lines):
        if (near_key is None or near_key in line) and any(_contains(line, n) for n in needles):
            return i + 1
    return None


def locate(rr: ReadResult, value: str, near_key: str | None = None) -> tuple[int, int, str]:
    """(line_start, line_end, quote), 1-based. The quote is always text from those lines."""
    needles = _needles(value)
    line = None
    if needles:
        if near_key:
            line = _find(rr.squashed, needles, near_key)
        line = line or _find(rr.squashed, needles, None)
        if line is None:
            line = _find([x.lower() for x in rr.squashed], [n.lower() for n in needles], None)
        if line is None and len(needles[0]) > 40:
            line = _find(rr.squashed, [needles[0][:40]], None)  # a value wrapped over lines
    if line is not None:
        return line, line, rr.quote(line, line)
    end = min(len(rr.lines), 5)
    return 1, end, rr.quote(1, end)


def locate_record(rr: ReadResult, fields: dict[str, str]) -> tuple[int, int, str]:
    """The smallest group of nearby lines holding every `key: value` pair of a record."""
    if not fields:
        return locate(rr, "")
    hits: list[list[int]] = []
    for key, value in fields.items():
        needles = _needles(value)
        found = [
            i + 1
            for i, line in enumerate(rr.squashed)
            if key in line and any(_contains(line, n) for n in needles)
        ]
        if not found:
            key, value = next(iter(fields.items()))
            return locate(rr, value, key)
        hits.append(found)
    best: tuple[int, int] | None = None
    for first in hits[0]:
        span = [first] + [min(h, key=lambda x, f=first: abs(x - f)) for h in hits[1:]]
        low, high = min(span), max(span)
        if high - low <= RECORD_SPAN and (best is None or high - low < best[1] - best[0]):
            best = (low, high)
    if best is None:
        best = (hits[0][0], hits[0][0])
    return best[0], best[1], rr.quote(*best)


def quote_ok(lines: list[str], start: int, end: int, quote: str) -> tuple[int, int] | None:
    """The lines where the quote really is, or None when the file does not contain it."""
    needle = squash(quote)
    if not needle:
        return None
    low = max(0, start - 3)
    if needle in squash(" ".join(lines[low : end + 2])):
        return start, min(end, len(lines))
    squashed = [squash(x) for x in lines]
    height = max(1, quote.strip().count("\n") + 1)
    for i in range(len(lines)):
        if needle in squash(" ".join(squashed[i : i + height])):
            return i + 1, min(i + height, len(lines))
    return None
