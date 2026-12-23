"""HTTP surface for axis-score scored-at age cohorts."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpLlmAxisScore

try:
    from .logic import get_scored_at_age_cohorts as _logic_get_cohorts
except ImportError:
    try:
        from .logic import axis_score_scored_at_age_cohorts as _logic_get_cohorts
    except ImportError:
        from .logic import scored_at_age_cohorts as _logic_get_cohorts


router = APIRouter(prefix="/api/axis/scored-at-age-cohorts", tags=["axis"])


class CohortResponse(BaseModel):
    cohort: str
    rows: int
    servers: int


class AxisCohortResponse(BaseModel):
    cohort: str
    rows: int


class ScoredAtAgeCohortsResponse(BaseModel):
    days: int
    generated_at: datetime
    cohorts: list[CohortResponse]
    by_axis: dict[str, list[AxisCohortResponse]]


@router.get("", response_model=ScoredAtAgeCohortsResponse)
def get_scored_at_age_cohorts(
    days: int = 30,
    db: Session = Depends(get_session),
) -> ScoredAtAgeCohortsResponse:
    result: Any = _logic_get_cohorts(db, days)

    if not isinstance(result, dict):
        result = {
            "days": days,
            "generated_at": datetime.now(timezone.utc),
            "cohorts": getattr(result, "cohorts", []),
            "by_axis": getattr(result, "by_axis", {}),
        }

    return ScoredAtAgeCohortsResponse(
        days=int(result.get("days", days)),
        generated_at=result.get("generated_at", datetime.now(timezone.utc)),
        cohorts=[
            CohortResponse(
                cohort=str(item["cohort"]),
                rows=int(item["rows"]),
                servers=int(item.get("servers", 0)),
            )
            for item in result.get("cohorts", [])
        ],
        by_axis={
            axis: [
                AxisCohortResponse(
                    cohort=str(item["cohort"]),
                    rows=int(item["rows"]),
                )
                for item in items
            ]
            for axis, items in result.get("by_axis", {}).items()
        },
    )


def _run_self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    with TestingSession() as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="server-a",
                    axis_name="overall_risk",
                    model_version="test",
                    scored_at=now - timedelta(hours=12),
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="server-b",
                    axis_name="overall_risk",
                    model_version="test",
                    scored_at=now - timedelta(days=2),
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="server-a",
                    axis_name="auth_strength",
                    model_version="test",
                    scored_at=now - timedelta(days=4),
                ),
            ]
        )
        session.commit()

        that_app = FastAPI()
        that_app.include_router(router)
        that_app.dependency_overrides[get_session] = lambda: session

        response = TestClient(that_app).get(
            "/api/axis/scored-at-age-cohorts", params={"days": 30}
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert sum(item["rows"] for item in payload["cohorts"]) == 3
        cohorts = {item["cohort"]: item["rows"] for item in payload["cohorts"]}
        assert cohorts["0-1d"] == 1, cohorts
        assert cohorts["1-7d"] == 2, cohorts

    print("PASS")


if __name__ == "__main__":
    _run_self_test()