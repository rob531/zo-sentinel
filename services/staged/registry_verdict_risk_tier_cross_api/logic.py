"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


VERDICT_LABELS = (
    "TRUSTED_GENERAL",
    "TRUSTED_RESEARCH",
    "ENTERPRISE_CONTROLLED",
    "CAUTION_LIMITED",
    "HIGH_RISK_ISOLATED",
    "KNOWN_THREAT",
    "INSUFFICIENT",
)

_VERDICT_SET = frozenset(VERDICT_LABELS)


def build_verdict_risk_tier_cross(
    db: Session, registry_source: Optional[str] = None
) -> Dict[str, Any]:
    """Build a verdict-by-risk-tier cross-tabulation for one registry source."""
    statement = select(
        McpServerRegistry.verdict,
        McpServerRegistry.risk_tier,
        func.count(McpServerRegistry.server_id),
    )
    if registry_source is not None:
        statement = statement.where(
            McpServerRegistry.registry_source == registry_source
        )
    statement = statement.group_by(
        McpServerRegistry.verdict,
        McpServerRegistry.risk_tier,
    )

    rows = db.execute(statement).all()

    cross_counts: Dict[tuple, int] = {}
    for verdict, risk_tier, count in rows:
        if verdict not in _VERDICT_SET:
            continue
        cross_counts[(verdict, risk_tier)] = int(count)

    verdict_counts = {label: 0 for label in VERDICT_LABELS}
    tier_counts: Dict[str, int] = {}
    unclassified = 0

    for (verdict, risk_tier), count in cross_counts.items():
        verdict_counts[verdict] += count
        if risk_tier is None:
            unclassified += count
        else:
            tier_counts[risk_tier] = tier_counts.get(risk_tier, 0) + count

    total_statement = select(func.count(McpServerRegistry.server_id))
    average_statement = select(func.avg(McpServerRegistry.trust_score))
    if registry_source is not None:
        total_statement = total_statement.where(
            McpServerRegistry.registry_source == registry_source
        )
        average_statement = average_statement.where(
            McpServerRegistry.registry_source == registry_source
        )

    servers = int(db.execute(total_statement).scalar() or 0)
    average = db.execute(average_statement).scalar()

    cross_tab = [
        {
            "verdict": verdict,
            "risk_tier": risk_tier,
            "count": count,
        }
        for (verdict, risk_tier), count in sorted(
            cross_counts.items(),
            key=lambda item: (
                VERDICT_LABELS.index(item[0][0]),
                item[0][1] is None,
                item[0][1] or "",
            ),
        )
    ]

    return {
        "registry_source": registry_source,
        "cross_tab": cross_tab,
        "totals": {
            "servers": servers,
            "verdicts": verdict_counts,
            "tiers": tier_counts,
        },
        "avg_trust_score": float(average) if average is not None else None,
        "unclassified": unclassified,
    }


# Compatibility aliases for routers using the service's shorter naming styles.
def get_verdict_risk_tier_cross(
    db: Session, registry_source: Optional[str] = None
) -> Dict[str, Any]:
    return build_verdict_risk_tier_cross(db, registry_source)


def get_verdict_tier_cross(
    db: Session, registry_source: Optional[str] = None
) -> Dict[str, Any]:
    return build_verdict_risk_tier_cross(db, registry_source)


def registry_verdict_risk_tier_cross(
    db: Session, registry_source: Optional[str] = None
) -> Dict[str, Any]:
    return build_verdict_risk_tier_cross(db, registry_source)


def __main__() -> None:
    """Exercise the real ORM/query path against a local SQLite fixture."""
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
    session_factory = sessionmaker(bind=engine)

    with session_factory() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="selftest-1",
                    name="selftest-one",
                    registry_source="S",
                    trust_score=0.9,
                    verdict="TRUSTED_GENERAL",
                    risk_tier="LOW",
                ),
                McpServerRegistry(
                    server_id="selftest-2",
                    name="selftest-two",
                    registry_source="S",
                    trust_score=0.8,
                    verdict="TRUSTED_GENERAL",
                    risk_tier="LOW",
                ),
                McpServerRegistry(
                    server_id="selftest-3",
                    name="selftest-three",
                    registry_source="S",
                    trust_score=0.6,
                    verdict="CAUTION_LIMITED",
                    risk_tier="MEDIUM",
                ),
                McpServerRegistry(
                    server_id="selftest-4",
                    name="selftest-four",
                    registry_source="S",
                    trust_score=0.4,
                    verdict="CAUTION_LIMITED",
                    risk_tier="MEDIUM",
                ),
                McpServerRegistry(
                    server_id="selftest-5",
                    name="selftest-five",
                    registry_source="S",
                    trust_score=0.2,
                    verdict="HIGH_RISK_ISOLATED",
                    risk_tier="HIGH",
                ),
            ]
        )
        db.commit()

        local_app = FastAPI()

        def override_get_session():
            yield db

        local_app.dependency_overrides[get_session] = override_get_session

        @local_app.get("/api/registry/verdict-tier-cross")
        def verdict_tier_cross(
            registry_source: str = "S",
            session: Session = Depends(get_session),
        ):
            return build_verdict_risk_tier_cross(session, registry_source)

        with TestClient(local_app) as client:
            response = client.get(
                "/api/registry/verdict-tier-cross",
                params={"registry_source": "S"},
            )
            assert response.status_code == 200
            payload = response.json()
            assert payload["totals"]["servers"] == 5
            assert any(
                row["verdict"] == "TRUSTED_GENERAL"
                and row["risk_tier"] == "LOW"
                and row["count"] == 2
                for row in payload["cross_tab"]
            )
            assert payload["avg_trust_score"] is not None

    print("PASS")


if __name__ == "__main__":
    __main__()