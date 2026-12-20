"""The real profiles, read against copies of real integrations."""

import io
import tarfile

import pytest
from atlas.ingest.discover import discover
from atlas.ingest.fetch import fetch
from atlas.ingest.pipeline import extract
from atlas.ingest.readers.locate import quote_ok

EXPECTED = {
    "elastic": {
        "packages/jamf_pro": "Jamf Pro",
        "packages/okta": "Okta",
        "packages/sentinel_one": "SentinelOne",
    },
    "sentinel": {
        "Solutions/Cloudflare": "Cloudflare",
        "Solutions/Okta Single Sign-On": "Okta Single Sign-On",
        "Solutions/SentinelOne": "SentinelOne",
    },
    "datadog": {
        "jamf_pro": "Jamf Pro",
        "palo_alto_panorama": "Palo Alto Panorama",
        "tenable": "Tenable Nessus",
    },
    "splunk_soar": {
        "crowdstrikeoauth": "CrowdStrike OAuth API",
        "okta": "Okta",
        "sentinelone": "SentinelOne",
    },
}


@pytest.mark.parametrize("source", EXPECTED)
def test_profile_reads_its_fixtures(cfg, fetched, source):
    profile, files = cfg.profiles[source], fetched(source)
    records = {u.unit_key: (u, extract(profile, u)) for u in discover(profile, files)}
    assert {k: rec.text("name") for k, (_, rec) in records.items()} == EXPECTED[source]
    for key, (unit, rec) in records.items():
        assert rec.text("version"), key
        assert rec.product_hints and rec.changelog, key
        assert rec.use_cases or source == "datadog", key  # no structured list there
        facts = [*rec.scalars.values(), *rec.use_cases, *rec.endpoints, *rec.field_mappings]
        for fact in facts:
            path = unit.unit_dir / fact.ev.path.removeprefix(f"{unit.unit_key}/")
            lines = path.read_text("utf-8-sig").splitlines()
            at = quote_ok(lines, fact.ev.line_start, fact.ev.line_end, fact.ev.quote)
            assert at and at[0] == fact.ev.line_start, (key, fact)


@pytest.mark.parametrize(
    ("source", "unit", "expected"),
    [
        (
            "elastic",
            "packages/okta",
            {
                ("json.actor.id", "okta.actor.id"),  # rename
                ("okta.actor.id", "user.id"),  # set with copy_from
                ("okta.actor.id", "client.user.id"),  # set with a template
                ("json.client.ipAddress", "okta.client.ip"),  # convert
                ("json.published", "@timestamp"),  # date, whose target is the default
            },
        ),
        (
            "sentinel",
            "Solutions/Okta Single Sign-On",
            {
                ("actor.id", "OriginalUserId"),  # in a JSON string
                ("actor.id", "userId"),
                ("userId", "ActorUserId"),
                ("OriginalUserId", "actor_id_s"),  # in a parser
            },
        ),
        (
            "datadog",
            "jamf_pro",
            {("webhook.webhookEvent", "evt.name"), ("event.targetUser.uid", "usr.id")},
        ),
    ],
)
def test_field_mappings(cfg, fetched, source, unit, expected):
    profile = cfg.profiles[source]
    [found] = [u for u in discover(profile, fetched(source)) if u.unit_key == unit]
    mappings = extract(profile, found).field_mappings
    assert expected <= {(m.source_field, m.target_field) for m in mappings}


def test_soar_actions_leave_out_the_connection_test(cfg, fetched):
    profile = cfg.profiles["splunk_soar"]
    for unit in discover(profile, fetched("splunk_soar")):
        names = {u.raw_name for u in extract(profile, unit).use_cases}
        assert "test connectivity" not in names and len(names) > 3


def test_soar_action_styles_in_code(cfg, fetched):
    source = fetched("splunk_soar")
    app = source.roots[0].root_dir / "src" / "app.py"
    app.write_text(
        'app = App(\n    name="X",\n)\n'
        '@app.action(\n    name="first action",\n    description="One",\n)\n'
        "def first() -> None: ...\n"
        "@app.action()\ndef second_action() -> None: ...\n"
        "def register(app):\n"
        "    app.register_action(\n"
        '        action=third_action,\n        description="Three",\n    )\n'
        "    app.register_action(\n"
        '        "actions.x:fourth_action",\n        read_only=True,\n    )\n'
        '    app.action(\n        description="Five",\n    )(fifth_action)\n'
        "@app.on_poll()\ndef poll() -> None: ...\n",
        "utf-8",
    )
    profile = cfg.profiles["splunk_soar"]
    rec = extract(profile, discover(profile, source)[0])
    found = {u.raw_name: u.description for u in rec.use_cases if u.ev.path.endswith("src/app.py")}
    assert found == {
        "first action": "One",
        "second_action": None,
        "third_action": "Three",
        "fourth_action": None,
        "fifth_action": "Five",
        "on_poll": None,
    }


def test_splunk_add_on_package(cfg, tmp_path):
    files = {
        "default/app.conf": "[ui]\nlabel = Example Add-on\n[launcher]\nversion = 2.1.0\n",
        "default/inputs.conf": "[example_input]\nsourcetype = example:audit\ninterval = 60\n",
        "default/props.conf": "[example:audit]\nFIELDALIAS-a = actor_ip AS src\n",
    }
    inbox = tmp_path / "data" / cfg.profiles["splunk_addons"].fetch.path
    inbox.mkdir(parents=True)
    with tarfile.open(inbox / "example_210.tgz", "w:gz") as tar:
        for name, content in files.items():
            info = tarfile.TarInfo(f"TA-example/{name}")
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content.encode()))
    profile = cfg.profiles["splunk_addons"]
    [unit] = discover(profile, fetch(profile, tmp_path / "data"))
    rec = extract(profile, unit)
    assert (rec.text("name"), rec.text("version")) == ("Example Add-on", "2.1.0")
    assert [u.raw_name for u in rec.use_cases] == ["example_input"]
    assert [(m.source_field, m.target_field) for m in rec.field_mappings] == [("actor_ip", "src")]
