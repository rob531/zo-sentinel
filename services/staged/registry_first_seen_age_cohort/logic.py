from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry


UNKNOWN_TIER = "UNKNOWN"


def _clamp_months(months: int) -> int:
    try:
        value = int(months)
    except (TypeError, ValueError):
        value = 6
    return max(1, min(36, value))


def _window_start(months: int) -> datetime:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    month_index = now.year * 12 + now.month - 1 - (months - 1)
    year, month_offset = divmod(month_index, 12)
    return datetime(year, month_offset + 1, 1)


def first_seen_cohorts(db: Session, months: int = 6) -> Dict[str, object]:
    """Build calendar-month cohorts from registry first-seen timestamps."""
    normalized_months = _clamp_months(months)
    cutoff = _window_start(normalized_months)

    rows = db.execute(
        select(McpServerRegistry.first_seen, McpServerRegistry.risk_tier)
        .where(
            McpServerRegistry.first_seen.is_not(None),
            McpServerRegistry.first_seen >= cutoff,
        )
    ).all()

    cohorts: Dict[str, Dict[str, object]] = {}
    for first_seen, risk_tier in rows:
        if first_seen is None:
            continue

        month = f"{first_seen.year:04d}-{first_seen.month:02d}"
        cohort = cohorts.setdefault(month, {"total": 0, "tiers": {}})
        cohort["total"] = int(cohort["total"]) + 1

        tiers = cohort["tiers"]
        assert isinstance(tiers, dict)
        tier_name = UNKNOWN_TIER if risk_tier is None else str(risk_tier)
        tiers[tier_name] = int(tiers.get(tier_name, 0)) + 1

    result: List[Dict[str, object]] = []
    for month in sorted(cohorts):
        cohort = cohorts[month]
        tiers = cohort["tiers"]
        assert isinstance(tiers, dict)
        result.append(
            {
                "month": month,
                "total": int(cohort["total"]),
                "tiers": {tier: int(tiers[tier]) for tier in sorted(tiers)},
            }
        )

    return {"months": normalized_months, "cohorts": result}


def build_first_seen_cohorts(db: Session, months: int = 6) -> Dict[str, object]:
    return first_seen_cohorts(db, months)


def get_first_seen_cohorts(db: Session, months: int = 6) -> Dict[str, object]:
    return first_seen_cohorts(db, months)


def compute_first_seen_cohorts(db: Session, months: int = 6) -> Dict[str, object]:
    return first_seen_cohorts(db, months)


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    current_month_start = now.replace(day=1, hour=12, minute=0, second=0, microsecond=0)
    previous_month_index = current_month_start.year * 12 + current_month_start.month - 2
    previous_year, previous_month_offset = divmod(previous_month_index, 12)
    previous_month_start = datetime(
        previous_year,
        previous_month_offset + 1,
        1,
        12,
        0,
        0,
        0,
    )

    testing_session.add_all(
        [
            McpServerRegistry(
                server_id="cohort-test-1",
                first_seen=current_month_start,
                risk_tier="HIGH_RISK_ISOLATED",
            ),
            McpServerRegistry(
                server_id="cohort-test-2",
                first_seen=current_month_start,
                risk_tier="HIGH_RISK_ISOLATED",
            ),
            McpServerRegistry(
                server_id="cohort-test-3",
                first_seen=previous_month_start,
                risk_tier="MEDIUM",
            ),
        ]
    )
    testing_session.commit()

    that_app = FastAPI()

    @that_app.get("/api/registry/first-seen-cohorts")
    def cohort_endpoint(
        months: int = 6,
        db: Session = Depends(get_session),
    ) -> Dict[str, object]:
        return first_seen_cohorts(db, months)

    that_app.dependency_overrides[get_session] = lambda: testing_session

    from fastapi.testclient import TestClient

    with TestClient(that_app) as client:
        response = client.get(
            "/api/registry/first-seen-cohorts",
            params={"months": 2},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["months"] == 2
        assert len(payload["cohorts"]) == 2

        current_month = current_month_start.strftime("%Y-%m")
        current_cohort = next(
            cohort for cohort in payload["cohorts"] if cohort["month"] == current_month
        )
        assert current_cohort["tiers"]["HIGH_RISK_ISOLATED"] == 2

    testing_session.close()
    engine.dispose()
    print("PASS")