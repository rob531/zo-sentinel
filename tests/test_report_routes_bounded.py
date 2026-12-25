"""Corpus report routes answer from the database or say no; none loads whole tables."""
from __future__ import annotations

import os
import pathlib
import sys
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


@pytest.fixture()
def ctx():
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base, get_session
    from app.main import app
    from app.models import CadenceJobRun, McpLlmAxisScore, McpServerRegistry

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    make = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    now = datetime.utcnow()
    with make() as s:
        s.add_all([
            McpServerRegistry(server_id="a", name="A", registry_source="npm", risk_tier="LOW",
                              first_seen=now - timedelta(days=9)),
            McpServerRegistry(server_id="b", name="B", registry_source="npm", risk_tier=None,
                              first_seen=now - timedelta(days=5)),
            McpServerRegistry(server_id="c", name="C", registry_source=None, risk_tier="LOW",
                              first_seen=now - timedelta(days=7)),
            McpLlmAxisScore(id=1, server_id="a", axis_name="overall_risk", label="LOW", p_top=0.9,
                            escalated=True, model_version="v", scored_at=now - timedelta(days=1)),
            CadenceJobRun(job="j", status="running", started_at=now),
        ])
        s.commit()

    def _session():
        s = make()
        try:
            yield s
        finally:
            s.close()

    statements = []
    event.listen(eng, "before_cursor_execute", lambda *a: statements.append(a[2]))
    previous = dict(app.dependency_overrides)
    app.dependency_overrides[get_session] = _session
    try:
        yield TestClient(app, raise_server_exceptions=False), statements
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.mark.parametrize("path,expected", [
    ("/registry/source-distribution", {"distribution": {"npm": 2, "unknown": 1}}),
    ("/risk_tier_summary", {"LOW": 2, "unassessed": 1}),
])
def test_counts_are_one_grouped_statement(ctx, path, expected):
    client, statements = ctx
    r = client.get(path)
    assert r.status_code == 200 and r.json() == expected, r.text
    assert len(statements) == 1 and "GROUP BY" in statements[0]


def test_risk_tiers_by_source(ctx):
    client, statements = ctx
    rows = {r["source"]: r["tier_counts"] for r in client.get("/report/risk-tiers-by-source").json()}
    assert rows == {"npm": {"LOW": 1, "unassessed": 1}, "unknown": {"LOW": 1}}
    assert len(statements) == 1


def test_never_scored_is_paged_oldest_first(ctx):
    client, _ = ctx
    first = client.get("/servers/never-scored?limit=1").json()
    assert [s["server_id"] for s in first["servers"]] == ["c"] and first["has_more"] is True
    second = client.get("/servers/never-scored?limit=1&offset=1").json()
    assert [s["server_id"] for s in second["servers"]] == ["b"] and second["has_more"] is False
    assert client.get("/servers/never-scored?limit=501").status_code == 422


def test_scoring_status(ctx):
    client, _ = ctx
    scored = client.get("/servers/a/scoring-status").json()["status"]
    assert scored["unscored"] is False and scored["last_scored_at"]
    page = client.get("/servers/scoring-status/unscored?limit=1").json()["unscored_servers"]
    assert [s["server_id"] for s in page] == ["b"]


def test_registry_times_with_and_without_a_zone():
    from datetime import timezone

    import never_scored_backlog_api
    import server_scoring_status_api
    naive = datetime(2026, 1, 1)
    for mod in (never_scored_backlog_api, server_scoring_status_api):
        assert mod._aware(naive) == mod._aware(naive.replace(tzinfo=timezone.utc))


def test_running_cadence_job_does_not_break_the_list(ctx):
    r = ctx[0].get("/api/cadence")
    assert r.status_code == 200 and r.json()["job_runs"][0]["rows_affected"] is None


def test_axis_summary_counts_escalated_scores(ctx):
    # r11-162: the route now aggregates the newest row per (server, axis) in Python, so pin the
    # behaviour the old SQL-compile check pinned: only escalated IS true counts (not NULL/False).
    from types import SimpleNamespace as R

    import scoring_axis_summary_stats_api as m
    rows = [R(server_id=s, axis_name="a", p_top=0.5, p_critical=0.0, escalated=e, risk_tier="LOW",
              scored_at=None) for s, e in [("s1", True), ("s2", False), ("s3", None)]]
    [ax], _, total, _ = m.summarize(rows)
    assert ax["servers_escalated"] == 1 and ax["servers_scored"] == 3 and total == 3


@pytest.mark.parametrize("path", [
    "/probes/routers/callers", "/probes/tiers/calibration", "/reports/axis-score-variance",
    "/scoring/consistency-anomalies", "/scoring/axis-summary",
])
def test_whole_table_reports_decline_a_large_corpus(ctx, monkeypatch, path):
    import app.read_surface_guard as guard
    client, statements = ctx
    monkeypatch.setattr(guard, "WHOLE_TABLE_REPORT_MAX_SERVERS", 2)
    r = client.get(path)
    assert r.status_code == 503 and "corpus of up to 2" in r.json()["detail"]
    assert len(statements) == 1 and "LIMIT" in statements[0]
