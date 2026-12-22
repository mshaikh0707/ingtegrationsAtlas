import pytest
from atlas.ingest import licensing, writer
from atlas.ingest.licence_rules import NOISE, access, statements, tier
from sqlalchemy import text


@pytest.mark.parametrize(
    ("line", "want_access", "want_tier"),
    [
        (
            '  "description": "1. Microsoft Entra ID Premium P2 license is required for Entra ID'
            ' Protection.",',
            "licensed",
            "Microsoft Entra ID Premium P2",
        ),
        ("* Requires Enterprise Plus subscription", "enterprise_only", "Enterprise Plus"),
        (
            "Log drains require a Pro, Team, or Enterprise plan.",
            "licensed",
            "Pro, Team, or Enterprise",
        ),
        (
            "- Miro Enterprise Plan with Enterprise Guard add-on is required.",
            "add_on",
            "Miro Enterprise",
        ),
        ("This endpoint requires a Zoom Pro (or higher) plan.", "licensed", "Zoom Pro"),
        ("You need a free or paid Steadybit license.", "free_trial", "Steadybit"),
        ("The organization must be part of an enterprise plan.", "enterprise_only", None),
        ("This action requires <b>Acme TI License</b>.", "licensed", "Acme TI"),
    ],
)
def test_a_licence_statement_gives_its_access_and_tier(line, want_access, want_tier):
    [found] = statements(line)
    assert not NOISE.search(found)
    assert (access(found), tier(found)) == (want_access, want_tier)


@pytest.mark.parametrize(
    "line",
    [
        "Licensed under the Apache License, Version 2.0; you must not use it except as allowed.",
        "The Custom Connector needs to be deployed under the same subscription.",
        "account_license_type required The type of account license.",
        "You must have the following resources: topic, subscription for the topic, and a pool.",
        "Confirm you are in the correct subscription, and switch if needed.",
        "Only required if the agent is expected to create a new subscription.",
        "In the Hosting tab, ensure Plan type is set to 'Consumption' as required.",
        "Redistribution as part of a paid service needs a commercial license.",
    ],
)
def test_other_kinds_of_licence_and_subscription_are_not_statements(line):
    assert all(NOISE.search(s) for s in statements(line))


def test_a_sentence_without_a_requirement_or_a_licence_is_not_one():
    assert statements("See the pricing page for every plan.") == []
    assert statements("This action requires the host name.") == []


def rows(db, sql):
    with db.writer_engine().connect() as c:
        return [tuple(r) for r in c.execute(text(sql))]


def test_connector_statements_become_requirements_unless_the_vendor_settled_it(seeded, cfg):
    with seeded.writer_engine().begin() as c:
        c.execute(
            text(
                # Okta's log ingestion is settled by the vendor's page; disable user is not.
                "INSERT INTO licence_requirement (product_id, use_case_type, access, basis, "
                "evidence_id) VALUES (1, 'log_ingestion', 'base', 'doc_statement', 17);"
                "INSERT INTO licence_requirement (product_id, use_case_type, action, access, "
                "basis) VALUES (1, 'incident_response', 'disable_user', 'unknown', 'unknown');"
                "INSERT INTO licence_note (integration_id, statement, access, via, evidence_id) "
                "VALUES (1, 'Requires an Enterprise plan', 'enterprise_only', 'rule', 18);"
                "INSERT INTO evidence (id, source_id, path, line_start, line_end, "
                "commit_or_version, quote) SELECT 9001, source_id, path, 1, 1, "
                "commit_or_version, 'Requires a paid licence' FROM evidence WHERE id = 19;"
                # Two statements on CrowdStrike's response actions disagree: the harder wins a tie.
                "INSERT INTO licence_note (integration_id, use_case_id, statement, access, via, "
                "evidence_id) SELECT 6, id, 'Requires a paid licence', 'licensed', 'rule', 9001 "
                "FROM use_case WHERE raw_name = 'disable user';"
                "INSERT INTO licence_note (integration_id, statement, access, via, evidence_id) "
                "VALUES (5, 'Requires the Insight add-on', 'add_on', 'rule', 24),"
                "       (7, 'Requires a paid licence', 'licensed', 'rule', 36)"
            )
        )
        assert licensing.from_connector_docs(c, cfg)["licence_connector_doc"] == 2

    assert rows(
        seeded,
        "SELECT p.canonical_name, use_case_type, action, access, basis, evidence_id "
        "FROM licence_requirement r JOIN product p ON p.id = r.product_id ORDER BY 1, 2",
    ) == [
        ("CrowdStrike Falcon", "incident_response", "isolate_host", "add_on", "connector_doc", 24),
        ("Okta", "incident_response", "disable_user", "licensed", "connector_doc", 9001),
        ("Okta", "log_ingestion", None, "base", "doc_statement", 17),
    ]

    # Reading the integration again drops the requirement with the evidence it cites.
    with seeded.writer_engine().begin() as c:
        writer._clear(c, 6)
    assert ("Okta", "disable_user") not in {
        r[:2]
        for r in rows(
            seeded,
            "SELECT p.canonical_name, action FROM licence_requirement r "
            "JOIN product p ON p.id = r.product_id WHERE basis = 'connector_doc'",
        )
    }
