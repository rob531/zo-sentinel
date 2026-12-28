"""HTTP surface for the dispute resolution notes API."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpScoreDispute

from .logic import resolution_hygiene


router = APIRouter(prefix="/api", tags=["disputes"])


class ResolutionStatus(BaseModel):
    status: str
    count: int
    with_admin_note: int
    with_public_reason: int
    with_explanation: int
    resolved: int
    mean_resolution_hours: float | None


class ResolutionNotesResponse(BaseModel):
    total_disputes: int
    statuses: list[ResolutionStatus]


@router.get(
    "/disputes/resolution-notes",
    response_model=ResolutionNotesResponse,
)
def get_resolution_notes(
    db: Session = Depends(get_session),
) -> ResolutionNotesResponse:
    result: Any = resolution_hygiene(db)

    if isinstance(result, dict) and "statuses" in result:
        return ResolutionNotesResponse.model_validate(result)

    statuses = list(result)
    return ResolutionNotesResponse(
        total_disputes=sum(int(row["count"]) for row in statuses),
        statuses=[ResolutionStatus.model_validate(row) for row in statuses],
    )


def _run_self_test() -> None:
    """Exercise the endpoint against a temporary SQLite-backed session."""
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with testing_session() as session:
        session.add_all(
            [
                McpScoreDispute(
                    id=1,
                    server_id=1,
                    submitted_by=1,
                    proposed_overall_risk=0.5,
                    proposed_axes=[],
                    reason_category="general",
                    explanation="An open dispute.",
                    status="OPEN",
                    created_at=now,
                ),
                McpScoreDispute(
                    id=2,
                    server_id=1,
                    submitted_by=1,
                    proposed_overall_risk=0.5,
                    proposed_axes=[],
                    reason_category="general",
                    explanation="A resolved dispute.",
                    status="RESOLVED",
                    admin_note="Reviewed internally.",
                    public_reason="Resolved after review.",
                    created_at=now - timedelta(hours=4),
                    resolved_at=now,
                ),
                McpScoreDispute(
                    id=3,
                    server_id=1,
                    submitted_by=1,
                    proposed_overall_risk=0.5,
                    proposed_axes=[],
                    reason_category="general",
                    explanation="Another resolved dispute.",
                    status="RESOLVED",
                    created_at=now - timedelta(hours=2),
                    resolved_at=now,
                ),
            ]
        )
        session.commit()

    application = FastAPI()
    application.include_router(router)

    def override_get_session():
        with testing_session() as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session

    with TestClient(application) as client:
        response = client.get("/api/disputes/resolution-notes")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_disputes"] == 3
        resolved = next(row for row in payload["statuses"] if row["status"] == "RESOLVED")
        assert resolved["count"] == 2
        assert resolved["with_admin_note"] == 1
        assert resolved["mean_resolution_hours"] is not None

    print("PASS")


if __name__ == "__main__":
    _run_self_test()