"""Parsers for each file format. They know formats, never platforms."""

import csv
import io
import json
import re
import tomllib
from typing import Any
from xml.etree import ElementTree

import yaml

from atlas.ingest.readers.base import TEMPLATE_VAR, Section, Stanza, Table


class _Loader(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
    """Keep numbers and dates as written: version 1.10 must not become 1.1."""


_Loader.yaml_implicit_resolvers = {
    first: [(tag, rx) for tag, rx in rules if tag.rsplit(":", 1)[-1] in ("null", "bool", "merge")]
    for first, rules in _Loader.yaml_implicit_resolvers.items()
}


def parse_json(text: str) -> Any:
    return json.loads(text, strict=False)


def parse_yaml(text: str) -> Any:
    docs = [d for d in yaml.load_all(text, _Loader) if d is not None]  # noqa: S506 - safe loader
    return docs[0] if len(docs) == 1 else docs or None


def parse_handlebars_yaml(text: str) -> Any:
    """YAML with handlebars tags: drop block lines and comments, stand in for variables."""
    blank = lambda m: "\n" * m[0].count("\n")  # noqa: E731 - keeps line numbers
    text = re.sub(r"\{\{!--.*?--\}\}|\{\{![^}]*\}\}", blank, text, flags=re.S)
    # A line of tags only is a block line, or a variable that brings in whole lines of its own.
    lines = ["" if re.fullmatch(r"\s*(\{\{[^}]*\}\}\s*)+", x) else x for x in text.split("\n")]
    return parse_yaml(re.sub(r"\{\{\{?[^}]*\}?\}\}", TEMPLATE_VAR, "\n".join(lines)))


def parse_toml(text: str) -> Any:
    return tomllib.loads(text)


def parse_csv(text: str) -> Any:
    return list(csv.DictReader(io.StringIO(text)))


def parse_xml(text: str) -> Any:
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("XML with a DTD is not parsed")  # entity expansion can exhaust memory

    def convert(e: ElementTree.Element) -> Any:
        out: dict[str, Any] = dict(e.attrib)
        for child in e:
            out.setdefault(child.tag, []).append(convert(child))
        value = (e.text or "").strip()
        if not out:
            return value
        return {**out, "text": value} if value else out

    root = ElementTree.fromstring(text)
    return {root.tag: convert(root)}


def parse_conf(lines: list[str]) -> list[Stanza]:
    stanzas = [Stanza(name="default", line_no=1, entries=[])]
    i = 0
    while i < len(lines):
        start, line = i + 1, lines[i].strip()
        i += 1
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and "]" in line:
            stanzas.append(Stanza(name=line[1 : line.rindex("]")], line_no=start, entries=[]))
            continue
        while line.endswith("\\") and i < len(lines):
            line = line[:-1].rstrip() + " " + lines[i].strip()
            i += 1
        key, sep, value = line.partition("=")
        if sep:
            stanzas[-1].entries.append((key.strip(), value.strip(), start))
    return stanzas if stanzas[0].entries else stanzas[1:]


def _cells(line: str) -> list[str]:
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def parse_markdown(lines: list[str]) -> tuple[list[Section], list[Table]]:
    sections: list[Section] = []
    tables: list[Table] = []
    fence: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if mark := re.match(r"\s*(```+|~~~+)", line):
            if fence is None:
                fence = mark[1][:3]
            elif mark[1].startswith(fence):
                fence = None
        elif fence is None:
            if heading := re.match(r"(#{1,6})\s+(.+?)\s*#*\s*$", line):
                level = len(heading[1])
                sections.append(
                    Section(heading=heading[2], level=level, line_start=i + 1, line_end=len(lines))
                )
            elif "|" in line and i + 1 < len(lines):
                rule = lines[i + 1].strip()
                if "-" in rule and "|" in rule and re.fullmatch(r"[|:\-\s]+", rule):
                    rows = []
                    j = i + 2
                    while j < len(lines) and "|" in lines[j]:
                        rows.append((_cells(lines[j]), j + 1))
                        j += 1
                    title = sections[-1].heading if sections else None
                    tables.append(Table(heading=title, header=_cells(line), rows=rows))
                    i = j
                    continue
        i += 1
    for k, s in enumerate(sections):
        after = next((n for n in sections[k + 1 :] if n.level <= s.level), None)
        if after:
            s.line_end = after.line_start - 1
    return sections, tables
