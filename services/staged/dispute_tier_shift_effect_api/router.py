"""HTTP surface for the dispute tier-shift effect service."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry

from .logic import summarise_disputes


router = APIRouter(prefix="/api/disputes", tags=["disputes"])


class StatusSummary(BaseModel):
    status: str
    count: int
    tier_mismatch: int
    avg_proposed_axes: float


class ReasonSummary(BaseModel):
    reason_category: str
    count: int
    tier_mismatch: int


class Totals(BaseModel):
    disputes: int
    tier_mismatch: int


class TierShiftEffectResponse(BaseModel):
    by_status: list[StatusSummary]
    by_reason: list[ReasonSummary]
    totals: Totals
    generated_at: str


@router.get("/tier-shift-effect", response_model=TierShiftEffectResponse)
def get_tier_shift_effect(db: Session = Depends(get_session)) -> TierShiftEffectResponse:
    dispute_rows = db.execute(select(McpScoreDispute)).scalars().all()
    registry_rows = db.execute(select(McpServerRegistry)).scalars().all()

    registry = {
        row.server_id: row.risk_tier
        for row in registry_rows
        if row.server_id is not None
    }
    disputes = [
        {
            "id": row.id,
            "server_id": row.server_id,
            "submitted_by": row.submitted_by,
            "proposed_overall_risk": row.proposed_overall_risk,
            "proposed_axes": row.proposed_axes,
            "reason_category": row.reason_category,
            "status": row.status,
            "admin_note": row.admin_note,
            "created_at": row.created_at,
            "resolved_at": row.resolved_at,
        }
        for row in dispute_rows
    ]

    result = summarise_disputes(disputes, registry)
    generated_at = result.get("generated_at")
    if isinstance(generated_at, datetime):
        result["generated_at"] = generated_at.isoformat()
    elif not generated_at:
        result["generated_at"] = datetime.now(timezone.utc).isoformat()

    return TierShiftEffectResponse(**result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[McpServerRegistry.__table__, McpScoreDispute.__table__],
    )
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as session:
        session.add(McpServerRegistry(server_id="server-test", risk_tier="high"))
        session.add_all(
            [
                McpScoreDispute(
                    id=1,
                    server_id="server-test",
                    submitted_by="user-a",
                    proposed_overall_risk="low",
                    proposed_axes=["security"],
                    reason_category="understated",
                    status="open",
                    explanation="test dispute",
                ),
                McpScoreDispute(
                    id=2,
                    server_id="server-test",
                    submitted_by="user-b",
                    proposed_overall_risk="high",
                    proposed_axes=["security", "privacy"],
                    reason_category="understated",
                    status="open",
                    explanation="test dispute",
                ),
                McpScoreDispute(
                    id=3,
                    server_id="server-test",
                    submitted_by="user-c",
                    proposed_overall_risk="high",
                    proposed_axes=["security"],
                    reason_category="other",
                    status="accepted",
                    explanation="test dispute",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/disputes/tier-shift-effect")

    assert response.status_code == 200
    payload = response.json()
    assert payload["totals"]["disputes"] == 3
    assert payload["totals"]["tier_mismatch"] == 1
    assert len(payload["by_status"]) == 2
    print("PASS")