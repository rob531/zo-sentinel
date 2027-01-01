"""logic.py -- the service's data/computation layer for registry risk-tier null rates."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def compute_registry_risk_tier_null_rate(
    db: Session,
    registry_source: Optional[str] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """Compute untiered-server rates and related registry statistics."""
    query = select(
        McpServerRegistry.registry_source,
        McpServerRegistry.risk_tier,
        McpServerRegistry.last_assessed,
        McpServerRegistry.verdict,
    )
    if registry_source is not None:
        query = query.where(McpServerRegistry.registry_source == registry_source)

    rows = db.execute(query).all()

    groups: Dict[str, Dict[str, Any]] = {}
    total_servers = 0
    untiered = 0
    now = datetime.now(timezone.utc)

    for source, risk_tier, last_assessed, verdict in rows:
        source_key = source if source is not None else "(unknown)"
        group = groups.setdefault(
            source_key,
            {
                "registry_source": source_key,
                "total": 0,
                "untiered": 0,
                "assessment_days": [],
                "verdicts": set(),
            },
        )

        total_servers += 1
        group["total"] += 1

        is_untiered = risk_tier is None or risk_tier == ""
        if is_untiered:
            untiered += 1
            group["untiered"] += 1

            if verdict is not None:
                group["verdicts"].add(str(verdict))

            if last_assessed is not None:
                assessed_at = last_assessed
                if assessed_at.tzinfo is None:
                    assessed_at = assessed_at.replace(tzinfo=timezone.utc)
                group["assessment_days"].append(
                    (now - assessed_at).total_seconds() / 86400.0
                )

    by_source: List[Dict[str, Any]] = []
    source_limit = max(0, int(limit))
    for source_key in sorted(groups)[:source_limit]:
        group = groups[source_key]
        total = int(group["total"])
        source_untiered = int(group["untiered"])
        days = group["assessment_days"]
        mean_days = round(sum(days) / len(days), 2) if days else None

        by_source.append(
            {
                "registry_source": source_key,
                "total": total,
                "untiered": source_untiered,
                "null_rate": round((source_untiered / total) * 100.0, 2)
                if total
                else 0.0,
                "mean_days_since_assessment": mean_days,
                "verdicts": sorted(group["verdicts"]),
            }
        )

    tiered = total_servers - untiered
    return {
        "total_servers": total_servers,
        "tiered": tiered,
        "untiered": untiered,
        "null_rate": round((untiered / total_servers) * 100.0, 2)
        if total_servers
        else 0.0,
        "by_source": by_source,
    }


def risk_tier_null_rate(
    db: Session,
    registry_source: Optional[str] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """Compatibility wrapper for the registry risk-tier null-rate computation."""
    return compute_registry_risk_tier_null_rate(db, registry_source, limit)


def get_registry_risk_tier_null_rate(
    db: Session,
    registry_source: Optional[str] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """Compatibility wrapper for the registry risk-tier null-rate computation."""
    return compute_registry_risk_tier_null_rate(db, registry_source, limit)


if __name__ == "__main__":
    from datetime import timedelta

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
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    that_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/risk-tier-null-rate")
    def registry_risk_tier_null_rate_endpoint(
        registry_source: Optional[str] = None,
        limit: int = 100,
        db: Session = Depends(get_session),
    ):
        return compute_registry_risk_tier_null_rate(db, registry_source, limit)

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-1",
                    name="Self test one",
                    registry_source="alpha",
                    risk_tier="low",
                    verdict="approved",
                    last_assessed=now - timedelta(days=2),
                ),
                McpServerRegistry(
                    server_id="self-test-2",
                    name="Self test two",
                    registry_source="alpha",
                    risk_tier=None,
                    verdict="pending",
                    last_assessed=now - timedelta(days=4),
                ),
                McpServerRegistry(
                    server_id="self-test-3",
                    name="Self test three",
                    registry_source="beta",
                    risk_tier="high",
                    verdict="approved",
                    last_assessed=now - timedelta(days=1),
                ),
                McpServerRegistry(
                    server_id="self-test-4",
                    name="Self test four",
                    registry_source="beta",
                    risk_tier=None,
                    verdict="pending",
                    last_assessed=now - timedelta(days=3),
                ),
            ]
        )
        session.commit()

    with TestClient(that_app) as client:
        response = client.get("/api/registry/risk-tier-null-rate")
        assert response.status_code == 200
        payload = response.json()
        assert payload["untiered"] == 2
        assert payload["null_rate"] == 50.0
        assert len(payload["by_source"]) == 2

    print("PASS")