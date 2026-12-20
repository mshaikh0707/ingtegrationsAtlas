import pytest
from atlas.ingest import globs
from atlas.ingest.discover import discover
from atlas.ingest.fingerprint import fingerprint


@pytest.mark.parametrize(
    ("path", "glob", "expected"),
    [
        ("a.yml", "*.yml", True),
        ("x/a.yml", "*.yml", False),
        ("a.yml", "**/*.yml", True),
        ("x/y/a.yml", "**/*.yml", True),
        ("x/y/a.yml", "x/**", True),
        ("Data/a.json", "?ata/*.json", True),
        ("A.YML", "*.yml", False),
        ("a+b.yml", "a+b.yml", True),
    ],
)
def test_globs(path, glob, expected):
    assert globs.matches(path, glob) is expected


def test_role_globs_can_exclude():
    roles = {"mapping": ["logs/*.yaml", "!logs/*_tests.yaml"], "other": ["logs/b*"]}
    found = {
        p: globs.role_of(p, roles)
        for p in ("logs/a.yaml", "logs/a_tests.yaml", "logs/b_tests.yaml")
    }
    assert list(found.values()) == ["mapping", None, "other"]


@pytest.mark.parametrize(
    ("source", "units"),
    [
        ("elastic", ["packages/jamf_pro", "packages/okta", "packages/sentinel_one"]),
        (
            "sentinel",
            ["Solutions/Cloudflare", "Solutions/Okta Single Sign-On", "Solutions/SentinelOne"],
        ),
        ("datadog", ["jamf_pro", "palo_alto_panorama", "tenable"]),
        ("splunk_soar", ["crowdstrikeoauth", "okta", "sentinelone"]),
    ],
)
def test_units_found(cfg, fetched, source, units):
    found = discover(cfg.profiles[source], fetched(source))
    assert [u.unit_key for u in found] == units
    assert all(u.files["manifest"] for u in found)


def test_unfinished_template_is_not_an_integration(cfg, fetched):
    source = fetched("splunk_soar")
    manifest = source.roots[1].root_dir / "okta.json"
    text = manifest.read_text("utf-8")
    manifest.write_text(text.replace('"name": "Okta"', '"name": "Example App Name"'), "utf-8")
    found = discover(cfg.profiles["splunk_soar"], source)
    assert [u.unit_key for u in found] == ["crowdstrikeoauth", "sentinelone"]


def test_fingerprint_follows_content_profile_and_layer(cfg, fetched):
    source = fetched("elastic")
    unit = discover(cfg.profiles["elastic"], source)[0]
    base = fingerprint(unit, "h", "catalog")
    assert fingerprint(unit, "h", "catalog") == base
    assert fingerprint(unit, "h2", "catalog") != base
    assert fingerprint(unit, "h", "deep") != base
    with (unit.unit_dir / "manifest.yml").open("ab") as f:
        f.write(b"#")
    assert fingerprint(unit, "h", "catalog") != base
