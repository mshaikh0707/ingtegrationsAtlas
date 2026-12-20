"""Read a file into a tree with line numbers, chosen by its format."""

import logging
from pathlib import Path

from atlas.ingest.readers import formats
from atlas.ingest.readers.base import ReadResult

__all__ = ["ReadResult", "read"]

log = logging.getLogger(__name__)

MAX_LINES_WHEN_TOO_BIG = 2000

PARSERS = {
    "json": formats.parse_json,
    "yaml": formats.parse_yaml,
    "handlebars_yaml": formats.parse_handlebars_yaml,
    "toml": formats.parse_toml,
    "csv": formats.parse_csv,
    "xml": formats.parse_xml,
}


def _format(name: str) -> str:
    name = name.lower()
    if name.endswith((".yml.hbs", ".yaml.hbs")):
        return "handlebars_yaml"
    if name == "app.manifest" or name.endswith(".json"):
        return "json"
    if name.endswith(".md") or name.startswith("readme") and "." not in name:
        return "markdown"
    if name.endswith((".conf", ".ini", ".spec")):
        return "conf"
    suffix = name.rsplit(".", 1)[-1]
    return {"yml": "yaml", "yaml": "yaml", "toml": "toml", "csv": "csv", "xml": "xml"}.get(
        suffix, "text"
    )


def read(path: Path, max_bytes: int = 2_000_000) -> ReadResult:
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    # Split on newlines only, so line numbers match what editors and code hosts show.
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\0", "")
    lines = text.split("\n")
    if lines[-1] == "" and len(lines) > 1:
        lines.pop()
    if path.stat().st_size > max_bytes:
        lines = lines[:MAX_LINES_WHEN_TOO_BIG]
        return ReadResult(format="text", text="\n".join(lines), lines=lines)

    fmt = _format(path.name)
    result = ReadResult(format=fmt, text=text, lines=lines)
    if fmt == "conf":
        result.stanzas = formats.parse_conf(lines)
    elif fmt == "markdown":
        result.sections, result.tables = formats.parse_markdown(lines)
    elif parse := PARSERS.get(fmt):
        try:
            result.data = parse(text)
        except Exception as e:  # any malformed file is still useful as text
            log.debug("%s is not valid %s: %s", path, fmt, e)
            result.format = "text"
    return result
