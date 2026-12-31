"""Logic for unauthenticated access registry coverage."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpUnauthAccess


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _is_flagged(value: Any) -> bool:
    if value is None:
        return False
    return _text(value).strip().lower() not in {"", "unknown"}


def _updated_sort_key(value: Any) -> float:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.timestamp()
    if value is None:
        return float("-inf")
    return float("-inf")


def build_unauth_access_coverage(db: Session) -> Dict[str, Any]:
    """Build coverage statistics from the real registry and access tables."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
            McpUnauthAccess.url,
            McpUnauthAccess.source,
            McpUnauthAccess.unauth_access,
            McpUnauthAccess.updated_at,
        )
        .select_from(McpServerRegistry)
        .outerjoin(
            McpUnauthAccess,
            McpUnauthAccess.server_id == McpServerRegistry.server_id,
        )
    ).all()

    source_stats: Dict[str, Dict[str, Any]] = {}
    recent_flagged: List[Dict[str, str]] = []

    for row in rows:
        registry_source = _text(row.registry_source) or "unknown"
        bucket = source_stats.setdefault(
            registry_source,
            {"observed": 0, "flagged": 0, "tiers": {}},
        )
        bucket["observed"] += 1

        if not _is_flagged(row.unauth_access):
            continue

        bucket["flagged"] += 1
        risk_tier = _text(row.risk_tier) or "unknown"
        bucket["tiers"][risk_tier] = bucket["tiers"].get(risk_tier, 0) + 1

        recent_flagged.append(
            {
                "server_id": _text(row.server_id),
                "name": _text(row.name),
                "url": _text(row.url),
                "source": _text(row.source),
                "unauth_access": _text(row.unauth_access),
                "updated_at": (
                    row.updated_at.isoformat()
                    if isinstance(row.updated_at, datetime)
                    else _text(row.updated_at)
                ),
            }
        )

    recent_flagged.sort(
        key=lambda item: (
            _updated_sort_key(
                next(
                    (
                        row.updated_at
                        for row in rows
                        if _text(row.server_id) == item["server_id"]
                    ),
                    None,
                )
            ),
            item["server_id"],
        ),
        reverse=True,
    )
    recent_flagged = recent_flagged[:20]

    sources = []
    for registry_source in sorted(source_stats):
        bucket = source_stats[registry_source]
        tiers = [
            {"risk_tier": risk_tier, "count": count}
            for risk_tier, count in sorted(bucket["tiers"].items())
        ]
        sources.append(
            {
                "registry_source": registry_source,
                "observed": int(bucket["observed"]),
                "flagged": int(bucket["flagged"]),
                "tiers": tiers,
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sources": sources,
        "recent_flagged": recent_flagged,
    }


def get_unauth_access_coverage(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """FastAPI dependency wrapper for the coverage computation."""
    return build_unauth_access_coverage(db)


def get_coverage(db: Session) -> Dict[str, Any]:
    """Backward-compatible named entry point for the coverage computation."""
    return build_unauth_access_coverage(db)


if __name__ == "__main__":
    from fastapi import FastAPI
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
    McpUnauthAccess.__table__.create(test_engine)

    SessionLocal = sessionmaker(bind=test_engine)
    test_session = SessionLocal()

    test_session.add_all(
        [
            McpServerRegistry(
                server_id="server-a",
                name="Server A",
                registry_source="source-one",
                risk_tier="high",
                trust_score=80,
                url="https://a.example",
            ),
            McpServerRegistry(
                server_id="server-b",
                name="Server B",
                registry_source="source-one",
                risk_tier="medium",
                trust_score=60,
                url="https://b.example",
            ),
            McpServerRegistry(
                server_id="server-c",
                name="Server C",
                registry_source="source-two",
                risk_tier="low",
                trust_score=40,
                url="https://c.example",
            ),
        ]
    )
    test_session.flush()

    test_session.add_all(
        [
            McpUnauthAccess(
                server_id="server-a",
                url="https://a.example",
                unauth_access="enabled",
                source="scan-one",
            ),
            McpUnauthAccess(
                server_id="server-b",
                url="https://b.example",
                unauth_access="enabled",
                source="scan-two",
            ),
            McpUnauthAccess(
                server_id="server-c",
                url="https://c.example",
                unauth_access=None,
                source="scan-three",
            ),
        ]
    )
    test_session.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/unauth-access-coverage")
    def coverage_route(db: Session = Depends(get_session)):
        return build_unauth_access_coverage(db)

    def override_get_session():
        return test_session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/registry/unauth-access-coverage")
    assert response.status_code == 200
    payload = response.json()
    assert sum(source["observed"] for source in payload["sources"]) == 3
    assert sum(source["flagged"] for source in payload["sources"]) == 2
    assert any(source["flagged"] == 2 for source in payload["sources"])
    assert len(payload["recent_flagged"]) == 2
    print("PASS")