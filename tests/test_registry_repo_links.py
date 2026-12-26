"""harvest/registry_repo_links.py: a link needs proof from the repository, never a name alone."""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "harvest"), str(ROOT / "tests")]
import registry_repo_links as rl  # noqa: E402
from test_official_registry_import import entry  # noqa: E402

KEY = "github.com/jo/kwern-mcp"
ROW = rl.to_row(entry("app.kwern/kwern", remote="https://api.kwern.app/mcp"))


def repo(**files):
    return {"homepage": "", **files}


def test_candidates_come_from_name_owner_and_namespace():
    reg = rl.Register([KEY, "github.com/kwern/docs", "github.com/other/thing", "url:x", "github.com/ann/tool//sub"])
    assert reg.candidates(ROW) == {KEY, "github.com/kwern/docs"}
    assert reg.candidates(rl.to_row(entry("io.github.Ann/tool-mcp", remote="https://t.fly.dev/mcp"))) == {"github.com/ann/tool"}


def test_generic_names_and_shared_hosts_choose_nothing():
    reg = rl.Register(["github.com/a/weather", "github.com/vercel/ai", "github.com/b/search-mcp"])
    assert reg.candidates(rl.to_row(entry("x.y/weather", remote="https://search.vercel.app/mcp"))) == set()


def test_a_shared_name_is_not_proof():
    assert rl.evidence(ROW, KEY, repo(readme="# Kwern, a typography tool")) is None
    assert rl.evidence(ROW, KEY, {}) is None


def test_each_kind_of_proof():
    assert rl.evidence(ROW, KEY, repo(server='{"name": "app.kwern/Kwern"}')) == "server.json"
    assert rl.evidence(ROW, "github.com/jo/x", repo(readme="add https://api.kwern.app/mcp to Claude")) == "endpoint"
    assert rl.evidence(ROW, KEY, repo(readme="docs at https://api.kwern.app/docs")) == "site and name"
    assert rl.evidence(ROW, "github.com/jo/x", repo(readme="docs at https://api.kwern.app/docs")) is None
    pkg = rl.to_row(entry("b/x", npm="b-weather-mcp"))
    assert rl.evidence(pkg, "github.com/b/x", repo(package='{"name": "b-weather-mcp"}')) == "package file"


def test_a_longer_endpoint_and_a_list_are_not_proof():
    assert rl.evidence(ROW, "github.com/jo/x", repo(readme="https://api.kwern.app/mcp/other")) is None
    many = " ".join(f"https://h{i}.acme.io/mcp" for i in range(20)) + " https://api.kwern.app/mcp"
    assert rl.evidence(ROW, "github.com/jo/x", repo(readme=many)) is None


def test_check_reports_none_only_when_every_candidate_was_read():
    reg = rl.Register([KEY])
    said = {"declared": lambda p: ""}
    assert list(rl.check([ROW], reg, read=lambda ks: ({}, 5000), **said)) == []
    got = list(rl.check([ROW], reg, read=lambda ks: ({k: {} for k in ks}, 5000), **said))
    assert [g["status"] for g in got] == ["none"]
    got = list(rl.check([ROW], reg, read=lambda ks: ({k: repo(server='{"name": "app.kwern/kwern"}') for k in ks}, 1), **said))
    assert got[0]["repos"] == {KEY: "server.json"}


def test_declared_repository_links_and_an_unreadable_package_index_leaves_it_unchecked():
    pkg, reg = rl.to_row(entry("b/x", npm="b-odd-name")), rl.Register(["github.com/b/y"])
    read = lambda ks: ({k: {} for k in ks}, 5000)  # noqa: E731
    assert list(rl.check([pkg], reg, read, lambda p: "github.com/b/y"))[0]["repos"] == {"github.com/b/y": "declared"}
    assert list(rl.check([pkg], reg, read, lambda p: "github.com/b/unknown"))[0]["status"] == "none"
    assert list(rl.check([pkg], reg, read, lambda p: None)) == []


def test_read_repos_tells_a_missing_repository_from_a_failed_read():
    def ask(q):
        assert "jo" in q
        return {"data": {"x0": {"homepageUrl": None, "readme": {"text": "hi"}}, "x1": None, "x2": None,
                         "rateLimit": {"remaining": 7}},
                "errors": [{"type": "NOT_FOUND", "path": ["x1"]}, {"type": "TIMEOUT", "path": ["x2"]}]}
    out, left = rl.read_repos(["github.com/jo/a", "github.com/jo/b", "github.com/jo/c"], ask)
    assert out["github.com/jo/a"]["readme"] == "hi" and out["github.com/jo/b"] == {} and "github.com/jo/c" not in out
    assert left == 7
    assert rl.read_repos(["github.com/jo/a"], lambda q: {}, sleep=lambda s: None) == ({}, None)


def test_links_file_survives_a_cut_line(tmp_path):
    p = tmp_path / "l.jsonl"
    p.write_text(json.dumps({"server_id": "1", "status": "none"}) + "\n" + json.dumps({"server_id": "1", "status": "linked"})
                 + '\n{"server_id": "2", "sta')
    assert rl.load_links(str(p)) == {"1": {"server_id": "1", "status": "linked"}} and rl.load_links(None) == {}
