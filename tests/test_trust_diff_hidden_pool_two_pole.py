"""r11-319 two-pole: trust-diff must not store or serve the tier of a hidden pool listing.

The held-back agent-payments pool (served_tier.is_hidden) keeps a stale pre-recalibration
registry tier that every per-server surface withholds. query_membership stored
{server_id: registry risk_tier}, so snapshots, diffs and the PerspectiveEvent rows queued
from them carried that label, and GET /perspectives/{id}/events served it to any signed-in
user. Prod RO 2026-12-27 (main 3d81a0c98d): all 5 perspectives' latest snapshots held 1,922
hidden members with their tier; 10,405 queued events carried one; 7 sat in the served
200-event window. And with r11-315 (label views leave hidden listings out) served, the next
cycle would have queued ~1,922 `left` events whose old_tier is the withheld label.

Pole A (this branch): every test passes.
Pole B (origin/main 3d81a0c98d): the hidden-tier tests fail; the control tests (ordinary
listings, a hybrid-released pool listing, an empty pool) pass on both poles.
"""
import pathlib
import sys
from datetime import datetime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import (Base, McpLlmAxisScore, McpServerRegistry as R, PerspectiveEvent,
                        PerspectiveSnapshot)
from verdict_breakdown_api import Principal, get_principal
import perspective_diff_service as mod
import perspective_query_api as PQ
from perspective_model import create_perspective

T0 = datetime(2026, 12, 20, 10, 0, 0)
_ids = iter(range(1, 100_000))


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    s = TS()
    s.add_all([
        R(server_id="ord1", name="plain-tool", risk_tier="HIGH", verdict="HIGH",
          registry_source="github"),
        # hidden pool listing: x402 in the name, no hybrid score -> its tier is withheld
        R(server_id="hid1", name="x402-pay-mcp", risk_tier="CRITICAL", verdict="CRITICAL",
          registry_source="github"),
        # released pool listing: its page serves the hybrid version -> tier shown
        R(server_id="rel1", name="x402-hybrid-mcp", risk_tier="MEDIUM", verdict="MEDIUM",
          registry_source="github"),
    ])
    for sid, mv in (("ord1", "v3.4"), ("hid1", "v3.4"), ("rel1", "v6c_x402_hybrid")):
        s.add(McpLlmAxisScore(id=next(_ids), server_id=sid, axis_name="overall_risk",
                              label="HIGH", model_version=mv, scored_at=T0))
    s.commit()

    def _sess():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app = FastAPI()
    app.include_router(mod.router)
    app.dependency_overrides[get_session] = _sess
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="u", role="public")
    # the cached exact set, as the warm web process holds it
    monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get", lambda: frozenset({"hid1"}))
    yield s, TestClient(app)
    s.close()


def _old_snapshot(s, pid, membership, at=T0):
    """A snapshot as main stored it (registry tiers, hidden members included)."""
    s.add(PerspectiveSnapshot(perspective_id=pid, taken_at=at, membership=membership))
    s.commit()


def _events(s, pid):
    return list(s.query(PerspectiveEvent).filter_by(perspective_id=pid))


def test_snapshot_does_not_store_hidden_tier(env):
    s, _ = env
    p = create_perspective(s, "github", {"registry_source": ["github"]}, "admin_1")
    snap = mod.snapshot_perspective(s, p.id)
    m = snap.membership
    assert set(m) == {"ord1", "hid1", "rel1"}, m      # non-label view: still a member
    assert m["hid1"] is None, m                       # ... with its tier withheld


def test_label_view_hidden_member_not_left_with_withheld_old_tier(env):
    s, _ = env
    p = create_perspective(s, "high", {"risk_tier": ["HIGH", "CRITICAL"]}, "admin_1")
    _old_snapshot(s, p.id, {"ord1": "HIGH", "hid1": "CRITICAL"})
    d = mod.diff_perspective(s, p.id, queue_events=True)
    assert "hid1" not in d["left"], d
    assert all(e.old_tier != "CRITICAL" and e.new_tier != "CRITICAL" for e in _events(s, p.id))


def test_non_label_view_stale_hidden_tier_change_queues_nothing(env):
    s, _ = env
    p = create_perspective(s, "github", {"registry_source": ["github"]}, "admin_1")
    _old_snapshot(s, p.id, {"ord1": "HIGH", "hid1": "HIGH", "rel1": "MEDIUM"})
    d = mod.diff_perspective(s, p.id, queue_events=True)
    assert d["tier_changed"] == [], d                 # main: hid1 HIGH -> CRITICAL
    assert _events(s, p.id) == []


def test_get_events_withholds_hidden_tiers_queued_before(env):
    s, c = env
    p = create_perspective(s, "github", {"registry_source": ["github"]}, "admin_1")
    for sid, old, new in (("hid1", "HIGH", "CRITICAL"), ("ord1", "MEDIUM", "HIGH"),
                          ("rel1", "LOW", "MEDIUM")):
        s.add(PerspectiveEvent(perspective_id=p.id, server_id=sid, change_type="tier_changed",
                               old_tier=old, new_tier=new, created_at=T0))
    s.commit()
    ev = {e["server_id"]: e for e in c.get(f"/api/perspectives/{p.id}/events").json()["events"]}
    assert ev["hid1"]["old_tier"] is None and ev["hid1"]["new_tier"] is None, ev["hid1"]
    assert (ev["ord1"]["old_tier"], ev["ord1"]["new_tier"]) == ("MEDIUM", "HIGH")   # control
    assert (ev["rel1"]["old_tier"], ev["rel1"]["new_tier"]) == ("LOW", "MEDIUM")    # released


def test_get_events_withholds_even_on_a_cold_process(env, monkeypatch):
    s, c = env
    monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get", lambda: None)   # cache not known
    p = create_perspective(s, "github", {"registry_source": ["github"]}, "admin_1")
    s.add(PerspectiveEvent(perspective_id=p.id, server_id="hid1", change_type="entered",
                           new_tier="CRITICAL", created_at=T0))
    s.commit()
    ev = c.get(f"/api/perspectives/{p.id}/events").json()["events"]
    assert ev[0]["new_tier"] is None, ev


def test_get_diff_cold_process_is_503_not_withheld_tiers(env, monkeypatch):
    s, c = env
    p = create_perspective(s, "github", {"registry_source": ["github"]}, "admin_1")
    _old_snapshot(s, p.id, {"ord1": "HIGH", "hid1": "HIGH", "rel1": "MEDIUM"})
    monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get", lambda: None)
    r = c.get(f"/api/perspectives/{p.id}/diff")
    assert r.status_code == 503 and r.headers.get("retry-after") == "30", r.status_code


def test_queueing_diff_on_cold_process_reads_the_pool_itself(env, monkeypatch):
    s, _ = env
    monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get", lambda: None)
    p = create_perspective(s, "github", {"registry_source": ["github"]}, "admin_1")
    _old_snapshot(s, p.id, {"ord1": "HIGH", "hid1": "HIGH", "rel1": "MEDIUM"})
    d = mod.diff_perspective(s, p.id, queue_events=True)
    assert d["tier_changed"] == [], d


# ---- controls: unchanged on both poles -------------------------------------------------

def test_control_ordinary_and_released_changes_still_alert(env):
    s, c = env
    p = create_perspective(s, "github", {"registry_source": ["github"]}, "admin_1")
    _old_snapshot(s, p.id, {"ord1": "LOW", "rel1": "LOW"})
    d = c.get(f"/api/perspectives/{p.id}/diff?sample=1000").json()
    ch = {x["server_id"]: (x["old"], x["new"]) for x in d["tier_changed"]}
    assert ch == {"ord1": ("LOW", "HIGH"), "rel1": ("LOW", "MEDIUM")}, d


def test_control_empty_pool_membership_unchanged(env, monkeypatch):
    s, _ = env
    monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get", lambda: frozenset())
    p = create_perspective(s, "github", {"registry_source": ["github"]}, "admin_1")
    m = PQ.query_membership(s, {"registry_source": ["github"]})
    assert m == {"ord1": "HIGH", "hid1": "CRITICAL", "rel1": "MEDIUM"}


def test_timeline_withholds_hidden_tiers_queued_before(env):
    # red-team r11-319: the sibling mounted route GET /perspectives/{id}/timeline (limit up
    # to 1000, keyset cursor) served the same rows.
    s, _ = env
    import server_perspective_change_timeline_api as TL
    app = FastAPI()
    app.include_router(TL.router)

    def _sess():
        yield s
    app.dependency_overrides[get_session] = _sess
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="u", role="public")
    p = create_perspective(s, "github", {"registry_source": ["github"]}, "admin_1")
    for sid, new in (("hid1", "CRITICAL"), ("ord1", "HIGH")):
        s.add(PerspectiveEvent(perspective_id=p.id, server_id=sid, change_type="entered",
                               new_tier=new, created_at=T0))
    s.commit()
    ev = {e["server_id"]: e for e in
          TestClient(app).get(f"/perspectives/{p.id}/timeline?limit=1000").json()["events"]}
    assert ev["hid1"]["new_tier"] is None, ev["hid1"]
    assert ev["ord1"]["new_tier"] == "HIGH"                                   # control


def test_cadence_run_fails_closed_when_the_pool_read_fails(env, monkeypatch):
    # a failed hidden pool read must fail the run (no events, no snapshot) and free the lock
    s, _ = env
    import app.db as app_db
    import cadence_admin_api as CA
    from app.models import CadenceJobRun
    monkeypatch.setattr(app_db, "SessionLocal", sessionmaker(bind=s.get_bind()))
    p = create_perspective(s, "github", {"registry_source": ["github"]}, "admin_1")
    _old_snapshot(s, p.id, {"ord1": "LOW", "hid1": "HIGH"})
    n_snap = s.query(PerspectiveSnapshot).count()

    def boom(*a, **k):
        raise RuntimeError("pool read failed")
    monkeypatch.setattr(PQ, "hidden_pool_ids", boom, raising=False)
    monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get", boom)
    rid = CA._start_run(s, CA.JOB_SNAPSHOTS).id
    CA._run_snapshots(rid)
    s.expire_all()
    row = s.get(CadenceJobRun, rid)
    assert row.status == "failed", (row.status, row.detail)
    assert _events(s, p.id) == [] and s.query(PerspectiveSnapshot).count() == n_snap
    assert CA._acquire(s, CA.JOB_SNAPSHOTS) is True                 # lock released
    CA._release(s, CA.JOB_SNAPSHOTS)
