"""Bring a source's files to the local data folder."""

from pathlib import Path

from atlas.config.models import SourceProfile
from atlas.ingest.fetch import archive, git, git_org, http_docs
from atlas.ingest.fetch.base import FetchedRoot, FetchedSource, FetchError

__all__ = ["FetchError", "FetchedRoot", "FetchedSource", "fetch"]


def fetch(
    profile: SourceProfile, data_dir: Path, only: set[str] | None = None, offline: bool = False
) -> FetchedSource:
    """Bring the source up to date. `only` names units; an organisation then syncs just their
    repositories. `offline`: read what was fetched before, with no network."""
    match profile.fetch.mode:
        case "git":
            root = git.sync_repo(profile, profile.fetch.repo, data_dir, offline=offline)
            return FetchedSource(source_id=profile.id, roots=[root])
        case "git_org":
            return git_org.fetch(profile, data_dir, only, offline)
        case "archive_dir":
            return archive.fetch(profile, data_dir)
        case "http_docs":
            return http_docs.fetch(profile, data_dir)
