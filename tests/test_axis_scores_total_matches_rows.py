"""GET /axis-scores: `total` and `next_cursor` describe only the rows the route shows."""
import os

os.environ.setdefault("DATABASE_URL", "sqlite://")

from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import axis_scores_query_api as A
from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry

HYBRID = "v6c_x402_hybrid"
T0 = datetime(2026, 12, 1)
REG = [  # server_id, name, stored tier
    ("held", "x402 payment wallet", "HIGH"),
    ("rel", "ap2 gateway", "HIGH"),
    ("shop", "e-commerce catalog", "MEDIUM"),   # shares a word with the pool, not in it
    ("plain", "file tools", "LOW"),
    ("thin", "small tools", "UNRATED"),
]
SCORES = [  # server_id, axis, p_top, model_version, day
    ("held", "overall_risk", .73, "v5", 9),
    ("held", "auth_strength", .71, "v5", 8),
    ("rel", "overall_risk", .64, "v5", 1),
    ("rel", "overall_risk", .62, HYBRID, 7),
    ("shop", "overall_risk", .55, "v5", 6),
    ("plain", "overall_risk", .45, "v5", 5),
    ("plain", "auth_strength", .44, "v5", 4),
    ("thin", "overall_risk", .35, "v5", 3),
    ("thin", "auth_strength", .34, "v5", 2),
    ("unregistered", "overall_risk", .25, "v5", 0),
]


@pytest.fixture()
def make(monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "SERVING_VERSION_ORDER", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    with S() as s:
        for sid, name, tier in REG:
            s.add(McpServerRegistry(server_id=sid, name=name, url=f"https://{sid}.example.com/mcp",
                                    risk_tier=tier))
        for n, (sid, axis, p, mv, day) in enumerate(SCORES, 1):
            s.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label="HIGH", p_top=p,
                                  escalated=(sid == "held"), model_version=mv,
                                  scored_at=T0 + timedelta(days=day)))
        s.commit()
    if hasattr(A, "_POOL_IDS"):
        def _ids():
            with S() as s:
                return A.pool_ids_from(s)
        monkeypatch.setattr(A._POOL_IDS, "get", _ids)
    return S


@pytest.fixture()
def client(make):
    app = FastAPI()
    app.include_router(A.router)

    def _s():
        with make() as s:
            yield s
    app.dependency_overrides[get_session] = _s
    return TestClient(app)


def _get(client, **params):
    r = client.get("/axis-scores", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _walk(client, **params):
    seen, cursor = [], None
    for _ in range(50):
        j = _get(client, **params, **({"cursor": cursor} if cursor else {}))
        seen += [(r["server_id"], r["axis_name"], r["p_top"]) for r in j["rows"]]
        cursor = j["next_cursor"]
        if cursor is None:
            return seen, j["total"]
        assert j["rows"], "a page with a next page is never empty"
    pytest.fail("walk did not end")


@pytest.mark.parametrize("params", [
    {"server_id": "held"},
    {"server_id": "held", "min_p_top": .73, "max_p_top": .73},
    {"server_id": "held", "escalated": True},
    {"min_p_top": .73, "max_p_top": .73},
    {"escalated": True},
])
def test_total_is_zero_when_no_row_is_shown(client, params):
    j = _get(client, **params)
    assert (j["rows"], j["total"], j["next_cursor"]) == ([], 0, None)


def test_no_next_page_is_announced_for_rows_not_shown(client):
    j = _get(client, server_id="held", limit=1)
    assert (j["rows"], j["next_cursor"]) == ([], None)


def test_released_server_counts_only_its_shown_row(client):
    j = _get(client, server_id="rel")
    assert [r["p_top"] for r in j["rows"]] == [.62] and j["total"] == 1


@pytest.mark.parametrize("limit", [1, 2, 3, 50])
def test_walk_sees_every_shown_row_once_and_total_agrees(client, limit):
    want = [(s, a, p) for s, a, p, mv, d in sorted(SCORES, key=lambda r: -r[4])
            if s != "held" and not (s == "rel" and mv != HYBRID)]
    seen, total = _walk(client, limit=limit)
    assert seen == want and total == len(want)


@pytest.mark.parametrize("limit", [1, 50])
def test_unrated_server_overall_row_is_not_counted(client, monkeypatch, limit):
    monkeypatch.setenv("UNRATED_DISPLAY", "1")
    assert _walk(client, server_id="thin", limit=limit) == ([("thin", "auth_strength", .34)], 1)
    assert _get(client, server_id="thin", min_p_top=.35, max_p_top=.35)["total"] == 0
    seen, total = _walk(client, limit=limit)
    assert total == len(seen) and ("thin", "overall_risk", .35) not in seen


def test_ordinary_servers_unchanged(client):
    for sid, n in (("plain", 2), ("shop", 1), ("thin", 2), ("unregistered", 1)):
        j = _get(client, server_id=sid)
        assert len(j["rows"]) == j["total"] == n, sid


def test_cold_process_reads_the_pool_in_the_request(client, monkeypatch):
    if hasattr(A, "_POOL_IDS"):
        monkeypatch.setattr(A._POOL_IDS, "get", lambda: None)
    assert _get(client, escalated=True)["total"] == 0


def test_page_is_full_when_the_cached_pool_is_behind(client, monkeypatch):
    if hasattr(A, "_POOL_IDS"):
        monkeypatch.setattr(A._POOL_IDS, "get", lambda: (frozenset(), frozenset()))
    seen, _ = _walk(client, limit=1)
    assert len(seen) == 7 and all(s != "held" for s, _, _ in seen)
