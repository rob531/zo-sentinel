"""Data and computation layer for freshness compute-seconds trends."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def _payload_dict(payload: Any) -> Dict[str, Any]:
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, (str, bytes, bytearray)):
        try:
            decoded = json.loads(payload)
        except (TypeError, ValueError):
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return {}


def _utc_timestamp(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def compute_seconds_trend(db: Session, days: int = 30) -> List[Dict[str, Any]]:
    """Return daily average and maximum compute seconds by surface."""
    day_count = int(days)
    if day_count < 1:
        raise ValueError("days must be at least 1")

    start_date = datetime.now(timezone.utc).date() - timedelta(days=day_count - 1)
    rows = db.execute(
        select(
            FreshnessStat.surface,
            FreshnessStat.payload,
            FreshnessStat.computed_at,
            FreshnessStat.compute_seconds,
        )
    ).all()

    aggregates: Dict[tuple[str, str], Dict[str, Any]] = {}

    for row_surface, payload, computed_at, compute_seconds in rows:
        if computed_at is None or compute_seconds is None:
            continue

        timestamp = _utc_timestamp(computed_at)
        if timestamp.date() < start_date:
            continue

        payload_data = _payload_dict(payload)
        payload_surface = payload_data.get("surface")
        surface = str(payload_surface) if payload_surface not in (None, "") else str(row_surface)
        date = timestamp.date().isoformat()
        key = (date, surface)

        aggregate = aggregates.get(key)
        if aggregate is None:
            aggregate = {
                "total": 0.0,
                "count": 0,
                "max_compute_seconds": compute_seconds,
                "computed_at": computed_at,
                "computed_at_utc": timestamp,
            }
            aggregates[key] = aggregate

        aggregate["total"] += float(compute_seconds)
        aggregate["count"] += 1
        if compute_seconds > aggregate["max_compute_seconds"]:
            aggregate["max_compute_seconds"] = compute_seconds
        if timestamp > aggregate["computed_at_utc"]:
            aggregate["computed_at_utc"] = timestamp
            aggregate["computed_at"] = computed_at

    series = [
        {
            "date": date,
            "surface": surface,
            "avg_compute_seconds": aggregate["total"] / aggregate["count"],
            "max_compute_seconds": aggregate["max_compute_seconds"],
            "computed_at": aggregate["computed_at"],
        }
        for (date, surface), aggregate in aggregates.items()
    ]
    series.sort(key=lambda item: (item["date"], item["surface"]))
    return series


get_compute_seconds_trend = compute_seconds_trend


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    FreshnessStat.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)()

    today = datetime.now(timezone.utc).date()
    today_at_noon = datetime.combine(today, datetime.min.time(), timezone.utc).replace(hour=12)
    yesterday_at_noon = today_at_noon - timedelta(days=1)

    testing_session.add_all(
        [
            FreshnessStat(
                surface="alpha:day-one",
                payload={"surface": "alpha"},
                computed_at=yesterday_at_noon,
                compute_seconds=1.5,
            ),
            FreshnessStat(
                surface="alpha:day-two",
                payload={"surface": "alpha"},
                computed_at=today_at_noon,
                compute_seconds=4.0,
            ),
            FreshnessStat(
                surface="beta:day-one",
                payload={"surface": "beta"},
                computed_at=yesterday_at_noon,
                compute_seconds=2.25,
            ),
        ]
    )
    testing_session.commit()

    test_app = FastAPI()

    @test_app.get("/api/freshness/compute-seconds-trend")
    def compute_seconds_trend_endpoint(
        days: int,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return {"days": days, "series": compute_seconds_trend(db, days)}

    def override_get_session() -> Session:
        return testing_session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/freshness/compute-seconds-trend",
        params={"days": 2},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["days"] == 2
    assert len(body["series"]) == 3
    assert {(item["date"], item["surface"]) for item in body["series"]} == {
        (today.isoformat(), "alpha"),
        (yesterday_at_noon.date().isoformat(), "alpha"),
        (yesterday_at_noon.date().isoformat(), "beta"),
    }
    assert next(
        item["max_compute_seconds"]
        for item in body["series"]
        if item["date"] == today.isoformat() and item["surface"] == "alpha"
    ) == 4.0
    print("PASS")