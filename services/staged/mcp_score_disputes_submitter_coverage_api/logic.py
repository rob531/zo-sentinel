"""Data and computation layer for score-dispute submitter coverage."""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


def compute_submitter_coverage(
    db_session: Session, status: Optional[str] = None
) -> dict:
    """Return dispute totals grouped by submitter, newest status filter optional."""
    statement = select(
        McpScoreDispute.submitted_by,
        func.count(McpScoreDispute.id).label("disputes"),
        func.sum(
            case(
                (McpScoreDispute.status != "RESOLVED", 1),
                else_=0,
            )
        ).label("open_disputes"),
    )
    if status is not None:
        statement = statement.where(McpScoreDispute.status == status)

    statement = statement.group_by(McpScoreDispute.submitted_by).order_by(
        func.count(McpScoreDispute.id).desc(),
        McpScoreDispute.submitted_by.asc(),
    )

    rows = db_session.execute(statement).all()
    submitters: List[Dict[str, object]] = [
        {
            "submitted_by": str(submitted_by),
            "disputes": int(disputes),
            "open_disputes": int(open_disputes or 0),
        }
        for submitted_by, disputes, open_disputes in rows
    ]

    return {
        "total": sum(int(row["disputes"]) for row in submitters),
        "distinct_submitters": len(submitters),
        "submitters": submitters,
    }


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from pydantic import BaseModel
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    class SubmitterCoverageItem(BaseModel):
        submitted_by: str
        disputes: int
        open_disputes: int

    class SubmitterCoverageResponse(BaseModel):
        total: int
        distinct_submitters: int
        submitters: List[SubmitterCoverageItem]

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                McpScoreDispute(
                    id=1,
                    server_id=1,
                    submitted_by="analyst-a",
                    proposed_overall_risk=5.0,
                    reason_category="test",
                    explanation="First test dispute",
                    status="OPEN",
                ),
                McpScoreDispute(
                    id=2,
                    server_id=1,
                    submitted_by="analyst-a",
                    proposed_overall_risk=6.0,
                    reason_category="test",
                    explanation="Second test dispute",
                    status="RESOLVED",
                ),
                McpScoreDispute(
                    id=3,
                    server_id=1,
                    submitted_by="analyst-b",
                    proposed_overall_risk=7.0,
                    reason_category="test",
                    explanation="Third test dispute",
                    status="OPEN",
                ),
            ]
        )
        session.commit()

        local_app = FastAPI()

        @local_app.get(
            "/api/disputes/submitter-coverage",
            response_model=SubmitterCoverageResponse,
        )
        def submitter_coverage(
            db_session: Session = Depends(get_session),
        ) -> dict:
            return compute_submitter_coverage(db_session)

        local_app.dependency_overrides[get_session] = lambda: session

        with TestClient(local_app) as client:
            response = client.get("/api/disputes/submitter-coverage")

        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert payload["distinct_submitters"] == 2
        assert payload["submitters"][0]["submitted_by"] == "analyst-a"
        assert payload["submitters"][0]["disputes"] == 2
        assert payload["submitters"][0]["open_disputes"] == 1

    test_engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()