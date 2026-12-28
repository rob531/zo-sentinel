"""logic.py -- data/computation for score_dispute_status_backlog_api.

Provides a function that aggregates dispute rows by status, returning counts,
distinct server counts, distinct reason_category counts, and unresolved counts.
"""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.models import McpScoreDispute


def status_backlog(db: Session) -> Dict[str, List[Dict[str, int | str]]]:
    """Aggregate McpScoreDispute rows by status.

    Returns a dict with a single key ``"statuses"`` whose value is a list of
    mappings:

    {
        "status": <status>,
        "count": <total rows>,
        "servers": <distinct server_id count>,
        "reason_categories": <distinct reason_category count>,
        "unresolved": <rows where resolved_at IS NULL>,
    }
    """
    stmt = (
        select(
            McpScoreDispute.status,
            func.count().label("count"),
            func.count(distinct(McpScoreDispute.server_id)).label("servers"),
            func.count(distinct(McpScoreDispute.reason_category)).label(
                "reason_categories"
            ),
            func.sum(
                case((McpScoreDispute.resolved_at.is_(None), 1), else_=0)
            ).label("unresolved"),
        )
        .group_by(McpScoreDispute.status)
    )

    rows = db.execute(stmt).all()
    out: Dict[str, List[Dict[str, int | str]]] = {"statuses": []}
    for status, count, servers, reason_cats, unresolved in rows:
        out["statuses"].append(
            {
                "status": status,
                "count": int(count),
                "servers": int(servers),
                "reason_categories": int(reason_cats),
                "unresolved": int(unresolved) if unresolved is not None else 0,
            }
        )
    return out


if __name__ == "__main__":
    # Self‑test using an in‑memory SQLite DB.
    from datetime import datetime

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.db import Base

    # Create temporary engine and session.
    engine = create_engine("sqlite:///:memory:", future=True, echo=False)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)
    db = SessionLocal()

    # Seed test data: 4 disputes across 3 statuses, one resolved.
    disputes = [
        McpScoreDispute(
            id=1,
            server_id="s1",
            submitted_by="u1",
            proposed_overall_risk=1,
            proposed_axes="axis1",
            reason_category="cat1",
            explanation="explanation 1",
            status="open",
            created_at=datetime.utcnow(),
            resolved_at=None,
        ),
        McpScoreDispute(
            id=2,
            server_id="s2",
            submitted_by="u2",
            proposed_overall_risk=2,
            proposed_axes="axis2",
            reason_category="cat2",
            explanation="explanation 2",
            status="open",
            created_at=datetime.utcnow(),
            resolved_at=datetime.utcnow(),
        ),
        McpScoreDispute(
            id=3,
            server_id="s1",
            submitted_by="u3",
            proposed_overall_risk=3,
            proposed_axes="axis3",
            reason_category="cat1",
            explanation="explanation 3",
            status="closed",
            created_at=datetime.utcnow(),
            resolved_at=datetime.utcnow(),
        ),
        McpScoreDispute(
            id=4,
            server_id="s3",
            submitted_by="u4",
            proposed_overall_risk=4,
            proposed_axes="axis4",
            reason_category="cat3",
            explanation="explanation 4",
            status="pending",
            created_at=datetime.utcnow(),
            resolved_at=None,
        ),
    ]

    db.add_all(disputes)
    db.commit()

    result = status_backlog(db)

    # Basic contract assertions.
    assert isinstance(result, dict)
    assert "statuses" in result
    assert len(result["statuses"]) == 3

    open_entry = next(
        (s for s in result["statuses"] if s["status"] == "open"), None
    )
    assert open_entry is not None
    assert open_entry["count"] == 2
    assert open_entry["unresolved"] == 1

    print("PASS")