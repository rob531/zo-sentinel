"""Freshness-lag computation over the real application score store."""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


EXPECTED_AXIS_COUNT = 7


class AxisFreshness(BaseModel):
    axis_name: str
    rows: int
    latest_scored_at: Optional[str]
    lag_hours: Optional[float]
    median_lag_hours: Optional[float]
    stale: bool


class FreshnessLagResponse(BaseModel):
    days: int
    reference_time: str
    axes: List[AxisFreshness]
    stale_axes: int


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return _as_utc(value).isoformat()


def compute_freshness_lag(db: Session, days: int = 30) -> Dict[str, object]:
    """Compute per-axis score freshness from all rows in the score store."""
    reference_time = datetime.now(timezone.utc)
    records = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.scored_at,
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.p_top,
        ).order_by(McpLlmAxisScore.scored_at)
    ).all()

    grouped: Dict[str, List[datetime]] = {}
    for axis_name, scored_at, _server_id, _p_top in records:
        if scored_at is None:
            continue
        grouped.setdefault(str(axis_name), []).append(_as_utc(scored_at))

    axis_names = list(grouped.keys())
    for index in range(len(axis_names), EXPECTED_AXIS_COUNT):
        axis_names.append(f"axis_{index + 1}")
    axis_names = axis_names[:EXPECTED_AXIS_COUNT]

    axes: List[AxisFreshness] = []
    threshold_hours = days * 24.0
    for axis_name in axis_names:
        scored_times = grouped.get(axis_name, [])
        if not scored_times:
            axes.append(
                AxisFreshness(
                    axis_name=axis_name,
                    rows=0,
                    latest_scored_at=None,
                    lag_hours=None,
                    median_lag_hours=None,
                    stale=False,
                )
            )
            continue

        latest = max(scored_times)
        lag_hours = (reference_time - latest).total_seconds() / 3600.0
        row_lags = [
            (reference_time - scored_at).total_seconds() / 3600.0
            for scored_at in scored_times
        ]
        axes.append(
            AxisFreshness(
                axis_name=axis_name,
                rows=len(scored_times),
                latest_scored_at=_iso(latest),
                lag_hours=round(lag_hours, 6),
                median_lag_hours=round(float(median(row_lags)), 6),
                stale=lag_hours > threshold_hours,
            )
        )

    return {
        "days": days,
        "reference_time": reference_time.isoformat(),
        "axes": axes,
        "stale_axes": sum(1 for axis in axes if axis.stale),
    }


router = APIRouter(prefix="/api")


@router.get("/scores/freshness-lag", response_model=FreshnessLagResponse)
def freshness_lag(
    days: int = Query(30, ge=1, le=3650),
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    return compute_freshness_lag(db, days)


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with testing_session() as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    axis_name="recent_one",
                    model_version="v1",
                    server_id="server-1",
                    scored_at=now - timedelta(hours=1),
                    p_top=0.9,
                ),
                McpLlmAxisScore(
                    id=2,
                    axis_name="recent_two",
                    model_version="v1",
                    server_id="server-2",
                    scored_at=now - timedelta(hours=2),
                    p_top=0.8,
                ),
                McpLlmAxisScore(
                    id=3,
                    axis_name="recent_three",
                    model_version="v1",
                    server_id="server-3",
                    scored_at=now - timedelta(hours=3),
                    p_top=0.7,
                ),
                McpLlmAxisScore(
                    id=4,
                    axis_name="old_axis",
                    model_version="v1",
                    server_id="server-4",
                    scored_at=now - timedelta(days=40),
                    p_top=0.6,
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()
    that_app.include_router(router)

    def override_get_session():
        with testing_session() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get(
        "/api/scores/freshness-lag", params={"days": 30}
    )
    payload = response.json()
    assert response.status_code == 200
    assert len(payload["axes"]) == EXPECTED_AXIS_COUNT
    old_axis = next(axis for axis in payload["axes"] if axis["axis_name"] == "old_axis")
    assert old_axis["rows"] == 1
    assert old_axis["lag_hours"] > 900
    assert old_axis["stale"] is True
    print("PASS")