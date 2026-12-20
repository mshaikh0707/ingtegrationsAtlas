"""List the integrations ("units") in a fetched source."""

import os
import re
from fnmatch import fnmatchcase
from pathlib import Path

from pydantic import BaseModel

from atlas.config.models import SourceProfile
from atlas.ingest import globs
from atlas.ingest.fetch.base import FetchedRoot, FetchedSource


class Unit(BaseModel):
    source_id: str
    unit_key: str  # folder inside the source: "packages/x", "<repo>" or "<repo>/<path>"
    root: FetchedRoot
    path: str  # folder inside the root, "" for the whole root
    files: dict[str, list[str]]  # role -> paths inside the unit, sorted
    name_guess: str

    @property
    def unit_dir(self) -> Path:
        return self.root.root_dir / self.path if self.path else self.root.root_dir

    def source_path(self, file: str) -> str:
        """Path inside the source's data folder, as stored in evidence."""
        return f"{self.unit_key}/{file}" if self.unit_key else file

    def repo_path(self, file: str) -> str:
        return f"{self.path}/{file}" if self.path else file


def _walk(root: Path) -> list[str]:
    out: list[str] = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        base = os.path.relpath(folder, root).replace(os.sep, "/")
        out += [f if base == "." else f"{base}/{f}" for f in sorted(files)]
    return out


def _is_template(profile: SourceProfile, folder: Path, files: list[str]) -> bool:
    return any(
        re.search(pattern, (folder / f).read_text("utf-8", errors="replace"))
        for glob, pattern in profile.unit.skip_if.items()
        for f in files
        if globs.matches(f, glob)
    )


def discover(profile: SourceProfile, fetched: FetchedSource) -> list[Unit]:
    units: list[Unit] = []
    for root in fetched.roots:
        by_unit: dict[str, list[str]] = {}
        for path in _walk(root.root_dir):
            folder = globs.unit_of(path, profile.unit.glob)
            if folder is not None:
                by_unit.setdefault(folder, []).append(path[len(folder) + 1 :] if folder else path)
        for folder, files in by_unit.items():
            if not all(any(globs.matches(f, r) for f in files) for r in profile.unit.require):
                continue
            key = (root.prefix + folder).rstrip("/")
            parts = key.split("/")
            part = profile.unit.name.part
            name = parts[part] if -len(parts) <= part < len(parts) else parts[-1]
            if profile.unit.include and not any(fnmatchcase(name, p) for p in profile.unit.include):
                continue
            if any(fnmatchcase(name, p) for p in profile.unit.exclude):
                continue
            if _is_template(profile, root.root_dir / folder, files):
                continue
            roles: dict[str, list[str]] = {}
            for f in files:
                if role := globs.role_of(f, profile.roles):
                    roles.setdefault(role, []).append(f)
            units.append(
                Unit(
                    source_id=profile.id,
                    unit_key=key,
                    root=root,
                    path=folder,
                    files=roles,
                    name_guess=name,
                )
            )
    return sorted(units, key=lambda u: u.unit_key)
