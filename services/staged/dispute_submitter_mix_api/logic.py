from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


RESOLVED_STATUSES = ("resolved", "closed", "dismissed", "rejected")
TOP_SUBMITTER_LIMIT = 50


class SubmitterRow(BaseModel):
    submitted_by: str
    disputes: int
    open: int


class SubmitterSummary(BaseModel):
    submitters: List[SubmitterRow]
    total_submitters: int
    total_disputes: int
    as_of: str


router = APIRouter()


def summarize_submitters(db: Session) -> Dict[str, Any]:
    """Return dispute counts by submitter using the real application model."""
    rows = db.execute(
        select(
            McpScoreDispute.submitted_by,
            func.count().label("disputes"),
            func.sum(
                case(
                    (
                        func.lower(McpScoreDispute.status).notin_(RESOLVED_STATUSES),
                        1,
                    ),
                    else_=0,
                )
            ).label("open"),
        )
        .group_by(McpScoreDispute.submitted_by)
        .order_by(
            func.count().desc(),
            McpScoreDispute.submitted_by.asc(),
        )
        .limit(TOP_SUBMITTER_LIMIT)
    ).all()

    total_disputes = int(
        db.execute(select(func.count()).select_from(McpScoreDispute)).scalar() or 0
    )
    total_submitters = int(
        db.execute(
            select(func.count(func.distinct(McpScoreDispute.submitted_by)))
        ).scalar()
        or 0
    )

    return {
        "submitters": [
            {
                "submitted_by": str(row.submitted_by),
                "disputes": int(row.disputes),
                "open": int(row.open or 0),
            }
            for row in rows
        ],
        "total_submitters": total_submitters,
        "total_disputes": total_disputes,
        "as_of": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/disputes/submitters", response_model=SubmitterSummary)
def dispute_submitters(db: Session = Depends(get_session)) -> Dict[str, Any]:
    return summarize_submitters(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(test_engine, checkfirst=True)
    TestingSession = sessionmaker(bind=test_engine)

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.include_router(router, prefix="/api")
    test_app.dependency_overrides[get_session] = override_get_session

    seed_rows = [
        ("analyst-a@example.org", "open"),
        ("analyst-a@example.org", "investigating"),
        ("analyst-a@example.org", "resolved"),
        ("analyst-b@example.org", "open"),
        ("analyst-b@example.org", "closed"),
        ("analyst-c@example.org", "open"),
        ("analyst-d@example.org", "rejected"),
    ]

    with TestingSession() as session:
        for index, (submitted_by, status) in enumerate(seed_rows, start=1):
            session.add(
                McpScoreDispute(
                    id=index,
                    server_id=1,
                    submitted_by=submitted_by,
                    status=status,
                    created_at=datetime.now(timezone.utc),
                    explanation="Test dispute",
                    proposed_overall_risk=0.5,
                    reason_category="test",
                )
            )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/disputes/submitters")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_disputes"] == len(seed_rows)
        assert payload["total_submitters"] == 4
        assert payload["submitters"][0]["submitted_by"] == "analyst-a@example.org"
        assert payload["submitters"][0]["disputes"] == 3
        assert payload["submitters"][0]["open"] == 2

    print("PASS")