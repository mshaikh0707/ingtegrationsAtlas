import pytest
from atlas.config.models import SourceProfile
from atlas.ingest import chronology
from atlas.ingest.discover import discover
from atlas.ingest.fetch.base import FetchedRoot, FetchedSource
from atlas.ingest.pipeline import extract


@pytest.fixture
def extracted(tmp_path):
    """extracted(files, roles, rules, changelog) runs a one-unit profile over the files."""

    def make(files, roles, rules=None, changelog=None):
        for name, content in files.items():
            (tmp_path / "u" / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / "u" / name).write_bytes(content.encode())
        profile = SourceProfile.model_validate(
            {
                "id": "src",
                "platform": "P",
                "default_categories": ["SIEM"],
                "fetch": {"mode": "git", "repo": "https://example.com/r"},
                "unit": {"glob": "*"},
                "roles": roles,
                "rules": rules or {},
                "changelog": changelog,
            }
        )
        root = FetchedRoot(root_dir=tmp_path, commit_or_version="c")
        [unit] = discover(profile, FetchedSource(source_id="src", roots=[root]))
        return extract(profile, unit)

    return make


def test_jmespath_many_with_fields(extracted):
    text = "actions:\n  - id: a\n    about: first\n  - id: b\n    about: second\n"
    rule = {
        "role": "manifest",
        "jmespath": "actions",
        "many": True,
        "fields": {"raw_name": "id", "description": "about"},
    }
    rec = extracted({"m.yml": text}, {"manifest": ["m.yml"]}, {"use_cases": [rule]})
    assert [(u.raw_name, u.description) for u in rec.use_cases] == [("a", "first"), ("b", "second")]
    assert [(u.ev.path, u.ev.line_start, u.ev.line_end) for u in rec.use_cases] == [
        ("u/m.yml", 2, 3),
        ("u/m.yml", 4, 5),
    ]


def test_first_selector_that_finds_something_wins(extracted):
    rec = extracted(
        {"m.yml": "b: two\n"},
        {"manifest": ["m.yml"]},
        {"name": [{"role": "manifest", "jmespath": k} for k in ("a", "b")]},
    )
    assert rec.text("name") == "two" and rec.scalars["name"].via == "rule"


def test_regex(extracted):
    rule = {"role": "code", "regex": r"^register\(\"(?P<raw_name>[^\"]+)\",\n\s+(?P<name>\w+)\)"}
    text = 'x\nregister("get thing",\n    get_thing)\n'
    [use_case] = extracted({"a.py": text}, {"code": ["*.py"]}, {"use_cases": [rule]}).use_cases
    assert (use_case.raw_name, use_case.name) == ("get thing", "get thing")
    assert (use_case.ev.line_start, use_case.ev.line_end) == (2, 3)
    assert use_case.ev.quote.startswith("register(")


def test_conf_with_value_groups(extracted):
    rule = {
        "role": "mapping",
        "target_schema": "CIM",
        "conf": {
            "stanza": "s",
            "key": "^FIELDALIAS",
            "value": r"(?P<source_field>\S+) AS (?P<target_field>\S+)",
        },
    }
    text = "[s]\nFIELDALIAS-a = ip AS src cl AS dest\nEVAL-x = 1\n"
    rec = extracted({"p.conf": text}, {"mapping": ["p.conf"]}, {"field_mappings": [rule]})
    assert [(m.source_field, m.target_field) for m in rec.field_mappings] == [
        ("ip", "src"),
        ("cl", "dest"),
    ]
    assert {m.ev.line_start for m in rec.field_mappings} == {2}


def test_mappings_from_lists_and_templates(extracted):
    text = (
        "p:\n"
        "  - {from: [a, b], to: x}\n"
        "  - {from: '{{{json.c}}}', to: y}\n"
        "  - {from: '{{d}}/{{e}}', to: z}\n"
        "  - {from: a, to: x}\n"  # the same again
        "  - {from: f, to: f}\n"  # changed in place
        "  - {from: '{{#g}}{{ g }}{{/g}}|{{^h}}none{{/h}}', to: w}\n"  # sections only test fields
    )
    rule = {
        "role": "mapping",
        "jmespath": "p",
        "many": True,
        "name_from_path": 0,
        "fields": {"source_field": "from", "target_field": "to"},
    }
    rec = extracted({"s/m.yml": text}, {"mapping": ["*/m.yml"]}, {"field_mappings": [rule]})
    assert [(m.source_field, m.target_field, m.transform) for m in rec.field_mappings] == [
        ("a", "x", None),
        ("b", "x", None),
        ("json.c", "y", None),
        ("d", "z", "{{d}}/{{e}}"),
        ("e", "z", "{{d}}/{{e}}"),
        ("g", "w", "{{#g}}{{ g }}{{/g}}|{{^h}}none{{/h}}"),
    ]
    assert {m.use_case_raw_name for m in rec.field_mappings} == {"s"}


def test_mappings_from_kql(extracted):
    files = {
        "a.json": '{"flows": [{"q": "T\\n| extend Who = tostring(actor.id)"}, {"q": null}]}',
        "b.yml": "Query: |\n  T\n  | extend Ip=iff(x, ip_s, '')\n",
        "c.txt": "T\n| extend Who = actor.id,\n  When = at\n",
    }
    rules = [
        {"role": "json", "kql": True, "jmespath": "flows[].q", "target_schema": "ASIM"},
        {"role": "text", "kql": True, "jmespath": "Query"},
    ]
    roles = {"json": ["*.json"], "text": ["*.yml", "*.txt"]}
    found = extracted(files, roles, {"field_mappings": rules}).field_mappings
    assert [(m.source_field, m.target_field, m.transform, m.ev.line_start) for m in found] == [
        ("actor.id", "Who", None, 1),
        ("ip_s", "Ip", "iff(x, ip_s, '')", 3),
        ("at", "When", None, 3),
    ]
    assert "Who = tostring(actor.id)" in found[0].ev.quote


def test_table(extracted):
    rule = {"role": "docs", "table": {"heading": "Scopes", "columns": {"scope_or_role": 1}}}
    text = "# Other\n|a|b|\n|-|-|\n|1|no|\n\n# Scopes\n|a|b|\n|-|-|\n|1|read:x|\n"
    [p] = extracted({"a.md": text}, {"docs": ["a.md"]}, {"permissions": [rule]}).permissions
    assert (p.scope_or_role, p.ev.line_start) == ("read:x", 9)


def test_heuristics_fill_a_manifest_without_rules(extracted):
    rec = extracted({"m.json": '{\n"title": "Thing",\n"version": "1.10"\n}'}, {"manifest": ["*"]})
    assert rec.text("name") == "Thing" and rec.scalars["name"].via == "heuristic"
    assert (rec.text("version"), rec.scalars["version"].ev.line_start) == ("1.10", 3)
    assert rec.product_hints == ["Thing"]


CHANGELOGS = {
    "markdown_table": (
        {"C.md": "| V | D | N |\n|---|---|---|\n| 1.1.0 | 02-03-2025 | b |\n| 1.0 | bad | a |\n"},
        {"columns": {"version": 0, "date": 1, "notes": 2}, "date_format": "%d-%m-%Y"},
        [("1.1.0", "2025-03-02", "b", 3), ("1.0", None, "a", 4)],
    ),
    "markdown_headings": (
        {"C.md": "# Log\n## 1.1.0 / 2025-03-02\n\n* b\n\n## 1.0.0\n\n* a\n"},
        {},
        [("1.1.0", "2025-03-02", "* b", 2), ("1.0.0", None, "* a", 6)],
    ),
    "keep_a_changelog": (
        {"C.md": "# Log\n## [Unreleased]\n## [1.1.0] - 2025-03-02\n### Added\n- b\n"},
        {},
        [("1.1.0", "2025-03-02", "### Added\n- b", 3)],
    ),
    "yaml_list": (
        {
            "C.yml": '- version: "1.10"\n  changes:\n    - description: b\n'
            "- version: 1.1\n  changes:\n    - description: a\n"
        },
        {"version_key": "version", "notes_key": "changes"},
        [("1.10", None, "b", 1), ("1.1", None, "a", 4)],
    ),
    "release_notes_dir": (
        {"n/1.9.0.md": "a", "n/1.10.0.md": "b", "n/unreleased.md": "c"},
        {"filename_version": r"(?P<version>\d+\.\d+\.\d+)"},
        [("1.10.0", None, "b", 1), ("1.9.0", None, "a", 1)],
    ),
}


@pytest.mark.parametrize("fmt", CHANGELOGS)
def test_changelog_formats(extracted, fmt):
    files, spec, expected = CHANGELOGS[fmt]
    rec = extracted(files, {"changelog": ["C.*", "n/*.md"]}, changelog={"format": fmt, **spec})
    assert [(e.version, e.date, e.notes, e.ev.line_start) for e in rec.changelog] == expected
    assert rec.text("version") == expected[0][0]


def test_versions_sort_by_number():
    assert sorted(["1.10.0", "1.9.0", "1.2"], key=chronology.version_key)[-1] == "1.10.0"
