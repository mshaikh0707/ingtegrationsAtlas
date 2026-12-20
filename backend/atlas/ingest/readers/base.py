"""What every reader returns: the parsed tree, the raw lines and any structure found."""

import json
import re
from functools import cached_property
from typing import Any

from pydantic import BaseModel

TEMPLATE_VAR = "__var__"  # stands for a template variable in a parsed tree


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class Section(BaseModel):
    heading: str
    level: int
    line_start: int
    line_end: int


class Table(BaseModel):
    heading: str | None
    header: list[str]
    rows: list[tuple[list[str], int]]  # cells, line number


class Stanza(BaseModel):
    name: str
    line_no: int
    entries: list[tuple[str, str, int]]  # key, value, line number


class ReadResult(BaseModel):
    format: str
    data: Any = None  # parsed tree, or None for text
    text: str
    lines: list[str]
    sections: list[Section] = []
    tables: list[Table] = []
    stanzas: list[Stanza] = []

    @cached_property
    def squashed(self) -> list[str]:
        return [squash(line) for line in self.lines]

    def quote(self, start: int, end: int, around: str = "", limit: int = 500) -> str:
        """The lines as written. A long line is cut to the part that holds `around`."""
        text = "\n".join(self.lines[start - 1 : end]).strip()
        if len(text) > limit and around and around not in squash(text[:limit]):
            text = squash(text)
            at = text.find(around)
            text = text[at if at > 0 else 0 :]
        return text[:limit].strip()


def json_escaped(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)[1:-1]
