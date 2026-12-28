"""r11-161: GET /scoring/axis-summary served an unauthenticated 500 whenever its
filters matched no score rows: an unknown server_id, a known but unscored
server, an axis_name with no rows, or a future min_scored_at. The response
model declared `last_updated: str`, and the empty max(scored_at) is None.

RED on the old module (500 on every empty case), GREEN on the fix: an unknown
server_id is a 404, a known server with no matching rows is a 200 with
last_updated null and zero totals, and a scored server is unchanged.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import scoring_axis_summary_stats_api as mod
from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


class _StdDev:
    def __init__(self):
        self.xs = []

    def step(self, x):
        if x is not None:
            self.xs.append(x)

    def finalize(self):
        n = len(self.xs)
        if n < 2:
            return None
        m = sum(self.xs) / n
        return math.sqrt(sum((x - m) ** 2 for x in self.xs) / (n - 1))


@pytest.fixture()
def client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(eng, "connect")
    def _fn(conn, _):
        conn.create_aggregate("stddev", 1, _StdDev)

    McpServerRegistry.__table__.create(eng)
    McpLlmAxisScore.__table__.create(eng)
    S = sessionmaker(bind=eng)
    now = datetime.utcnow()
    with S() as s:
        s.add_all([McpServerRegistry(server_id="scored", name="a", risk_tier="LOW"),
                   McpServerRegistry(server_id="unscored", name="b", risk_tier=None)])
        s.add_all([McpLlmAxisScore(id=1, server_id="scored", axis_name="auth_strength", p_top=0.6,
                                   p_critical=0.0, model_version="m1", scored_at=now - timedelta(days=1)),
                   McpLlmAxisScore(id=2, server_id="scored", axis_name="auth_strength", p_top=0.8,
                                   p_critical=0.1, model_version="m2", scored_at=now)])
        s.commit()

    def _sess():
        with S() as s:
            yield s

    app = FastAPI()
    app.include_router(mod.router)
    app.dependency_overrides[get_session] = _sess
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("sid", ["zz_nonexistent", "a" * 4000, "'\")--", "%00"],
                         ids=["nonexistent", "long", "quote", "literal_pct00"])
def test_unknown_server_id_is_404_never_500(client, sid):
    r = client.get("/scoring/axis-summary", params={"server_id": sid})
    assert r.status_code == 404, (sid[:20], r.status_code, r.text[:120])


@pytest.mark.parametrize("extra", [{}, {"axis_name": "no_such_axis"},
                                   {"min_scored_at": "2099-01-01T00:00:00"}])
def test_known_server_without_matching_rows_is_honest_empty(client, extra):
    sid = "unscored" if not extra else "scored"
    r = client.get("/scoring/axis-summary", params={"server_id": sid, **extra})
    assert r.status_code == 200, (extra, r.status_code, r.text[:120])
    body = r.json()
    assert body["last_updated"] is None
    assert body["total_servers"] == 0 and body["axis_stats"] == []


def test_scored_server_unchanged(client):
    r = client.get("/scoring/axis-summary", params={"server_id": "scored"})
    assert r.status_code == 200, r.text[:200]
    body = r.json()
    assert body["last_updated"] is not None
    [ax] = body["axis_stats"]
    # r11-162: the newest row (0.8), not the mean over history rows (0.7)
    assert ax["axis_name"] == "auth_strength" and abs(ax["avg_p_top"] - 0.8) < 1e-9


def test_empty_server_id_is_404_not_unfiltered_full_scan(client):
    # server_id="" is not None, so it skipped require_small_corpus, and `if
    # server_id:` is falsy, so no filter applied: prod answered 200 after a
    # 30.5s unauthenticated whole-table aggregate. It must be a fast 404.
    r = client.get("/scoring/axis-summary?server_id=")
    assert r.status_code == 404, (r.status_code, r.text[:120])
