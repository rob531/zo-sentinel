from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def _source_value(value: Any) -> str:
    return value if value not in (None, "") else "UNKNOWN"


def build_registry_verdict_source_crosstab(db: Session) -> Dict[str, Any]:
    """Build a registry source cross-tabulation from the real registry table."""
    source_expr = func.coalesce(
        func.nullif(McpServerRegistry.registry_source, ""), "UNKNOWN"
    )
    verdict_expr = func.coalesce(
        func.nullif(McpServerRegistry.verdict, ""), "UNKNOWN"
    )
    tier_expr = func.coalesce(
        func.nullif(McpServerRegistry.risk_tier, ""), "UNKNOWN"
    )

    source_rows = db.execute(
        select(
            source_expr.label("registry_source"),
            func.count().label("servers"),
            func.avg(McpServerRegistry.trust_score).label("avg_trust_score"),
            func.avg(McpServerRegistry.confidence).label("avg_confidence"),
            func.max(McpServerRegistry.last_assessed).label("last_assessed_max"),
        )
        .group_by(source_expr)
        .order_by(source_expr)
    ).all()

    verdict_rows = db.execute(
        select(
            source_expr.label("registry_source"),
            verdict_expr.label("verdict"),
            func.count().label("count"),
        )
        .group_by(source_expr, verdict_expr)
        .order_by(source_expr, verdict_expr)
    ).all()

    tier_rows = db.execute(
        select(
            source_expr.label("registry_source"),
            tier_expr.label("risk_tier"),
            func.count().label("count"),
        )
        .group_by(source_expr, tier_expr)
        .order_by(source_expr, tier_expr)
    ).all()

    verdicts_by_source: Dict[str, List[Dict[str, Any]]] = {}
    for source, verdict, count in verdict_rows:
        verdicts_by_source.setdefault(_source_value(source), []).append(
            {"verdict": _source_value(verdict), "count": int(count)}
        )

    tiers_by_source: Dict[str, List[Dict[str, Any]]] = {}
    for source, tier, count in tier_rows:
        tiers_by_source.setdefault(_source_value(source), []).append(
            {"risk_tier": _source_value(tier), "count": int(count)}
        )

    by_source: List[Dict[str, Any]] = []
    total_servers = 0
    for source, servers, avg_trust, avg_confidence, last_assessed in source_rows:
        source_name = _source_value(source)
        server_count = int(servers)
        total_servers += server_count

        by_source.append(
            {
                "registry_source": source_name,
                "servers": server_count,
                "verdicts": verdicts_by_source.get(source_name, []),
                "tiers": tiers_by_source.get(source_name, []),
                "avg_trust_score": (
                    float(avg_trust) if avg_trust is not None else None
                ),
                "avg_confidence": (
                    float(avg_confidence) if avg_confidence is not None else None
                ),
                "last_assessed_max": last_assessed,
            }
        )

    return {"total_servers": total_servers, "by_source": by_source}


# Descriptive aliases for callers that use either build or get naming.
get_registry_verdict_source_crosstab = build_registry_verdict_source_crosstab
registry_verdict_source_crosstab = build_registry_verdict_source_crosstab


def _self_test() -> None:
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
    TestSession = sessionmaker(bind=engine, expire_on_commit=False)

    def override_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_session

    @that_app.get("/api/registry/verdict-source-crosstab")
    def registry_verdict_source_crosstab_endpoint(
        db: Session = Depends(get_session),
    ):
        return build_registry_verdict_source_crosstab(db)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-1",
                    registry_source="source-a",
                    verdict="SAFE",
                    risk_tier="LOW",
                    trust_score=0.90,
                    confidence=0.95,
                    last_assessed=datetime(2025, 1, 1, 12, 0, 0),
                ),
                McpServerRegistry(
                    server_id="self-test-2",
                    registry_source="source-a",
                    verdict="REVIEW",
                    risk_tier="MEDIUM",
                    trust_score=0.70,
                    confidence=0.80,
                    last_assessed=datetime(2025, 1, 2, 12, 0, 0),
                ),
                McpServerRegistry(
                    server_id="self-test-3",
                    registry_source="source-b",
                    verdict="SAFE",
                    risk_tier="LOW",
                    trust_score=0.85,
                    confidence=0.90,
                    last_assessed=datetime(2025, 1, 3, 12, 0, 0),
                ),
            ]
        )
        session.commit()

    response = TestClient(that_app).get(
        "/api/registry/verdict-source-crosstab"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 3
    assert len(payload["by_source"]) == 2
    assert any(
        verdict["verdict"] == "SAFE"
        for source in payload["by_source"]
        for verdict in source["verdicts"]
    )
    print("PASS")


if __name__ == "__main__":
    _self_test()