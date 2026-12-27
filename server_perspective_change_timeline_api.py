"""GET /perspectives/{perspective_id}/timeline -- a perspective's change events.

GR-29 (2026-11-27): rewritten DB-direct. perspective_events is a Postgres table
(app.models.PerspectiveEvent); the previous version POSTed a query for it to the
factory write_service on 127.0.0.1:8772, which is not in the Fly image, and took an
un-injectable `write_service` handler argument that FastAPI read as a REQUIRED query
parameter -- so the route answered 422 without it and 500 with it.

r11-188 (2026-12-25): the route returned EVERY event of a perspective in one
unauthenticated response. On prod perspective_events holds 4,539,541 rows over 5
perspectives (the largest 1,837,669), so one GET materialised millions of ORM rows.
It is now bounded (limit 1..1000, default 200, newest first) with a keyset cursor
(before_id = the last page's next_before_id; ids are the PK, so the walk is total)
and it requires the same (Clerk) bearer principal as its sibling
GET /api/perspectives/{perspective_id}/events and the rest of the perspective family.
"""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, PerspectiveEvent
from verdict_breakdown_api import Principal, get_principal

router = APIRouter()


class PerspectiveEventResponse(BaseModel):
    id: int
    server_id: str
    server_name: str
    change_type: str
    old_tier: Optional[str] = None
    new_tier: Optional[str] = None
    seen: bool
    created_at: Optional[datetime] = None


class TimelineResponse(BaseModel):
    perspective_id: str
    events: List[PerspectiveEventResponse]
    limit: int = 200
    next_before_id: Optional[int] = None


def fetch_server_names(server_ids: List[str], session: Session) -> dict:
    if not server_ids:
        return {}
    stmt = select(McpServerRegistry.server_id, McpServerRegistry.name).where(
        McpServerRegistry.server_id.in_(server_ids))
    return {row[0]: row[1] for row in session.execute(stmt).fetchall()}


MAX_LIMIT = 1000


@router.get("/perspectives/{perspective_id}/timeline", response_model=TimelineResponse)
def get_timeline(perspective_id: str,
                 limit: int = Query(200, ge=1, le=MAX_LIMIT),
                 before_id: Optional[int] = Query(None, ge=1, le=2**63 - 1),
                 session: Session = Depends(get_session),
                 principal: Principal = Depends(get_principal)):
    # Keyset on the PK: newest-first by id. created_at is not unique (and not the
    # insert order a cursor can rely on), so a created_at-keyed page could repeat
    # or skip rows; id is unique, so successive pages are a total, disjoint walk.
    stmt = select(PerspectiveEvent).where(PerspectiveEvent.perspective_id == perspective_id)
    if before_id is not None:
        stmt = stmt.where(PerspectiveEvent.id < before_id)
    rows = session.execute(
        stmt.order_by(PerspectiveEvent.id.desc()).limit(limit + 1)
    ).scalars().all()
    more = len(rows) > limit
    rows = rows[:limit]
    names = fetch_server_names(sorted({r.server_id for r in rows}), session)
    # r11-319: never serve a hidden pool listing's withheld tier (events queued before the
    # trust-diff fix stored it); same exact per-page check as GET /api/perspectives/{id}/events.
    from perspective_diff_service import mask_event_tiers
    _t = mask_event_tiers(session, rows)
    return TimelineResponse(
        perspective_id=perspective_id,
        events=[
            PerspectiveEventResponse(
                id=r.id,
                server_id=r.server_id,
                server_name=names.get(r.server_id) or f"server_{r.server_id}",
                change_type=r.change_type,
                old_tier=_t(r, r.old_tier),
                new_tier=_t(r, r.new_tier),
                seen=bool(r.seen),
                created_at=r.created_at,
            )
            for r in rows
        ],
        limit=limit,
        next_before_id=rows[-1].id if more else None,
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    s = TS()
    s.add(McpServerRegistry(server_id="10", name="Test Server Alpha"))
    s.add_all([
        PerspectiveEvent(perspective_id="p1", server_id="10", change_type="tier_changed",
                         old_tier="basic", new_tier="premium", seen=False,
                         created_at=datetime(2024, 1, 15, 10)),
        PerspectiveEvent(perspective_id="p1", server_id="11", change_type="entered",
                         new_tier="basic", seen=True, created_at=datetime(2024, 1, 14, 9)),
        PerspectiveEvent(perspective_id="p2", server_id="10", change_type="left",
                         created_at=datetime(2024, 1, 16)),
    ])
    s.commit(); s.close()

    def _override():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app = FastAPI(); app.include_router(router)
    app.dependency_overrides[get_session] = _override
    c = TestClient(app)
    assert c.get("/perspectives/p1/timeline").status_code == 401  # no bearer -> refused
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="u", role="admin")
    r = c.get("/perspectives/p1/timeline")
    assert r.status_code == 200, r.text
    ev = r.json()["events"]
    assert [e["server_id"] for e in ev] == ["11", "10"], ev  # newest id first
    assert ev[1]["server_name"] == "Test Server Alpha" and ev[0]["server_name"] == "server_11"
    assert r.json()["next_before_id"] is None
    p1 = c.get("/perspectives/p1/timeline?limit=1").json()
    assert len(p1["events"]) == 1 and p1["next_before_id"] == p1["events"][0]["id"], p1
    p2 = c.get(f"/perspectives/p1/timeline?limit=1&before_id={p1['next_before_id']}").json()
    assert [e["id"] for e in p1["events"] + p2["events"]] == [e["id"] for e in ev], (p1, p2)
    assert p2["next_before_id"] is None
    assert c.get("/perspectives/p1/timeline?limit=0").status_code == 422
    assert c.get("/perspectives/p1/timeline?limit=1001").status_code == 422
    assert c.get("/perspectives/none/timeline").json()["events"] == []
    print("PASS")
