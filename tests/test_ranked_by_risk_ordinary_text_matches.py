"""GET /servers/ranked-by-risk leaves out only held-back servers, not every text match."""
import os

os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_composite_risk_ranking_api as RR
from app.db import get_session
from app.identity import alias_tier_counts
from app.models import Base, McpServerRegistry, ServerIdentity
from served_tier import held_back

PATH = "/servers/ranked-by-risk"
ROWS = [  # server_id, description, tier, canonical; listed in rank order
    ("a_shop", "e-commerce catalog tools", "CRITICAL", "a_shop"),
    ("b_soap2rest", "soap bridge", "CRITICAL", "b_soap2rest"),
    ("c_plain", "file tools", "CRITICAL", "c_plain"),
    ("d_stripe", "Stripe payments MCP", "HIGH", "d_stripe"),
    ("e_cjk", "支持x402支付", "HIGH", "e_cjk"),
    ("f_low", "file tools", "LOW", "f_low"),
    ("m_shop_mirror", "e-commerce mirror", "CRITICAL", "a_shop"),
    ("p_pool", "pay-per-call x402 tools", "CRITICAL", "p_pool"),
    ("q_pool_mirror", "agent payments", "CRITICAL", "p_pool"),
    ("r_pool", "ucp checkout", "LOW", "r_pool"),
]
LISTED = [r[0] for r in ROWS[:6]]
POOL = {"p_pool", "q_pool_mirror", "r_pool"}


@pytest.fixture()
def client(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    with S() as s:
        for sid, desc, tier, canon in ROWS:
            url = f"https://{sid}.example.com/mcp"
            assert held_back(sid, desc, url) == (sid in POOL)
            s.add(McpServerRegistry(server_id=sid, name=sid, description=desc, url=url, risk_tier=tier))
            s.add(ServerIdentity(server_id=sid, canonical_server_id=canon, base_key=canon,
                                 identity_key=canon, identity_class="x", rule="x"))
        s.commit()

    def _on(fn):
        def get():
            with S() as s:
                return fn(s)
        return get
    monkeypatch.setattr(RR._ALIAS_COUNTS, "get", _on(alias_tier_counts))
    monkeypatch.setattr(RR._POOL_COUNTS, "get", _on(RR.pool_counts_from))
    app = FastAPI()
    app.include_router(RR.router)

    def _s():
        with S() as s:
            yield s
    app.dependency_overrides[get_session] = _s
    return TestClient(app)


def _get(client, **params):
    r = client.get(PATH, params=params)
    assert r.status_code == 200, r.text
    j = r.json()
    return [s["server_id"] for s in j["servers"]], j["total"]


def test_unfiltered_list_and_total(client):
    assert _get(client, limit=100) == (LISTED, len(LISTED))


@pytest.mark.parametrize("tier,want", [("CRITICAL", LISTED[:3]), ("HIGH", LISTED[3:5]), ("LOW", LISTED[5:])])
def test_filtered_list_and_total(client, tier, want):
    assert _get(client, risk_tier=tier, limit=100) == (want, len(want))


@pytest.mark.parametrize("params", [{}, {"risk_tier": "CRITICAL"}])
def test_offset_walk_has_no_hole(client, params):
    full, total = _get(client, limit=100, **params)
    walk = [_get(client, limit=1, offset=k, **params)[0] for k in range(total + 1)]
    assert walk == [[s] for s in full] + [[]]


@pytest.mark.parametrize("value", [None, {}])
def test_pool_stays_out_before_the_first_pool_read(client, monkeypatch, value):
    monkeypatch.setattr(RR._POOL_COUNTS, "get", lambda: value)
    ids, _ = _get(client, limit=100)
    assert "c_plain" in ids and not POOL & set(ids)
    assert not POOL & set(_get(client, limit=100, risk_tier="CRITICAL")[0])


def test_pool_rows_never_listed(client):
    for params in ({}, {"risk_tier": "CRITICAL"}, {"risk_tier": "LOW"}):
        assert not POOL & set(_get(client, limit=100, **params)[0])
