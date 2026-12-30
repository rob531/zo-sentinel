"""Data and computation layer for the unauthenticated tier crosstab service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List

from sqlalchemy import String, case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpUnauthAccess


_TRUE_VALUES = {"true", "1", "yes", "y", "t"}
_FALSE_VALUES = {"false", "0", "no", "n", "f"}


def _access_value(value: Any) -> str:
    """Normalize an unauth_access value to true, false, or unknown."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "unknown"
    normalized = str(value).strip().lower()
    if normalized in _TRUE_VALUES:
        return "true"
    if normalized in _FALSE_VALUES:
        return "false"
    return "unknown"


def _access_expression() -> Any:
    return func.lower(
        func.trim(func.cast(McpUnauthAccess.unauth_access, String))
    )


def unauth_tier_crosstab(db: Session) -> Dict[str, Any]:
    """Build the unauthenticated-access/registry crosstab from app tables."""
    matrix_rows = db.execute(
        select(
            McpServerRegistry.risk_tier,
            McpUnauthAccess.unauth_access,
            func.count(McpServerRegistry.server_id),
        )
        .select_from(McpServerRegistry)
        .outerjoin(
            McpUnauthAccess,
            McpUnauthAccess.server_id == McpServerRegistry.server_id,
        )
        .group_by(
            McpServerRegistry.risk_tier,
            McpUnauthAccess.unauth_access,
        )
    ).all()

    matrix_counts: Dict[tuple[str, str], int] = {}
    for risk_tier, unauth_access, count in matrix_rows:
        tier = risk_tier or "unknown"
        access = _access_value(unauth_access)
        key = (tier, access)
        matrix_counts[key] = matrix_counts.get(key, 0) + int(count or 0)

    matrix: List[Dict[str, Any]] = [
        {
            "risk_tier": risk_tier,
            "unauth_access": unauth_access,
            "count": count,
        }
        for (risk_tier, unauth_access), count in sorted(matrix_counts.items())
    ]

    is_true = case((_access_expression() == "true", 1), else_=0)
    source_rows = db.execute(
        select(
            McpServerRegistry.registry_source,
            func.count(McpServerRegistry.server_id),
            func.sum(is_true),
            func.count(McpServerRegistry.trust_score),
            func.avg(McpServerRegistry.trust_score),
        )
        .select_from(McpServerRegistry)
        .outerjoin(
            McpUnauthAccess,
            McpUnauthAccess.server_id == McpServerRegistry.server_id,
        )
        .group_by(McpServerRegistry.registry_source)
    ).all()

    by_source: List[Dict[str, Any]] = []
    total_servers = 0
    total_unauth_servers = 0
    for registry_source, server_count, unauth_count, scored_count, avg_score in source_rows:
        source = registry_source or "unknown"
        unauth_servers = int(unauth_count or 0)
        total_servers += int(server_count or 0)
        total_unauth_servers += unauth_servers
        by_source.append(
            {
                "registry_source": source,
                "unauth_servers": unauth_servers,
                "scored_servers": int(scored_count or 0),
                "avg_trust_score": (
                    float(avg_score) if avg_score is not None else None
                ),
            }
        )

    by_source.sort(key=lambda row: row["registry_source"])

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "matrix": matrix,
        "by_source": by_source,
        "totals": {
            "servers": total_servers,
            "unauth_servers": total_unauth_servers,
        },
    }


# Keep common service-layer naming variants available to thin routers.
get_unauth_tier_crosstab = unauth_tier_crosstab
build_tier_crosstab = unauth_tier_crosstab
compute_tier_crosstab = unauth_tier_crosstab


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    McpUnauthAccess.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-1",
                    name="one",
                    risk_tier="high",
                    registry_source="source-a",
                    trust_score=0.9,
                ),
                McpServerRegistry(
                    server_id="self-test-2",
                    name="two",
                    risk_tier="high",
                    registry_source="source-a",
                    trust_score=0.8,
                ),
                McpServerRegistry(
                    server_id="self-test-3",
                    name="three",
                    risk_tier="low",
                    registry_source="source-b",
                    trust_score=0.7,
                ),
                McpServerRegistry(
                    server_id="self-test-4",
                    name="four",
                    risk_tier="low",
                    registry_source="source-b",
                    trust_score=0.6,
                ),
            ]
        )
        db.add_all(
            [
                McpUnauthAccess(
                    server_id="self-test-1",
                    source="source-a",
                    unauth_access="true",
                    url="https://one.example",
                ),
                McpUnauthAccess(
                    server_id="self-test-2",
                    source="source-a",
                    unauth_access="false",
                    url="https://two.example",
                ),
                McpUnauthAccess(
                    server_id="self-test-3",
                    source="source-b",
                    unauth_access="true",
                    url="https://three.example",
                ),
                McpUnauthAccess(
                    server_id="self-test-4",
                    source="source-b",
                    unauth_access="false",
                    url="https://four.example",
                ),
            ]
        )
        db.commit()

        result = unauth_tier_crosstab(db)
        assert result["totals"]["servers"] == 4
        assert result["totals"]["unauth_servers"] == 2
        assert {
            "risk_tier": "high",
            "unauth_access": "true",
            "count": 1,
        } in result["matrix"]
        assert {
            "risk_tier": "low",
            "unauth_access": "true",
            "count": 1,
        } in result["matrix"]

    print("PASS")