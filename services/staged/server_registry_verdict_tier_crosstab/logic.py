"""Logic for the server registry verdict/risk-tier crosstab."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


VERDICTS = (
    "TRUSTED_GENERAL",
    "TRUSTED_RESEARCH",
    "ENTERPRISE_CONTROLLED",
    "CAUTION_LIMITED",
    "HIGH_RISK_ISOLATED",
    "KNOWN_THREAT",
    "INSUFFICIENT",
)

RISK_TIERS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")


def verdict_tier_crosstab(db: Session) -> Dict[str, object]:
    """Build a registry crosstab using the real ORM model."""
    rows = db.execute(
        select(
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
            func.count(),
        ).group_by(
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
        )
    ).all()

    by_verdict: Dict[str, int] = {}
    by_tier: Dict[str, int] = {}
    matrix: Dict[tuple[str, str], int] = {}

    for verdict_value, tier_value, count in rows:
        verdict = verdict_value or "UNKNOWN"
        tier = tier_value or "UNKNOWN"
        count = int(count)

        by_verdict[verdict] = by_verdict.get(verdict, 0) + count
        by_tier[tier] = by_tier.get(tier, 0) + count
        matrix[(verdict, tier)] = matrix.get((verdict, tier), 0) + count

    total = sum(by_verdict.values())

    return {
        "total": total,
        "by_verdict": [
            {"verdict": verdict, "count": count}
            for verdict, count in by_verdict.items()
        ],
        "by_tier": [
            {"tier": tier, "count": count}
            for tier, count in by_tier.items()
        ],
        "matrix": [
            {"verdict": verdict, "tier": tier, "count": count}
            for (verdict, tier), count in matrix.items()
        ],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def get_verdict_tier_crosstab(db: Session) -> Dict[str, object]:
    """Compatibility alias for callers using a getter-style name."""
    return verdict_tier_crosstab(db)


def build_crosstab(db: Session) -> Dict[str, object]:
    """Compatibility alias for callers using a builder-style name."""
    return verdict_tier_crosstab(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)
    test_db = TestSession()

    test_db.add_all(
        [
            McpServerRegistry(
                server_id="crosstab-test-1",
                verdict="TRUSTED_GENERAL",
                risk_tier="LOW",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="crosstab-test-2",
                verdict="TRUSTED_GENERAL",
                risk_tier="MEDIUM",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="crosstab-test-3",
                verdict="TRUSTED_RESEARCH",
                risk_tier="LOW",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="crosstab-test-4",
                verdict="TRUSTED_RESEARCH",
                risk_tier="MEDIUM",
                registry_source="test",
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/verdict-tier-crosstab")
    def read_crosstab(db: Session = Depends(get_session)):
        return verdict_tier_crosstab(db)

    test_app.dependency_overrides[get_session] = lambda: test_db

    with TestClient(test_app) as client:
        response = client.get("/api/registry/verdict-tier-crosstab")
        assert response.status_code == 200
        payload = response.json()

    assert set(payload) == {
        "total",
        "by_verdict",
        "by_tier",
        "matrix",
        "generated_at",
    }
    assert payload["total"] == 4
    assert any(
        cell["verdict"] == "TRUSTED_GENERAL"
        and cell["tier"] == "LOW"
        and cell["count"] == 1
        for cell in payload["matrix"]
    )

    print("PASS")