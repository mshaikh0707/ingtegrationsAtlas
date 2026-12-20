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
        shown = next((n for n in needles if n in rr.squashed[line - 1]), "")
        return line, line, rr.quote(line, line, shown)
    end = min(len(rr.lines), 5)
    return 1, end, rr.quote(1, end)


def locate_written(rr: ReadResult, text: str) -> tuple[int, int, str] | None:
    """Where this text is written, or None. Inside a string its line breaks are escaped."""
    parts = [squash(x) for x in text.split("\n")]
    starts = re.compile(r"(?:(?<!\w)|(?<=\\[ntr]))" + re.escape(parts[0]))
    for i, line in enumerate(rr.squashed[: len(rr.lines) - len(parts) + 1]):
        if (
            parts[0] in line
            and starts.search(line)
            and all(p in rr.squashed[i + k] for k, p in enumerate(parts))
        ):
            return i + 1, i + len(parts), rr.quote(i + 1, i + len(parts), parts[0])
    escaped = squash(json_escaped(text))
    for needle in dict.fromkeys((escaped, escaped.replace("'", "\\u0027"))):
        starts = re.compile(r"(?:(?<!\w)|(?<=\\[ntr]))" + re.escape(needle))
        for i, line in enumerate(rr.squashed):
            if needle in line and starts.search(line):
                return i + 1, i + 1, needle[:500].strip()
    return None


def _lines_with(lines: list[str], key: str | None, needles: list[str]) -> list[int]:
    """Numbers of the lines holding `key: value`; exact matches only, if there are any."""
    if key is None:
        alone = [i + 1 for i, x in enumerate(lines) if x.strip("-,'\"[] ") in needles]
        # Or an item of a list written on one line: `value: ["{{a.b}}", c]`.
        items = "|".join(map(re.escape, needles))
        inline = re.compile(rf"\[(?:[^\]]*,)?\s*[\"']?(?:{items})[\"']?\s*[,\]]")
        return alone or [i + 1 for i, x in enumerate(lines) if inline.search(x)]
    near = [
        i + 1 for i, x in enumerate(lines) if key in x and any(_contains(x, n) for n in needles)
    ]
    # `field: a.b` is neither `target_field: a.b` nor `field: a.b.c`.
    values = "|".join(map(re.escape, needles))
    exact = re.compile(
        rf"(?<![\w.]){re.escape(key)}[\"']?\s*[:=].*(?<![\w.])(?:{values})(?!\w|\.\w)"
    )
    return [n for n in near if exact.search(lines[n - 1])] or near


def _column(line: str) -> int:
    """Where the content starts, after the dash of a list item."""
    return len(line) - len(line.lstrip(" \t-"))


def _one_record(lines: list[str], a: int, b: int) -> bool:
    """Whether two lines belong to the same record, going by indentation and list dashes."""
    low, high = sorted((a, b))
    column = min(_column(lines[low - 1]), _column(lines[high - 1]))
    return not any(
        x.strip() and (_column(x) < column or _column(x) == column and x.lstrip()[0] == "-")
        for x in lines[low:high]
    )


def locate_record(rr: ReadResult, fields: list[tuple[str | None, str]]) -> tuple[int, int, str]:
    """The smallest group of nearby lines holding every (key, value) pair of a record.

    A pair without a key is a list item, on a line of its own.
    """
    if not fields:
        return locate(rr, "")
    hits: list[list[int]] = []
    for key, value in fields:
        found = _lines_with(rr.squashed, key, _needles(value))
        if not found:
            key, value = fields[0]
            return locate(rr, value, key)
        hits.append(found)
    spans: list[tuple[int, int, int]] = []  # (values outside the record, height, first line)
    for first in hits[0]:
        span, outside = [first], 0
        for found in hits[1:]:
            near = [x for x in found if abs(x - first) <= RECORD_SPAN + len(fields)]
            same = [x for x in near if _one_record(rr.lines, first, x)]
            if not near:
                break
            outside += not same
            span.append(min(same or near, key=lambda x, f=first: abs(x - f)))
        else:
            spans.append((outside, max(span) - min(span), min(span)))
    _, height, start = min(spans, default=(0, 0, hits[0][0]))
    return start, start + height, rr.quote(start, start + height)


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
