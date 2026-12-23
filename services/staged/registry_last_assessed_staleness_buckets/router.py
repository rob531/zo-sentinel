"""router.py -- assessment staleness bucket API.

Exposes the service through a thin FastAPI router and delegates data access to
the service logic layer when available.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry

try:
    from .logic import get_staleness_buckets as _logic_get_staleness_buckets
except ImportError:
    _logic_get_staleness_buckets = None


router = APIRouter(
    prefix="/api/registry/assessment-staleness",
    tags=["registry", "assessment-staleness"],
)


class StalenessBucket(BaseModel):
    bucket: str
    count: int
    tiers: dict[str, int]


class StalenessBucketsResponse(BaseModel):
    generated_at: str
    total_servers: int
    buckets: list[StalenessBucket]


_BUCKET_ORDER = ("never_assessed", "0-24h", "1-7d", "7-30d", "30d+")
_TIERS = (
    "TRUSTED_GENERAL",
    "TRUSTED_RESEARCH",
    "ENTERPRISE_CONTROLLED",
    "CAUTION_LIMITED",
    "HIGH_RISK_ISOLATED",
    "INSUFFICIENT",
    "KNOWN_THREAT",
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _local_staleness_buckets(db: Session) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    rows = db.execute(select(McpServerRegistry)).scalars().all()
    buckets: dict[str, dict[str, int]] = {
        bucket: {tier: 0 for tier in _TIERS} for bucket in _BUCKET_ORDER
    }

    for row in rows:
        assessed = row.last_assessed
        if assessed is None:
            bucket = "never_assessed"
        else:
            age = now - _as_utc(assessed)
            if age < timedelta(hours=24):
                bucket = "0-24h"
            elif age < timedelta(days=7):
                bucket = "1-7d"
            elif age < timedelta(days=30):
                bucket = "7-30d"
            else:
                bucket = "30d+"

        buckets[bucket]["count"] = buckets[bucket].get("count", 0) + 1
        if row.risk_tier:
            tier = str(row.risk_tier)
            buckets[bucket].setdefault(tier, 0)
            buckets[bucket][tier] += 1

    return {
        "generated_at": now.isoformat(),
        "total_servers": len(rows),
        "buckets": [
            {
                "bucket": bucket,
                "count": buckets[bucket].get("count", 0),
                "tiers": {
                    tier: count
                    for tier, count in buckets[bucket].items()
                    if tier != "count"
                },
            }
            for bucket in _BUCKET_ORDER
        ],
    }


def _payload_from_logic(db: Session) -> dict[str, Any]:
    if _logic_get_staleness_buckets is not None:
        payload = _logic_get_staleness_buckets(db)
        if isinstance(payload, dict):
            generated_at = payload.get("generated_at")
            if isinstance(generated_at, datetime):
                payload = dict(payload)
                payload["generated_at"] = generated_at.isoformat()
            return payload
    return _local_staleness_buckets(db)


@router.get("/buckets", response_model=StalenessBucketsResponse)
def get_staleness_buckets(
    db: Session = Depends(get_session),
) -> StalenessBucketsResponse:
    return StalenessBucketsResponse(**_payload_from_logic(db))


if __name__ == "__main__":
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    with TestSession() as db:
        db.add_all(
            [
                McpServerRegistry(server_id="null-assessment"),
                McpServerRegistry(
                    server_id="recent-assessment",
                    last_assessed=now - timedelta(hours=2),
                    risk_tier="TRUSTED_GENERAL",
                ),
                McpServerRegistry(
                    server_id="ten-day-assessment",
                    last_assessed=now - timedelta(days=10),
                    risk_tier="CAUTION_LIMITED",
                ),
                McpServerRegistry(
                    server_id="sixty-day-assessment",
                    last_assessed=now - timedelta(days=60),
                    risk_tier="KNOWN_THREAT",
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session
    test_app.include_router(router)

    from fastapi.testclient import TestClient

    with TestClient(test_app) as client:
        response = client.get("/api/registry/assessment-staleness/buckets")
        assert response.status_code == 200, response.text
        payload = response.json()
        counts = {item["bucket"]: item["count"] for item in payload["buckets"]}
        assert counts["never_assessed"] == 1, payload
        assert counts["0-24h"] == 1, payload
        assert counts["7-30d"] == 1, payload
        assert counts["30d+"] == 1, payload

    print("PASS")