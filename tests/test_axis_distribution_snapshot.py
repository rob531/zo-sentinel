"""/servers/axis-distribution default view is served from a shared snapshot (r11-114).

Prod 2026-12-24: the unauthenticated route took 57 s cold / ~4 s warm, two full scans of
mcp_llm_axis_scores per call on a shared-cpu machine whose CPU credit already ran out
once under crawl load. The default view is now computed by one elected worker on the
snapshot cadence; everything the snapshot cannot answer honestly still runs live.
"""
import random
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_axis_score_distribution_api as dist
from app import db as appdb
from app.models import FreshnessStat, McpLlmAxisScore


@pytest.fixture()
def factory(monkeypatch):
    eng = create_engine("sqlite://", poolclass=StaticPool,
                        connect_args={"check_same_thread": False})
    appdb.Base.metadata.create_all(eng)
    f = sessionmaker(bind=eng)
    snap = getattr(dist, "_snapshot", None)
    if snap is not None:
        monkeypatch.setattr(snap, "_session_factory", f)
        monkeypatch.setattr(snap, "start", lambda: None)  # no background thread in tests
    return f


def _seed(factory, n=300, seed=7):
    rnd = random.Random(seed)
    data = {"overall_risk": [round(rnd.random(), 3) for _ in range(n)],
            "auth_strength": [0.5, 0.5], "network_egress": [0.0, 0.25, 1.0]}
    with factory() as s:
        start = (s.query(McpLlmAxisScore).count() or 0) + 1
        rows = [(a, v) for a, vs in data.items() for v in vs]
        s.add_all(McpLlmAxisScore(id=start + i, server_id=f"s{start + i}", model_version="v",
                                  axis_name=a, p_top=v) for i, (a, v) in enumerate(rows))
        s.commit()


def _client(factory):
    app = FastAPI()
    app.include_router(dist.router)

    def _session():
        with factory() as s:
            yield s
    app.dependency_overrides[appdb.get_session] = _session
    return TestClient(app)


def _axis_scans(factory):
    seen = []
    event.listen(factory.kw["bind"], "before_cursor_execute",
                 lambda c, cur, sql, *a: seen.append(sql) if "mcp_llm_axis_scores" in sql else None)
    return seen


def _live(factory, query=""):
    with factory() as s:
        axes = [query] if query else dist.AXES
        return dist._distribution(axes, dist.DEFAULT_BAND_COUNT, s)


def _warm(factory):
    assert dist._snapshot.refresh_if_stale(force=True) is True, dist._snapshot._last_error


def _set_computed_at(factory, when):
    with factory() as s:
        row = s.get(FreshnessStat, "axis_distribution")
        row.computed_at = when
        s.commit()


def test_warm_default_view_reads_no_score_rows_and_equals_live(factory):
    _seed(factory)
    expected = _live(factory)
    _warm(factory)
    scans = _axis_scans(factory)
    r = _client(factory).get("/servers/axis-distribution")
    assert r.status_code == 200
    assert r.json()["axes"] == expected
    assert scans == []


def test_one_axis_is_a_slice_of_the_snapshot(factory):
    _seed(factory)
    _warm(factory)
    expected = _live(factory, "overall_risk")
    scans = _axis_scans(factory)
    r = _client(factory).get("/servers/axis-distribution?axis=overall_risk")
    assert r.status_code == 200 and list(r.json()["axes"]) == ["overall_risk"]
    assert r.json()["axes"] == expected
    assert scans == []


def test_cold_snapshot_runs_live(factory):
    _seed(factory)
    expected = _live(factory)
    scans = _axis_scans(factory)
    r = _client(factory).get("/servers/axis-distribution")
    assert r.status_code == 200 and r.json()["axes"] == expected
    assert len(scans) == 1  # r11-205: live is one pass over the newest rows (was two full scans)


def test_other_band_count_runs_live_even_when_warm(factory):
    _seed(factory)
    _warm(factory)
    scans = _axis_scans(factory)
    r = _client(factory).get("/servers/axis-distribution?band_count=7")
    assert r.status_code == 200
    assert all(len(v["band_counts"]) == 7 for v in r.json()["axes"].values())
    assert len(scans) == 1  # r11-205: live is one pass over the newest rows (was two full scans)


@pytest.mark.parametrize("age", [timedelta(seconds=dist.SNAPSHOT_TTL_SECONDS + 60),
                                 timedelta(hours=-2)])
def test_stale_or_future_snapshot_is_not_served(factory, age):
    _seed(factory)
    _warm(factory)
    _seed(factory, n=50, seed=8)  # the data moved after the snapshot
    _set_computed_at(factory, datetime.now(timezone.utc) - age)
    r = _client(factory).get("/servers/axis-distribution")
    assert r.json()["axes"]["overall_risk"]["total_rows"] == 350
    assert r.json()["axes"] == _live(factory)


@pytest.mark.parametrize("payload", [
    {},
    {"axes": []},
    {"axes": {"overall_risk": {"total_rows": 1, "band_edges": [0, 1], "band_counts": [1]}}},
    "not-a-dict",
    # Argon QA-20261224T053624Z-7044: each of these 500ed or was served as 200 in v1
    {"axes": {a: {"total_rows": 4, "band_edges": [0.0] * 6, "band_counts": ["bad", 1, 1, 1, 1]} for a in dist.AXES}},
    {"axes": {a: {"total_rows": 0, "band_edges": [0.0] * 6, "band_counts": [None, 0, 0, 0, 0]} for a in dist.AXES}},
    {"axes": {a: {"total_rows": 5, "band_edges": [0.0] * 6, "band_counts": [10, -5, 0, 0, 0]} for a in dist.AXES}},
    {"axes": {a: {"total_rows": 0, "band_edges": ["x", None, {}, [], "z", True], "band_counts": [0] * 5} for a in dist.AXES}},
    {"axes": {a: {"total_rows": True, "band_edges": [0.0] * 6, "band_counts": [True, False, False, False, False]} for a in dist.AXES}},
    {"axes": {a: {"total_rows": 0, "band_edges": [1.0, 0.8, 0.6, 0.4, 0.2, 0.0], "band_counts": [0] * 5} for a in dist.AXES}},
])
def test_malformed_snapshot_runs_live(factory, payload):
    _seed(factory)
    _warm(factory)
    if isinstance(payload, dict):  # r11-205: a current-basis payload, so only its shape is wrong
        payload = {"basis": getattr(dist, "BASIS", None), **payload}
    with factory() as s:
        s.get(FreshnessStat, "axis_distribution").payload = payload
        s.commit()
    r = _client(factory).get("/servers/axis-distribution")
    assert r.status_code == 200 and r.json()["axes"] == _live(factory)


def test_snapshot_with_wrong_totals_runs_live(factory):
    _seed(factory)
    _warm(factory)
    with factory() as s:
        row = s.get(FreshnessStat, "axis_distribution")
        p = dict(row.payload)
        axes = {k: dict(v) for k, v in p["axes"].items()}
        axes["overall_risk"]["total_rows"] += 1  # counts no longer add up
        row.payload = {**p, "axes": axes}
        s.commit()
    r = _client(factory).get("/servers/axis-distribution")
    assert r.json()["axes"] == _live(factory)


def test_future_stamped_row_is_recomputed_not_kept(factory):
    _seed(factory)
    _warm(factory)
    _seed(factory, n=50, seed=8)
    _set_computed_at(factory, datetime.now(timezone.utc) + timedelta(hours=2))
    assert dist._snapshot.refresh_if_stale() is True  # v1 kept it as "fresh" for 2 h
    with factory() as s:
        assert dist._snapshot.peek(s, max_age_seconds=dist._snapshot.ttl_seconds) is not None
    scans = _axis_scans(factory)
    r = _client(factory).get("/servers/axis-distribution")
    assert r.json()["axes"]["overall_risk"]["total_rows"] == 350 and scans == []


def test_small_clock_skew_still_counts_as_fresh(factory):
    _seed(factory)
    _warm(factory)
    _set_computed_at(factory, datetime.now(timezone.utc) + timedelta(seconds=60))
    assert dist._snapshot.refresh_if_stale() is False


def test_peek_max_age_and_failed_read_rolls_back(factory):
    _seed(factory)
    _warm(factory)
    snap = dist._snapshot
    with factory() as s:
        assert snap.peek(s, max_age_seconds=3600) is not None
    _set_computed_at(factory, datetime.now(timezone.utc) - timedelta(hours=2))
    with factory() as s:
        assert snap.peek(s, max_age_seconds=3600) is None
        assert snap.peek(s) is not None  # old callers keep the old contract

    class _Broken:
        rolled = False

        def get(self, *a, **k):
            raise RuntimeError("relation does not exist")

        def rollback(self):
            _Broken.rolled = True
    assert snap.peek(_Broken()) is None and _Broken.rolled
