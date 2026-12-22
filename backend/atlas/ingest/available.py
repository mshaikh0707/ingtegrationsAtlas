"""The integrations a source offers, listed from the files saved by earlier fetches.

Nothing is downloaded, unpacked or stored in the database, so people can choose what to ingest
first. Reading every name takes seconds, so the list is kept per repository or package.
"""

import hashlib
import logging
import os
import threading
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ValidationError

from atlas.config.loader import profile_hash
from atlas.config.models import ProductsConfig, SourceProfile
from atlas.ingest import globs, rules
from atlas.ingest.discover import Unit, discover
from atlas.ingest.fetch.base import FetchedRoot, FetchedSource, files_dir, slug
from atlas.ingest.normalise.products import joined, norm_name
from atlas.ingest.readers import read
from atlas.ingest.records import IntegrationRecord

log = logging.getLogger(__name__)

_lock = threading.Lock()  # one listing at a time: a second request then finds it cached


class AvailableUnit(BaseModel):
    unit_key: str
    name: str  # as the source names it, or its folder when it does not
    folder: str


class _Listed(BaseModel):
    stamp: str
    units: list[AvailableUnit]


class _Cache(BaseModel):
    profile_hash: str
    roots: dict[str, _Listed] = {}


class Catalogue(BaseModel):
    fetched_at: datetime | None  # the newest download; None when nothing is saved
    units: list[AvailableUnit]


class _Saved(BaseModel):
    root: FetchedRoot
    stamp: str | None  # changes with the files; None while they are being written
    fetched_at: float


def _git_root(git_dir: Path, folder: Path, prefix: str) -> _Saved | None:
    if not folder.is_dir():
        return None
    try:
        # The fetcher writes this index last, so without one the files may be incomplete.
        stamp = hashlib.sha256((git_dir / "atlas-files.json").read_bytes()).hexdigest()
    except OSError:
        stamp = None
    marks = [git_dir / n for n in ("atlas-cloned", "FETCH_HEAD") if (git_dir / n).exists()]
    if not marks:
        return None
    return _Saved(
        root=FetchedRoot(root_dir=folder, prefix=prefix, commit_or_version="saved"),
        stamp=stamp,
        fetched_at=max(m.stat().st_mtime for m in marks),
    )


def _saved(profile: SourceProfile, data_dir: Path) -> dict[str, _Saved]:
    """What earlier fetches left on disk, by repository or package."""
    files = files_dir(profile.id, data_dir)
    clones = data_dir.resolve() / "repos" / profile.id
    out: dict[str, _Saved | None] = {}
    match profile.fetch.mode:
        case "git":
            name = slug(profile.fetch.repo or "")
            out[name] = _git_root(clones / f"{name}.git", files, "")
        case "git_org":
            names = [slug(r) for r in profile.fetch.repos] or [
                d.name.removesuffix(".git") for d in sorted(clones.glob("*.git"))
            ]
            for name in names:
                out[name] = _git_root(clones / f"{name}.git", files / name, f"{name}/")
        case "archive_dir":
            for folder in sorted(files.iterdir()) if files.is_dir() else []:
                mtime = folder.stat().st_mtime
                out[folder.name] = _Saved(
                    root=FetchedRoot(
                        root_dir=folder, prefix=f"{folder.name}/", commit_or_version="saved"
                    ),
                    stamp=str(mtime),
                    fetched_at=mtime,
                )
    return {name: s for name, s in out.items() if s is not None}


def _name(profile: SourceProfile, unit: Unit) -> str:
    """The integration's own name, read with the profile's name rules only."""
    selectors = profile.rules.get("name", [])
    rec = IntegrationRecord(
        source_id=unit.source_id, unit_key=unit.unit_key, unit_path=unit.path, commit_or_version=""
    )
    try:
        reads = {
            path: read(unit.unit_dir / path, profile.max_file_bytes)
            for s in selectors
            for path in unit.files.get(s.role, [])
            if not s.file or globs.matches(path, s.file)
        }
        rules.apply(profile.model_copy(update={"rules": {"name": selectors}}), unit, reads, rec)
    except Exception as e:  # one unreadable file must not hide the rest of the list
        log.warning("%s: no name read for %s: %s", profile.id, unit.unit_key, e)
    return rec.text("name") or unit.name_guess


def _load(path: Path, phash: str) -> _Cache:
    try:
        cache = _Cache.model_validate_json(path.read_text("utf-8"))
    except (OSError, ValidationError):
        return _Cache(profile_hash=phash)
    return cache if cache.profile_hash == phash else _Cache(profile_hash=phash)


def catalogue(profile: SourceProfile, data_dir: Path) -> Catalogue:
    """Every integration in the source's saved files, by name."""
    path = data_dir / "available" / f"{profile.id}.json"
    with _lock:
        saved = _saved(profile, data_dir)
        before = _load(path, profile_hash(profile))
        now = _Cache(profile_hash=before.profile_hash)
        for name, s in saved.items():
            known = before.roots.get(name)
            if known and s.stamp in (None, known.stamp):
                now.roots[name] = known
            elif s.stamp is not None:
                units = discover(profile, FetchedSource(source_id=profile.id, roots=[s.root]))
                now.roots[name] = _Listed(
                    stamp=s.stamp,
                    units=[
                        AvailableUnit(
                            unit_key=u.unit_key, name=_name(profile, u), folder=u.name_guess
                        )
                        for u in units
                    ],
                )
        if now != before:
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".part")
            part.write_text(now.model_dump_json(), "utf-8")
            os.replace(part, path)
    units = [u for listed in now.roots.values() for u in listed.units]
    newest = max((saved[name].fetched_at for name in now.roots), default=None)
    return Catalogue(
        fetched_at=datetime.fromtimestamp(newest, UTC) if newest is not None else None,
        units=sorted(units, key=lambda u: (u.name.lower(), u.unit_key)),
    )


def focus_names(products: ProductsConfig) -> dict[str, str]:
    """Focus product by every normalised name it goes by."""
    return {
        joined(norm_name(n, products.strip_words)): p.name
        for p in products.focus
        for n in (p.name, *p.aliases)
    }


def focus_product(
    unit: AvailableUnit, products: ProductsConfig, names: dict[str, str]
) -> str | None:
    """The focus product a unit is named after, if any."""
    for raw in (unit.name, unit.folder):
        if found := names.get(joined(norm_name(raw, products.strip_words))):
            return found
    return None
