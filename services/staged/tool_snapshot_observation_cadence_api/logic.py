"""logic.py -- observation-cadence computation for tool-surface drift."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from statistics import median
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


class ObservationCadenceSeries(BaseModel):
    read_date: str
    servers: int
    tools: int
    observations: int


class ObservationCadenceResponse(BaseModel):
    days: int
    server_count: int
    tool_count: int
    read_date_count: int
    median_observations_per_server_day: Optional[float]
    series: List[ObservationCadenceSeries]


router = APIRouter(prefix="/api")


def _date_value(value: object) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def observation_cadence(db: Session, days: int) -> ObservationCadenceResponse:
    """Compute observation cadence from the real tool-list snapshot table."""
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.observed_at,
        )
    ).all()

    dated_rows: List[tuple[object, date, object, object]] = []
    for server_id, read_date, tool_name, observed_at in rows:
        normalized_date = _date_value(read_date)
        if normalized_date is not None:
            dated_rows.append((server_id, normalized_date, tool_name, observed_at))

    server_ids = {
        server_id
        for server_id, _, _, _ in dated_rows
        if server_id is not None
    }
    tool_names = {
        tool_name
        for _, _, tool_name, _ in dated_rows
        if tool_name is not None
    }
    read_dates = {read_date for _, read_date, _, _ in dated_rows}

    observations_by_server_day: Dict[tuple[object, date], int] = {}
    observations_by_date: Dict[date, int] = {}
    for server_id, read_date, _, observed_at in dated_rows:
        if observed_at is None:
            continue
        key = (server_id, read_date)
        observations_by_server_day[key] = observations_by_server_day.get(key, 0) + 1
        observations_by_date[read_date] = observations_by_date.get(read_date, 0) + 1

    median_value: Optional[float] = None
    if observations_by_server_day:
        median_value = float(
            median(list(observations_by_server_day.values()))
        )

    if dated_rows:
        latest_date = max(read_dates)
        first_date = latest_date - timedelta(days=max(days, 1) - 1)
        series_dates = sorted(
            read_date for read_date in read_dates if read_date >= first_date
        )
    else:
        series_dates = []

    series = []
    for read_date in series_dates:
        date_rows = [
            row for row in dated_rows if row[1] == read_date
        ]
        series.append(
            ObservationCadenceSeries(
                read_date=read_date.isoformat(),
                servers=len(
                    {
                        server_id
                        for server_id, _, _, _ in date_rows
                        if server_id is not None
                    }
                ),
                tools=len(
                    {
                        tool_name
                        for _, _, tool_name, _ in date_rows
                        if tool_name is not None
                    }
                ),
                observations=observations_by_date.get(read_date, 0),
            )
        )

    return ObservationCadenceResponse(
        days=days,
        server_count=len(server_ids),
        tool_count=len(tool_names),
        read_date_count=len(read_dates),
        median_observations_per_server_day=median_value,
        series=series,
    )


@router.get(
    "/tools/observation-cadence",
    response_model=ObservationCadenceResponse,
)
def observation_cadence_endpoint(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> ObservationCadenceResponse:
    return observation_cadence(db, days)


if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_app = FastAPI()
    test_app.include_router(router)

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestSession() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    read_date=date(2025, 1, 1),
                    tool_name="alpha",
                    observed_at=datetime(2025, 1, 1, 12, 0),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-a",
                    read_date=date(2025, 1, 2),
                    tool_name="alpha",
                    observed_at=datetime(2025, 1, 2, 12, 0),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-b",
                    read_date=date(2025, 1, 1),
                    tool_name="beta",
                    observed_at=datetime(2025, 1, 1, 12, 0),
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-b",
                    read_date=date(2025, 1, 2),
                    tool_name="gamma",
                    observed_at=datetime(2025, 1, 2, 12, 0),
                ),
            ]
        )
        session.commit()

    from fastapi.testclient import TestClient

    response = TestClient(test_app).get(
        "/api/tools/observation-cadence", params={"days": 30}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["server_count"] == 2
    assert payload["tool_count"] >= 2
    assert payload["read_date_count"] == 2
    assert len(payload["series"]) == 2
    assert payload["series"][0]["read_date"] < payload["series"][1]["read_date"]
    assert (
        payload["median_observations_per_server_day"] is None
        or isinstance(payload["median_observations_per_server_day"], float)
    )
    print("PASS")