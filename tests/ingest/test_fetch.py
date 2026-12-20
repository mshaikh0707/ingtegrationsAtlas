import io
import subprocess
import tarfile

import httpx
import pytest
from atlas.config.models import SourceProfile
from atlas.ingest.fetch import FetchError, fetch, git_org, http_docs
from atlas.ingest.fetch.git import _selected, is_safe


def run(folder, *args):
    subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)


def make_repo(path, files):
    path.mkdir(parents=True)
    run(path, "init", "-q", "-b", "main")
    for key, value in {
        "user.name": "t",
        "user.email": "t@example.com",
        "core.autocrlf": "false",
        "uploadpack.allowFilter": "true",
        "uploadpack.allowAnySHA1InWant": "true",
    }.items():
        run(path, "config", key, value)
    commit(path, files)
    return path


def commit(path, files):
    for name, content in files.items():
        target = path / name
        if content is None:
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content.encode())
    run(path, "add", "-A")
    run(path, "commit", "-q", "-m", "x")


def head(path):
    done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True)
    return done.stdout.strip()


def profile(**fetch_spec):
    return SourceProfile.model_validate(
        {
            "id": "src",
            "platform": "P",
            "default_categories": ["SIEM"],
            "fetch": fetch_spec,
            "unit": {"glob": "packages/*"} if fetch_spec["mode"] == "git" else {"glob": "."},
            "roles": {"manifest": ["manifest.yml", "new.yml"], "docs": ["*.md"]},
        }
    )


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_text() for p in root.rglob("*") if p.is_file()}


def test_git_fetches_only_files_with_a_role_and_follows_updates(tmp_path):
    files = {
        "packages/a/manifest.yml": "a: 1\n",
        "packages/a/logo.svg": "<svg/>",
        "packages/b/manifest.yml": "b: 1\n",
        "other/manifest.yml": "c: 1\n",
    }
    repo = make_repo(tmp_path / "repo", files)
    p = profile(mode="git", repo=repo.as_uri(), ref="main", sparse_paths=["/packages/"])

    first = fetch(p, tmp_path / "data").roots[0]
    assert first.commit_or_version == head(repo)
    assert tree(first.root_dir) == {
        "packages/a/manifest.yml": "a: 1\n",
        "packages/b/manifest.yml": "b: 1\n",
    }

    commit(
        repo,
        {
            "packages/a/manifest.yml": "a: 2\n",
            "packages/b/manifest.yml": None,
            "packages/b/new.yml": "n: 1\n",
        },
    )
    second = fetch(p, tmp_path / "data").roots[0]
    assert second.commit_or_version == head(repo) != first.commit_or_version
    assert tree(second.root_dir) == {
        "packages/a/manifest.yml": "a: 2\n",
        "packages/b/new.yml": "n: 1\n",
    }


def test_sparse_patterns():
    assert _selected("a/b.txt", [])
    assert _selected("a/b.txt", ["/a/"]) and not _selected("c/b.txt", ["/a/"])
    assert not _selected("a/x/b.txt", ["/a/", "!/a/x/"])


@pytest.mark.parametrize("path", ["a/../b", "/a", "a/b:c.yml", "a/con.txt", "a/b.", "a\\b"])
def test_unsafe_names_are_skipped(path):
    assert not is_safe(path)


def test_git_org_lists_pages_skips_archived_and_reports_failures(tmp_path, monkeypatch):
    good = make_repo(tmp_path / "good", {"manifest.yml": "a: 1\n"})
    repos = [
        {"name": "good", "clone_url": good.as_uri(), "archived": False},
        {"name": "old", "clone_url": "file:///old", "archived": True},
        {"name": "broken", "clone_url": (tmp_path / "broken").as_uri(), "archived": False},
    ]
    seen = []

    def api(request):
        seen.append(str(request.url))
        page = int(request.url.params["page"])
        return httpx.Response(200, json=repos[(page - 1) * 2 : page * 2])

    client = httpx.Client
    monkeypatch.setattr(git_org, "PAGE_SIZE", 2)
    monkeypatch.setattr(
        git_org.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(api))
    )
    p = profile(mode="git_org", org="o", api_base="https://api.example.com")
    out = fetch(p, tmp_path / "data")
    assert [r.prefix for r in out.roots] == ["good/"]
    assert list(out.failures) == ["broken"]
    assert len(seen) == 2


def add_member(tar, name, content=b"x"):
    info = tarfile.TarInfo(name)
    info.size = len(content)
    tar.addfile(info, io.BytesIO(content))


def test_archive_unpacks_and_rejects_path_traversal(tmp_path):
    inbox = tmp_path / "data" / "in"
    inbox.mkdir(parents=True)
    with tarfile.open(inbox / "good_120.tgz", "w:gz") as tar:
        add_member(tar, "TA-x/default/app.conf", b"[launcher]\nversion = 1.10\n")
    with tarfile.open(inbox / "evil.tgz", "w:gz") as tar:
        add_member(tar, "../../escaped.txt")
    out = fetch(profile(mode="archive_dir", path="in"), tmp_path / "data")
    assert [(r.prefix, r.commit_or_version) for r in out.roots] == [("good_120/", "1.10")]
    assert list(out.failures) == ["evil"]
    assert not list(tmp_path.rglob("escaped.txt"))


def test_archive_with_no_packages_is_empty_not_an_error(tmp_path):
    assert fetch(profile(mode="archive_dir", path="none"), tmp_path / "data").roots == []


def test_http_docs_writes_a_dated_snapshot(tmp_path, monkeypatch):
    page = "<html><body><article><h1>Plans</h1><p>" + "Audit logs need Enterprise. " * 20
    ok, bad = "https://example.com/pricing", "https://example.com/gone"

    def site(request):
        found = str(request.url) == ok
        return httpx.Response(200 if found else 404, text=page + "</p></article></body></html>")

    client = httpx.Client
    monkeypatch.setattr(
        http_docs.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(site))
    )
    urls = [{"url": ok, "product": "X", "kind": "licence"}, {"url": bad}]
    out = fetch(profile(mode="http_docs", urls=urls), tmp_path / "data")
    [text] = tree(out.roots[0].root_dir).values()
    lines = text.splitlines()
    assert lines[0] == f"URL: {ok}" and lines[1].startswith("FETCHED: 20")
    assert lines[2:5] == ["PRODUCT: X", "KIND: licence", "---"]
    assert "Audit logs need Enterprise." in text
    assert list(out.failures) == [bad]


def test_failed_clone_is_reported(tmp_path):
    p = profile(mode="git", repo=(tmp_path / "nothing").as_uri())
    with pytest.raises(FetchError, match="git clone"):
        fetch(p, tmp_path / "data")
