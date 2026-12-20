"""One way to write an endpoint: METHOD, host, path with variable parts as {id}."""

import re

VAR = "\x00"  # stands for any template variable while parsing

_TEMPLATES = re.compile(
    r"\$\{[^}]*\}|\{\{[^}]*\}\}|\{[^}/]*\}|<[^>/]+>|%\([^)]*\)[sd]|%[sd]|__var__"
)
_VARIABLE_SEGMENT = re.compile(
    r"\d+|[0-9a-fA-F]{16,}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
    r"|\d{4}-\d{2}-\d{2}.*|:[A-Za-z_]\w*"
)


def _arguments(text: str) -> list[str]:
    """Split the arguments of a call whose opening bracket was just read."""
    args, depth, quoted, start = [], 0, False, 0
    for i, ch in enumerate(text):
        if ch == "'":
            quoted = not quoted
        elif quoted:
            continue
        elif ch == "(":
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
        elif ch in ",)" and depth == 0:
            args.append(text[start:i].strip())
            start = i + 1
            if ch == ")":
                break
    return args


def _unwrap_expression(text: str) -> str:
    """Template expressions such as [concat(parameters('x'), '/api')]: join the literal parts."""
    if not re.fullmatch(r"\[+.*\]", text, re.DOTALL):
        return text
    _, call, rest = text.partition("concat(")
    if not call:
        return VAR
    parts = [a[1:-1].replace("''", "'") if a[:1] == "'" else VAR for a in _arguments(rest)]
    return re.sub(f"{VAR}+", VAR, "".join(parts))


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
