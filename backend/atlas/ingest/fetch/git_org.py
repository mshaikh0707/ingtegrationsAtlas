"""Many repositories as one source: an explicit list, or every repo of an organisation."""

import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from atlas.config.models import FetchSpec, SourceProfile
from atlas.ingest.fetch.base import FetchedSource, FetchError, slug
from atlas.ingest.fetch.git import git, sync_repo

log = logging.getLogger(__name__)

WORKERS = 8
PAGE_SIZE = 100


def list_repos(spec: FetchSpec) -> list[str]:
    """Clone URLs of the organisation's repos, without archived ones."""
    token = os.environ.get("GITHUB_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    urls: list[str] = []
    page = 1
    with httpx.Client(headers=headers, timeout=30, follow_redirects=True) as client:
        while True:
            response = client.get(
                f"{spec.api_base}/orgs/{spec.org}/repos",
                params={"per_page": PAGE_SIZE, "page": page},
            )
            if response.is_error:
                raise FetchError(f"listing {spec.org}: HTTP {response.status_code}")
            repos = response.json()
            urls += [
                r["clone_url"]
                for r in repos
                if not r.get("archived")
                and (not spec.repo_filter or re.search(spec.repo_filter, r["name"]))
            ]
            if len(repos) < PAGE_SIZE:
                return sorted(urls)
            page += 1


def local_repos(profile: SourceProfile, data_dir: Path) -> list[str]:
    """Clone URLs of the repos already cloned for this source, read from their own config."""
    urls = []
    for git_dir in sorted((data_dir.resolve() / "repos" / profile.id).glob("*.git")):
        if (git_dir / "atlas-cloned").exists():
            urls.append(git(git_dir, "config", "--get", "remote.origin.url").decode().strip())
    return urls


def fetch(
    profile: SourceProfile, data_dir: Path, only: set[str] | None = None, offline: bool = False
) -> FetchedSource:
    if profile.fetch.repos:
        repos = profile.fetch.repos
    else:
        repos = local_repos(profile, data_dir) if offline else list_repos(profile.fetch)
    if only is not None:
        wanted = {key.split("/", 1)[0] for key in only}
        repos = [r for r in repos if slug(r) in wanted]
    out = FetchedSource(source_id=profile.id, roots=[])
    with ThreadPoolExecutor(WORKERS) as pool:
        jobs = {
            repo: pool.submit(
                sync_repo, profile, repo, data_dir, prefix=f"{slug(repo)}/", offline=offline
            )
            for repo in repos
        }
    for repo, job in jobs.items():
        if error := job.exception():
            log.error("%s: could not fetch %s: %s", profile.id, repo, error)
            out.failures[slug(repo)] = str(error)
        else:
            out.roots.append(job.result())
    if not out.roots:
        raise FetchError(f"{profile.id}: no repository could be fetched")
    return out
