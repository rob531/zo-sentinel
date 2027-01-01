"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


class LeaderboardRow(BaseModel):
    surface: str
    compute_seconds: float
    computed_at: str
    payload_keys: List[str]
    payload_bytes: int
    age_seconds: int


class LeaderboardResponse(BaseModel):
    rows: List[LeaderboardRow]
    total_surfaces: int
    slowest_surface: Optional[str]
    median_compute_seconds: Optional[float]


router = APIRouter(prefix="/api/freshness")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _computed_at_string(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def compute_leaderboard(db: Session, limit: int = 25) -> Dict[str, Any]:
    """Return freshness surfaces ordered by their recorded compute time."""
    records = db.execute(
        select(
            FreshnessStat.surface,
            FreshnessStat.payload,
            FreshnessStat.computed_at,
            FreshnessStat.compute_seconds,
        ).order_by(FreshnessStat.compute_seconds.desc())
    ).all()

    compute_values = [
        float(record.compute_seconds)
        for record in records
        if record.compute_seconds is not None
    ]
    now = datetime.now(timezone.utc)
    output_rows: List[Dict[str, Any]] = []

    for record in records[:limit]:
        payload = record.payload or {}
        payload_keys = sorted(payload.keys())
        payload_bytes = len(json.dumps(payload))
        computed_at = record.computed_at
        age_seconds = 0
        if isinstance(computed_at, datetime):
            age_seconds = max(0, int((now - _as_utc(computed_at)).total_seconds()))

        output_rows.append(
            {
                "surface": record.surface,
                "compute_seconds": float(record.compute_seconds),
                "computed_at": _computed_at_string(computed_at),
                "payload_keys": payload_keys,
                "payload_bytes": payload_bytes,
                "age_seconds": age_seconds,
            }
        )

    slowest_surface = output_rows[0]["surface"] if output_rows else None
    median_compute_seconds = float(median(compute_values)) if compute_values else None

    return {
        "rows": output_rows,
        "total_surfaces": len(records),
        "slowest_surface": slowest_surface,
        "median_compute_seconds": median_compute_seconds,
    }


@router.get(
    "/compute-leaderboard",
    response_model=LeaderboardResponse,
)
def get_compute_leaderboard(
    limit: int = Query(default=25, ge=1),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return compute_leaderboard(db, limit)


if __name__ == "__main__":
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
    FreshnessStat.__table__.create(engine)
    local_session = sessionmaker(bind=engine)

    with local_session() as session:
        session.add(
            FreshnessStat(
                surface="surface-fast",
                payload={"name": "fast", "kind": "surface"},
                compute_seconds=0.5,
                computed_at=datetime.now(timezone.utc),
            )
        )
        session.add(
            FreshnessStat(
                surface="surface-medium",
                payload={"name": "medium", "kind": "surface"},
                compute_seconds=2.0,
                computed_at=datetime.now(timezone.utc),
            )
        )
        session.add(
            FreshnessStat(
                surface="surface-slow",
                payload={"name": "slow", "kind": "surface"},
                compute_seconds=10.0,
                computed_at=datetime.now(timezone.utc),
            )
        )
        session.commit()

    def override_get_session():
        with local_session() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session
    that_app.include_router(router)

    with TestClient(that_app) as client:
        response = client.get("/api/freshness/compute-leaderboard")
        assert response.status_code == 200
        body = response.json()
        assert [row["surface"] for row in body["rows"]] == [
            "surface-slow",
            "surface-medium",
            "surface-fast",
        ]
        assert body["slowest_surface"] == "surface-slow"
        assert body["rows"][0]["payload_keys"] == ["kind", "name"]

    print("PASS")