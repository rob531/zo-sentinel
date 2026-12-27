from fastapi import APIRouter, Depends, Query
from app.paging import MAX_OFFSET
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
from app.db import get_session
from app.rating_view import pool_safe_canonical
from app.models import McpLlmAxisScore
from app.rating_view import shown_scores
from sqlalchemy.orm import Session

router = APIRouter()

# A server's whole score history is read, then paged by pass. Prod 2026-12-25: max 28 rows
# per server (p99 21). The cap only bounds a pathological server; it is not a page size.
MAX_HISTORY_ROWS = 5000

AXES = ("overall_risk", "auth_strength", "capability_breadth", "data_sensitivity",
        "network_egress", "maintainer_trust", "exploit_surface")


class AxisSnapshot(BaseModel):
    # When the scoring pass ran, and which model(s) wrote it. Without these a reader saw
    # three undated snapshots from three different models as one score moving (r11-181).
    scored_at: Optional[datetime] = None
    model_versions: List[str] = []
    # An axis a scoring pass did not emit is None, not a 500.
    overall_risk: Optional[dict] = None
    auth_strength: Optional[dict] = None
    capability_breadth: Optional[dict] = None
    data_sensitivity: Optional[dict] = None
    network_egress: Optional[dict] = None
    maintainer_trust: Optional[dict] = None
    exploit_surface: Optional[dict] = None


class ScoringTimelineResponse(BaseModel):
    snapshots: List[AxisSnapshot]


@router.get("/servers/{server_id}/scoring-timeline", response_model=ScoringTimelineResponse)
def get_scoring_timeline(
    server_id: str,
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    db: Session = Depends(get_session),
):
    # An alias listing (server_identity: the same server listed by another directory) reads
    # its canonical's rows, as /s/{alias} (301), the badge, MCP get_assessment and (#19491)
    # /verdict_summary, /entity, scoring-consistency and risk_axes do (app/identity.py). On
    # prod 2026-12-26 this route answered all 13 sampled aliases with the alias row's own
    # (mostly empty) scores while the canonical was scored (r11-218). Fails open to the id.
    server_id = pool_safe_canonical(db, server_id)
    # GR-29 (2026-11-27): DB-direct. This used to POST its SQL to the factory
    # write_service on 127.0.0.1:8772, which is not in the Fly image, so on Fly the
    # route could only answer 500 (Errno 111). Same rows, parameterized ORM.
    q = db.query(McpLlmAxisScore).filter(McpLlmAxisScore.server_id == server_id)
    if start_date:
        q = q.filter(McpLlmAxisScore.scored_at >= start_date)
    if end_date:
        q = q.filter(McpLlmAxisScore.scored_at <= end_date)
    # id (the PK) breaks scored_at ties: one batch stamps all 7 axes with one
    # scored_at, so without it offset pages over a server's rows were not stable (r11-147).
    rows = (q.order_by(McpLlmAxisScore.scored_at.desc(), McpLlmAxisScore.id.desc())
             .limit(MAX_HISTORY_ROWS).all())

    # limit/offset count SNAPSHOTS (one scoring pass = one scored_at), not rows. They used
    # to go to SQL as a row LIMIT: one pass writes 7 rows, so the default limit=10 cut the
    # second pass to 3 axes and served overall_risk as None, i.e. "not emitted" (r11-181).
    # A server's history is a few passes, so its rows are read whole and paged here, after
    # shown_scores, so a pass the held-back filter hides never takes a page slot.
    snapshots: dict = {}
    for r in shown_scores(db, rows):
        if r.axis_name not in AXES:
            continue
        snap = snapshots.setdefault(r.scored_at, {"scored_at": r.scored_at, "model_versions": set()})
        snap[r.axis_name] = {"p_top": r.p_top, "label": r.label}
        if r.model_version:
            snap["model_versions"].add(r.model_version)

    page = list(snapshots.values())[offset:offset + limit]
    for snap in page:
        snap["model_versions"] = sorted(snap["model_versions"])
    return {"snapshots": [AxisSnapshot(**snap) for snap in page]}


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
    i = 1
    for day in (1, 2, 3):
        for ax in AXES:
            s.add(McpLlmAxisScore(id=i, server_id="test-server-1", axis_name=ax, label="LOW",
                                  p_top=0.1 * day, model_version=f"v{day}",
                                  scored_at=datetime(2023, 1, day)))
            i += 1
    s.add(McpLlmAxisScore(id=i, server_id="other", axis_name="overall_risk", label="HIGH",
                          model_version="v1", scored_at=datetime(2023, 1, 1)))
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
    r = c.get("/servers/test-server-1/scoring-timeline?limit=100")
    assert r.status_code == 200, r.text
    snaps = r.json()["snapshots"]
    assert len(snaps) == 3, snaps
    assert all(set(k for k in AXES if sn[k]) == set(AXES) for sn in snaps), snaps
    assert [sn["model_versions"] for sn in snaps] == [["v3"], ["v2"], ["v1"]], snaps
    assert snaps[0]["scored_at"].startswith("2023-01-03"), snaps
    # limit counts passes: the default (10) returns all 3 whole, limit=1 one whole pass.
    assert [sum(1 for k in AXES if sn[k]) for sn in c.get("/servers/test-server-1/scoring-timeline").json()["snapshots"]] == [7, 7, 7]
    one = c.get("/servers/test-server-1/scoring-timeline?limit=1&offset=1").json()["snapshots"]
    assert len(one) == 1 and one[0]["model_versions"] == ["v2"], one
    r = c.get("/servers/nobody/scoring-timeline")
    assert r.status_code == 200 and r.json()["snapshots"] == []
    print("PASS")
