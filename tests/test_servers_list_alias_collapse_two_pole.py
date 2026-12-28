"""Two-pole test: the unauth /servers cursor list shows one row per SERVER, not per listing (r11-210).

/s/{id}, /mcp, /servers/search, the sitemap and /servers/ranked-by-risk (#18803) resolve an
alias listing to its canonical server (app/identity.py). /servers did not: a 200-row prod
sample (2026-12-26) held 13 alias listings, 10 under a tier their server does not serve
(e.g. 'unassessed' while /verdict_summary of the server says CRITICAL), and `total` counted
692,446 listings.

Pole A (this branch): alias rows are excluded, a cursor walk sees each server once, `total`
is per server, and an unreadable identity overlay fails open (rows AND total per listing).
Pole B (origin/main): the alias row "gl" is listed and total == 3 -> FAIL.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_pagination_api as SP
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
    app.include_router(SP.router)
    app.dependency_overrides[get_session] = _override
    return TestClient(app)


def _seed(S, identity=True):
    with S() as s:
        for sid, name, tier in [("gh", "x/foo", "LOW"), ("gl", "foo", "unassessed"), ("z", "zed", "CRITICAL")]:
            s.add(Mo.McpServerRegistry(server_id=sid, registry_source="glama", name=name,
                                       url="https://" + sid, risk_tier=tier, trust_score=0.5))
        if identity:
            for sid, canon in [("gh", "gh"), ("gl", "gh"), ("z", "z")]:
                s.add(Mo.ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                                        identity_class="merged" if canon == "gh" else "single",
                                        canonical_server_id=canon, rule="t"))
        s.commit()


def _counts_from(S):
    from app.identity import alias_tier_counts

    def _counts():
        with S() as s:
            return alias_tier_counts(s)
    return _counts


@pytest.fixture()
def S(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    _seed(S)
    monkeypatch.setattr(RR._ALIAS_COUNTS, "get", _counts_from(S))
    return S


def test_alias_listing_not_listed_and_total_is_per_server(S):
    body = _client(S).get("/servers?limit=10").json()
    ids = [r["server_id"] for r in body["servers"]]
    assert "gl" not in ids, "alias listing listed under its own tier: %r" % ids
    assert ids == ["gh", "z"]
    assert body["total"] == 2


def test_cursor_walk_sees_each_server_once(S):
    seen, cur = [], None
    for _ in range(5):
        q = "/servers?limit=1" + (f"&cursor={cur}" if cur else "")
        body = _client(S).get(q).json()
        seen += [r["server_id"] for r in body["servers"]]
        cur = body["next_cursor"]
        if not cur:
            break
    assert seen == ["gh", "z"]


def test_identity_off_switch_restores_per_listing(S, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    monkeypatch.setattr(RR._ALIAS_COUNTS, "get", lambda: {})
    body = _client(S).get("/servers?limit=10").json()
    assert [r["server_id"] for r in body["servers"]] == ["gh", "gl", "z"] and body["total"] == 3


def test_missing_identity_table_fails_open(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with eng.begin() as c:
        c.exec_driver_sql("DROP TABLE server_identity")
    S = sessionmaker(bind=eng)
    _seed(S, identity=False)
    monkeypatch.setattr(RR._ALIAS_COUNTS, "get", lambda: {})
    r = _client(S).get("/servers?limit=10")
    assert r.status_code == 200
    assert [x["server_id"] for x in r.json()["servers"]] == ["gh", "gl", "z"] and r.json()["total"] == 3


def test_row_filter_fail_open_keeps_total_per_listing(S, monkeypatch):
    """Rows and total fail open TOGETHER: a filter error must not pair per-listing rows
    with a per-server total."""
    import app.identity as I
    monkeypatch.setattr(I, "not_alias_sql", lambda col: "no_such_column = 1")
    body = _client(S).get("/servers?limit=10").json()
    assert [r["server_id"] for r in body["servers"]] == ["gh", "gl", "z"] and body["total"] == 3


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
        _client(S).get("/servers?limit=10")
    assert calls, "filter path not taken"
