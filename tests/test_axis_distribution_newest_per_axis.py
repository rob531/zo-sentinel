"""/servers/axis-distribution bands the score each server serves, not every history row (r11-205).

Prod 2026-12-26: the unauthenticated route banded every row of mcp_llm_axis_scores, 1,207,583 per
axis for 465,118 scored servers (three model versions of history). A server counted once per
rescore and retired versions shaped the bands: overall_risk's top band held 13.4% of rows but
15.5% of served scores. The pick is the one every per-server route uses: serving allowlist, then
newest scored_at (NULL oldest), id breaks ties. Fixtures put the OLDEST version in the LAST table
row so a last-row or first-row pick cannot pass by coincidence.
"""
import random
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_axis_score_distribution_api as dist
from app import db as appdb
from app.models import FreshnessStat, McpLlmAxisScore

T0 = datetime(2026, 12, 1)


@pytest.fixture()
def factory(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    appdb.Base.metadata.create_all(eng)
    f = sessionmaker(bind=eng)
    snap = getattr(dist, "_snapshot", None)
    if snap is not None:
        monkeypatch.setattr(snap, "_session_factory", f)
        monkeypatch.setattr(snap, "start", lambda: None)
    return f


def _add(factory, rows):
    """rows: (id, server, axis, model_version, p_top, scored_at)"""
    # Core insert: the ORM would drop scored_at=None and let the server default (now()) fill it.
    with factory() as s:
        s.execute(McpLlmAxisScore.__table__.insert(), [
            {"id": i, "server_id": sid, "axis_name": a, "model_version": mv, "p_top": p, "scored_at": at}
            for i, sid, a, mv, p, at in rows])
        s.commit()


def _get(factory, q=""):
    app = FastAPI()
    app.include_router(dist.router)

    def _session():
        with factory() as s:
            yield s
    app.dependency_overrides[appdb.get_session] = _session
    r = TestClient(app).get("/servers/axis-distribution" + q)
    assert r.status_code == 200, r.text
    return r.json()["axes"]


def _history(factory):
    """s1 rescored twice (newest 0.9), s2 once (0.1), s3 once (0.5). Oldest rows inserted last."""
    _add(factory, [
        (1, "s1", "overall_risk", "v5", 0.9, T0 + timedelta(days=2)),
        (2, "s2", "overall_risk", "v5", 0.1, T0 + timedelta(days=2)),
        (3, "s3", "overall_risk", "v5", 0.5, T0 + timedelta(days=2)),
        (4, "s1", "overall_risk", "v3.4", 0.2, T0 + timedelta(days=1)),
        (5, "s1", "overall_risk", "v3.0", 0.2, T0),
    ])


def test_each_server_counts_once_on_its_newest_score(factory):
    _history(factory)
    d = _get(factory, "?axis=overall_risk")["overall_risk"]
    assert d["total_rows"] == 3  # servers, not the 5 history rows
    assert d["band_edges"][0] == pytest.approx(0.1) and d["band_edges"][-1] == pytest.approx(0.9)
    # newest: 0.1 -> band 0, 0.5 -> band 2, 0.9 -> band 4; the retired 0.2s are not counted
    assert d["band_counts"] == [1, 0, 1, 0, 1]


def test_null_scored_at_is_older_than_any_dated_row(factory):
    _add(factory, [
        (1, "s1", "overall_risk", "v5", 0.9, T0),
        (2, "s2", "overall_risk", "v5", 0.1, T0),
        (3, "s1", "overall_risk", "vX", 0.1, None),  # undated, higher id: must not win
    ])
    d = _get(factory, "?axis=overall_risk")["overall_risk"]
    assert d["total_rows"] == 2 and d["band_counts"] == [1, 0, 0, 0, 1]


def test_scored_at_tie_goes_to_the_higher_id(factory):
    _add(factory, [
        (1, "s2", "overall_risk", "v5", 0.0, T0),
        (7, "s1", "overall_risk", "vB", 1.0, T0),
        (3, "s1", "overall_risk", "vA", 0.0, T0),
    ])
    d = _get(factory, "?axis=overall_risk")["overall_risk"]
    assert d["total_rows"] == 2 and d["band_counts"] == [1, 0, 0, 0, 1]


def test_newest_row_without_p_top_is_not_replaced_by_an_older_row(factory):
    _add(factory, [
        (1, "s1", "overall_risk", "v5", None, T0 + timedelta(days=1)),
        (2, "s2", "overall_risk", "v5", 0.0, T0),
        (3, "s3", "overall_risk", "v5", 1.0, T0),
        (4, "s1", "overall_risk", "v3", 0.5, T0),
    ])
    d = _get(factory, "?axis=overall_risk")["overall_risk"]
    assert d["total_rows"] == 2 and d["band_counts"] == [1, 0, 0, 0, 1]


def test_armed_allowlist_keeps_an_unserved_newer_version_out(factory, monkeypatch):
    _add(factory, [
        (1, "s1", "overall_risk", "v5", 0.0, T0),
        (2, "s2", "overall_risk", "v5", 1.0, T0),
        (3, "s1", "overall_risk", "probe", 1.0, T0 + timedelta(days=1)),
    ])
    assert _get(factory, "?axis=overall_risk")["overall_risk"]["band_counts"] == [0, 0, 0, 0, 2]
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v5")
    d = _get(factory, "?axis=overall_risk")["overall_risk"]
    assert d["total_rows"] == 2 and d["band_counts"] == [1, 0, 0, 0, 1]


def _reference(rows, axis, k):
    newest = {}
    for i, sid, a, mv, p, at in rows:
        if a != axis:
            continue
        key = (at is not None, at or datetime.min, i)
        if sid not in newest or key > newest[sid][0]:
            newest[sid] = (key, p)
    ps = [p for _, p in newest.values() if p is not None]
    lo, hi = min(ps), max(ps)
    w = (hi - lo) / k
    edges = [lo + j * w for j in range(k + 1)]
    counts = [0] * k
    for p in ps:
        b = next((j for j in range(k - 1) if edges[j] <= p < edges[j + 1]), k - 1)
        counts[b] += 1
    return {"total_rows": len(ps), "band_edges": edges, "band_counts": counts}


@pytest.mark.parametrize("k", [1, 2, 5, 7, 50])
def test_matches_a_brute_force_reference_including_scores_on_edges(factory, k):
    rnd = random.Random(k)
    rows, i = [], 0
    grid = [j / 20 for j in range(21)]  # many scores sit exactly on band edges
    for s in range(120):
        for v in range(rnd.randint(1, 3)):
            i += 1
            at = None if rnd.random() < 0.1 else T0 + timedelta(hours=rnd.randint(0, 5))
            p = None if rnd.random() < 0.05 else rnd.choice(grid)
            rows.append((i, f"s{s}", "overall_risk", f"v{v}", p, at))
    rnd.shuffle(rows)
    _add(factory, rows)
    got = _get(factory, f"?axis=overall_risk&band_count={k}")["overall_risk"]
    want = _reference(rows, "overall_risk", k)
    assert got["total_rows"] == want["total_rows"]
    assert got["band_counts"] == want["band_counts"]
    assert got["band_edges"] == pytest.approx(want["band_edges"])


def test_snapshot_computed_before_r11_205_is_not_served(factory):
    _history(factory)
    with factory() as s:  # an all-rows snapshot as the pre-fix refresher wrote it
        stale_basis = {"axes": {a: {"total_rows": 5, "band_edges": [0.1, 0.26, 0.42, 0.58, 0.74, 0.9],
                                    "band_counts": [1, 2, 1, 0, 1]} for a in dist.AXES}}
        s.add(FreshnessStat(surface="axis_distribution", payload=stale_basis, computed_at=datetime.utcnow()))
        s.commit()
    assert _get(factory)["overall_risk"]["total_rows"] == 3


def test_warm_snapshot_serves_the_newest_pick(factory):
    _history(factory)
    assert dist._snapshot.refresh_if_stale(force=True) is True, dist._snapshot._last_error
    with factory() as s:
        assert s.get(FreshnessStat, "axis_distribution").payload.get("basis") == dist.BASIS
    d = _get(factory)
    assert d["overall_risk"]["total_rows"] == 3 and d["overall_risk"]["band_counts"] == [1, 0, 1, 0, 1]
    assert d["auth_strength"]["total_rows"] == 0


def test_postgres_order_puts_undated_rows_last():
    """SQLite already sorts NULL last under DESC, so the case above cannot catch a pick that
    drops the IS NULL key; Postgres sorts NULL FIRST under DESC, where an undated row would win."""
    from sqlalchemy.dialects import postgresql
    pg = str(dist._newest(["overall_risk"]).select().compile(dialect=postgresql.dialect())).lower()
    order = pg.split("order by", 1)[1].split(")", 1)[0]
    assert order.index("scored_at is null") < order.index("scored_at desc") < order.index(".id desc")


def test_a_recent_old_basis_snapshot_is_replaced_on_the_first_refresh(factory):
    """Red-team catch: the refresher judged freshness by computed_at alone, so the pre-deploy
    all-rows snapshot read as fresh for up to SNAPSHOT_REFRESH_SECONDS (6h) and every default
    request ran live meanwhile. An old-basis row is stale whatever its age."""
    _history(factory)
    with factory() as s:
        s.add(FreshnessStat(surface="axis_distribution", computed_at=datetime.utcnow(),
                            payload={"axes": {a: {"total_rows": 0, "band_edges": [0.0] * 6,
                                                  "band_counts": [0] * 5} for a in dist.AXES}}))
        s.commit()
    assert dist._snapshot.refresh_if_stale() is True, dist._snapshot._last_error
    with factory() as s:
        assert s.get(FreshnessStat, "axis_distribution").payload.get("basis") == dist.BASIS
    assert dist._snapshot.refresh_if_stale() is False  # now current and recent: left alone


def test_snapshots_without_is_current_keep_the_age_only_rule(factory):
    from app.read_surface_guard import SharedSnapshot
    calls = []
    snap = SharedSnapshot("probe_surface", lambda db: calls.append(1) or {"x": 1}, factory,
                          advisory_lock_key=1)
    assert snap.refresh_if_stale() is True and snap.refresh_if_stale() is False and calls == [1]
