import pytest
from atlas.agent.citations import Backing, caveats, check, drop_unsupported, tidy
from atlas.agent.tools import ToolResult


def row(name, platform, *evidence):
    return {"name": name, "platform": platform, "version": "1.2.0", "evidence_ids": list(evidence)}


@pytest.fixture
def backing():
    result = ToolResult(
        tool="find_integrations",
        rows=[row("Okta", "Elastic", 10), row("Cloudflare", "Splunk SOAR", 20)],
        total=2105,
        query_id="Q1",
    )
    failed = ToolResult(error="no", query_id="Q2")
    return Backing(question="q", results=[result, failed], texts=[result.for_model(9999)])


@pytest.mark.parametrize(
    ("claim", "problem"),
    [
        ("There are 2,105 integrations [Q1].", None),
        ("There are 2105 integrations. [Q1]", None),
        ("- Okta on Elastic, version 1.2.0 [E10]", None),
        ("There are 2105 integrations.", "no citation"),
        ("Okta is on Elastic.", "no citation"),
        ("I hope this helps.", "the whole answer: no citation"),
        ("There are 7 integrations [Q1].", "7 is not in any tool result"),
        ("Okta is at version 1.2.1 [E10].", "1.2.1 is not in any tool result"),
        ("There are 2105 integrations [E999].", "no citation"),
        ("There are 2105 integrations [Q2].", "no citation"),  # that call failed
        ("None of them match Okta [Q1].", "Q1 found 2105, not none"),
        ("- Okta, version 1.2.0 [E20]", "E20 is about Cloudflare, Splunk SOAR"),
        ("| Okta | yes |", "no citation"),
        ("Okta " + "[E10]" * 9, "cites too many sources; give the one that shows it"),
    ],
)
def test_claims(backing, claim, problem):
    _, problems = check(claim, backing)
    assert bool(problems) == bool(problem)
    if problem:
        assert problems[0].endswith(problem)


def test_unsupported_claims_are_dropped_and_the_rest_kept(backing):
    answer = (
        "There are 2105 in total [Q1]. Okta has 9 of them [E10].\n\n"
        "| Name | Version |\n|---|---|\n| Okta | 1.2.0 [E10] |\n| Cloudflare | 8.8 [E20] |\n"
        "[E10] is the evidence id of the row.\n[E20]"
    )
    assert drop_unsupported(answer, backing) == (
        "There are 2105 in total [Q1].\n\n| Name | Version |\n|---|---|\n| Okta | 1.2.0 [E10] |"
    )


def test_introductions_and_headings_need_no_citation(backing):
    answer = "# Okta\nThe integrations for Okta are:\n- Okta on Elastic [E10]"
    assert check(answer, backing) == (answer, [])
    assert check(answer + "\n\n- On Elastic:\nThe rest:", backing) == (answer, [])


def test_a_claim_that_repeats_a_row_is_cited_for_the_model():
    def mapping(source, target, evidence):
        return {"source_field": source, "target_field": target, "evidence_ids": [evidence]}

    rows = [mapping("json.actor.ip", "source.address", 5), mapping("json.actor", "user.id", 6)]
    result = ToolResult(tool="get_integration", rows=rows, query_id="Q1")
    backing = Backing(question="q", results=[result], texts=[result.for_model(9999)])
    kept, problems = check("- `json.actor.ip` to `source.address`\n- `json.actor` to `x`", backing)
    assert kept == "- `json.actor.ip` to `source.address` [E5]\n- `json.actor` to `x`"
    assert problems == ['- "- `json.actor` to `x`": no citation']  # names a field, so it is a claim


@pytest.fixture
def compared():
    def row(platform, source, target, *evidence, via=None):
        return {
            "field": "actor.id",
            "platform": platform,
            "integration": "Okta",
            "source_field": source,
            "target_field": target,
            **({"via": via} if via else {}),
            "evidence_ids": list(evidence),
        }

    rows = [
        row("Elastic", "json.actor.id", "user.id", 50, 51, via="okta.actor.id"),
        row("Microsoft Sentinel", "actor.id", "ActorUserId", 24, 25, via="userId"),
        row("Microsoft Sentinel", "client.ip", "SrcIpAddr", 26),
    ]
    note = "No Splunk integrations have been indexed yet. Listed: 2 of the 9 fields."
    result = ToolResult(tool="compare_mappings", rows=rows, total=9, query_id="Q1", note=note)
    return Backing(question="q", results=[result], texts=[result.for_model(9999)])


def test_a_row_repeating_several_mappings_cites_each_in_its_last_cell(compared):
    kept, problems = check("| actor.id | user.id | ActorUserId |", compared)
    assert kept == "| actor.id | user.id | ActorUserId [E50] [E51] [E24] [E25] |" and not problems
    kept, _ = check("On Microsoft Sentinel, actor.id becomes ActorUserId.", compared)
    assert kept == "On Microsoft Sentinel, actor.id becomes ActorUserId. [E24] [E25]"
    assert compared.label(26) == "Okta"


def test_field_names_must_come_from_the_tools(compared):
    _, problems = check("Elastic also maps it to `client.ip_x` [E50].", compared)
    assert problems == [
        '- "Elastic also maps it to `client.ip_x` [E50].": client.ip_x is not in any tool result'
    ]
    _, problems = check("It is copied to user.id.", compared)
    assert problems[0].endswith("no citation")
    assert check("Okta's `user.id` comes from `okta.actor.id` [E50] [E51].", compared)[1] == []


def test_platforms_left_out_of_a_comparison_are_stated(compared):
    assert caveats("a [E26]", compared) == [
        "No Splunk integrations have been indexed yet. Listed: 2 of the 9 fields. [Q1]"
    ]
    said = "No Splunk integrations have been indexed yet. [Q1] a [E26]"
    assert caveats(said, compared) == ["Listed: 2 of the 9 fields. [Q1]"]
    assert caveats("unrelated", compared) == []


def test_a_marker_below_a_list_backs_its_introduction(backing):
    answer = "Okta maps these:\n\n- `a` to `b`\n- `c` to `d`\n\n[Q1]"
    kept, problems = check(answer, backing)
    assert kept == "Okta maps these: [Q1]\n\n- `a` to `b`\n- `c` to `d`" and not problems


def test_marker_spellings():
    assert tidy("a [E1]. b [E2, E3, E") == "a [E1]. b "
    assert (
        tidy("a [E1, E2] b (Q3) c [E4 and E5] d (2024)") == "a [E1][E2] b [Q3] c [E4][E5] d (2024)"
    )


def test_cut_lists_and_unindexed_data_are_stated(backing):
    parts = ToolResult(
        tool="get_integration",
        rows=[{"kind": "field_mapping", "evidence_ids": [5]}],
        counts={"field_mapping": 58, "use_case": 12},
        total=70,
        query_id="Q3",
    )
    empty = ToolResult(tool="find_integrations", note="Nothing indexed yet.", query_id="Q4")
    backing.results += [parts, empty]
    assert caveats("a [E5] b [Q4]", backing) == [
        "Only the first 1 of 58 field mappings were read. [Q3]",
        "Nothing indexed yet. [Q4]",
    ]
    assert caveats("a [E10]", backing) == []
    # A query that then read them all leaves nothing to warn about.
    backing.results = [parts, ToolResult(tool="sql", total=58, query_id="Q5")]
    assert caveats("a [E5]", backing) == []


def test_dates_come_with_their_limit():
    dates = ToolResult(tool="chronology", rows=[row("A", "Elastic", 7)], total=1, query_id="Q1")
    backing = Backing(question="q", results=[dates])
    [caveat] = caveats("by 2021-05-01 [E7]", backing)
    assert caveat.startswith("Dates are the latest") and caveat.endswith("[Q1]")
    assert caveats("unrelated [E8]", backing) == []
