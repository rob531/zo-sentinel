"""Two-pole test: /servers/ranked-by-risk lists one row per SERVER, not per listing (r11-165).

/mcp get_assessment, /s/{id} and the sitemap resolve an alias listing to its canonical
server (app/identity.py). /servers/ranked-by-risk did not: on prod (2026-12-25) it ranked
87,638 alias listings under their own per-listing tier (9,600 of them a tier the canonical
server does not serve, e.g. f8173106... CRITICAL here while /mcp answered MEDIUM for it),
and `total` counted 690,678 listings for 603,040 servers.

Pole A (this branch): alias rows are excluded, `total` is per server (also under a
risk_tier filter), and a missing server_identity table fails open to the per-listing list.
Pole B (origin/main): the alias row "gl" (CRITICAL; its server "gh" serves LOW) is ranked
first and total == 3 -> FAIL.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_composite_risk_ranking_api as RR
from app.db import Base, get_session
from app import models as Mo


def _client(S):
    def _override():
        d = S()
        try:
            yield d
        finally:
            d.close()
    app = FastAPI()
    app.include_router(RR.router)
    app.dependency_overrides[get_session] = _override
    return TestClient(app)


def _seed(S, identity=True):
    with S() as s:
        for sid, name, tier, trust in [("gh", "x/foo", "LOW", 0.9), ("gl", "foo", "CRITICAL", 0.0),
                                       ("z", "zed", "CRITICAL", 0.1)]:
            s.add(Mo.McpServerRegistry(server_id=sid, registry_source="glama", name=name,
                                       url="https://" + sid, risk_tier=tier, trust_score=trust))
        if identity:
            for sid, canon in [("gh", "gh"), ("gl", "gh"), ("z", "z")]:
                s.add(Mo.ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                                        identity_class="merged" if canon == "gh" else "single",
                                        canonical_server_id=canon, rule="t"))
        s.commit()


@pytest.fixture()
def S(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    _seed(S)
    if hasattr(RR, "_ALIAS_COUNTS"):
        from app.identity import alias_tier_counts
        def _counts():
            with S() as s:
                return alias_tier_counts(s)
        monkeypatch.setattr(RR._ALIAS_COUNTS, "get", _counts)
    return S


def test_alias_listing_not_ranked_and_total_is_per_server(S):
    body = _client(S).get("/servers/ranked-by-risk?limit=10").json()
    ids = [r["server_id"] for r in body["servers"]]
    assert "gl" not in ids, "alias listing ranked under its own tier: %r" % ids
    assert ids == ["z", "gh"]
    assert body["total"] == 2


def test_tier_filter_total_excludes_aliases(S):
    body = _client(S).get("/servers/ranked-by-risk?risk_tier=CRITICAL").json()
    assert [r["server_id"] for r in body["servers"]] == ["z"]
    assert body["total"] == 1
    low = _client(S).get("/servers/ranked-by-risk?risk_tier=LOW").json()
    assert [r["server_id"] for r in low["servers"]] == ["gh"] and low["total"] == 1


def test_paging_walk_sees_each_server_once(S):
    seen = []
    for off in range(0, 4):
        seen += [r["server_id"] for r in _client(S).get(f"/servers/ranked-by-risk?limit=1&offset={off}").json()["servers"]]
    assert seen == ["z", "gh"]


def test_identity_off_switch_restores_per_listing(S, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    if hasattr(RR, "_ALIAS_COUNTS"):
        monkeypatch.setattr(RR._ALIAS_COUNTS, "get", lambda: {})
    body = _client(S).get("/servers/ranked-by-risk?limit=10").json()
    assert [r["server_id"] for r in body["servers"]] == ["gl", "z", "gh"] and body["total"] == 3


def test_missing_identity_table_fails_open(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with eng.begin() as c:
        c.exec_driver_sql("DROP TABLE server_identity")
    S = sessionmaker(bind=eng)
    _seed(S, identity=False)
    if hasattr(RR, "_ALIAS_COUNTS"):
        monkeypatch.setattr(RR._ALIAS_COUNTS, "get", lambda: {})
    r = _client(S).get("/servers/ranked-by-risk?limit=10")
    assert r.status_code == 200
    assert [x["server_id"] for x in r.json()["servers"]] == ["gl", "z", "gh"] and r.json()["total"] == 3


def test_row_filter_fail_open_keeps_total_per_listing(S, monkeypatch):
    """Rows and total fail open TOGETHER: a filter error must not pair per-listing rows
    with a per-server total."""
    import app.identity as I
    monkeypatch.setattr(I, "not_alias_sql", lambda col: "no_such_column = 1")
    body = _client(S).get("/servers/ranked-by-risk?limit=10").json()
    assert [r["server_id"] for r in body["servers"]] == ["gl", "z", "gh"] and body["total"] == 3


def test_statement_timeout_is_not_retried(S, monkeypatch):
    import app.identity as I
    from sqlalchemy.exc import OperationalError

    class _Orig(Exception):
        sqlstate = "57014"
    calls = []

    def boom(col):
        calls.append(col)
        raise OperationalError("SELECT", {}, _Orig())
    monkeypatch.setattr(I, "not_alias_sql", boom)
    with pytest.raises(OperationalError):
        _client(S).get("/servers/ranked-by-risk?limit=10")
    assert calls, "filter path not taken"
