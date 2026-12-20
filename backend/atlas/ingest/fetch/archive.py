"""Packages downloaded by hand into a folder; each archive becomes one unit."""

import re
import tarfile
from pathlib import Path

from atlas.config.models import SourceProfile
from atlas.ingest.fetch.base import (
    FetchedRoot,
    FetchedSource,
    FetchError,
    files_dir,
    long_path,
    remove_tree,
)
from atlas.ingest.readers import read

SUFFIXES = (".tgz", ".tar.gz", ".spl")


def _version(folder: Path, archive_name: str) -> str:
    for conf in sorted(folder.glob("*/default/app.conf")):
        for stanza in read(conf).stanzas:
            for key, value, _ in stanza.entries:
                if stanza.name == "launcher" and key == "version":
                    return value
    found = re.search(r"\d+(?:[._]\d+)+", archive_name)
    return found[0].replace("_", ".") if found else "unknown"


def fetch(profile: SourceProfile, data_dir: Path) -> FetchedSource:
    inbox = long_path(data_dir) / (profile.fetch.path or "")
    archives = sorted(p for p in inbox.glob("*") if p.name.endswith(SUFFIXES))
    target = files_dir(profile.id, data_dir)
    target.mkdir(parents=True, exist_ok=True)
    out = FetchedSource(source_id=profile.id, roots=[])
    keep: set[str] = set()
    for archive in archives:
        name = next(archive.name.removesuffix(s) for s in SUFFIXES if archive.name.endswith(s))
        keep.add(name)
        folder = target / name
        remove_tree(folder)
        folder.mkdir()
        try:
            with tarfile.open(archive) as tar:
                tar.extractall(folder, filter="data")  # rejects absolute paths and ".."
        except (tarfile.TarError, OSError) as e:
            remove_tree(folder)
            out.failures[name] = f"{type(e).__name__}: {e}"
            continue
        out.roots.append(
            FetchedRoot(
                root_dir=folder, prefix=f"{name}/", commit_or_version=_version(folder, archive.name)
            )
        )
    for old in target.iterdir():
        if old.name not in keep:
            remove_tree(old)
    if archives and not out.roots:
        raise FetchError(f"{profile.id}: no archive could be unpacked: {out.failures}")
    return out
