"""harvest/registry_refresh.py: official MCP Registry entries become harvest rows the importer loads."""
import ast
import hashlib
import importlib.util
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("registry_refresh", ROOT / "harvest" / "registry_refresh.py")
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

OFFICIAL = "io.modelcontextprotocol.registry/official"


def entry(name="io.github.demo/thing", **kw):
    server = {"name": name, "description": "Does a thing.", "version": "1.0.0",
              "repository": {"url": "https://github.com/demo/thing", "source": "github"},
              "remotes": [{"type": "streamable-http", "url": "https://thing.example/mcp"}],
              "packages": [{"registryType": "npm", "identifier": "@demo/thing", "version": "1.0.0"}]}
    server.update(kw.pop("server", {}))
    meta = {"status": "active", "isLatest": True, "publishedAt": "2026-12-20T00:00:00Z",
            "updatedAt": "2026-12-20T00:00:00Z"}
    meta.update(kw)
    return {"server": server, "_meta": {OFFICIAL: meta}}


def test_id_is_the_existing_registry_lanes_id():
    # A row prod already holds: name io.github.sophymarine/openregistry.
    assert R.server_id("io.github.sophymarine/openregistry") == "000048fb0875daf2b4a5c6a0b42cccbc"
    from discovery_mcp_registry_paginator import compute_server_id
    assert R.server_id("a.b/c") == compute_server_id("a.b/c")


def test_row_matches_the_existing_lanes_shape():
    from discovery_mcp_registry_paginator import normalize_entry
    e = entry()
    row, old = R.row_from_entry(e, "t"), normalize_entry(e)
    assert (row["name"], row["url"], row["description"]) == (old["name"], old["url"], old["description"])
    assert row["meta"] == json.loads(old["metadata"])
    assert row["source"] == "mcp_registry"


def test_url_precedence_and_rejects():
    assert R.row_from_entry(entry(server={"repository": None}), "t")["url"] == "https://thing.example/mcp"
    bare = R.row_from_entry(entry(server={"repository": None, "remotes": []}), "t")
    assert bare["url"].startswith("https://registry.modelcontextprotocol.io/v0/servers?search=")
    assert R.row_from_entry(entry(isLatest=False), "t") is None
    assert R.row_from_entry(entry(status="deleted"), "t") is None
    assert R.row_from_entry(entry(name=""), "t") is None
    assert R.row_from_entry(entry(name="x" * 513), "t") is None
    assert R.row_from_entry(entry(server={"repository": {"url": "javascript:alert(1)"}}), "t") is None
    assert R.row_from_entry("nope", "t") is None
    assert len(R.row_from_entry(entry(server={"description": "d" * 5000}), "t")["description"]) == 1000


def test_harvest_follows_cursors_dedupes_and_fails_loud():
    pages = {None: {"servers": [entry("a/one"), entry("a/one"), entry("a/old", isLatest=False)],
                    "metadata": {"nextCursor": "c2"}},
             "c2": {"servers": [entry("a/two")], "metadata": {}}}
    rows, stats = R.harvest("2026-12-16T00:00:00Z", fetch=lambda since, cur: pages[cur])
    assert [r["name"] for r in rows] == ["a/one", "a/two"]
    assert stats == {"pages": 2, "entries": 4, "skipped": 2}

    def broken(since, cur):
        raise RuntimeError("registry page failed")
    with pytest.raises(RuntimeError):
        R.harvest("2026-12-16T00:00:00Z", fetch=broken)

    def endless(since, cur):
        return {"servers": [], "metadata": {"nextCursor": "again"}}
    old, R.MAX_PAGES = R.MAX_PAGES, 3
    try:
        with pytest.raises(RuntimeError):
            R.harvest("2026-12-16T00:00:00Z", fetch=endless)
    finally:
        R.MAX_PAGES = old


def test_main_writes_the_file_the_importer_globs(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "harvest", lambda since: ([R.row_from_entry(entry(), "t")], {"pages": 1, "entries": 1, "skipped": 0}))
    out = tmp_path / "refresh_x_registry.jsonl"
    assert R.main(["--since", "2026-12-16", "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["name"] == "io.github.demo/thing"
    assert not list(tmp_path.glob("*.tmp"))
    dry = tmp_path / "dry.jsonl"
    assert R.main(["--days", "3", "--out", str(dry), "--dry-run"]) == 0 and not dry.exists()
    with pytest.raises(ValueError):
        R.main(["--since", "not-a-date", "--dry-run"])


def _importer_rows(tmp_path, lines):
    """Run sprint_import.rows_from_file without importing the module (it needs psycopg2 and the
    tower's paths): lift the id helpers and that one function out of the source."""
    src = (ROOT / "harvest" / "sprint_import.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef)
            and (n.name.startswith("sid_") or n.name == "rows_from_file")]
    ns = {"hashlib": hashlib, "json": json, "datetime": __import__("datetime")}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "sprint_import_part", "exec"), ns)
    f = tmp_path / "in.jsonl"
    f.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    return ns["rows_from_file"](str(f))


def test_importer_loads_registry_rows_and_mints_the_id_itself(tmp_path):
    good = R.row_from_entry(entry(), "2026-12-23T00:00:00+00:00")
    forged = dict(good, name="b/forged", server_id="0" * 32)
    rows, bad = _importer_rows(tmp_path, [good, forged, dict(good, url="ftp://x"), dict(good, name=None),
                                          dict(good, name="c/meta", meta="not a dict")])
    assert bad == 2 and len(rows) == 3
    sid, name, source, url, desc, _now, meta, ghid = rows[0]
    assert sid == R.server_id("io.github.demo/thing") and source == "mcp_registry" and ghid is None
    assert url == "https://github.com/demo/thing" and desc == "Does a thing."
    assert meta["harvest_lane"] == "registry_refresh" and meta["remotes"] == ["https://thing.example/mcp"]
    assert rows[1][0] == R.server_id("b/forged")                     # never the id in the file
    assert rows[2][6]["harvest_lane"] == "registry_refresh"
