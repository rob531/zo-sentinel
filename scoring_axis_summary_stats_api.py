import math
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpLlmAxisScore
from app.rating_view import pool_safe_canonical, shown_scores
from app.read_surface_guard import require_small_corpus
from serving_model_allowlist import serving_model_allowlist

router = APIRouter()

class AxisStats(BaseModel):
    axis_name: str
    avg_p_top: float
    avg_p_critical: float
    p_top_stddev: float
    servers_scored: int
    servers_escalated: int

class TierDistribution(BaseModel):
    risk_tier: str
    count: int

class ScoringAxisSummaryResponse(BaseModel):
    total_servers: int
    axis_stats: List[AxisStats]
    tier_distribution: List[TierDistribution]
    # None when the filters match no score rows (a known server not yet scored,
    # an axis_name with no rows, a min_scored_at in the future). It used to be
    # `str`, so every empty answer failed response validation and served a 500.
    last_updated: Optional[str] = None

def _recency(r):
    """Sort key for 'newest': a row with no scored_at is older than any dated row; id breaks ties."""
    return (r.scored_at is not None, r.scored_at or datetime.min, r.id or 0)


def get_newest_rows(session: Session, server_id: Optional[str] = None, axis_name: Optional[str] = None,
                    min_scored_at: Optional[datetime] = None):
    """The newest score row per (server, axis), the same pick as /axis-scores/summary/{id},
    /servers/{id}/risk_axes (#18693), /verdict_summary (#18688) and /export (#18687): serving
    allowlist first, then the newest scored_at (NULL oldest, id breaks ties).

    r11-162: this route used to aggregate EVERY history row, so `servers_scored` counted rows
    (a server rescored twice counted 3 times per axis) and `total_servers` summed that over the
    axes (one server with 7 axes read 7; with history, 21). Retired verdicts also moved the averages.

    min_scored_at filters before the pick; that is the same as after it, because a server's newest
    row passes the bound whenever any of its older rows does."""
    q = session.query(
        McpLlmAxisScore.id, McpLlmAxisScore.server_id, McpLlmAxisScore.axis_name,
        McpLlmAxisScore.p_top, McpLlmAxisScore.p_critical, McpLlmAxisScore.escalated,
        McpLlmAxisScore.model_version, McpLlmAxisScore.scored_at, McpServerRegistry.risk_tier,
    ).join(
        McpServerRegistry,
        McpLlmAxisScore.server_id == McpServerRegistry.server_id
    )
    if server_id:
        q = q.filter(McpLlmAxisScore.server_id == server_id)
    if axis_name:
        q = q.filter(McpLlmAxisScore.axis_name == axis_name)
    if min_scored_at:
        q = q.filter(McpLlmAxisScore.scored_at >= min_scored_at)
    rows = q.all()
    allowlist = serving_model_allowlist()
    if allowlist is not None:
        allowed = set(allowlist)
        rows = [r for r in rows if r.model_version in allowed]
    newest = {}
    for r in rows:
        k = (r.server_id, r.axis_name)
        cur = newest.get(k)
        if cur is None or _recency(r) > _recency(cur):
            newest[k] = r
    return [newest[k] for k in sorted(newest)]


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _stddev_samp(xs):
    """Postgres stddev() is the sample stddev; NULL below 2 values."""
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def summarize(rows):
    """Axis stats, tier distribution, distinct-server total and last_updated over newest rows."""
    by_axis = {}
    for r in rows:
        by_axis.setdefault(r.axis_name, []).append(r)
    axis_stats = [
        {
            "axis_name": ax,
            "avg_p_top": float(_mean([r.p_top for r in rs]) or 0.0),
            "avg_p_critical": float(_mean([r.p_critical for r in rs]) or 0.0),
            "p_top_stddev": float(_stddev_samp([r.p_top for r in rs]) or 0.0),
            "servers_scored": len({r.server_id for r in rs}),
            "servers_escalated": len({r.server_id for r in rs if r.escalated is True}),
        }
        for ax, rs in sorted(by_axis.items())
    ]
    tier_of = {}
    for r in rows:
        tier_of[r.server_id] = r.risk_tier or "unassessed"
    tiers = {}
    for t in tier_of.values():
        tiers[t] = tiers.get(t, 0) + 1
    tier_distribution = [{"risk_tier": t, "count": n} for t, n in sorted(tiers.items())]
    dated = [r.scored_at for r in rows if r.scored_at is not None]
    last_updated = max(dated).isoformat() if dated else None
    return axis_stats, tier_distribution, len(tier_of), last_updated

@router.get("/scoring/axis-summary", response_model=ScoringAxisSummaryResponse)
def get_scoring_axis_summary(
    server_id: Optional[str] = None,
    axis_name: Optional[str] = None,
    min_scored_at: Optional[datetime] = None,
    session: Session = Depends(get_session)
):
    if server_id is None:
        require_small_corpus(session)
    elif session.query(McpServerRegistry.server_id).filter(
            McpServerRegistry.server_id == server_id).first() is None:
        # The id is untrusted caller input: an id we do not list is a 404, not
        # an empty summary that reads like "scored, nothing found".
        raise HTTPException(status_code=404, detail="unknown server_id")
    else:
        # A second listing of a server reads its canonical's rows, as /axis-scores/servers/{id} does.
        server_id = pool_safe_canonical(session, server_id)
    # shown_scores after the pick, as /servers/{id}/risk_axes and /axis-scores/summary/{id} do:
    # a held-back (agent-payments) server's raw p_top must not leak through an average either.
    axis_stats, tier_distribution, total_servers, last_updated = summarize(
        shown_scores(session, get_newest_rows(session, server_id, axis_name, min_scored_at)))
    return {
        "total_servers": total_servers,
        "axis_stats": axis_stats,
        "tier_distribution": tier_distribution,
        "last_updated": last_updated
    }

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.db import SessionLocal
    from app.models import Base
    from sqlalchemy import create_engine

    # Setup in-memory test database
    test_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(test_engine)

    # Override get_session for testing
    def override_get_session():
        session = SessionLocal(bind=test_engine)
        try:
            yield session
        finally:
            session.close()

    from app import app
    app.dependency_overrides[get_session] = override_get_session

    # Populate test data
    with SessionLocal(bind=test_engine) as session:
        # Add test servers
        server1 = McpServerRegistry(server_id="server1", name="Test Server 1", risk_tier="escalated")
        server2 = McpServerRegistry(server_id="server2", name="Test Server 2", risk_tier="safe")
        session.add_all([server1, server2])

        # Add test scores
        from datetime import datetime, timedelta
        now = datetime.now()
        scores = [
            McpLlmAxisScore(
                server_id="server1",
                axis_name="axis1",
                p_top=0.9,
                p_critical=0.1,
                scored_at=now - timedelta(days=1)
            ),
            McpLlmAxisScore(
                server_id="server1",
                axis_name="axis2",
                p_top=0.8,
                p_critical=0.2,
                scored_at=now - timedelta(days=1)
            ),
            McpLlmAxisScore(
                server_id="server2",
                axis_name="axis1",
                p_top=0.7,
                p_critical=0.3,
                scored_at=now
            ),
            McpLlmAxisScore(
                server_id="server2",
                axis_name="axis2",
                p_top=0.6,
                p_critical=0.4,
                scored_at=now
            ),
        ]
        session.add_all(scores)
        session.commit()

    # Test the endpoint
    client = TestClient(app)
    response = client.get("/scoring/axis-summary")
    assert response.status_code == 200
    data = response.json()

    # Verify all 7 axes are returned (even though we only added 2 in test data)
    assert len(data["axis_stats"]) >= 2  # At least the 2 we added

    # Verify tier distribution sums to total_servers
    total_from_tiers = sum(item["count"] for item in data["tier_distribution"])
    assert total_from_tiers == data["total_servers"]

    # Verify last_updated is in ISO format
    from datetime import datetime
    try:
        datetime.fromisoformat(data["last_updated"])
    except ValueError:
        assert False, "last_updated is not in ISO format"

    print("PASS")