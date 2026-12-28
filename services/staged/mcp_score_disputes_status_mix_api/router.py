"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpScoreDispute

from .logic import status_mix

router = APIRouter(
    prefix="/api/score-disputes",
    tags=["mcp-score-disputes"],
)


class TotalsResponse(BaseModel):
    disputes: int
    open: int
    resolved: int
    resolution_rate: float
    median_open_age_days: float | None
    p95_open_age_days: float | None


class StatusBreakdownResponse(BaseModel):
    status: str
    count: int
    oldest_created_at: datetime | None
    newest_created_at: datetime | None


class ServerDisputesResponse(BaseModel):
    server_id: int
    count: int


class StatusMixResponse(BaseModel):
    generated_at: datetime
    totals: TotalsResponse
    by_status: list[StatusBreakdownResponse]
    top_servers: list[ServerDisputesResponse]


@router.get("/status-mix", response_model=StatusMixResponse)
def get_status_mix(db: Session = Depends(get_session)) -> StatusMixResponse:
    result: Any = status_mix(db)

    if isinstance(result, dict):
        payload = dict(result)
    else:
        payload = {
            "generated_at": getattr(result, "generated_at", None),
            "totals": getattr(result, "totals", {}),
            "by_status": getattr(result, "by_status", []),
            "top_servers": getattr(result, "top_servers", []),
        }

    if payload.get("generated_at") is None:
        payload["generated_at"] = datetime.now(timezone.utc)

    return StatusMixResponse(**payload)


def _run_self_test() -> None:
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(test_engine, checkfirst=True)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    now = datetime.now(timezone.utc)
    session = TestSession()
    try:
        session.add_all(
            [
                McpScoreDispute(
                    server_id=1,
                    submitted_by=10,
                    proposed_overall_risk=0.8,
                    explanation="Suspicious ranking result",
                    reason_category="model_quality",
                    status="open",
                    created_at=now,
                ),
                McpScoreDispute(
                    server_id=1,
                    submitted_by=11,
                    proposed_overall_risk=0.6,
                    explanation="Unclear model output",
                    reason_category="model_quality",
                    status="resolved",
                    created_at=now,
                    resolved_at=now,
                ),
                McpScoreDispute(
                    server_id=2,
                    submitted_by=12,
                    proposed_overall_risk=0.4,
                    explanation="Incorrect category assignment",
                    reason_category="taxonomy",
                    status="resolved",
                    created_at=now,
                    resolved_at=now,
                ),
                McpScoreDispute(
                    server_id=2,
                    submitted_by=13,
                    proposed_overall_risk=0.2,
                    explanation="Request outside policy",
                    reason_category="policy",
                    status="rejected",
                    created_at=now,
                    resolved_at=now,
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    from fastapi.testclient import TestClient

    with TestClient(test_app) as client:
        response = client.get("/api/score-disputes/status-mix")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["totals"]["disputes"] == 4
        assert body["totals"]["open"] == 1
        assert len(body["by_status"]) == 3

    print("PASS")


if __name__ == "__main__":
    _run_self_test()