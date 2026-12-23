"""harvest/registry_sightings.py: appearances, changes and removals are kept, dated, and never rewritten."""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "harvest"))
import registry_sightings as S  # noqa: E402


def entry(name, repo_id="1", status="active"):
    return {"server": {"name": name, "version": "1", "repository": {"url": "https://github.com/a/b", "id": repo_id}},
            "_meta": {S.OFFICIAL: {"status": status}}}


def read(tmp, names, day, **kw):
    (tmp / "list").write_text("\n".join(json.dumps(entry(n, **kw.get(n, {}))) for n in names))
    before = (tmp / "log").read_bytes() if (tmp / "log").exists() else b""
    rc = S.main(["--from", str(tmp / "list"), "--log", str(tmp / "log"), "--at", f"2026-12-{day}T00:00:00+00:00"])
    after = (tmp / "log").read_bytes() if (tmp / "log").exists() else b""
    assert after.startswith(before)
    return rc, [(e["event"], e.get("name")) for e in map(json.loads, after[len(before):].strip().splitlines())]


def test_history(tmp_path):
    names = [f"x{i}/s" for i in range(20)]
    assert len(read(tmp_path, names, 10)[1]) == 21
    assert read(tmp_path, names, 11) == (0, [("read", None)])                       # nothing changed is recorded too
    assert read(tmp_path, names[1:], 12) == (0, [("not_listed", "x0/s"), ("read", None)])
    gone = [json.loads(x) for x in (tmp_path / "log").read_text().splitlines()][-2]
    assert gone["last_seen"].startswith("2026-12-11")
    # same name and address, another repository id: the name changed hands
    assert read(tmp_path, names, 13, **{"x1/s": {"repo_id": "2"}})[1][:2] == [("listed_again", "x0/s"), ("changed", "x1/s")]


def test_a_short_or_old_list_is_refused(tmp_path):
    names = [f"x{i}/s" for i in range(20)]
    read(tmp_path, names, 10)
    assert read(tmp_path, names[:10], 11) == (1, [])
    assert read(tmp_path, [], 11) == (1, [])
    assert read(tmp_path, names, 10) == (1, [])


def test_a_line_cut_short_is_recorded_again(tmp_path):
    names = [f"x{i}/s" for i in range(20)]
    read(tmp_path, names, 10)
    lines = (tmp_path / "log").read_text().splitlines(True)
    (tmp_path / "log").write_text("".join(lines[:19]) + lines[19][:30])
    assert read(tmp_path, names, 11) == (0, [("first_seen", json.loads(lines[19])["name"]), ("read", None)])
