"""A held-back row is ranked by the tier it shows, not the one stored (r11-63).

Search lists rows with a verdict first (r11-35). A held-back agent-payments server
keeps its stored tier while its page shows none, so ranked by the stored tier it sat
among the verdicts, ahead of every unassessed row: its position told a caller the
hidden server had a stored verdict. It must sit with the rows that show no verdict.
"""
import os
from datetime import datetime

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_registry_search_api as sapi
from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry

# id order: a1 < hyb < pay < pay2 < u1 < z1
ROWS = [
    ("a1", "srv tools a", None, "HIGH"),
    ("hyb", "srv x402 released", None, "HIGH"),     # hybrid-released: shows LOW
    ("pay", "srv x402 payments", None, "HIGH"),     # hidden: shows nothing
    ("pay2", "srv agent", "payments for agents", "MEDIUM"),  # pattern spans name|description
    ("u1", "srv tools u", None, "unassessed"),
    ("z1", "srv tools z", None, "CRITICAL"),
]
# Shown order: verdicts (a1, hyb, z1) by id, then no-verdict rows (pay, pay2, u1) by id.
EXPECTED = ["a1", "hyb", "z1", "pay", "pay2", "u1"]


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v5,v6c_x402_hybrid")
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        s.add_all([McpServerRegistry(server_id=i, name=n, description=d,
                                     url=f"https://e.com/{i}", registry_source="npm",
                                     risk_tier=t) for i, n, d, t in ROWS])
        for k, (sid, mv, label, day) in enumerate([
                ("pay", "v5", "HIGH", 1),
                ("pay2", "v5", "MEDIUM", 1),
                ("hyb", "v5", "HIGH", 1),
                ("hyb", "v6c_x402_hybrid", "LOW", 2)], start=1):
            s.add(McpLlmAxisScore(id=k, server_id=sid, model_version=mv,
                                  axis_name="overall_risk", label=label,
                                  scored_at=datetime(2026, 12, day)))
        s.commit()

    def session():
        with TS() as s:
            yield s

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = session
    return TestClient(app, raise_server_exceptions=False)


def _walk(client, limit, **extra):
    seen, after = [], None
    for _ in range(20):
        p = {"q": "srv", "limit": limit, **extra}
        if after:
            p["after"] = after
        r = client.get("/servers/search", params=p)
        assert r.status_code == 200, r.text
        body = r.json()
        seen += [(x["server_id"], x["risk_tier"]) for x in body["results"]]
        after = body["next_cursor"]
        if not after:
            return seen
    raise AssertionError("walk did not end")


def test_fixture_really_hides_the_pool_rows(client):
    # Not vacuous: pay/pay2 show no tier, hyb shows its released LOW.
    shown = dict(_walk(client, 100))
    assert shown == {"a1": "HIGH", "hyb": "LOW", "pay": None, "pay2": None,
                     "u1": "unassessed", "z1": "CRITICAL"}


def test_hidden_rows_are_ranked_with_the_no_verdict_rows(client):
    order = [sid for sid, _ in _walk(client, 100)]
    assert order == EXPECTED


@pytest.mark.parametrize("limit", [1, 2, 3, 4])
def test_paging_walk_neither_loses_nor_repeats_a_row(client, limit):
    order = [sid for sid, _ in _walk(client, limit)]
    assert order == EXPECTED


def test_no_verdict_row_ever_precedes_a_verdict_row(client):
    shown = _walk(client, 100)
    verdict = [t in sapi.TIERS for _, t in shown]
    assert verdict == sorted(verdict, reverse=True), shown


def test_tier_filter_unchanged(client):
    # With ?risk_tier= nothing moves: hidden rows never match a published tier.
    assert [s for s, _ in _walk(client, 10, risk_tier="HIGH")] == ["a1"]
    assert [s for s, _ in _walk(client, 10, risk_tier="unassessed")] == ["u1"]


@pytest.fixture()
def crowded(monkeypatch):
    # Argon r11-63 v1 repro: 100 hidden ap2 rows ahead of one verdict row and one
    # unassessed row. With a limit+1 budget every round, page 1 came back empty.
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v5")
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        s.add_all([McpServerRegistry(server_id=f"h{i:03d}", name="srv ap2 bridge",
                                     url=f"https://e.com/h{i}", registry_source="npm",
                                     risk_tier="HIGH") for i in range(100)])
        s.add(McpServerRegistry(server_id="z1", name="srv tools", url="https://e.com/z",
                                registry_source="npm", risk_tier="LOW"))
        s.add(McpServerRegistry(server_id="zu", name="srv tools u", url="https://e.com/zu",
                                registry_source="npm", risk_tier="unassessed"))
        s.commit()

    def session():
        with TS() as s:
            yield s

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = session
    return TestClient(app, raise_server_exceptions=False)


def test_many_hidden_rows_do_not_empty_the_first_page(crowded):
    body = crowded.get("/servers/search", params={"q": "srv"}).json()
    ids = [x["server_id"] for x in body["results"]]
    assert ids[0] == "z1" and len(ids) == 10, ids
    walk = [sid for sid, _ in _walk(crowded, 10)]
    assert walk == ["z1"] + [f"h{i:03d}" for i in range(100)] + ["zu"]


def test_pool_sql_is_a_superset_of_held_back():
    from served_tier import held_back
    samples = ["x402 pay", "AP2 bridge", "Agent Payments Protocol", "agentic commerce",
               "UCP server", "Universal Commerce Protocol", "agent payment"]
    for text in samples:
        assert held_back(text, None, None)
        assert any(n in text.lower() for n in sapi._POOL_NEEDLES), text
