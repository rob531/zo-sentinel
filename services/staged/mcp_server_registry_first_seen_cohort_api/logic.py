"""Data and computation layer for the MCP registry first-seen cohort API."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_TIERS = ("LOW", "MEDIUM", "HIGH", "CRITICAL", "UNKNOWN")


def _normalise_tier(value: Any) -> str:
    if value is None:
        return "UNKNOWN"
    tier = str(value).strip().upper()
    return tier if tier in _TIERS else "UNKNOWN"


def _month_cutoff(months: int) -> datetime:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    month_index = now.year * 12 + now.month - 1 - (months - 1)
    year, month = divmod(month_index, 12)
    return now.replace(year=year, month=month + 1, day=1, hour=0, minute=0, second=0, microsecond=0)


def get_first_seen_cohorts(db: Session, months: int = 6) -> Dict[str, Any]:
    """Return registry growth cohorts for the requested number of months."""
    months = max(1, min(24, int(months)))
    cutoff = _month_cutoff(months)

    cohort = func.coalesce(
        func.to_char(
            func.date_trunc("month", McpServerRegistry.first_seen),
            "YYYY-MM",
        ),
        "unknown",
    ).label("cohort")

    rows = db.execute(
        select(
            cohort,
            McpServerRegistry.risk_tier,
            McpServerRegistry.registry_source,
            func.count(McpServerRegistry.server_id),
        )
        .where(
            or_(
                McpServerRegistry.first_seen.is_(None),
                McpServerRegistry.first_seen >= cutoff,
            )
        )
        .group_by(
            cohort,
            McpServerRegistry.risk_tier,
            McpServerRegistry.registry_source,
        )
    ).all()

    cohort_counts: Dict[str, int] = {}
    cohort_tiers: Dict[str, Dict[str, int]] = {}
    source_counts: Dict[str, int] = {}
    total_servers = 0

    for cohort_name, risk_tier, registry_source, count in rows:
        cohort_name = str(cohort_name)
        count = int(count)
        total_servers += count
        cohort_counts[cohort_name] = cohort_counts.get(cohort_name, 0) + count

        tiers = cohort_tiers.setdefault(
            cohort_name,
            {tier: 0 for tier in _TIERS},
        )
        tiers[_normalise_tier(risk_tier)] += count

        source = "unknown" if registry_source is None else str(registry_source).strip()
        if not source:
            source = "unknown"
        source_counts[source] = source_counts.get(source, 0) + count

    cohorts = [
        {
            "cohort": cohort_name,
            "count": cohort_counts[cohort_name],
            "tiers": cohort_tiers[cohort_name],
        }
        for cohort_name in sorted(
            cohort_counts,
            key=lambda value: (value == "unknown", value),
        )
    ]

    return {
        "months": months,
        "total_servers": total_servers,
        "cohorts": cohorts,
        "by_registry_source": [
            {"registry_source": source, "count": source_counts[source]}
            for source in sorted(source_counts)
        ],
    }


# Compatibility aliases used by service routers.
first_seen_cohorts = get_first_seen_cohorts
build_first_seen_cohort_report = get_first_seen_cohorts
get_cohort_report = get_first_seen_cohorts


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    def _sqlite_date_trunc(_part: str, value: Any) -> str | None:
        if value is None:
            return None
        parsed = datetime.fromisoformat(str(value))
        return f"{parsed.year:04d}-{parsed.month:02d}"

    def _sqlite_to_char(value: Any, _format: str) -> str | None:
        return None if value is None else str(value)

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(test_engine, "connect")
    def _register_sqlite_functions(dbapi_connection, _connection_record):
        dbapi_connection.create_function("date_trunc", 2, _sqlite_date_trunc)
        dbapi_connection.create_function("to_char", 2, _sqlite_to_char)

    McpServerRegistry.__table__.create(test_engine)
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    current_month = now.replace(day=15, hour=0, minute=0, second=0, microsecond=0)
    previous_month = (current_month - timedelta(days=40)).replace(day=15)

    with test_session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="cohort-test-1",
                    first_seen=current_month,
                    risk_tier="LOW",
                    registry_source="seed",
                ),
                McpServerRegistry(
                    server_id="cohort-test-2",
                    first_seen=current_month,
                    risk_tier="MEDIUM",
                    registry_source="seed",
                ),
                McpServerRegistry(
                    server_id="cohort-test-3",
                    first_seen=previous_month,
                    risk_tier="HIGH",
                    registry_source="seed",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with test_session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/first-seen-cohorts")
    def first_seen_cohorts_endpoint(
        months: int = 6,
        db: Session = Depends(get_session),
    ):
        return get_first_seen_cohorts(db, months)

    response = TestClient(test_app).get(
        "/api/registry/first-seen-cohorts",
        params={"months": 24},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 3
    assert len(payload["cohorts"]) == 2
    assert sum(item["count"] for item in payload["cohorts"]) == 3
    assert any(item["count"] == 2 for item in payload["cohorts"])
    for item in payload["cohorts"]:
        assert set(item["tiers"]) == set(_TIERS)
    print("PASS")