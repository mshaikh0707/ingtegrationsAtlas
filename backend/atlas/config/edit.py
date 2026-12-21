"""Change `config/models.yaml` and `.env` in place for the Settings page.

Only the values the page sets are touched; comments and every other line stay as written.
A changed models.yaml is checked with the same model the loader uses before it is written.
"""

import os
import re
from pathlib import Path

import yaml
from pydantic import ValidationError

from atlas.config.models import ModelsConfig
from atlas.llm.cost import price_of

MODEL_ID = re.compile(r"^[A-Za-z0-9_.:/@+-]{1,200}$")
ENV_FILE = Path(".env")  # where get_settings loads it from


class EditError(ValueError):
    """The requested change would make the file invalid."""


def _role_line(role: str) -> re.Pattern[str]:
    return re.compile(rf'^(\s+{re.escape(role)}:\s*\{{\s*model:\s*")([^"]*)(")', re.MULTILINE)


def _flow(values: dict[str, int | float]) -> str:
    return "{" + ", ".join(f"{k}: {v}" for k, v in values.items()) + "}"


def edit_models(text: str, roles: dict[str, str], limits: dict[str, int]) -> str:
    """models.yaml with these role models and limits; new models get a price line to fill in."""
    current = ModelsConfig.model_validate(yaml.safe_load(text))
    for role, model in roles.items():
        if role not in current.roles:
            raise EditError(f"There is no role '{role}' in models.yaml.")
        if not MODEL_ID.match(model):
            raise EditError(f"'{model}' is not a model id.")
        line = _role_line(role)
        if not line.search(text):
            raise EditError(f"Role '{role}' is not written as one line, so it cannot be changed.")
        text = line.sub(lambda m, v=model: f"{m[1]}{v}{m[3]}", text, count=1)

    if limits:
        merged = {**current.limits.model_dump(), **limits}
        line = re.compile(r"^limits:.*$", re.MULTILINE)
        new = f"limits: {_flow(merged)}"
        text = line.sub(new, text, count=1) if line.search(text) else text.rstrip() + f"\n{new}\n"

    priced = ModelsConfig.model_validate(yaml.safe_load(text))
    models = {s.model for s in priced.roles.values()}
    missing = sorted(m for m in models if price_of(priced.prices, m) is None)  # as the gateway
    if missing:
        block = re.search(r"^prices:.*\n((?:[ \t]+.*\n)*)", text, re.MULTILINE)
        if not block:
            raise EditError("models.yaml has no prices section.")
        lines = "".join(
            f'  "{m}": {{input: 0.0, output: 0.0}}   # fill from the provider price page\n'
            for m in missing
        )
        text = text[: block.end()] + lines + text[block.end() :]

    try:
        ModelsConfig.model_validate(yaml.safe_load(text))
    except (ValidationError, yaml.YAMLError) as e:
        raise EditError(f"The change would make models.yaml invalid: {e}") from None
    return text


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)


def read_env(path: Path = ENV_FILE) -> dict[str, str]:
    """The variables a .env file sets; later lines win, as dotenv reads it."""
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if m:
            value = m[2]
            if "#" in value and not value.startswith(("'", '"')):
                value = value.split(" #", 1)[0].rstrip()
            out[m[1]] = value.strip("'\"")
    return out


def edit_env(text: str, changes: dict[str, str | None]) -> str:
    """The .env text with these variables set; None empties one. Other lines stay as they are."""
    for key, value in changes.items():
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}", key):
            raise EditError(f"'{key}' is not a variable name.")
        value = value or ""
        if any(c in value for c in "\r\n\0") or len(value) > 4096:
            raise EditError(f"The value for {key} must be one line of at most 4,096 characters.")
        line = re.compile(rf"^\s*{key}\s*=.*$", re.MULTILINE)
        new = f"{key}={value}"
        if line.search(text):
            text = line.sub(lambda _m, v=new: v, text)
        else:
            text = text.rstrip("\n") + ("\n" if text else "") + new + "\n"
    return text


def apply_env(changes: dict[str, str | None]) -> None:
    """Make the change visible to this process too: the LLM library reads os.environ."""
    for key, value in changes.items():
        if value:
            os.environ[key] = value
        else:
            os.environ.pop(key, None)
