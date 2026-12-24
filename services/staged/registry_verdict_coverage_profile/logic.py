"""Logic for the registry verdict coverage profile service."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def registry_verdict_coverage_profile(db: Session) -> Dict[str, Any]:
    """Build registry coverage and verdict tier counts from the real registry."""
    rows = db.execute(
        select(McpServerRegistry.registry_source, McpServerRegistry.risk_tier)
    ).all()

    source_counts: Dict[str, Dict[str, int]] = {}
    tier_counts: Dict[str, int] = {}
    total_servers = 0
    scored = 0

    for registry_source, risk_tier in rows:
        total_servers += 1
        source_name = registry_source or "unknown"
        tier_name = risk_tier.strip() if isinstance(risk_tier, str) else risk_tier
        is_scored = bool(tier_name)

        source = source_counts.setdefault(
            source_name, {"total": 0, "scored": 0, "unscored": 0}
        )
        source["total"] += 1
        if is_scored:
            scored += 1
            source["scored"] += 1
            tier_counts[tier_name] = tier_counts.get(tier_name, 0) + 1
        else:
            source["unscored"] += 1
            tier_counts["unscored"] = tier_counts.get("unscored", 0) + 1

    unscored = total_servers - scored
    coverage_pct = round((scored / total_servers) * 100, 2) if total_servers else 0.0

    by_source: List[Dict[str, Any]] = []
    for registry_source, counts in sorted(source_counts.items()):
        source_coverage = (
            round((counts["scored"] / counts["total"]) * 100, 2)
            if counts["total"]
            else 0.0
        )
        by_source.append(
            {
                "registry_source": registry_source,
                "total": counts["total"],
                "scored": counts["scored"],
                "unscored": counts["unscored"],
                "coverage_pct": source_coverage,
            }
        )

    by_tier = [
        {"risk_tier": risk_tier, "count": count}
        for risk_tier, count in sorted(
            tier_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]

    return {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "total_servers": total_servers,
        "scored": scored,
        "unscored": unscored,
        "coverage_pct": coverage_pct,
        "by_source": by_source,
        "by_tier": by_tier,
    }


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=test_engine)
    SessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    test_db = SessionLocal()

    test_db.add_all(
        [
            McpServerRegistry(
                server_id="self-test-1",
                registry_source="source-a",
                risk_tier="high",
            ),
            McpServerRegistry(
                server_id="self-test-2",
                registry_source="source-a",
                risk_tier="low",
            ),
            McpServerRegistry(
                server_id="self-test-3",
                registry_source="source-b",
                risk_tier=None,
            ),
        ]
    )
    test_db.commit()

    that_app = FastAPI()

    @that_app.get("/api/registry/verdict-coverage")
    def verdict_coverage(db: Session = Depends(get_session)):
        return registry_verdict_coverage_profile(db)

    def override_get_session():
        yield test_db

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/registry/verdict-coverage")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_servers"] == 3
    assert payload["unscored"] == 1
    assert len(payload["by_source"]) == 2
    print("PASS")
    test_db.close()
    test_engine.dispose()