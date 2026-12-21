from pathlib import Path

from atlas.ingest.readers import read
from atlas.ingest.trim import build_excerpts, spans

FIXTURES = Path(__file__).parents[1] / "fixtures"
HELPER = "src/helper.py"


def helper():
    return read(FIXTURES / "splunk_soar" / "crowdstrikeoauth" / HELPER)


def lines_of(excerpts):
    return {int(line.split("|", 1)[0]) for e in excerpts for line in e.text.splitlines()}


def test_code_excerpts_keep_retry_and_paging_lines():
    rr = helper()
    excerpts, dropped = build_excerpts({"code": [HELPER]}, {HELPER: rr}, ["code"], 100_000)
    shown = lines_of(excerpts)
    assert {399, 515, 1003} <= shown  # retry once, the paging offset, the polling sleep
    assert len(shown) < len(rr.lines)  # not the whole file
    assert not dropped
    first = excerpts[0].text.splitlines()[0]
    number, text = first.split("| ", 1)
    assert rr.lines[int(number) - 1].startswith(text[:40])


def test_unrelated_code_is_left_out(tmp_path):
    rr = read_text(
        tmp_path,
        [
            "def unrelated():",
            *["    x = 1"] * 60,
            "    requests.get('https://api.example.com/v1/logs')",
        ],
    )
    assert spans("code", rr) == [(42, 62)]


def test_the_budget_is_kept_and_what_did_not_fit_is_named():
    rr = helper()
    excerpts, dropped = build_excerpts({"code": [HELPER]}, {HELPER: rr}, ["code"], 3000)
    assert sum(len(e.text) for e in excerpts) <= 3000
    assert dropped and all(d.startswith(f"{HELPER}:") for d in dropped)


def test_roles_follow_the_order_and_files_are_read_once(tmp_path):
    rr = read_text(tmp_path, ["a: 1", "url: https://x.example/api"])
    files = {"docs": ["m.yml"], "connector": ["m.yml"]}
    excerpts, _ = build_excerpts(files, {"m.yml": rr}, ["docs", "connector"], 10_000)
    assert [(e.path, e.line_start, e.line_end) for e in excerpts] == [("m.yml", 1, 2)]


def read_text(tmp_path, lines):
    path = tmp_path / "case.py"
    path.write_text("\n".join(lines), encoding="utf-8")
    return read(path)
