"""logic.py -- registry growth forecast data and API layer."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


class ForecastSeriesItem(BaseModel):
    date: str
    servers_total: int
    servers_new: int
    scored: int
    coverage_pct: float


class ForecastSummary(BaseModel):
    total_servers: int
    scored_servers: int
    unscored_backlog: int
    projected_unscored_in_days: int


class GrowthForecastResponse(BaseModel):
    days: int
    series: List[ForecastSeriesItem]
    summary: ForecastSummary


def _as_date(value: object) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(text).date()
        except ValueError:
            return None
    return None


def _registry_rows(db: Session) -> List[tuple]:
    return list(
        db.execute(
            select(
                McpServerRegistry.server_id,
                McpServerRegistry.first_seen,
            )
        ).all()
    )


def _score_rows(db: Session) -> List[tuple]:
    return list(
        db.execute(
            select(
                McpLlmAxisScore.server_id,
                McpLlmAxisScore.scored_at,
            ).where(McpLlmAxisScore.axis_name == "overall_risk")
        ).all()
    )


def build_growth_forecast(
    db: Session,
    days: int,
    today: Optional[date] = None,
) -> GrowthForecastResponse:
    """Build a daily registry growth and scoring forecast from the live ORM data."""
    horizon = max(1, min(180, int(days)))
    end_date = today or datetime.now(timezone.utc).date()
    start_date = end_date - timedelta(days=horizon - 1)

    registry = _registry_rows(db)
    scores = _score_rows(db)

    registry_ids = {str(row.server_id) for row in registry}
    first_seen_by_id: Dict[str, date] = {}
    for row in registry:
        first_seen = _as_date(row.first_seen)
        if first_seen is not None:
            first_seen_by_id[str(row.server_id)] = first_seen

    score_dates_by_id: Dict[str, List[Optional[date]]] = {}
    for row in scores:
        server_id = str(row.server_id)
        if server_id in registry_ids:
            score_dates_by_id.setdefault(server_id, []).append(_as_date(row.scored_at))

    scored_servers = {
        server_id
        for server_id, score_dates in score_dates_by_id.items()
        if score_dates
    }
    total_servers = len(registry)
    unscored_backlog = max(0, total_servers - len(scored_servers))

    if not registry:
        return GrowthForecastResponse(
            days=horizon,
            series=[],
            summary=ForecastSummary(
                total_servers=0,
                scored_servers=0,
                unscored_backlog=0,
                projected_unscored_in_days=0,
            ),
        )

    cohorts: Dict[date, List[str]] = {}
    for server_id, first_seen in first_seen_by_id.items():
        if start_date <= first_seen <= end_date:
            cohorts.setdefault(first_seen, []).append(server_id)

    series: List[ForecastSeriesItem] = []
    cumulative_servers = 0

    for offset in range(horizon):
        bucket_date = start_date + timedelta(days=offset)
        cohort = cohorts.get(bucket_date, [])
        cumulative_servers += len(cohort)

        scored_in_bucket = 0
        for server_id in cohort:
            score_dates = score_dates_by_id.get(server_id, [])
            dated_in_bucket = any(
                score_date == bucket_date for score_date in score_dates
            )
            if dated_in_bucket or score_dates:
                scored_in_bucket += 1

        coverage_pct = (
            round(scored_in_bucket / cumulative_servers * 100, 2)
            if cumulative_servers
            else 0.0
        )
        series.append(
            ForecastSeriesItem(
                date=bucket_date.isoformat(),
                servers_total=cumulative_servers,
                servers_new=len(cohort),
                scored=scored_in_bucket,
                coverage_pct=coverage_pct,
            )
        )

    return GrowthForecastResponse(
        days=horizon,
        series=series,
        summary=ForecastSummary(
            total_servers=total_servers,
            scored_servers=len(scored_servers),
            unscored_backlog=unscored_backlog,
            projected_unscored_in_days=unscored_backlog,
        ),
    )


router = APIRouter(prefix="/api")


@router.get(
    "/registry/growth-forecast",
    response_model=GrowthForecastResponse,
)
def registry_growth_forecast(
    days: int = Query(30),
    db: Session = Depends(get_session),
) -> GrowthForecastResponse:
    return build_growth_forecast(db, days)


app = FastAPI(title="Registry Growth Forecast API")
app.include_router(router)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as OrmSession
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    McpLlmAxisScore.__table__.create(test_engine)

    now = datetime.now(timezone.utc)
    with OrmSession(test_engine) as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="registry-growth-test-1",
                    first_seen=now - timedelta(days=1),
                ),
                McpServerRegistry(
                    server_id="registry-growth-test-2",
                    first_seen=now - timedelta(days=1),
                ),
                McpServerRegistry(
                    server_id="registry-growth-test-3",
                    first_seen=now,
                ),
                McpLlmAxisScore(
                    id=1,
                    server_id="registry-growth-test-1",
                    axis_name="overall_risk",
                    model_version="test-model",
                    scored_at=now - timedelta(days=1),
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="registry-growth-test-2",
                    axis_name="overall_risk",
                    model_version="test-model",
                    scored_at=now,
                ),
            ]
        )
        session.commit()

        local_app = FastAPI()
        local_app.include_router(router)

        def override_session():
            yield session

        local_app.dependency_overrides[get_session] = override_session
        with TestClient(local_app) as client:
            response = client.get("/api/registry/growth-forecast?days=30")
            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload["days"] == 30
            assert payload["summary"]["total_servers"] == 3
            assert sum(item["servers_new"] for item in payload["series"]) == 3
            assert all(item["coverage_pct"] <= 100.0 for item in payload["series"])

    print("PASS")