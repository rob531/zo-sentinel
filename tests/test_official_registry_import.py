"""harvest/official_registry_import.py: only new servers, never a partial list."""
import pathlib
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "harvest"), str(ROOT / "tools" / "canonical")]
import official_registry_import as ori  # noqa: E402
from identity_rules import parse_listing  # noqa: E402

NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)


def entry(name, repo=None, npm=None, remote=None, status="active", latest=True, days=1, **server):
    s = {"name": name, "description": "d", "version": "1.0.0", **server}
    if repo:
        s["repository"] = {"url": repo, "source": "github"}
    if npm:
        s["packages"] = [{"registryType": "npm", "identifier": npm, "version": "1.0.0"}]
    if remote:
        s["remotes"] = [{"type": "streamable-http", "url": remote}]
    at = (NOW - timedelta(days=days)).isoformat().replace("+00:00", "Z")
    return {"server": s, "_meta": {ori.OFFICIAL: {"status": status, "isLatest": latest, "publishedAt": at}}}


def held(sid, source, url, name, meta=None):
    return parse_listing(sid, source, url, name, meta)


def new_names(entries, stored=()):
    new, counts = ori.choose_new([r for r in map(ori.to_row, entries) if r], list(stored))
    return sorted(r["name"] for r in new), counts


def test_id_matches_rows_written_by_the_first_reader():
    assert ori.server_id("io.github.pmady/gpu-mcp-server") == "42803840ff5fc15368f67b73b931d2b8"


def test_new_endpoint_package_and_repo_servers_are_added():
    got, _ = new_names([entry("a/hosted", remote="https://tools.acme.io/mcp"),
                        entry("b/pkg", npm="b-weather-mcp"),
                        entry("c/repo", repo="https://github.com/c/repo")])
    assert got == ["a/hosted", "b/pkg", "c/repo"]


def test_server_held_through_another_directory_is_skipped():
    got, counts = new_names([entry("io.github.x/foo", repo="https://github.com/x/foo")],
                            [held("g1", "github", "https://github.com/x/foo", "x/foo")])
    assert got == [] and counts["same_server_held"] == 1


def test_row_from_the_first_reader_is_not_added_again():
    e = entry("io.github.x/foo", repo="https://github.com/x/foo")
    sid = ori.server_id("io.github.x/foo")
    got, counts = new_names([e], [held(sid, "mcp_registry", "https://github.com/x/foo", "io.github.x/foo")])
    assert got == [] and counts["already_listed"] == 1


def test_several_servers_in_one_repo_are_kept_apart():
    repo = "https://github.com/x/tools"
    got, _ = new_names([entry("x/weather", repo=repo, npm="@x/weather-mcp"),
                        entry("x/stocks", repo=repo, npm="@x/stocks-mcp")],
                       [held("g1", "github", repo, "x/tools")])
    assert got == ["x/stocks", "x/weather"]


def test_one_endpoint_listed_twice_is_added_once():
    got, counts = new_names([entry("a/one", remote="https://tools.acme.io/mcp"),
                             entry("a/two", remote="https://tools.acme.io/mcp/")])
    assert len(got) == 1 and counts["same_server_twice_in_list"] == 1


def test_inactive_old_and_malformed_entries_are_ignored():
    assert ori.to_row(entry("a/x", status="deprecated")) is None
    assert ori.to_row(entry("a/x", latest=False)) is None
    assert ori.to_row({"server": {}}) is None and ori.to_row("x") is None


def test_pick_is_newest_first_inside_the_window():
    rows = [ori.to_row(entry(f"a/{d}", days=d)) for d in (30, 2, 5)]
    batch, due = ori.pick(rows, 7, 1, NOW)
    assert [r["name"] for r in batch] == ["a/2"] and due == 2
    assert ori.pick(rows, None, 10, NOW)[1] == 3


def test_fetch_follows_cursors_and_retries():
    calls = []

    def get(url):
        calls.append(url)
        if len(calls) == 2:
            raise OSError("reset")
        return {"servers": [entry(f"a/{len(calls)}")],
                "metadata": {"nextCursor": "c1"} if len(calls) == 1 else {}}
    assert len(ori.fetch_all(get, sleep=lambda s: None)) == 2


@pytest.mark.parametrize("second", ["error", "repeat", "noshape"])
def test_a_partial_list_is_an_error(second):
    n = [0]

    def get(url):
        n[0] += 1
        if n[0] == 1 or second == "repeat":
            return {"servers": [entry("a/1")], "metadata": {"nextCursor": "c1"}}
        if second == "error":
            raise OSError("down")
        return {"detail": "oops"}
    with pytest.raises(ori.ShortList):
        ori.fetch_all(get, sleep=lambda s: None)


def test_short_list_exits_red_and_says_why(tmp_path, capsys):
    p = tmp_path / "l.jsonl"
    p.write_text("{}\n")
    assert ori.main(["--from", str(p), "--status-out", str(tmp_path / "s.jsonl")]) == 1
    assert "ShortList" in (tmp_path / "s.jsonl").read_text()


def kept(entries, remotes=(), links=None):
    rows = [r for r in map(ori.to_row, entries) if r]
    new, _ = ori.choose_new(rows, [])
    got, why = ori.hold_back(new, remotes, rows, {ori.server_id(n): {"status": s} for n, s in (links or {}).items()})
    return sorted(r["name"] for r in got), {k: v for k, v in why.items() if v}


def test_entries_that_name_no_repository_are_held_back():
    got, why = kept([entry("com.acme/hosted", remote="https://tools.acme.io/mcp"), entry("b/pkg", npm="b-weather-mcp"),
                     entry("io.github.acme/bare"), entry("c/repo", repo="https://github.com/c/repo")])
    assert got == ["c/repo"] and why == {"no_repository": 3}


def test_repo_entry_whose_endpoint_is_already_held_is_held_back():
    r = entry("io.github.acme/b", repo="https://github.com/acme/b", remote="https://tools.acme.io/mcp/")
    assert kept([r])[0] == ["io.github.acme/b"]
    assert kept([r], ["https://TOOLS.acme.io/mcp"]) == ([], {"endpoint_held": 1})
    assert kept([r], ["https://tools.acme.io/mcp?tools=a"])[0] == ["io.github.acme/b"]


def test_template_endpoints_and_forks_are_not_held_back():
    t = entry("io.github.acme/t", repo="https://github.com/acme/t", remote="https://{host}/mcp")
    assert kept([t], ["https://{host}/mcp"])[0] == ["io.github.acme/t"]
    # A foreign-scope package names its repository; the identity rules already keep it apart.
    fork = entry("io.github.me/f", repo="https://github.com/orig/f", npm="@me/f-mcp")
    assert kept([fork])[0] == ["io.github.me/f"]


def test_checked_entries_are_added_only_when_no_repository_was_found():
    es = [entry("com.acme/a", remote="https://a.acme.io/mcp"), entry("com.acme/b", remote="https://b.acme.io/mcp"),
          entry("com.acme/c", remote="https://c.acme.io/mcp")]
    assert kept(es, links={"com.acme/a": "none", "com.acme/b": "linked"}) \
        == (["com.acme/a"], {"no_repository": 1, "repo_linked": 1})
    # Checked or not, an endpoint that a listed repository entry also names is that server.
    twin = entry("io.github.acme/a", repo="https://github.com/acme/a", remote="https://a.acme.io/mcp")
    assert kept([es[0], twin], links={"com.acme/a": "none"}) == (["io.github.acme/a"], {"endpoint_held": 1})
