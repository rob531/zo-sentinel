"""logic.py -- registry verdict and risk-tier aggregation for the app surface."""

from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


def _bucket(value: Optional[str], unknown: str = "UNKNOWN") -> str:
    """Return a stable, non-empty bucket label."""
    if value is None:
        return unknown
    text = str(value).strip()
    return text if text else unknown


def get_registry_verdict_mix(
    db: Session,
    registry_source: Optional[str] = None,
) -> Dict[str, Any]:
    """Aggregate registry server counts by source, risk tier, and verdict.

    The overall-risk score is selected as a correlated scalar subquery so that
    each registry server contributes at most once even when it has multiple
    historical ``overall_risk`` assessments.
    """
    latest_overall_risk = (
        select(McpLlmAxisScore.p_top)
        .where(
            McpLlmAxisScore.server_id == McpServerRegistry.server_id,
            McpLlmAxisScore.axis_name == "overall_risk",
        )
        .order_by(
            McpLlmAxisScore.scored_at.desc(),
            McpLlmAxisScore.id.desc(),
        )
        .limit(1)
        .scalar_subquery()
    )

    statement = select(
        McpServerRegistry.registry_source,
        McpServerRegistry.risk_tier,
        McpServerRegistry.verdict,
        McpServerRegistry.trust_score,
        McpServerRegistry.last_assessed,
        latest_overall_risk.label("latest_overall_risk"),
    )
    if registry_source is not None:
        statement = statement.where(
            McpServerRegistry.registry_source == registry_source
        )

    source_rows: Dict[str, Dict[str, Any]] = {}
    total_servers = 0

    for source, risk_tier, verdict, trust_score, last_assessed, _score in db.execute(
        statement
    ):
        source_name = _bucket(source)
        tier_name = _bucket(risk_tier)
        verdict_name = _bucket(verdict)

        source_row = source_rows.setdefault(
            source_name,
            {
                "registry_source": source_name,
                "total": 0,
                "tiers": {},
                "verdicts": {},
            },
        )
        source_row["total"] += 1
        source_row["tiers"][tier_name] = source_row["tiers"].get(tier_name, 0) + 1
        source_row["verdicts"][verdict_name] = (
            source_row["verdicts"].get(verdict_name, 0) + 1
        )
        total_servers += 1

    sources = []
    for source_name in sorted(source_rows):
        row = source_rows[source_name]
        sources.append(
            {
                "registry_source": row["registry_source"],
                "total": row["total"],
                "tiers": {
                    key: row["tiers"][key] for key in sorted(row["tiers"])
                },
                "verdicts": {
                    key: row["verdicts"][key] for key in sorted(row["verdicts"])
                },
            }
        )

    return {
        "total_servers": total_servers,
        "sources": sources,
    }


def get_verdict_mix(
    db: Session,
    registry_source: Optional[str] = None,
) -> Dict[str, Any]:
    """Compatibility alias for :func:`get_registry_verdict_mix`."""
    return get_registry_verdict_mix(db, registry_source=registry_source)


def get_verdict_mix_matrix(
    db: Session,
    registry_source: Optional[str] = None,
) -> Dict[str, Any]:
    """Compatibility alias for :func:`get_registry_verdict_mix`."""
    return get_registry_verdict_mix(db, registry_source=registry_source)


def registry_verdict_mix(
    db: Session,
    registry_source: Optional[str] = None,
) -> Dict[str, Any]:
    """Compatibility alias for :func:`get_registry_verdict_mix`."""
    return get_registry_verdict_mix(db, registry_source=registry_source)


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
    McpServerRegistry.__table__.create(test_engine)
    McpLlmAxisScore.__table__.create(test_engine)
    TestingSession = sessionmaker(bind=test_engine)

    with TestingSession() as test_db:
        test_db.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-1",
                    registry_source="registry-a",
                    risk_tier="LOW",
                    verdict="trusted",
                ),
                McpServerRegistry(
                    server_id="self-test-2",
                    registry_source="registry-a",
                    risk_tier="MEDIUM",
                    verdict="review",
                ),
                McpServerRegistry(
                    server_id="self-test-3",
                    registry_source="registry-b",
                    risk_tier="HIGH",
                    verdict="risky",
                ),
                McpLlmAxisScore(
                    id=1,
                    server_id="self-test-1",
                    axis_name="overall_risk",
                    model_version="self-test",
                    p_top=0.1,
                ),
            ]
        )
        test_db.commit()

        test_app = FastAPI()

        @test_app.get("/api/registry/verdict-mix")
        def read_verdict_mix(
            registry_source: Optional[str] = None,
            db: Session = Depends(get_session),
        ):
            return get_registry_verdict_mix(db, registry_source=registry_source)

        test_app.dependency_overrides[get_session] = lambda: test_db
        response = TestClient(test_app).get("/api/registry/verdict-mix")

        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 3
        assert payload["sources"][0]["tiers"]["LOW"] == 1

    print("PASS")