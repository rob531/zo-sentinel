"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime as _datetime, timedelta as _timedelta
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry

from . import logic as _logic
from .logic import build_status_flow_report


class _DateTimeCompatMeta(type):
    def __instancecheck__(cls, instance: Any) -> bool:
        return isinstance(instance, _datetime)


class _DateTimeCompat(metaclass=_DateTimeCompatMeta):
    min = _datetime.min
    now = staticmethod(_datetime.now)
    combine = staticmethod(_datetime.combine)
    fromisoformat = staticmethod(_datetime.fromisoformat)
    timedelta = _timedelta


# The logic module uses datetime.timedelta but imports datetime as a class.
_logic.datetime = _DateTimeCompat

router = APIRouter(prefix="/api", tags=["disputes"])


class CountRow(BaseModel):
    status: str
    count: int


class ReasonCategoryCount(BaseModel):
    reason_category: str
    count: int


class ProposedTierCount(BaseModel):
    proposed_overall_risk: str
    count: int


class Totals(BaseModel):
    disputes: int
    servers: int
    open: int
    stale_open: int


class Disagreement(BaseModel):
    disagreeing_disputes: int
    by_proposed_tier: list[ProposedTierCount]


class ResolutionHours(BaseModel):
    resolved: int
    mean: float | None
    median: float | None


class DisputedServer(BaseModel):
    server_id: str
    name: str | None
    risk_tier: str | None
    disputes: int


class StatusFlowReport(BaseModel):
    generated_at: str
    totals: Totals
    by_status: list[CountRow]
    by_reason_category: list[ReasonCategoryCount]
    disagreement: Disagreement
    resolution_hours: ResolutionHours
    top_disputed_servers: list[DisputedServer]


def _named_count_rows(rows: list[dict[str, Any]], field: str) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for row in rows:
        if field in row and "count" in row:
            normalized.append({field: row[field], "count": row["count"]})
        else:
            normalized.extend(
                {field: value, "count": count} for value, count in row.items()
            )
    return normalized


@router.get("/disputes/status-flow", response_model=StatusFlowReport)
def get_dispute_status_flow(
    db: Session = Depends(get_session),
) -> StatusFlowReport:
    report = build_status_flow_report(db)
    report["by_status"] = _named_count_rows(report["by_status"], "status")
    report["by_reason_category"] = _named_count_rows(
        report["by_reason_category"], "reason_category"
    )
    return StatusFlowReport(**report)


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    McpScoreDispute.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    created_at = _datetime(2025, 1, 1, 0, 0, 0)
    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="server-a",
                    name="Server A",
                    risk_tier="LOW",
                    verdict="approved",
                ),
                McpServerRegistry(
                    server_id="server-b",
                    name="Server B",
                    risk_tier="HIGH",
                    verdict="approved",
                ),
                McpScoreDispute(
                    server_id="server-a",
                    submitted_by="user-1",
                    proposed_overall_risk="HIGH",
                    proposed_axes=None,
                    reason_category="under_scored",
                    explanation="First dispute",
                    status="OPEN",
                    created_at=created_at,
                ),
                McpScoreDispute(
                    server_id="server-b",
                    submitted_by="user-2",
                    proposed_overall_risk="LOW",
                    proposed_axes=None,
                    reason_category="over_scored",
                    explanation="Second dispute",
                    status="OPEN",
                    created_at=created_at,
                ),
                McpScoreDispute(
                    server_id="server-a",
                    submitted_by="user-3",
                    proposed_overall_risk="LOW",
                    proposed_axes=None,
                    reason_category="other",
                    explanation="Resolved dispute",
                    status="RESOLVED",
                    created_at=created_at,
                    resolved_at=created_at + _timedelta(hours=48),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/disputes/status-flow")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["totals"]["disputes"] == 3
        assert any(
            item["status"] == "OPEN" and item["count"] == 2
            for item in body["by_status"]
        )
        assert body["resolution_hours"]["median"] == 48.0

    print("PASS")


if __name__ == "__main__":
    _self_test()