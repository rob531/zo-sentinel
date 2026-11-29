from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


router = APIRouter(prefix="/api/registry", tags=["registry"])


class TierAgingEntry(BaseModel):
    risk_tier: str
    total: int
    stale_assessment: int
    stale_scan: int
    oldest_stale_days: float = Field(ge=0)


class TierAgingResponse(BaseModel):
    days: int
    generated_at: datetime
    tiers: list[TierAgingEntry]


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        result = datetime.fromisoformat(text)
    else:
        return None

    if result.tzinfo is None:
        return result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _age_days(value: Any, now: datetime) -> float | None:
    timestamp = _as_datetime(value)
    if timestamp is None:
        return None
    return max(0.0, (now - timestamp).total_seconds() / 86400.0)


def _is_stale(value: Any, cutoff: datetime, now: datetime) -> bool:
    timestamp = _as_datetime(value)
    if timestamp is None:
        return True
    return timestamp < cutoff


def calculate_tier_aging(session: Session, days: int) -> TierAgingResponse:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    rows = session.execute(select(McpServerRegistry)).scalars().all()

    buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        tier = getattr(row, "risk_tier", None) or "unknown"
        bucket = buckets.setdefault(
            tier,
            {
                "total": 0,
                "stale_assessment": 0,
                "stale_scan": 0,
                "oldest_stale_days": 0.0,
            },
        )
        bucket["total"] += 1

        assessment_stale = _is_stale(
            getattr(row, "last_assessed", None), cutoff, now
        )
        scan_stale = _is_stale(getattr(row, "last_scanned", None), cutoff, now)

        if assessment_stale:
            bucket["stale_assessment"] += 1
            age = _age_days(getattr(row, "last_assessed", None), now)
            if age is not None:
                bucket["oldest_stale_days"] = max(
                    bucket["oldest_stale_days"], age
                )

        if scan_stale:
            bucket["stale_scan"] += 1

    tiers = [
        TierAgingEntry(
            risk_tier=tier,
            total=int(bucket["total"]),
            stale_assessment=int(bucket["stale_assessment"]),
            stale_scan=int(bucket["stale_scan"]),
            oldest_stale_days=float(bucket["oldest_stale_days"]),
        )
        for tier, bucket in sorted(buckets.items())
    ]

    return TierAgingResponse(
        days=days,
        generated_at=now,
        tiers=tiers,
    )


@router.get("/tier-aging", response_model=TierAgingResponse)
def tier_aging(
    days: int = Query(30, ge=0),
    session: Session = Depends(get_session),
) -> TierAgingResponse:
    return calculate_tier_aging(session, days)


def _run_self_test() -> None:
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
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    seed_rows = [
        McpServerRegistry(
            server_id="high-1",
            risk_tier="high",
            last_assessed=now - timedelta(days=40),
            last_scanned=now - timedelta(days=2),
            scan_count=8,
        ),
        McpServerRegistry(
            server_id="high-2",
            risk_tier="high",
            last_assessed=now - timedelta(days=31),
            last_scanned=now - timedelta(days=1),
            scan_count=4,
        ),
        McpServerRegistry(
            server_id="high-3",
            risk_tier="high",
            last_assessed=now - timedelta(days=3),
            last_scanned=now - timedelta(days=45),
            scan_count=12,
        ),
        McpServerRegistry(
            server_id="critical-1",
            risk_tier="critical",
            last_assessed=now - timedelta(days=2),
            last_scanned=now - timedelta(days=2),
            scan_count=6,
        ),
        McpServerRegistry(
            server_id="medium-1",
            risk_tier="medium",
            last_assessed=now - timedelta(days=5),
            last_scanned=now - timedelta(days=5),
            scan_count=2,
        ),
    ]

    db = testing_session()
    try:
        db.add_all(seed_rows)
        db.commit()

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = lambda: db

        with TestClient(test_app) as client:
            response = client.get("/api/registry/tier-aging", params={"days": 30})
            assert response.status_code == 200, response.text
            payload = response.json()
            high = next(
                item for item in payload["tiers"] if item["risk_tier"] == "high"
            )
            assert high["stale_assessment"] == 2
            assert high["oldest_stale_days"] > 0
            assert payload["days"] == 30
            assert len(payload["tiers"]) == 3
    finally:
        db.close()
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _run_self_test()