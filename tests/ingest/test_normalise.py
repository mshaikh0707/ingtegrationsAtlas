import pytest
from atlas.ingest.normalise.endpoints import normalise_endpoint, vocab_value
from atlas.ingest.normalise.products import Products, norm_name, relink, seed
from atlas.ingest.normalise.taxonomy import classify
from sqlalchemy import text


@pytest.mark.parametrize(
    ("method", "url", "expected"),
    [
        (None, "https://{{url}}/api/v1/devices/12345/actions?x=1",
         (None, None, "/api/v1/devices/{id}/actions")),
        ("get", "https://API.example.com/v2/users/", ("GET", "api.example.com", "/v2/users")),
        ("POST", "${base}/x/%s", ("POST", None, "/x/{id}")),
        (None, "[concat('https://', parameters('h'), '/a/', parameters('b'), '/c')]",
         (None, None, "/a/{id}/c")),
        (None, "[[concat(if(startsWith(trim(parameters('u')), 'http'), '', 'https://'), "
               "trim(parameters('u')), '/v1/log')]", (None, None, "/v1/log")),
        (None, "/t/0f8fad5b-d9cb-469f-a165-70867728950e", (None, None, "/t/{id}")),
        ("", "{base}", (None, None, "/")),
    ],
)  # fmt: skip
def test_endpoints(method, url, expected):
    assert normalise_endpoint(method, url) == expected


def test_vocabulary():
    assert vocab_value("APIKey", ["api_key", "basic"]) == "api_key"
    assert vocab_value("magic", ["api_key"]) == "unknown"


@pytest.mark.parametrize(
    ("raw", "category", "expected"),
    [
        ("cs-falcon-contain-host", "SOAR", ("incident_response", "isolate_host")),
        ("get system info", "SOAR", ("alert_enrichment", None)),
        ("unisolate device", "SOAR", ("incident_response", "unisolate_host")),
        ("lift containment", "SOAR", (None, "unisolate_host")),
        ("block ip", "SOAR", ("incident_response", "block_ip")),
        ("disable user", "SOAR", (None, "disable_user")),
        ("do something odd", "SOAR", ("other", None)),
        ("audit_events", "SIEM", ("log_ingestion", None)),
    ],
)
def test_taxonomy(cfg, raw, category, expected):
    kind, action, _ = classify(cfg.taxonomy, raw_name=raw, default_category=category)
    assert (expected[0] or kind, action) == (kind, expected[1])


def test_norm_name(cfg):
    strip = cfg.products.strip_words
    assert norm_name("Acme Guard v2 Add-on for Splunk", strip) == "acme guard"
    assert norm_name("Add-on", strip) == "add on"  # never empty


@pytest.fixture
def products(test_db, cfg):
    with test_db.writer_engine().begin() as c:
        seed(c, cfg.products)
        yield Products(c, cfg.products)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Falcon", "CrowdStrike Falcon"),
        ("CrowdStrike", "CrowdStrike Falcon"),
        ("CrowdStrike Falcon Endpoint Protection", "CrowdStrike Falcon"),
        ("Okta Identity Cloud Add-on for Splunk", "Okta"),
        ("Sentinel One", "SentinelOne"),
        ("CiscoUmbrella", "Cisco Umbrella"),
        ("MicrosoftDefenderForEndpoint", "Microsoft Defender for Endpoint"),
    ],
)
def test_known_products(products, raw, expected):
    assert [m.canonical for m in products.resolve([raw])] == [expected]


def test_one_name_can_hold_two_products(products):
    found = products.resolve(["Microsoft Defender XDR and Entra ID"])
    assert [m.canonical for m in found] == ["Microsoft Defender XDR", "Microsoft Entra ID"]


def test_similar_names_stay_apart_and_wait_for_review(products):
    for raw in ("iOS", "IIS", "Container", "containerd", "Trend Micro Vision One"):
        assert products.resolve([raw])[0].canonical == raw
    match = products.resolve(["CrowdStrike Falcon Something"])[0]
    assert (match.canonical, match.method) == ("CrowdStrike Falcon Something", "pending")


def test_unknown_name_becomes_a_product(products):
    match = products.resolve(["Zyxxy Qorp"])[0]
    assert (match.canonical, match.method) == ("Zyxxy Qorp", "new")
    assert products.resolve(["zyxxy qorp"])[0].method == "exact"


def test_relink_is_repeatable_and_follows_config(test_db, cfg):
    with test_db.writer_engine().begin() as c:
        c.execute(
            text(
                "INSERT INTO source (id, platform, default_categories, fetch_mode, location, "
                "profile_hash) VALUES ('s', 'P', '{SIEM}', 'git', 'x', 'h')"
            )
        )
        c.execute(
            text(
                "INSERT INTO integration (source_id, unit_key, name, raw_name, layer, path, "
                "commit_or_version, fingerprint, product_hints) "
                "VALUES ('s', 'u', 'n', 'n', 'catalog', 'u', 'c', 'f', '{Acme Guard}')"
            )
        )
        linked = text(
            "SELECT p.canonical_name FROM product p "
            "JOIN integration_product ip ON ip.product_id = p.id"
        )
        assert relink(c, cfg.products) == 1
        assert relink(c, cfg.products) == 0
        assert c.execute(linked).scalars().all() == ["Acme Guard"]
        changed = cfg.products.model_copy(deep=True)
        changed.focus[0].aliases.append("acme guard")
        assert relink(c, changed) == 1
        assert c.execute(linked).scalars().all() == [changed.focus[0].name]
