"""logic.py -- scan-count-by-tier computation over the real registry."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def get_scan_count_by_tier(
    db: Session,
    min_scan_count: int = 0,
    source: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Return registry scan-count aggregates and the most rescanned servers."""
    min_scan_count = max(0, int(min_scan_count))
    limit = max(0, int(limit))

    filters = [McpServerRegistry.scan_count >= min_scan_count]
    if source is not None:
        filters.append(McpServerRegistry.registry_source == source)

    tier_expression = func.coalesce(McpServerRegistry.risk_tier, "untiered")
    tier_rows = db.execute(
        select(
            tier_expression.label("risk_tier"),
            func.count().label("servers"),
            func.avg(func.coalesce(McpServerRegistry.scan_count, 0)).label(
                "avg_scan_count"
            ),
            func.max(func.coalesce(McpServerRegistry.scan_count, 0)).label(
                "max_scan_count"
            ),
            func.sum(func.coalesce(McpServerRegistry.scan_count, 0)).label(
                "total_scans"
            ),
        )
        .where(*filters)
        .group_by(tier_expression)
    ).all()

    tiers: List[Dict[str, Any]] = []
    for row in tier_rows:
        tiers.append(
            {
                "risk_tier": str(row.risk_tier),
                "servers": int(row.servers),
                "avg_scan_count": float(row.avg_scan_count or 0),
                "max_scan_count": int(row.max_scan_count or 0),
                "total_scans": int(row.total_scans or 0),
            }
        )

    tiers.sort(key=lambda item: item["risk_tier"])
    total_servers = sum(item["servers"] for item in tiers)

    top_rows = db.execute(
        select(McpServerRegistry)
        .where(*filters)
        .order_by(
            func.coalesce(McpServerRegistry.scan_count, 0).desc(),
            McpServerRegistry.name.asc(),
            McpServerRegistry.server_id.asc(),
        )
        .limit(limit)
    ).scalars().all()

    top_rescanned = [
        {
            "server_id": row.server_id,
            "name": row.name,
            "risk_tier": row.risk_tier or "untiered",
            "verdict": row.verdict,
            "scan_count": int(row.scan_count or 0),
            "last_scanned": row.last_scanned,
            "last_seen": row.last_seen,
        }
        for row in top_rows
    ]

    return {
        "tiers": tiers,
        "top_rescanned": top_rescanned,
        "total_servers": total_servers,
    }


def scan_count_by_tier(
    db: Session,
    min_scan_count: int = 0,
    source: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Compatibility entry point for the registry scan-count-by-tier service."""
    return get_scan_count_by_tier(
        db,
        min_scan_count=min_scan_count,
        source=source,
        limit=limit,
    )


def compute_scan_count_by_tier(
    db: Session,
    min_scan_count: int = 0,
    source: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Compute registry scan-count-by-tier results."""
    return get_scan_count_by_tier(
        db,
        min_scan_count=min_scan_count,
        source=source,
        limit=limit,
    )


if __name__ == "__main__":
    from datetime import datetime, timedelta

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

    db = SessionLocal()
    now = datetime.utcnow()
    seed_rows = [
        McpServerRegistry(
            server_id="registry-1",
            name="Alpha",
            registry_source="contract",
            verdict="malicious",
            risk_tier="high",
            scan_count=9,
            last_scanned=now,
            last_seen=now,
            confidence=0.99,
        ),
        McpServerRegistry(
            server_id="registry-2",
            name="Beta",
            registry_source="contract",
            verdict="suspicious",
            risk_tier="medium",
            scan_count=6,
            last_scanned=now - timedelta(minutes=1),
            last_seen=now,
            confidence=0.95,
        ),
        McpServerRegistry(
            server_id="registry-3",
            name="Gamma",
            registry_source="contract",
            verdict="safe",
            risk_tier="low",
            scan_count=3,
            last_scanned=now - timedelta(minutes=2),
            last_seen=now,
            confidence=0.90,
        ),
        McpServerRegistry(
            server_id="registry-4",
            name="Delta",
            registry_source="contract",
            verdict="malicious",
            risk_tier="high",
            scan_count=8,
            last_scanned=now - timedelta(minutes=3),
            last_seen=now,
            confidence=0.98,
        ),
        McpServerRegistry(
            server_id="registry-5",
            name="Epsilon",
            registry_source="contract",
            verdict="suspicious",
            risk_tier="medium",
            scan_count=5,
            last_scanned=now - timedelta(minutes=4),
            last_seen=now,
            confidence=0.92,
        ),
        McpServerRegistry(
            server_id="registry-6",
            name="Zeta",
            registry_source="contract",
            verdict="unknown",
            risk_tier=None,
            scan_count=2,
            last_scanned=now - timedelta(minutes=5),
            last_seen=now,
            confidence=0.70,
        ),
    ]
    db.add_all(seed_rows)
    db.commit()

    that_app = FastAPI()

    def override_session() -> Session:
        return db

    that_app.dependency_overrides[get_session] = override_session

    @that_app.get("/api/registry/scan-count-by-tier")
    def registry_scan_count_by_tier(
        min_scan_count: int = 0,
        source: Optional[str] = None,
        limit: int = 50,
        session: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_scan_count_by_tier(
            session,
            min_scan_count=min_scan_count,
            source=source,
            limit=limit,
        )

    with TestClient(that_app) as client:
        response = client.get("/api/registry/scan-count-by-tier")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 6
        assert sum(tier["servers"] for tier in payload["tiers"]) == 6
        scan_counts = [
            item["scan_count"] for item in payload["top_rescanned"]
        ]
        assert scan_counts == sorted(scan_counts, reverse=True)

    db.close()
    engine.dispose()
    print("PASS")