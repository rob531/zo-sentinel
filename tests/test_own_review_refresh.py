"""tools/evidence/own_review_refresh.py: readings of a pinned row against the repository's head."""
import importlib.util
import json
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "own_review_refresh", Path(__file__).resolve().parents[1] / "tools" / "evidence" / "own_review_refresh.py")
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)

PIN = "a" * 40
MARK = "curl -k https://example.invalid/x"
KEY = "demo/tool"


def row(**kw):
    r = {"decision_id": "d-1", "server_id": "abc123", "date": "2026-12-24", "finding": "its install step ...",
         "url": f"https://github.com/Demo/Tool/blob/{PIN}/package.json#L9", "pinned": PIN, "marker": MARK}
    r.update(kw)
    return r


def files(then, now):
    seen = []

    def get(owner, repo, ref, path):
        seen.append((owner, repo, ref, path))
        v = then if ref == PIN else now
        if isinstance(v, Exception):
            raise v
        return v
    get.seen = seen
    return get


OLD = b'{"scripts": {"install": "' + MARK.encode() + b'"}}'


@pytest.mark.parametrize("then,now,state", [
    (OLD, OLD, "unchanged"),
    (OLD, OLD + b"\n// edited", "marker_present"),
    (OLD, b'{"scripts": {}}', "marker_gone"),
    (OLD, R.GONE, "file_gone"),
    (R.GONE, R.GONE, "repository_gone"),
    (R.GONE, OLD, "marker_present"),               # history rewritten, the fact is still at head
    (R.GONE, b"{}", "marker_gone"),
    (OLD, R.NotRead("HTTP 503"), "not_read"),
    (R.NotRead("TimeoutError"), OLD, "not_read"),
    (b"{}", b"{}", "bad_row"),                     # the marker was never in the pinned file
])
def test_states(then, now, state):
    get = files(then, now)
    out = R.read_row(KEY, row(), get)
    assert out["state"] == state and out["repo"] == KEY and out["decision_id"] == "d-1"
    if state not in ("bad_row", "not_read") or get.seen:
        assert get.seen[0] == ("Demo", "Tool", PIN, "package.json")


@pytest.mark.parametrize("bad", [
    {"pinned": "HEAD"}, {"pinned": "A" * 40}, {"pinned": PIN + "\n"},
    {"url": "https://github.com/Demo/Tool/blob/HEAD/package.json"},
    {"url": f"https://github.com/other/tool/blob/{PIN}/package.json"},
    {"url": f"https://github.com.evil.example/Demo/Tool/blob/{PIN}/package.json"},
    {"url": f"http://github.com/Demo/Tool/blob/{PIN}/package.json"},
    {"url": f"https://user@github.com/Demo/Tool/blob/{PIN}/package.json"},
    {"url": f"https://github.com/Demo/Tool/blob/{PIN}/../../other/repo/main/x"},
    {"url": f"https://github.com/Demo/Tool/blob/{PIN}/a%2F..%2Fb"},
    {"url": f"https://github.com/Demo/Tool/tree/{PIN}/package.json"},
    {"marker": ""}, {"marker": "abc"}, {"marker": "two\nlines"}, {"marker": " padded "}, {"marker": 7},
])
def test_a_row_that_does_not_hold_together_is_never_fetched(bad):
    def never(*a):
        raise AssertionError("nothing may be fetched for a bad row")
    assert R.read_row(KEY, row(**bad), never)["state"] == "bad_row"
    assert R.read_row(KEY, "not a row", never)["state"] == "bad_row"
    r = row()
    del r["marker"]
    assert R.read_row(KEY, r, never)["state"] == "bad_row"


def test_only_a_changed_fact_is_flagged_and_an_unread_row_never_is():
    table = {"demo/tool": row(), "demo/gone": row(url=f"https://github.com/demo/gone/blob/{PIN}/a.py"),
             "demo/down": row(url=f"https://github.com/demo/down/blob/{PIN}/a.py"),
             "demo/same": row(url=f"https://github.com/demo/same/blob/{PIN}/a.py")}

    def get(owner, repo, ref, path):
        if repo == "down":
            raise R.NotRead("HTTP 502")
        if repo == "gone":
            return R.GONE
        if repo == "same":
            return OLD
        return OLD if ref == PIN else b"clean"
    rep = R.refresh(table, get, now="2026-12-24T00:00:00Z")
    assert [r["repo"] for r in rep["rows"]] == sorted(table)
    assert {r["repo"]: r["state"] for r in rep["flagged"]} == {"demo/tool": "marker_gone",
                                                              "demo/gone": "repository_gone"}
    assert R.exit_code(rep) == 2                     # something was not read: the run is not a clean bill
    del table["demo/down"]
    assert R.exit_code(R.refresh(table, get)) == 1
    assert R.exit_code(R.refresh({"demo/same": table["demo/same"]}, get)) == 0
    assert R.exit_code(R.refresh({}, get)) == 0 and R.refresh({}, get)["flagged"] == []


def test_flag_file_and_printout(tmp_path, capsys, monkeypatch):
    table = tmp_path / "t.json"
    table.write_text(json.dumps({KEY: row()}), encoding="utf-8")
    monkeypatch.setattr(R, "fetch", files(OLD, b"clean"))
    out = tmp_path / "flags.json"
    assert R.main(["--table", str(table), "--out", str(out)]) == 1
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["schema"] == R.SCHEMA and [r["decision_id"] for r in rep["flagged"]] == ["d-1"]
    assert "changes no rating" in rep["note"] and "marker_gone" in capsys.readouterr().out


def test_fetch_builds_only_the_raw_host_address(monkeypatch):
    asked = []

    class Opener:
        def open(self, req, timeout):
            asked.append(req.full_url)
            raise R.urllib.error.HTTPError(req.full_url, 404, "nf", {}, None)
    monkeypatch.setattr(R.urllib.request, "build_opener", lambda *a: Opener())
    assert R.fetch("Demo", "Tool", PIN, "dir/a file.py") is R.GONE
    from urllib.parse import urlsplit
    u = urlsplit(asked[0])
    assert u.hostname == R.RAW_HOST and u.path == f"/Demo/Tool/{PIN}/dir/a%20file.py"
