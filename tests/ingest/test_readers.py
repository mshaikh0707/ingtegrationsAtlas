import pytest
from atlas.ingest.readers import read
from atlas.ingest.readers.locate import locate, locate_record, quote_ok

from tests.ingest.conftest import FIXTURES


@pytest.fixture
def reader(tmp_path):
    def make(name, content, **kw):
        path = tmp_path / name
        path.write_bytes(content.encode())
        return read(path, **kw)

    return make


def test_yaml_keeps_versions_and_dates_as_written(reader):
    rr = reader("a.yml", "version: 1.10\ndate: 2025-01-02\non: true\nempty:\n")
    assert rr.data == {"version": "1.10", "date": "2025-01-02", "on": "true", "empty": None} or (
        rr.data["version"] == "1.10" and rr.data["date"] == "2025-01-02"
    )


def test_handlebars_yaml_from_a_real_package():
    path = FIXTURES / "elastic/okta/data_stream/system/agent/stream/httpjson.yml.hbs"
    rr = read(path)
    assert rr.format == "handlebars_yaml" and isinstance(rr.data, dict)
    assert rr.data["request.method"] == "GET"


def test_conf_continuations_and_duplicate_keys(reader):
    rr = reader("props.conf", "# c\n[a]\nk = 1 \\\n  2\nk = 3\n[b]\nx=y=z\n")
    assert [(s.name, s.line_no) for s in rr.stanzas] == [("a", 2), ("b", 6)]
    assert rr.stanzas[0].entries == [("k", "1 2", 3), ("k", "3", 5)]
    assert rr.stanzas[1].entries == [("x", "y=z", 7)]


def test_markdown_tables_have_lines_and_ignore_code_fences(reader):
    text = "# T\n\n```\n| no | no |\n|---|---|\n```\n\n| a | b |\n|---|---|\n| 1 | x \\| y |\n"
    rr = reader("a.md", text)
    [table] = rr.tables
    assert (table.heading, table.header) == ("T", ["a", "b"])
    assert table.rows == [(["1", "x | y"], 10)]
    assert (rr.sections[0].line_start, rr.sections[0].line_end) == (1, 10)


@pytest.mark.parametrize(
    ("name", "text", "data"),
    [
        ("a.json", '\ufeff{"a": 1}', {"a": 1}),
        ("a.toml", '[p]\nv = "1"\n', {"p": {"v": "1"}}),
        ("a.csv", "a,b\n1,2\n", [{"a": "1", "b": "2"}]),
        ("a.xml", '<r x="1"><c>t</c></r>', {"r": {"x": "1", "c": ["t"]}}),
    ],
)
def test_other_formats(reader, name, text, data):
    assert reader(name, text).data == data


def test_broken_dangerous_and_huge_files_become_text(reader):
    assert reader("a.json", "{nope").data is None
    assert reader("a.xml", '<!DOCTYPE r [<!ENTITY a "b">]><r>&a;</r>').data is None
    big = reader("b.json", '{"a":\n1}\n', max_bytes=3)
    assert big.format == "text" and big.data is None


def test_locate(reader):
    rr = reader("a.yml", "title: other\nname: Some Product\ndescription: Some   Product two\n")
    assert locate(rr, "Some Product", "description") == (3, 3, "description: Some   Product two")
    assert locate(rr, "Some Product")[0] == 2
    assert locate(rr, "absent")[:2] == (1, 3)


def test_locate_matches_template_variables(reader):
    text = "url: {{a}}/repos/{{b}}/issues\nurl: {{a}}/orgs/{{b}}/issues\n"
    rr = reader("a.yml.hbs", text)
    assert rr.data["url"] == "__var__/orgs/__var__/issues"
    assert locate(rr, rr.data["url"], "url")[:2] == (2, 2)


def test_locate_record_prefers_the_tightest_group(reader):
    rr = reader("a.yml", "- field: a\n  to: z\n- field: a\n  to: b\n- field: c\n  to: b\n")
    assert locate_record(rr, {"field": "a", "to": "b"})[:2] == (3, 4)


def test_quote_ok():
    lines = ["one", "two  words", "three", "four", "five", "six", "seven"]
    assert quote_ok(lines, 2, 2, "two words") == (2, 2)
    assert quote_ok(lines, 1, 1, "seven") == (7, 7)  # right quote, wrong line
    assert quote_ok(lines, 2, 2, "never written") is None
    assert quote_ok(lines, 2, 2, "  ") is None
