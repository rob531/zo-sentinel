"""r11-189 two-pole: GET /api/perspectives/{id}/diff must return exact counts and a
bounded sample, not every changed server id.

Prod 2026-12-25: one snapshot cycle queued 84,537 events for one perspective (largest
membership 393,270), and the only consumer (perspective_tree_view.html) renders the
counts and the first 50 of each list. Pole B (origin/main) fails the bound / count /
range tests; pole A passes them all. The small-diff invariance test passes on both.
"""
import pathlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpServerRegistry as R
from verdict_breakdown_api import Principal, get_principal
import perspective_diff_service as mod
from perspective_model import create_perspective

N = 137  # entered after the snapshot: more than the default sample (50)


@pytest.fixture(autouse=True)
def _hidden_pool_known(monkeypatch):
    """r11-319: trust-diff needs the hidden pool set; known and empty here (no pool rows)."""
    import perspective_query_api as PQ
    if hasattr(PQ, "_HIDDEN_POOL_IDS"):
        monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get", lambda: frozenset())


@pytest.fixture()
def env():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    s = TS()
    s.add_all([R(server_id=f"base{i:03d}", risk_tier="HIGH", verdict="HIGH", registry_source="github")
               for i in range(5)])
    s.commit()
    big = create_perspective(s, "highs", {"risk_tier": ["HIGH"]}, "admin_1")
    mod.snapshot_perspective(s, big.id)
    s.add_all([R(server_id=f"new{i:03d}", risk_tier="HIGH", verdict="HIGH", registry_source="npm")
               for i in range(N)])
    s.get(R, "base000").risk_tier = "LOW"   # one leaves
    s.commit()
    pids = {"big": big.id}
    s.close()

    def _sess():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app = FastAPI(); app.include_router(mod.router)
    app.dependency_overrides[get_session] = _sess
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="u", role="public")
    return app, TestClient(app), pids


def test_default_response_is_bounded_with_exact_counts(env):
    _, c, p = env
    d = c.get(f"/api/perspectives/{p['big']}/diff").json()
    assert len(d["entered"]) == 50, len(d["entered"])
    assert d.get("entered_count") == N, d.get("entered_count")
    assert d.get("left_count") == 1 and d["left"] == ["base000"]
    assert d.get("truncated") is True


def test_sample_is_the_sorted_prefix(env):
    _, c, p = env
    full = sorted(f"new{i:03d}" for i in range(N))
    d = c.get(f"/api/perspectives/{p['big']}/diff?sample=7").json()
    assert d["entered"] == full[:7], d["entered"]
    d0 = c.get(f"/api/perspectives/{p['big']}/diff?sample=0").json()
    assert d0["entered"] == [] and d0.get("entered_count") == N


def test_sample_out_of_range_rejected(env):
    _, c, p = env
    assert c.get(f"/api/perspectives/{p['big']}/diff?sample=-1").status_code == 422
    assert c.get(f"/api/perspectives/{p['big']}/diff?sample=1001").status_code == 422


def test_small_diff_unchanged_and_404_kept(env):
    # invariance: when every list fits, the lists are the full diff (both poles).
    _, c, p = env
    d = c.get(f"/api/perspectives/{p['big']}/diff?sample=1000").json()
    assert len(d["entered"]) == N and d["left"] == ["base000"] and d["tier_changed"] == []
    assert d["baseline"] is False and d["live_count"] == N + 4
    assert c.get("/api/perspectives/nope/diff").status_code == 404


def test_tree_view_reads_exact_counts():
    html = (pathlib.Path(__file__).resolve().parents[1] / "perspective_tree_view.html").read_text(encoding="utf-8")
    assert "d.entered_count" in html and "d.tier_changed_count" in html
