"""Case-sensitive path globs: `*` stays inside a folder, `**/` spans any number of folders."""

import re
from functools import lru_cache


@lru_cache(maxsize=4096)
def _compile(glob: str) -> re.Pattern[str]:
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out, i = out + r"(?:[^/]+/)*", i + 3
        elif glob.startswith("**", i):
            out, i = out + r".*", i + 2
        elif glob[i] == "*":
            out, i = out + r"[^/]*", i + 1
        elif glob[i] == "?":
            out, i = out + r"[^/]", i + 1
        else:
            out, i = out + re.escape(glob[i]), i + 1
    return re.compile(out)


def matches(path: str, glob: str) -> bool:
    return _compile(glob).fullmatch(path) is not None


def unit_of(path: str, unit_glob: str) -> str | None:
    """The unit folder a file belongs to ("" when the whole root is one unit), or None."""
    if unit_glob == ".":
        return ""
    depth = unit_glob.count("/") + 1
    parts = path.split("/")
    folder = "/".join(parts[:depth])
    return folder if len(parts) > depth and matches(folder, unit_glob) else None


def role_of(path_in_unit: str, roles: dict[str, list[str]]) -> str | None:
    """The first role with a matching glob. A glob starting with `!` excludes files."""
    for role, globs in roles.items():
        if any(matches(path_in_unit, g) for g in globs) and not any(
            matches(path_in_unit, g[1:]) for g in globs if g.startswith("!")
        ):
            return role
    return None
