"""Data and computation layer for the risk-tier trend service."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


def risk_tier_trend_series(
    db: Session,
    days: int = 30,
    source: Optional[str] = None,
    scored_only: bool = False,
) -> Dict[str, object]:
    """Build a daily risk-tier histogram from the real server registry."""
    if days < 1:
        raise ValueError("days must be at least 1")

    to_date = date.today()
    from_date = to_date - timedelta(days=days - 1)

    statement = select(
        McpServerRegistry.server_id,
        McpServerRegistry.risk_tier,
        McpServerRegistry.last_seen,
    )
    if source is not None:
        statement = statement.where(
            McpServerRegistry.registry_source == source
        )

    if scored_only:
        latest_scores = (
            select(
                McpLlmAxisScore.server_id.label("server_id"),
                func.max(McpLlmAxisScore.scored_at).label("scored_at"),
            )
            .group_by(McpLlmAxisScore.server_id)
            .subquery()
        )
        score_cutoff = datetime.combine(from_date, time.min)
        statement = statement.join(
            latest_scores,
            McpServerRegistry.server_id == latest_scores.c.server_id,
        ).where(latest_scores.c.scored_at >= score_cutoff)

    rows = db.execute(statement).all()

    daily_counts: Counter[tuple[str, str]] = Counter()
    for _server_id, tier, last_seen in rows:
        if tier is None or last_seen is None:
            continue
        observed_date = (
            last_seen.date()
            if isinstance(last_seen, datetime)
            else last_seen
        )
        if from_date <= observed_date <= to_date:
            daily_counts[(observed_date.isoformat(), str(tier))] += 1

    series = [
        {"date": bucket_date, "tier": tier, "count": count}
        for (bucket_date, tier), count in sorted(daily_counts.items())
    ]
    totals = Counter()
    for item in series:
        totals[item["tier"]] += int(item["count"])

    return {
        "days": days,
        "from": from_date.isoformat(),
        "to": to_date.isoformat(),
        "series": series,
        "totals": dict(sorted(totals.items())),
    }


def build_risk_tier_trend_series(
    db: Session,
    days: int = 30,
    source: Optional[str] = None,
    scored_only: bool = False,
) -> Dict[str, object]:
    """Compatibility name for the trend-series computation."""
    return risk_tier_trend_series(
        db,
        days=days,
        source=source,
        scored_only=scored_only,
    )


def get_risk_tier_trend_series(
    db: Session,
    days: int = 30,
    source: Optional[str] = None,
    scored_only: bool = False,
) -> Dict[str, object]:
    """Compatibility name for the trend-series computation."""
    return risk_tier_trend_series(
        db,
        days=days,
        source=source,
        scored_only=scored_only,
    )


def _self_test() -> None:
    from fastapi import Depends, FastAPI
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
    McpLlmAxisScore.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    today = date.today()
    yesterday = today - timedelta(days=1)
    registry_source = "self-test"

    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-trusted-1",
                    name="self-test-trusted-1",
                    registry_source=registry_source,
                    risk_tier="TRUSTED_GENERAL",
                    last_seen=datetime.combine(today, time(12)),
                ),
                McpServerRegistry(
                    server_id="self-test-trusted-2",
                    name="self-test-trusted-2",
                    registry_source=registry_source,
                    risk_tier="TRUSTED_GENERAL",
                    last_seen=datetime.combine(today, time(13)),
                ),
                McpServerRegistry(
                    server_id="self-test-research",
                    name="self-test-research",
                    registry_source=registry_source,
                    risk_tier="TRUSTED_RESEARCH",
                    last_seen=datetime.combine(yesterday, time(12)),
                ),
                McpServerRegistry(
                    server_id="self-test-enterprise",
                    name="self-test-enterprise",
                    registry_source=registry_source,
                    risk_tier="ENTERPRISE_CONTROLLED",
                    last_seen=datetime.combine(yesterday, time(13)),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/risk/tier-trend")
    def tier_trend(
        days: int = 30,
        source: Optional[str] = None,
        db: Session = Depends(get_session),
    ) -> Dict[str, object]:
        return risk_tier_trend_series(db, days=days, source=source)

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get(
            "/api/risk/tier-trend",
            params={"days": 2, "source": registry_source},
        )
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["series"]) == 3
        assert payload["totals"]["TRUSTED_GENERAL"] == 2
        assert any(
            item["date"] == today.isoformat()
            and item["tier"] == "TRUSTED_GENERAL"
            and item["count"] == 2
            for item in payload["series"]
        )

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()