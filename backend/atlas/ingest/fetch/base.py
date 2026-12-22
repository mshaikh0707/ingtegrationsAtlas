"""Common types for fetchers."""

import os
import re
import shutil
import stat
from pathlib import Path

from pydantic import BaseModel

from atlas.config.models import SourceProfile
from atlas.ingest import globs


class FetchedRoot(BaseModel):
    root_dir: Path  # local folder with this root's files
    prefix: str = ""  # folder of this root inside the source ("<repo>/"), "" when there is one root
    commit_or_version: str  # commit SHA, package version or fetch date
    web_base: str | None = None  # https URL of the repo, for links
    git_dir: Path | None = None  # bare clone, for history


class FetchedSource(BaseModel):
    source_id: str
    roots: list[FetchedRoot]
    failures: dict[str, str] = {}  # root name -> error, when one of many roots could not be fetched


class FetchError(Exception):
    pass


def remove_tree(path: Path) -> None:
    """Delete a folder, including read-only files, which Git creates and Windows protects."""

    def make_writable(function, name, _error):
        os.chmod(name, stat.S_IWRITE)
        function(name)

    if path.exists():
        shutil.rmtree(path, onexc=make_writable)


def long_path(path: Path) -> Path:
    """Allow paths over 260 characters on Windows."""
    path = path.resolve()
    if os.name == "nt" and not str(path).startswith("\\\\"):
        return Path("\\\\?\\" + str(path))
    return path


def files_dir(profile_id: str, data_dir: Path) -> Path:
    return long_path(data_dir) / "files" / profile_id


# Parent folders, Windows separators and drive letters, absolute paths, NUL.
UNSAFE_PATH = re.compile(r"(^|/)\.\.(/|$)|\\|:|^/|\x00")


def stored_file(source_id: str, path: str, data_dir: Path) -> Path | None:
    """A file kept from the last fetch, or None. Raises ValueError for a path that could leave the
    source's folder. `source_id` must be a configured source."""
    if not path or UNSAFE_PATH.search(path):
        raise ValueError("That path is not allowed.")
    base = files_dir(source_id, data_dir).resolve()
    target = (base / path).resolve()
    return target if target.is_relative_to(base) and target.is_file() else None


def wanted(profile: SourceProfile, path: str) -> bool:
    """Whether the profile gives this file a role; only those files are downloaded."""
    unit = globs.unit_of(path, profile.unit.glob)
    if unit is None:
        return False
    return globs.role_of(path[len(unit) + 1 :] if unit else path, profile.roles) is not None


def slug(url: str) -> str:
    return url.rstrip("/").removesuffix(".git").rsplit("/", 1)[-1]
