"""Read field assignments (`Name = expression`) from a KQL query.

Only `extend`, `project` and `project-rename` are read. An expression gives the fields its value
comes from: the condition of an `iff` or `case` is not a source, and neither is a lookup table.
"""

import re
from itertools import pairwise

from pydantic import BaseModel

TOKEN = re.compile(
    r"""(?P<space>\s+|//[^\n]*)
      |(?P<string>```.*?```|[hH]?@'[^']*'|[hH]?@"[^"]*"
         |[hH]?'(?:\\.|[^'\\\n])*'|[hH]?"(?:\\.|[^"\\\n])*")
      |(?P<number>\d\w*(?:\.\d\w*)?)
      |(?P<name>[A-Za-z_]\w*)
      |(?P<op>==|=~|!=|!~|<=|>=|=>|<>|\.\.|.)""",
    re.VERBOSE | re.DOTALL,
)
OPEN, CLOSE = "([{", ")]}"
PARSERS = set("parse_json todynamic parse_xml toobject".split())
CASTS = PARSERS | set(
    "tostring toint tolong toreal todouble todecimal tobool toguid todatetime totimespan "
    "column_ifexists".split()
)
LITERALS = set("dynamic datetime timespan typeof time".split())  # hold a constant, not a field
WORDS = set(
    "and or not in has contains startswith endswith matches regex between has_any has_all has_cs "
    "contains_cs hasprefix hassuffix true false null".split()
)


class Assignment(BaseModel):
    target: str
    sources: list[str]
    expression: str | None  # None when the value is taken over as it is
    text: str  # the assignment as written


class _Token(BaseModel):
    kind: str
    text: str
    start: int
    end: int


Tokens = list[_Token]


def _tokens(query: str) -> Tokens:
    return [
        _Token(kind=m.lastgroup, text=m[0], start=m.start(), end=m.end())
        for m in TOKEN.finditer(query)
        if m.lastgroup != "space"
    ]


def _is(tokens: Tokens, i: int, text: str) -> bool:
    return i < len(tokens) and tokens[i].kind == "op" and tokens[i].text == text


def _split(tokens: Tokens, start: int, stops: str) -> tuple[list[Tokens], int]:
    """Comma-separated parts from `start` up to a stop or an unmatched closing bracket."""
    parts: list[Tokens] = [[]]
    depth, i = 0, start
    while i < len(tokens):
        t = tokens[i]
        if t.kind == "op":
            if depth == 0 and (t.text in stops or t.text in CLOSE):
                break
            depth += (t.text in OPEN) - (t.text in CLOSE)
            if depth == 0 and t.text == ",":
                parts.append([])
                i += 1
                continue
        parts[-1].append(t)
        i += 1
    return [p for p in parts if p], i


def _unquote(text: str) -> str:
    return re.sub(r"^[hH]?@?(['\"])(.*)\1$", r"\2", text, flags=re.DOTALL)


def _accessors(tokens: Tokens, i: int) -> tuple[list[str], Tokens | None, int]:
    """What follows a value: `.b`, `['b']` and `[0]`. A computed `[key]` is a table lookup."""
    path: list[str] = []
    while i < len(tokens):
        if _is(tokens, i, ".") and i + 1 < len(tokens) and tokens[i + 1].kind == "name":
            path.append(tokens[i + 1].text)
            i += 2
            continue
        if not _is(tokens, i, "["):
            break
        inside, end = _split(tokens, i + 1, "")
        i = end + 1
        key = [t for part in inside for t in part]
        if len(key) == 1 and key[0].kind == "string":
            path.append(_unquote(key[0].text))
        elif not (key and all(t.kind == "number" or t.text == "-" for t in key)):
            return path, key, i
    return path, None, i


def _sources(tokens: Tokens, constants: set[str]) -> list[str]:
    """The fields a value comes from, in order."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        word = t.text.lower()
        if t.kind == "name" and _is(tokens, i + 1, "("):
            args, end = _split(tokens, i + 2, "")
            path, key, i = _accessors(tokens, end + 1)
            if word in LITERALS:
                continue
            if word in ("iff", "iif"):
                args = args[1:]
            elif word == "case":
                args = [*args[1::2], *(args[-1:] if len(args) % 2 else [])]
            elif word == "column_ifexists" and args and args[0][0].kind == "string":
                out.append(_unquote(args[0][0].text))
                args = args[1:]
            found = [s for a in args for s in _sources(a, constants)]
            if path and word in PARSERS and len(found) == 1:
                found = [".".join([found[0], *path])]
            out += found + (_sources(key, constants) if key else [])
        elif t.kind == "name" and word not in WORDS:
            path, key, i = _accessors(tokens, i + 1)
            if key is not None:
                out += _sources(key, constants)
            elif t.text not in constants:
                out.append(".".join([t.text, *path]))
        elif _is(tokens, i, "[") and i + 2 < len(tokens) and tokens[i + 1].kind == "string":
            path, key, i = _accessors(tokens, i)  # a field with an unusual name: ['x-id']
            out += _sources(key, constants) if key is not None else [".".join(path)]
        else:
            i += 1
    return list(dict.fromkeys(out))


def _target(item: Tokens) -> tuple[str, Tokens] | None:
    """`Name = …` or `['name'] = …`, split into the name and its expression."""
    if item[0].kind == "name" and _is(item, 1, "="):
        return item[0].text, item[2:]
    if _is(item, 0, "[") and len(item) > 3 and item[1].kind == "string" and _is(item, 3, "="):
        return _unquote(item[1].text), item[4:]
    return None


def _is_plain(expression: Tokens, constants: set[str]) -> bool:
    """Whether the value is copied, at most with its type changed."""
    calls = {a.text.lower() for a, b in pairwise(expression) if a.kind == "name" and b.text == "("}
    marks = {t.text for t in expression if t.kind == "op"}
    return (
        calls <= CASTS and marks <= set("()[].,") and not constants & {t.text for t in expression}
    )


def assignments(query: str) -> list[Assignment]:
    tokens = _tokens(query)
    constants = {b.text for a, b in pairwise(tokens) if a.text == "let"}
    out: list[Assignment] = []
    for i in range(len(tokens) - 1):
        if not _is(tokens, i, "|") or tokens[i + 1].text not in ("extend", "project"):
            continue
        start = i + 2
        if tokens[i + 1].text == "project" and _is(tokens, start, "-"):
            if tokens[start + 1].text != "rename":
                continue
            start += 2
        items, _ = _split(tokens, start, "|;")
        for item in items:
            named = _target(item)
            if named is None or not named[1]:
                continue
            target, expression = named
            sources = [s for s in _sources(expression, constants) if s != target]
            if not sources:
                continue
            written = query[expression[0].start : expression[-1].end]
            taken_over = len(sources) == 1 and _is_plain(expression, constants)
            out.append(
                Assignment(
                    target=target,
                    sources=sources,
                    expression=None if taken_over else " ".join(written.split()),
                    text=query[item[0].start : item[-1].end],
                )
            )
    return out
