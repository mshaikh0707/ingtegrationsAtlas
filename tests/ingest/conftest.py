"""The fixture integrations, laid out as the fetchers would leave them."""

import shutil
from pathlib import Path

import pytest
from atlas.config.loader import load_all
from atlas.ingest.fetch.base import FetchedRoot, FetchedSource

ROOT = Path(__file__).parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
CONFIG = load_all(ROOT / "config")


@pytest.fixture
def cfg():
    return CONFIG


@pytest.fixture
def fetched(tmp_path):
    """fetched(source_id) copies that source's fixtures and returns them as fetched."""

    def make(source_id: str) -> FetchedSource:
        base = tmp_path / source_id
        folder, per_repo = {
            "elastic": ("packages/", False),
            "sentinel": ("Solutions/", False),
            "datadog": ("", False),
            "splunk_soar": ("", True),
        }[source_id]
        skip = shutil.ignore_patterns("fixture_meta.json")
        shutil.copytree(FIXTURES / source_id, base / folder, ignore=skip, dirs_exist_ok=True)
        web = f"https://example.com/{source_id}"
        if per_repo:
            roots = [
                FetchedRoot(root_dir=d, prefix=f"{d.name}/", commit_or_version="c1", web_base=web)
                for d in sorted(base.iterdir())
            ]
        else:
            roots = [FetchedRoot(root_dir=base, commit_or_version="c1", web_base=web)]
        return FetchedSource(source_id=source_id, roots=roots)

    return make
