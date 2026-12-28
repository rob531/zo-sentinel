"""r11-162: GET /scoring/axis-summary counted score ROWS as servers.

`servers_scored` was count(server_id) over every history row, and `total_servers` summed that
over the axes. Prod 2026-12-25 (unauth): server 0b296c43c5fd9fb8, one row per axis, read
total_servers=7 and tier_distribution MEDIUM=7 for ONE server; a server with three model
versions read 21. Retired history rows also moved avg_p_top. The route must read the newest row
per (server, axis), the same pick as /axis-scores/summary/{id} and /servers/{id}/risk_axes
(#18693): serving allowlist first, then newest scored_at (NULL oldest, id breaks ties).

The fixture's last-inserted row per axis is the OLDEST version, so these cases discriminate
rather than pass by table order.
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
from app import read_surface_guard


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


AXES = ["auth_strength", "exploit_surface", "overall_risk"]


@pytest.fixture()
def client(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(eng, "connect")
    def _fn(conn, _):
        conn.create_aggregate("stddev", 1, _StdDev)

    McpServerRegistry.__table__.create(eng)
    McpLlmAxisScore.__table__.create(eng)
    S = sessionmaker(bind=eng)
    now = datetime.utcnow()
    rows, i = [], 0
    with S() as s:
        s.add_all([McpServerRegistry(server_id="hist", name="a", risk_tier="MEDIUM"),
                   McpServerRegistry(server_id="once", name="b", risk_tier="LOW")])
        # "hist": three versions per axis; newest inserted FIRST so table order != recency.
        for ax in AXES:
            for age, p, esc, mv in [(0, 0.9, False, "v3"), (5, 0.3, True, "v2"), (9, 0.1, True, "v1")]:
                i += 1
                rows.append(McpLlmAxisScore(id=i, server_id="hist", axis_name=ax, p_top=p,
                                            p_critical=p / 10, escalated=esc, model_version=mv,
                                            scored_at=now - timedelta(days=age)))
        # "once": one row per axis.
        for ax in AXES:
            i += 1
            rows.append(McpLlmAxisScore(id=i, server_id="once", axis_name=ax, p_top=0.5,
                                        p_critical=0.05, escalated=False, model_version="v3",
                                        scored_at=now - timedelta(days=1)))
        s.add_all(rows)
        s.commit()

    def _sess():
        with S() as s:
            yield s

    monkeypatch.setattr(mod, "require_small_corpus", lambda session: None, raising=False)
    monkeypatch.setattr(read_surface_guard, "require_small_corpus", lambda session: None)
    app = FastAPI()
    app.include_router(mod.router)
    app.dependency_overrides[get_session] = _sess
    return TestClient(app, raise_server_exceptions=False)


def _get(client, **params):
    r = client.get("/scoring/axis-summary", params=params)
    assert r.status_code == 200, (params, r.status_code, r.text[:200])
    return r.json()


def test_one_server_with_history_is_one_server(client):
    body = _get(client, server_id="hist")
    assert body["total_servers"] == 1, body["total_servers"]
    assert {a["servers_scored"] for a in body["axis_stats"]} == {1}
    assert body["tier_distribution"] == [{"risk_tier": "MEDIUM", "count": 1}]


def test_one_server_one_row_per_axis_is_one_server_not_axis_count(client):
    body = _get(client, server_id="once")
    assert body["total_servers"] == 1, body["total_servers"]
    assert body["tier_distribution"] == [{"risk_tier": "LOW", "count": 1}]


def test_stats_read_newest_row_not_retired_history(client):
    body = _get(client, server_id="hist")
    for a in body["axis_stats"]:
        assert abs(a["avg_p_top"] - 0.9) < 1e-9, a
        assert a["servers_escalated"] == 0, a  # only retired v1/v2 rows were escalated
        assert a["p_top_stddev"] == 0.0, a      # one newest value per axis


def test_corpus_wide_counts_distinct_servers(client):
    body = _get(client)
    assert body["total_servers"] == 2, body["total_servers"]
    assert {a["axis_name"]: a["servers_scored"] for a in body["axis_stats"]} == {ax: 2 for ax in AXES}
    assert sum(t["count"] for t in body["tier_distribution"]) == body["total_servers"]
    for a in body["axis_stats"]:
        assert abs(a["avg_p_top"] - 0.7) < 1e-9, a  # mean of 0.9 (hist newest) and 0.5


def test_axis_filter_counts_servers(client):
    body = _get(client, axis_name="overall_risk")
    assert body["total_servers"] == 2
    [a] = body["axis_stats"]
    assert a["servers_scored"] == 2 and a["servers_escalated"] == 0


def test_serving_allowlist_applies_before_the_pick(client, monkeypatch):
    monkeypatch.setattr(mod, "serving_model_allowlist", lambda: ["v2"])
    body = _get(client, server_id="hist")
    assert body["total_servers"] == 1
    for a in body["axis_stats"]:
        assert abs(a["avg_p_top"] - 0.3) < 1e-9, a
        assert a["servers_escalated"] == 1, a


def test_min_scored_at_bound_reads_newest_row(client):
    bound = (datetime.utcnow() - timedelta(days=3)).isoformat()
    body = _get(client, server_id="hist", min_scored_at=bound)
    assert body["total_servers"] == 1
    for a in body["axis_stats"]:
        assert abs(a["avg_p_top"] - 0.9) < 1e-9 and a["servers_scored"] == 1, a


def test_held_back_server_is_not_shown_through_the_average(client, monkeypatch):
    from app import rating_view
    monkeypatch.setattr(rating_view, "_held_back_ids", lambda db, ids: {"hist"} & set(ids))
    monkeypatch.setattr(rating_view, "_released_ids", lambda db, ids: set())
    body = _get(client, server_id="hist")
    assert body["total_servers"] == 0 and body["axis_stats"] == [], body
    body = _get(client)
    assert body["total_servers"] == 1  # only "once" is shown
    for a in body["axis_stats"]:
        assert abs(a["avg_p_top"] - 0.5) < 1e-9, a
