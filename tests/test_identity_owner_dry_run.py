"""The owner-rule dry run: one count per rule, only changed listings, nothing written, no unmeasured zero."""
import importlib.util
import json
import pathlib
import sys
import types

import pytest
from sqlalchemy import create_engine, event, text

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools" / "canonical"), str(ROOT / "tools" / "evidence"), str(ROOT / "harvest")]
import identity_rules as R  # noqa: E402

REPO = "https://github.com/knownorg/ledger-mcp"
LISTINGS = [      # server_id, source, name, url, repository named in metadata, rating
    ("repo", "github", "knownorg/ledger-mcp", REPO, None, "LOW"),
    ("dir", "glama", "Ledger", REPO, None, None),
    ("near", "npm", "@knownorg-tools/ledger-mcp", "", REPO, "HIGH"),
    ("bare", "npm", "ledger-mcp", "", REPO, "CRITICAL"),
    ("same", "pypi", "ledger-mcp", "", REPO, "LOW"),
    ("own", "npm", "@knownorg/ledger-mcp", "", REPO, "MEDIUM"),
    ("far", "npm", "@someone/ledger-mcp", "", REPO, "HIGH"),
    ("pool", "npm", "x402-ledger-mcp", "", "https://github.com/pay/x402-ledger-mcp", "HIGH"),
    ("poolrepo", "github", "pay/x402-ledger-mcp", "https://github.com/pay/x402-ledger-mcp", None, "MEDIUM"),
    ("solo", "github", "acme/solo", "https://github.com/acme/solo", None, "CRITICAL"),
    ("mate", "glama", "solo", "https://github.com/acme/solo", None, None),
]


@pytest.fixture()
def tool(monkeypatch):
    if importlib.util.find_spec("psycopg2") is None:
        extras = types.ModuleType("psycopg2.extras")
        extras.execute_values = None
        monkeypatch.setitem(sys.modules, "psycopg2", types.ModuleType("psycopg2"))
        monkeypatch.setitem(sys.modules, "psycopg2.extras", extras)
    import identity_owner_dry_run as D
    return D


@pytest.fixture()
def url(tmp_path, monkeypatch):
    from app import models as Mo
    from app.db import Base
    u = f"sqlite:///{tmp_path}/r.db"
    eng = create_engine(u)
    Base.metadata.create_all(eng)
    old = {a.server_id: a for a in R.assign([
        R.parse_listing(i, s, link, n, {"repository": repo} if repo else {}, t, owner_rules=frozenset())
        for i, s, n, link, repo, t in LISTINGS])}
    with eng.begin() as c:
        c.execute(text("ALTER TABLE mcp_server_registry ADD COLUMN gh_repo_id BIGINT"))     # migration 0013
        for i, s, n, link, repo, t in LISTINGS:
            meta = {"harvested_at": "2026-10-01T00:00:00Z", **({"repository": repo} if repo else {})}
            c.execute(Mo.McpServerRegistry.__table__.insert().values(
                server_id=i, registry_source=s, name=n, url=link, risk_tier=t, metadata=json.dumps(meta)))
            a = old[i]
            c.execute(Mo.ServerIdentity.__table__.insert().values(
                server_id=i, base_key=a.base_key, identity_key=a.identity_key, identity_class=a.identity_class,
                canonical_server_id=a.canonical_server_id, rule="identity-v2.7"))
    monkeypatch.setenv("DATABASE_URL", u)
    return u


def go(D, tmp_path, rule, *extra):
    out = tmp_path / rule
    rc = D.main(["--rule", rule, "--out", str(out), "--links", str(tmp_path / "links.jsonl"), *extra])
    rows = {p.stem: {r["server_id"]: r for r in map(json.loads, p.read_text().splitlines())} for p in out.glob("*.jsonl")}
    return rc, rows, json.loads((out / "summary.json").read_text())["rules"]


def test_scope_rule_alone(tool, url, tmp_path):
    rc, rows, s = go(tool, tmp_path, "scope-equal")
    got = rows["scope-equal"]
    assert rc == 0 and set(got) == {"near"}
    assert (got["near"]["answer_before"], got["near"]["answer_after"]) == ("LOW", "HIGH")
    assert got["near"]["answer_rests_on"]["kind"] == "its own rating"
    assert s["scope-equal"]["listings"] == 1 and s["scope-equal"]["answer_rises"] == 1


def test_package_rule_alone(tool, url, tmp_path):
    rc, rows, s = go(tool, tmp_path, "package-proof")
    got = rows["package-proof"]
    assert rc == 0 and set(got) == {"bare", "same", "pool"}
    assert got["same"]["answer_before"] == got["same"]["answer_after"] == "LOW"      # listed for its group only
    assert got["same"]["changes"] == ["group", "main_listing"]
    assert got["pool"]["answer_before"] == got["pool"]["answer_after"] == "withheld"
    assert s["package-proof"]["answer_changes"] == 1 and s["package-proof"]["group_changes"] == 3


def test_a_proven_link_takes_a_listing_off_the_list(tool, url, tmp_path):
    (tmp_path / "links.jsonl").write_text(json.dumps({"server_id": "bare", "repo": "github.com/knownorg/ledger-mcp"}) + "\n")
    assert set(go(tool, tmp_path, "package-proof")[1]["package-proof"]) == {"same", "pool"}


def harvest(tmp_path, rid):
    p = tmp_path / "h.jsonl"
    p.write_text(json.dumps({"source": "github", "full_name": "acme/solo", "html_url": "https://github.com/acme/solo",
                             "description": "Another one", "gh_repo_id": rid, "fetched_at": "2026-12-01T00:00:00Z"}) + "\n")
    return str(p)


def test_repository_id_rule(tool, url, tmp_path, monkeypatch):
    rc, rows, s = go(tool, tmp_path, "repository-id")
    assert rc == 3 and s["repository-id"]["measured"] is False and "listings" not in s["repository-id"]
    import sprint_import
    monkeypatch.setattr(sprint_import, "sid_github", lambda full: "solo")
    with create_engine(url).begin() as c:
        c.execute(text("UPDATE mcp_server_registry SET gh_repo_id = 11 WHERE server_id = 'solo'"))
    rc, rows, s = go(tool, tmp_path, "repository-id", "--harvest", harvest(tmp_path, 11))
    assert rc == 0 and s["repository-id"]["listings"] == 0 and s["repository-id"]["repository_ids"]["compared"] == 1
    rc, rows, s = go(tool, tmp_path, "repository-id", "--harvest", harvest(tmp_path, 22))
    got = rows["repository-id"]
    assert rc == 0 and set(got) == {"solo", "mate"}
    assert {(r["answer_before"], r["answer_after"]) for r in got.values()} == {("CRITICAL", "unassessed")}
    assert got["solo"]["repository_id"] == {"stored_id": 11, "current_id": 22, "records": []}
    assert s["repository-id"]["high_or_critical_no_longer_shown"] == 2
    monkeypatch.setattr(sprint_import, "rating_records", lambda r: ["public_report"])
    rc, rows, s = go(tool, tmp_path, "repository-id", "--harvest", harvest(tmp_path, 22))
    assert s["repository-id"]["listings"] == 0
    assert s["repository-id"]["repository_ids"]["left_because_the_rating_rests_on_a_record"] == 1


def test_a_directory_rating_of_the_name_is_reported_as_still_shown(tool, url, tmp_path, monkeypatch):
    import sprint_import
    monkeypatch.setattr(sprint_import, "sid_github", lambda full: "solo")
    with create_engine(url).begin() as c:
        c.execute(text("UPDATE mcp_server_registry SET gh_repo_id = 11 WHERE server_id = 'solo'"))
        c.execute(text("UPDATE mcp_server_registry SET risk_tier = 'HIGH' WHERE server_id = 'mate'"))
    _, rows, s = go(tool, tmp_path, "repository-id", "--harvest", harvest(tmp_path, 22))
    assert rows["repository-id"]["solo"]["answer_after"] == "HIGH"
    assert s["repository-id"]["started_over_but_still_rated_by_another_listing"] == 1


def test_all_reports_each_rule_and_writes_nothing_to_the_database(tool, url, tmp_path):
    sent = []
    from sqlalchemy.engine import Engine

    def note(_conn, _cur, stmt, *_a):
        sent.append(stmt.split()[0].upper())
    event.listen(Engine, "before_cursor_execute", note)
    try:
        rc, rows, s = go(tool, tmp_path, "all", "--harvest", harvest(tmp_path, 11))
    finally:
        event.remove(Engine, "before_cursor_execute", note)
    # no listing here holds a stored repository id, so that rule compared nothing: not measured, never zero
    assert rc == 3 and set(s) == {"scope-equal", "package-proof", "repository-id", "all"}
    assert s["repository-id"]["measured"] is False and s["scope-equal"]["measured"] and s["package-proof"]["measured"]
    assert set(rows["all"]) == {"near", "bare", "same", "pool"}
    assert set(sent) == {"SELECT"}
