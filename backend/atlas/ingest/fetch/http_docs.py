"""Public documentation pages, stored as dated text snapshots."""

import hashlib
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

import httpx
import trafilatura

from atlas.config.models import DocUrl, SourceProfile
from atlas.ingest.fetch.base import FetchedRoot, FetchedSource, files_dir

log = logging.getLogger(__name__)

USER_AGENT = "IntegrationAtlas/0.1"


def snapshot_name(url: str) -> str:
    readable = re.sub(r"[^a-z0-9]+", "-", url.split("://", 1)[-1].lower()).strip("-")[:80]
    return f"{readable}-{hashlib.sha256(url.encode()).hexdigest()[:8]}.txt"


def _snapshot(client: httpx.Client, doc: DocUrl, path: Path, now: datetime) -> None:
    response = client.get(doc.url)
    response.raise_for_status()
    text = trafilatura.extract(response.text, url=doc.url, include_tables=True)
    if not text:
        raise ValueError("no readable text on the page")
    header = (
        f"URL: {doc.url}\nFETCHED: {now.isoformat(timespec='seconds')}\n"
        f"PRODUCT: {doc.product or '-'}\nKIND: {doc.kind}\n---\n"
    )
    path.write_text(header + text + "\n", encoding="utf-8", newline="\n")


def fetch(profile: SourceProfile, data_dir: Path) -> FetchedSource:
    root = files_dir(profile.id, data_dir)
    root.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    out = FetchedSource(source_id=profile.id, roots=[])
    with httpx.Client(
        headers={"User-Agent": USER_AGENT}, timeout=30, follow_redirects=True
    ) as client:
        for doc in profile.fetch.urls:
            try:
                _snapshot(client, doc, root / snapshot_name(doc.url), now)
            except (httpx.HTTPError, ValueError) as e:
                log.error("%s: %s: %s", profile.id, doc.url, e)
                out.failures[doc.url] = str(e)
    out.roots.append(FetchedRoot(root_dir=root, commit_or_version=now.date().isoformat()))
    return out
