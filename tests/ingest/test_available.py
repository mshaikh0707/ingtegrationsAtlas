import json
import shutil

import pytest
from atlas.ingest import available, pipeline
from atlas.ingest.fetch.base import files_dir

REPO = "integrations"


@pytest.fixture
def saved(tmp_path, fetched, cfg):
    """One source's fixtures laid out as the git fetcher leaves them, in a data folder."""
    data = tmp_path / "data"
    files = files_dir("elastic", data)
    shutil.copytree(fetched("elastic").roots[0].root_dir, files)
    clone = data / "repos" / "elastic" / f"{REPO}.git"
    clone.mkdir(parents=True)
    (clone / "atlas-cloned").touch()
    (clone / "atlas-files.json").write_text(json.dumps({"a": "1"}))
    return data, clone, cfg.profiles["elastic"]


def test_nothing_saved_is_an_empty_list(tmp_path, cfg):
    for source in ("elastic", "splunk_soar", "splunk_addons"):
        listed = available.catalogue(cfg.profiles[source], tmp_path)
        assert (listed.fetched_at, listed.units) == (None, [])


def test_saved_integrations_are_listed_by_their_own_name(saved):
    data, _, profile = saved
    listed = available.catalogue(profile, data)
    assert listed.fetched_at is not None
    assert len(listed.units) == 3
    okta = next(u for u in listed.units if u.unit_key == "packages/okta")
    assert (okta.name, okta.folder) == ("Okta", "okta")


def test_the_list_is_read_again_only_when_the_files_change(saved, monkeypatch):
    data, clone, profile = saved
    first = available.catalogue(profile, data)
    reads = []
    real = available.discover
    monkeypatch.setattr(available, "discover", lambda *a: reads.append(1) or real(*a))
    assert available.catalogue(profile, data) == first
    # The index is missing while a fetch writes the files: the list known before still stands.
    index = (clone / "atlas-files.json").read_text()
    (clone / "atlas-files.json").unlink()
    assert available.catalogue(profile, data) == first
    assert not reads
    shutil.rmtree(files_dir("elastic", data) / "packages" / "okta")
    (clone / "atlas-files.json").write_text(index.replace("1", "2"))
    assert len(available.catalogue(profile, data).units) == 2
    assert reads


def test_an_unfinished_first_download_is_not_listed(saved):
    data, clone, profile = saved
    (clone / "atlas-files.json").unlink()
    assert available.catalogue(profile, data).units == []


def test_focus_products_are_found_by_alias(cfg):
    names = available.focus_names(cfg.products)
    focus = cfg.products.focus[0]
    unit = available.AvailableUnit(unit_key="x", name=focus.aliases[0], folder="x")
    assert available.focus_product(unit, cfg.products, names) == focus.name
    other = available.AvailableUnit(unit_key="x", name="Nothing known", folder="x")
    assert available.focus_product(other, cfg.products, names) is None


@pytest.mark.parametrize("extra", [{"limit": 3}, {"units": ["elastic:packages/okta"]}])
def test_list_only_takes_no_other_choice(extra):
    with pytest.raises(ValueError, match="--list-only"):
        pipeline.ingest(["elastic"], list_only=True, **extra)


def test_list_only_reads_no_integration(test_db, fetched, monkeypatch):
    monkeypatch.setattr(pipeline, "fetch", lambda *a, **k: fetched("elastic"))
    units = [available.AvailableUnit(unit_key="packages/okta", name="Okta", folder="okta")]
    listed = available.Catalogue(fetched_at=None, units=units)
    monkeypatch.setattr(available, "catalogue", lambda *a: listed)
    summary = pipeline.ingest(["elastic", "vendor_licensing"], list_only=True)
    assert summary.sources["elastic"]["available"] == 1
    assert "vendor_licensing" not in summary.sources
    with test_db.writer_engine().connect() as c:
        assert c.exec_driver_sql("SELECT count(*) FROM integration").scalar() == 0
