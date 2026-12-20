"""One way to write an endpoint: METHOD, host, path with variable parts as {id}."""

import re

VAR = "\x00"  # stands for any template variable while parsing

_TEMPLATES = re.compile(
    r"\$\{[^}]*\}|\{\{[^}]*\}\}|\{[^}/]*\}|<[^>/]+>|%\([^)]*\)[sd]|%[sd]|__var__"
)
_CONCAT_PART = re.compile(r"'((?:[^']|'')*)'|\w+\((?:[^()]|\([^()]*\))*\)")
_VARIABLE_SEGMENT = re.compile(
    r"\d+|[0-9a-fA-F]{16,}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
    r"|\d{4}-\d{2}-\d{2}.*|:[A-Za-z_]\w*"
)


def _unwrap_expression(text: str) -> str:
    """Template expressions such as [concat(parameters('x'), '/api')]: join the literal parts."""
    if not re.fullmatch(r"\[+.*\]", text, re.DOTALL):
        return text
    found = re.search(r"concat\((.*)\)", text, re.DOTALL)
    if not found:
        return VAR
    return "".join(
        VAR if m[1] is None else m[1].replace("''", "'") for m in _CONCAT_PART.finditer(found[1])
    )


def normalise_endpoint(method: str | None, url_or_path: str) -> tuple[str | None, str | None, str]:
    """(METHOD or None, host or None, path template)."""
    text = _TEMPLATES.sub(VAR, _unwrap_expression(url_or_path.strip()))
    text = re.split(r"[?#]", text, maxsplit=1)[0]
    host = None
    if scheme := re.match(r"[A-Za-z][A-Za-z0-9+.-]*://([^/]*)", text):
        host, text = scheme[1], text[scheme.end() :]
        if VAR in host:
            host = None
    elif text.startswith(VAR):
        text = text[1:]  # a base URL variable
    segments = [
        "{id}" if VAR in s or _VARIABLE_SEGMENT.fullmatch(s) else s for s in text.split("/") if s
    ]
    verb = (method or "").strip().upper()
    return (
        verb if re.fullmatch(r"[A-Z]+", verb) else None,
        host.lower() if host else None,
        "/" + "/".join(segments),
    )


def vocab_value(value: str, vocab: list[str]) -> str:
    """Match a spelling such as "APIKey" to the vocabulary's "api_key", else unknown."""
    plain = re.sub(r"[^a-z0-9]", "", value.lower())
    return next((v for v in vocab if v.replace("_", "") == plain), "unknown")
