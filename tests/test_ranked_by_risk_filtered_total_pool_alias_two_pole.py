"""Two-pole test: a tier-filtered /servers/ranked-by-risk total counts every served row (r11-215).

The filtered list excludes the held-back agent-payments pool IN SQL (r11-170), so pool
ALIAS listings are already out of `listings`. `total` then subtracted _alias_count(tier),
which counts ALL alias listings of the tier, pool ones included: pool aliases were
subtracted twice. Prod 2026-12-26 (origin/main ce5db1ea3, read-only): CRITICAL served
20,267 rows but total 20,149; the 118 missing = pool CRITICAL aliases. A client that pages
until offset >= total never sees the last 118 rows.

Fixture: z (CRITICAL, plain canonical), gh/gl (canonical LOW + plain CRITICAL alias),
p/pa (x402 pool canonical CRITICAL + pool CRITICAL alias of it).
Pole A (this branch): CRITICAL total == 1 == rows served; unfiltered total unchanged.
Pole B (origin/main): CRITICAL total == 0 while z is served -> FAIL.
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
from app.identity import alias_tier_counts

ROWS = [  # sid, name, tier, canonical
    ("z", "zed", "CRITICAL", "z"),
    ("gh", "x/foo", "LOW", "gh"),
    ("gl", "foo", "CRITICAL", "gh"),
    ("p", "x402 pay", "CRITICAL", "p"),
    ("pa", "x402 pay mirror", "CRITICAL", "p"),
]


@pytest.fixture()
def client(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    with S() as s:
        for sid, name, tier, canon in ROWS:
            s.add(Mo.McpServerRegistry(server_id=sid, registry_source="glama", name=name,
                                       url="https://" + sid, risk_tier=tier, trust_score=0.5))
            s.add(Mo.ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                                    identity_class="merged" if canon in ("gh", "p") else "single",
                                    canonical_server_id=canon, rule="t"))
        s.commit()

    def _alias():
        with S() as s:
            return alias_tier_counts(s)
    monkeypatch.setattr(RR._ALIAS_COUNTS, "get", _alias)
    if hasattr(RR, "pool_counts_from"):  # Pole A: the real pool census SQL on this DB
        def _pool():
            with S() as s:
                return RR.pool_counts_from(s)
        monkeypatch.setattr(RR._POOL_COUNTS, "get", _pool)
    else:  # Pole B: origin/main's canonical-only pool count
        monkeypatch.setattr(RR, "_pool_count", lambda: 1)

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


def test_filtered_total_counts_every_served_row(client):
    j = client.get("/servers/ranked-by-risk?risk_tier=CRITICAL&limit=100").json()
    assert [r["server_id"] for r in j["servers"]] == ["z"]
    assert j["total"] == len(j["servers"]) == 1, "pool alias subtracted twice: %r" % j


def test_offset_walk_to_total_reaches_every_row(client):
    j = client.get("/servers/ranked-by-risk?risk_tier=CRITICAL&limit=1").json()
    seen = []
    for k in range(j["total"]):
        seen += [r["server_id"] for r in
                 client.get(f"/servers/ranked-by-risk?risk_tier=CRITICAL&limit=1&offset={k}").json()["servers"]]
    assert seen == ["z"], "a walk to total missed rows: %r" % seen


def test_unfiltered_total_unchanged(client):
    j = client.get("/servers/ranked-by-risk?limit=100").json()
    assert sorted(r["server_id"] for r in j["servers"]) == ["gh", "z"]
    assert j["total"] == 2


def test_unknown_alias_counts_fail_open_to_listings(client, monkeypatch):
    monkeypatch.setattr(RR._ALIAS_COUNTS, "get", lambda: {})
    j = client.get("/servers/ranked-by-risk?risk_tier=CRITICAL").json()
    # listings = z + gl (pool out in SQL); unknown alias counts fail open to listings (pre-0018 rule); the pool term is never added back
    assert j["total"] == 2
