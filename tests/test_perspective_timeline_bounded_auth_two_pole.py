"""r11-188 two-pole: GET /perspectives/{id}/timeline must be bounded and auth-gated.

Prod perspective_events holds 4,539,541 rows over 5 perspectives (largest 1,837,669),
and the route returned all of them in one unauthenticated response. Pole B (origin/main)
fails the auth, bound and cursor tests; pole A (the fix) passes them all. The ordering
invariance test passes on both (prod: 0 id-vs-created_at inversions over 4.54M rows).
"""
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpServerRegistry, PerspectiveEvent
from verdict_breakdown_api import Principal, get_principal
import server_perspective_change_timeline_api as mod

N = 450  # more than the default page (200), fewer than MAX_LIMIT (1000)


@pytest.fixture()
def env():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    s = TS()
    s.add(McpServerRegistry(server_id="s0", name="Zero"))
    t0 = datetime(2026, 7, 3)
    s.add_all([PerspectiveEvent(perspective_id="big", server_id=f"s{i % 7}", change_type="entered",
                                new_tier="HIGH", seen=False, created_at=t0 + timedelta(minutes=i))
               for i in range(N)])
    s.add(PerspectiveEvent(perspective_id="other", server_id="s0", change_type="left",
                           created_at=t0))
    s.commit(); s.close()

    def _sess():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app = FastAPI(); app.include_router(mod.router)
    app.dependency_overrides[get_session] = _sess
    return app, TestClient(app)


def _auth(app):
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="u", role="viewer")


def test_unauthenticated_is_refused(env):
    app, c = env
    r = c.get("/perspectives/big/timeline")
    assert r.status_code == 401, (r.status_code, len(r.json().get("events", [])))


def test_default_page_is_bounded(env):
    app, c = env; _auth(app)
    body = c.get("/perspectives/big/timeline").json()
    assert len(body["events"]) == 200, len(body["events"])
    assert body.get("next_before_id") is not None


def test_limit_out_of_range_rejected(env):
    app, c = env; _auth(app)
    assert c.get("/perspectives/big/timeline?limit=0").status_code == 422
    assert c.get("/perspectives/big/timeline?limit=1001").status_code == 422
    assert c.get("/perspectives/big/timeline?before_id=0").status_code == 422
    assert c.get(f"/perspectives/big/timeline?before_id={2**63}").status_code == 422


def test_keyset_walk_is_total_and_disjoint(env):
    app, c = env; _auth(app)
    seen, cursor, pages = [], None, 0
    while True:
        url = "/perspectives/big/timeline?limit=97" + (f"&before_id={cursor}" if cursor else "")
        body = c.get(url).json()
        seen += [e["id"] for e in body["events"]]
        pages += 1
        cursor = body.get("next_before_id")
        if cursor is None:
            break
        assert pages < 20
    assert len(seen) == N and len(set(seen)) == N, (len(seen), len(set(seen)))
    assert seen == sorted(seen, reverse=True)


def test_order_newest_first_and_scoped(env):
    """Invariance: both poles serve this perspective's events newest first."""
    app, c = env; _auth(app)
    ev = c.get("/perspectives/other/timeline").json()["events"]
    assert [e["change_type"] for e in ev] == ["left"]
    assert ev[0]["server_name"] == "Zero"
    first = c.get("/perspectives/big/timeline?limit=5").json()["events"]
    ts = [e["created_at"] for e in first]
    assert ts == sorted(ts, reverse=True)
