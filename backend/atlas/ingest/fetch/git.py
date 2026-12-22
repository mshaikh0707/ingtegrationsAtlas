"""Git fetcher: a bare clone without file contents, then only the files the profile needs.

There is no checkout. Some repositories hold file names that Windows cannot create, which
makes a checkout of any part of them fail, and a checkout would download far more than needed.
"""

import json
import logging
import os
import re
import subprocess
from pathlib import Path

from atlas.config.models import SourceProfile
from atlas.ingest import globs
from atlas.ingest.fetch.base import FetchedRoot, FetchError, files_dir, remove_tree, slug, wanted

log = logging.getLogger(__name__)

TIMEOUT_S = 1800
BLOB_BATCH = 2000
UNSAFE_NAME = re.compile(r'[<>:"\\|?*\x00-\x1f]|[. ]$')
RESERVED = {"con", "prn", "aux", "nul", *(f"{d}{n}" for d in ("com", "lpt") for n in range(1, 10))}


def git(git_dir: Path | None, *args: str, stdin: bytes | None = None) -> bytes:
    cmd = ["git", *(["--git-dir", str(git_dir)] if git_dir else []), *args]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    # Git must never wait for input, so an absent stdin is an empty one.
    done = subprocess.run(cmd, input=stdin or b"", capture_output=True, env=env, timeout=TIMEOUT_S)
    if done.returncode:
        raise FetchError(f"git {args[0]}: {done.stderr.decode(errors='replace').strip()[-500:]}")
    return done.stdout


def is_safe(path: str) -> bool:
    parts = path.split("/")
    return not any(
        p in ("", ".", "..") or UNSAFE_NAME.search(p) or p.split(".")[0].lower() in RESERVED
        for p in parts
    )


def _selected(path: str, patterns: list[str]) -> bool:
    """Sparse paths: folders or globs from the repo root; later `!` patterns exclude."""
    if not patterns:
        return True
    keep = all(p.startswith("!") for p in patterns)
    for p in patterns:
        rule = p.lstrip("!").lstrip("/")
        if path.startswith(rule) if rule.endswith("/") else globs.matches(path, rule):
            keep = not p.startswith("!")
    return keep


def _clone_or_update(repo: str, ref: str, git_dir: Path, offline: bool = False) -> str:
    # A marker file, not a rename, shows the clone finished: Windows may lock a new folder.
    done = git_dir / "atlas-cloned"
    if offline:
        if not done.exists():
            raise FetchError(f"offline: {git_dir.name} has not been cloned yet")
    elif done.exists():
        git(git_dir, "fetch", "-q", "--no-tags", "--filter=blob:none", "origin", f"+{ref}:atlas")
    else:
        remove_tree(git_dir)
        git_dir.parent.mkdir(parents=True, exist_ok=True)
        clone = ["clone", "-q", "--bare", "--filter=blob:none", "--single-branch", "--no-tags"]
        if ref != "HEAD":
            clone += ["--branch", ref]
        git(None, *clone, "--", repo, str(git_dir))
        git(git_dir, "update-ref", "refs/heads/atlas", "HEAD")
        done.touch()
    return git(git_dir, "rev-parse", "refs/heads/atlas").decode().strip()


def _download_blobs(git_dir: Path, oids: list[str]) -> None:
    """Fetch file contents in batches; left to itself, Git would fetch them one at a time."""
    for i in range(0, len(oids), BLOB_BATCH):
        log.info("downloading files %d-%d of %d", i + 1, i + BLOB_BATCH, len(oids))
        git(git_dir, "-c", "fetch.negotiationAlgorithm=noop", "fetch", "-q", "--no-tags",
            "--no-write-fetch-head", "--filter=blob:none", "--stdin", "origin",
            stdin="\n".join(oids[i : i + BLOB_BATCH]).encode())  # fmt: skip


def _read_blobs(git_dir: Path, oids: list[str]):
    out = git(git_dir, "cat-file", "--batch", stdin=("\n".join(oids) + "\n").encode())
    pos = 0
    for _ in oids:
        end = out.index(b"\n", pos)
        oid, kind, size = out[pos:end].split()
        if kind != b"blob":
            raise FetchError(f"{oid.decode()} is a {kind.decode()}")
        start = end + 1
        yield oid.decode(), out[start : start + int(size)]
        pos = start + int(size) + 1


def sync_repo(
    profile: SourceProfile, repo: str, data_dir: Path, *, prefix: str = "", offline: bool = False
) -> FetchedRoot:
    """Bring one repo up to date and write the files the profile uses.

    `offline`: use the clone and files already here; nothing is downloaded.
    """
    name = slug(repo)
    git_dir = data_dir.resolve() / "repos" / profile.id / f"{name}.git"
    commit = _clone_or_update(repo, profile.fetch.ref, git_dir, offline)

    files: dict[str, str] = {}
    for entry in git(git_dir, "ls-tree", "-r", "-z", commit).decode(errors="replace").split("\0"):
        if not entry:
            continue
        meta, path = entry.split("\t", 1)
        mode, kind, oid = meta.split()
        if kind != "blob" or mode == "120000":  # submodules and symlinks
            continue
        if not _selected(path, profile.fetch.sparse_paths) or not wanted(profile, path):
            continue
        if not is_safe(path):
            log.warning("%s: skipped file with an unsafe name: %s", profile.id, path)
            continue
        files[path] = oid

    root = files_dir(profile.id, data_dir) / prefix
    index_path = git_dir / "atlas-files.json"
    index = json.loads(index_path.read_text("utf-8")) if index_path.exists() else {}
    if not root.exists():
        index = {}
    for path in index.keys() - files.keys():
        (root / path).unlink(missing_ok=True)
    changed = {p: oid for p, oid in files.items() if index.get(p) != oid}
    # The index goes first: an interrupted run must not believe stale files are current.
    index_path.unlink(missing_ok=True)
    by_oid: dict[str, list[str]] = {}
    for path, oid in changed.items():
        by_oid.setdefault(oid, []).append(path)
    oids = list(by_oid)
    if offline and oids:
        raise FetchError(f"offline: {len(oids)} files of {name} were never downloaded")
    _download_blobs(git_dir, oids)
    for i in range(0, len(oids), BLOB_BATCH):
        for oid, content in _read_blobs(git_dir, oids[i : i + BLOB_BATCH]):
            for path in by_oid[oid]:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
    root.mkdir(parents=True, exist_ok=True)
    index_path.write_text(json.dumps(files), "utf-8")
    log.info("%s: %s at %s, %d files", profile.id, name, commit[:8], len(files))
    web = repo.removesuffix(".git") if repo.startswith("https://") else None
    return FetchedRoot(
        root_dir=root, prefix=prefix, commit_or_version=commit, web_base=web, git_dir=git_dir
    )
