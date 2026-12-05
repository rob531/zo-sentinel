"""services/staged/score_dispute_ageing_rollup/logic.py

Data/computation layer for the *score_dispute_ageing_rollup* service.
Provides a single pure function that operates over a SQLAlchemy Session.
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session, Base
from app.models import McpScoreDispute


def _bucket_name(days: int) -> str:
    """Return the bucket label for a given age in days."""
    if days <= 2:
        return "0-2"
    if days <= 7:
        return "3-7"
    if days <= 14:
        return "8-14"
    if days <= 30:
        return "15-30"
    return "30+"


def score_dispute_ageing_rollup(
    db: Session, *, as_of: datetime | None = None
) -> Dict:
    """
    Return a dict matching the contract:

    {
        "as_of": ISO8601 timestamp,
        "total": int,
        "by_status": {status: int, ...},
        "ageing": [
            {"bucket": str, "count": int, "oldest_days": int},
            ...
        ],
        "by_reason_category": {category: int, ...}
    }

    * ``as_of`` – the moment against which ages are measured. If omitted,
      ``datetime.utcnow()`` is used.
    """
    as_of = (as_of or datetime.utcnow()).replace(tzinfo=timezone.utc)

    # ------------------------------------------------------------------ total
    total = db.scalar(select(func.count()).select_from(McpScoreDispute)) or 0

    # --------------------------------------------------------------- by_status
    rows = db.execute(
        select(McpScoreDispute.status, func.count())
        .group_by(McpScoreDispute.status)
    ).all()
    by_status: Dict[str, int] = {status or "unknown": int(cnt) for status, cnt in rows}

    # ---------------------------------------------------------- by_reason_category
    rows = db.execute(
        select(McpScoreDispute.reason_category, func.count())
        .group_by(McpScoreDispute.reason_category)
    ).all()
    by_reason_category: Dict[str, int] = {
        cat or "unknown": int(cnt) for cat, cnt in rows
    }

    # ------------------------------------------------------------------ ageing
    # fetch open disputes only
    open_rows = db.execute(
        select(McpScoreDispute.created_at).where(McpScoreDispute.status == "open")
    ).all()

    # initialise bucket aggregates
    bucket_counts: Dict[str, int] = {b: 0 for b in ("0-2", "3-7", "8-14", "15-30", "30+")}
    bucket_oldest: Dict[str, int] = {b: 0 for b in ("0-2", "3-7", "8-14", "15-30", "30+")}

    for (created_at,) in open_rows:
        # ensure timezone‑aware datetime for subtraction
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        age_days = (as_of - created_at).days
        bucket = _bucket_name(age_days)
        bucket_counts[bucket] += 1
        if age_days > bucket_oldest[bucket]:
            bucket_oldest[bucket] = age_days

    ageing: List[Dict] = [
        {"bucket": b, "count": bucket_counts[b], "oldest_days": bucket_oldest[b]}
        for b in ("0-2", "3-7", "8-14", "15-30", "30+")
    ]

    return {
        "as_of": as_of.isoformat(),
        "total": int(total),
        "by_status": by_status,
        "ageing": ageing,
        "by_reason_category": by_reason_category,
    }


# --------------------------------------------------------------------------- #
# __main__ self‑test -------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    import json

    # ------------------------------------------------------------------- setup
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def get_test_session() -> Session:
        with SessionLocal() as s:
            yield s

    app = FastAPI()
    app.dependency_overrides[get_session] = get_test_session

    # --------------------------------------------------------------- seed data
    now = datetime.utcnow().replace(tzinfo=timezone.utc)

    def add_dispute(**kwargs):
        dispute = McpScoreDispute(
            id=kwargs["id"],
            server_id=kwargs["server_id"],
            submitted_by=kwargs["submitted_by"],
            proposed_overall_risk=kwargs["proposed_overall_risk"],
            proposed_axes=kwargs["proposed_axes"],
            reason_category=kwargs["reason_category"],
            explanation=kwargs["explanation"],
            status=kwargs["status"],
            admin_note=kwargs.get("admin_note"),
            created_at=kwargs["created_at"],
            resolved_at=kwargs.get("resolved_at"),
        )
        return dispute

    with SessionLocal() as s:
        disputes = [
            # open, age 1 day
            add_dispute(
                id=1,
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.1,
                proposed_axes=json.dumps({}),
                reason_category="catA",
                explanation="ex1",
                status="open",
                created_at=now - timedelta(days=1),
            ),
            # open, age 5 days
            add_dispute(
                id=2,
                server_id=2,
                submitted_by=2,
                proposed_overall_risk=0.2,
                proposed_axes=json.dumps({}),
                reason_category="catA",
                explanation="ex2",
                status="open",
                created_at=now - timedelta(days=5),
            ),
            # open, age 40 days
            add_dispute(
                id=3,
                server_id=3,
                submitted_by=3,
                proposed_overall_risk=0.3,
                proposed_axes=json.dumps({}),
                reason_category="catA",
                explanation="ex3",
                status="open",
                created_at=now - timedelta(days=40),
            ),
            # open, different reason_category, age 10 days
            add_dispute(
                id=4,
                server_id=4,
                submitted_by=4,
                proposed_overall_risk=0.4,
                proposed_axes=json.dumps({}),
                reason_category="catB",
                explanation="ex4",
                status="open",
                created_at=now - timedelta(days=10),
            ),
            # resolved dispute
            add_dispute(
                id=5,
                server_id=5,
                submitted_by=5,
                proposed_overall_risk=0.5,
                proposed_axes=json.dumps({}),
                reason_category="catA",
                explanation="ex5",
                status="resolved",
                created_at=now - timedelta(days=20),
                resolved_at=now - timedelta(days=2),
            ),
        ]
        s.add_all(disputes)
        s.commit()

    # --------------------------------------------------------------- run test
    with SessionLocal() as db:
        result = score_dispute_ageing_rollup(db, as_of=now)

    # ------------------------------- assertions per acceptance spec
    assert result["total"] == 5, "total count mismatch"
    open_count = sum(b["count"] for b in result["ageing"])
    assert open_count == 4, "open disputes count mismatch"
    assert "open" in result["by_status"], "missing open status"
    assert "resolved" in result["by_status"], "missing resolved status"
    required_keys = {"as_of", "total", "by_status", "ageing", "by_reason_category"}
    assert required_keys.issubset(result.keys()), "missing response keys"

    print("PASS")