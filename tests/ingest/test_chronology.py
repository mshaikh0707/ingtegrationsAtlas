"""When use cases first appeared: Git add dates and changelog matching (plan.md section 6.9)."""

import os
import subprocess

from atlas.ingest import chronology
from atlas.ingest.discover import Unit
from atlas.ingest.fetch.base import FetchedRoot
from atlas.ingest.records import ChangelogEntry, Ev, IntegrationRecord, UseCaseRec


def _git(repo, *args, date=None):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com"}
    env |= {"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    if date:
        env |= {"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    subprocess.run(["git", "-C", str(repo), *args], check=True, env=env, capture_output=True)


def test_first_added_gives_the_date_each_file_entered_the_repo(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    _git(work, "init", "-q")
    days = ["2021-03-04T10:00:00", "2022-05-06T10:00:00", "2023-07-08T10:00:00"]
    for n, day in enumerate(days):
        (work / "pkg").mkdir(exist_ok=True)
        (work / "pkg" / f"f{n}.yml").write_text(f"n: {n}\n")
        (work / "pkg" / "f0.yml").write_text(f"changed: {n}\n")  # changed later, added once
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", f"c{n}", date=day)
    bare = tmp_path / "repo.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(work), str(bare)], check=True)

    added = chronology.first_added(bare, "HEAD", ["pkg/"])
    assert added == {
        "pkg/f0.yml": "2021-03-04",
        "pkg/f1.yml": "2022-05-06",
        "pkg/f2.yml": "2023-07-08",
    }
    assert chronology.first_added(None, "HEAD") == {}


def _unit(tmp_path):
    root = FetchedRoot(root_dir=tmp_path, commit_or_version="c1")
    return Unit(source_id="s", unit_key="pkg", root=root, path="pkg", files={}, name_guess="pkg")


def _ev(path, line=1):
    return Ev(path=path, line_start=line, line_end=line, quote="q")


def test_a_use_case_is_dated_by_changelog_then_git_then_the_oldest_entry(tmp_path):
    changelog = [
        ChangelogEntry(
            version="2.0.0", date="2024-02-01", notes="Add alert ingestion", ev=_ev("pkg/c.md", 1)
        ),
        ChangelogEntry(
            version="1.10.0", date=None, notes="New alert stream", ev=_ev("pkg/notes/1.10.0.md", 1)
        ),
        ChangelogEntry(
            version="1.2.0", date="2021-01-01", notes="First release", ev=_ev("pkg/c.md", 9)
        ),
    ]
    rec = IntegrationRecord(source_id="s", unit_key="pkg", unit_path="pkg", commit_or_version="c1")
    rec.changelog = changelog
    rec.use_cases = [
        UseCaseRec(raw_name="alert", ev=_ev("pkg/a.yml"), via="rule"),  # named in 2.0.0 and 1.10.0
        UseCaseRec(raw_name="audit", ev=_ev("pkg/b.yml"), via="rule"),  # named nowhere; file in git
        UseCaseRec(raw_name="metrics", ev=_ev("pkg/m.yml"), via="rule"),  # neither
    ]
    added = {"pkg/b.yml": "2022-09-09", "pkg/notes/1.10.0.md": "2023-03-03"}
    chronology.date_use_cases(rec, _unit(tmp_path), added)

    alert, audit, metrics = rec.use_cases
    # The oldest entry naming it, by version; its own file's Git date stands in for no date.
    assert (alert.version_added, alert.date_added, alert.date_source) == (
        "1.10.0",
        "2023-03-03",
        "changelog",
    )
    assert alert.date_ev.path == "pkg/notes/1.10.0.md"
    assert (audit.version_added, audit.date_added, audit.date_source, audit.date_ev) == (
        None,
        "2022-09-09",
        "git",
        None,
    )
    assert (metrics.version_added, metrics.date_added, metrics.date_source) == (
        "1.2.0",
        "2021-01-01",
        "inferred",
    )


def test_short_names_and_parts_of_words_do_not_match_a_changelog():
    assert not chronology._mentions("Fix login errors", ["log"])
    assert not chronology._mentions("Add catalogue view", ["catalog"])
    assert chronology._mentions("Add the Audit Logs stream", ["audit_logs"])


def test_an_entry_date_comes_from_its_notes_or_its_own_file_only(tmp_path):
    rec = IntegrationRecord(source_id="s", unit_key="pkg", unit_path="pkg", commit_or_version="c1")
    rec.changelog = [
        # A shared changelog without dates: its file's Git date is not the entry's date.
        ChangelogEntry(version="1.1.0", date=None, notes="Add enrich ip", ev=_ev("pkg/c.md", 4)),
        ChangelogEntry(version="1.0.0", date=None, notes="First release", ev=_ev("pkg/c.md", 9)),
        ChangelogEntry(
            version="2.0.0",
            date=None,
            notes="Published by the team, February 24, 2021\n* Add block host",
            ev=_ev("pkg/notes/2.0.0.md", 1),
        ),
    ]
    rec.use_cases = [
        UseCaseRec(raw_name="enrich ip", ev=_ev("pkg/e.yml"), via="rule"),
        UseCaseRec(raw_name="block host", ev=_ev("pkg/h.yml"), via="rule"),
    ]
    added = {
        "pkg/c.md": "2019-01-01",
        "pkg/e.yml": "2020-05-05",
        "pkg/notes/2.0.0.md": "2022-02-02",
    }
    chronology.date_use_cases(rec, _unit(tmp_path), added)

    enrich, block = rec.use_cases
    assert (enrich.version_added, enrich.date_added, enrich.date_source) == (
        "1.1.0",
        "2020-05-05",
        "git",
    )
    assert (block.version_added, block.date_added, block.date_source) == (
        "2.0.0",
        "2021-02-24",
        "changelog",
    )
    assert chronology.written_date("Released 1 Feb 2021") is None


def test_a_longer_sibling_name_is_not_a_mention_of_the_shorter_one():
    notes = 'Added new action "get user groups"'
    assert chronology._mentions(notes, ["get user groups"])
    assert not chronology._mentions(notes, ["get user"], longer=["get user groups"])
    both = 'Added "get user groups" and "get user"'
    assert chronology._mentions(both, ["get user"], longer=["get user groups"])
