"""Site queries that could run for hours or load a whole table (prod, 2026-12-21)."""
import random
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import facet_enum_service as fes
import server_axis_score_distribution_api as dist
from app import db as appdb
from app.models import McpLlmAxisScore


@pytest.fixture()
def factory():
    eng = create_engine("sqlite://", poolclass=StaticPool,
                        connect_args={"check_same_thread": False})
    appdb.Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)


def _client(factory):
    app = FastAPI()
    app.include_router(dist.router)

    def _session():
        with factory() as s:
            yield s
    app.dependency_overrides[appdb.get_session] = _session
    return TestClient(app)


def _python_bands(vals, n):
    """The banding the route did before, row by row."""
    lo, width = min(vals), (max(vals) - min(vals)) / n
    edges, counts = [lo + i * width for i in range(n + 1)], [0] * n
    for v in vals:
        for i in range(n):
            if edges[i] <= v < edges[i + 1]:
                counts[i] += 1
                break
        else:
            counts[-1] += 1
    return edges, counts


@pytest.mark.parametrize("n", [1, 5, 7])
def test_distribution_matches_row_by_row_banding_without_fetching_rows(factory, n, monkeypatch):
    monkeypatch.setattr(dist._snapshot, "start", lambda: None)  # no refresher thread in tests
    rnd = random.Random(7)
    data = {"overall_risk": [round(rnd.random(), 3) for _ in range(300)],
            "auth_strength": [0.5, 0.5], "network_egress": [0.0, 0.25, 1.0]}
    with factory() as s:
        rows = [(a, v) for a, vs in data.items() for v in vs]
        s.add_all(McpLlmAxisScore(id=i, server_id=f"s{i}", model_version="v", axis_name=a, p_top=v) for i, (a, v) in enumerate(rows, 1))
        s.commit()
    seen = []
    event.listen(factory.kw["bind"], "before_cursor_execute",
                 lambda c, cur, sql, *a: seen.append(sql))
    axes = _client(factory).get(f"/servers/axis-distribution?band_count={n}").json()["axes"]
    assert len(axes) == 7 and axes["exploit_surface"]["total_rows"] == 0
    for a, vs in data.items():
        edges, counts = _python_bands(vs, n)
        assert axes[a]["total_rows"] == len(vs)
        assert axes[a]["band_edges"] == pytest.approx(edges)
        assert axes[a]["band_counts"] == counts
    scans = [q for q in seen if "mcp_llm_axis_scores" in q]  # the default view also peeks its snapshot row
    # r11-205: one pass (newest-per-axis CTE, then banded) instead of two full scans
    assert len(scans) == 1 and all("GROUP BY" in q for q in scans)


@pytest.mark.parametrize("n", [0, 51])
def test_distribution_rejects_unbounded_band_count(factory, n):
    assert _client(factory).get(f"/servers/axis-distribution?band_count={n}").status_code == 422


@pytest.mark.parametrize("dialect,expected", [("postgresql", 1), ("sqlite", 0)])
def test_request_sessions_get_a_statement_ceiling(dialect, expected):
    sent = []
    conn = SimpleNamespace(dialect=SimpleNamespace(name=dialect),
                           execute=lambda q: sent.append(str(q)))
    s = next(appdb.get_session())
    assert isinstance(s, appdb.RequestSession)
    s.dispatch.after_begin(s, None, conn)
    assert len(sent) == expected
    assert all(q == "SET LOCAL statement_timeout = 60000" for q in sent)
    assert not isinstance(appdb.SessionLocal(), appdb.RequestSession)


@pytest.mark.parametrize("got_lock", [True, False])
def test_facets_refresh_runs_once_fleet_wide(monkeypatch, got_lock):
    sent, computed = [], []

    class _Pg:
        def execute(self, q, params=None):
            sent.append(str(q))
            return SimpleNamespace(scalar=lambda: got_lock)

        def close(self):
            pass
    monkeypatch.setattr(fes, "_dialect_name", lambda db: "postgresql")
    monkeypatch.setattr(fes, "compute_facets", lambda db: computed.append(1) or {"x": []})
    monkeypatch.setattr(fes, "_save_persisted_facets", lambda db, f: None)
    monkeypatch.setitem(fes._CACHE, "facets", None)
    assert fes._REFRESH_LOCK.acquire(blocking=False)
    fes._run_locked_refresh(session_factory=_Pg)
    assert computed == ([1] if got_lock else [])
    assert any("statement_timeout" in q for q in sent) is got_lock
    assert not fes._REFRESH_LOCK.locked()
