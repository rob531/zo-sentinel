"""Logic layer for registry facet search."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def _filters(
    q: Optional[str],
    registry_source: Optional[str],
    risk_tier: Optional[str],
    verdict: Optional[str],
) -> tuple[Any, ...]:
    clauses = []

    if q:
        pattern = f"%{q}%"
        clauses.append(
            or_(
                McpServerRegistry.name.ilike(pattern),
                McpServerRegistry.description.ilike(pattern),
            )
        )

    if registry_source is not None:
        clauses.append(McpServerRegistry.registry_source == registry_source)
    if risk_tier is not None:
        clauses.append(McpServerRegistry.risk_tier == risk_tier)
    if verdict is not None:
        clauses.append(McpServerRegistry.verdict == verdict)

    return tuple(clauses)


def _facet_counts(
    db: Session,
    column: Any,
    filters: tuple[Any, ...],
) -> Dict[str, int]:
    rows = db.execute(
        select(column, func.count())
        .select_from(McpServerRegistry)
        .where(*filters)
        .group_by(column)
    ).all()

    counts: Dict[str, int] = {}
    for value, count in rows:
        key = str(value) if value is not None else "unknown"
        counts[key] = int(count)
    return counts


def search_registry(
    db: Session,
    q: Optional[str] = None,
    registry_source: Optional[str] = None,
    risk_tier: Optional[str] = None,
    verdict: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Search the registry and calculate facets over the filtered result set."""
    filters = _filters(q, registry_source, risk_tier, verdict)

    count = int(
        db.execute(
            select(func.count())
            .select_from(McpServerRegistry)
            .where(*filters)
        ).scalar_one()
    )

    rows = db.execute(
        select(McpServerRegistry)
        .where(*filters)
        .order_by(McpServerRegistry.server_id)
        .limit(max(0, int(limit)))
    ).scalars().all()

    items = [
        {
            "server_id": row.server_id,
            "name": row.name,
            "registry_source": row.registry_source,
            "risk_tier": row.risk_tier,
            "verdict": row.verdict,
            "trust_score": row.trust_score,
            "confidence": row.confidence,
            "last_seen": row.last_seen,
        }
        for row in rows
    ]

    return {
        "count": count,
        "items": items,
        "facets": {
            "registry_source": _facet_counts(
                db, McpServerRegistry.registry_source, filters
            ),
            "risk_tier": _facet_counts(db, McpServerRegistry.risk_tier, filters),
            "verdict": _facet_counts(db, McpServerRegistry.verdict, filters),
        },
    }


def get_registry_facets(
    db: Session,
    q: Optional[str] = None,
    registry_source: Optional[str] = None,
    risk_tier: Optional[str] = None,
    verdict: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    return search_registry(
        db,
        q=q,
        registry_source=registry_source,
        risk_tier=risk_tier,
        verdict=verdict,
        limit=limit,
    )


def search_registry_facets(
    db: Session,
    q: Optional[str] = None,
    registry_source: Optional[str] = None,
    risk_tier: Optional[str] = None,
    verdict: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    return search_registry(
        db,
        q=q,
        registry_source=registry_source,
        risk_tier=risk_tier,
        verdict=verdict,
        limit=limit,
    )


if __name__ == "__main__":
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
    Session = sessionmaker(bind=engine)

    db = Session()
    now = datetime.now(timezone.utc)
    seed_rows = [
        McpServerRegistry(
            server_id="registry-1",
            name="Registry One",
            description="First registry server",
            registry_source="source-a",
            risk_tier="low",
            verdict="trusted",
            trust_score=0.95,
            confidence=0.99,
            last_seen=now,
        ),
        McpServerRegistry(
            server_id="registry-2",
            name="Registry Two",
            description="Second registry server",
            registry_source="source-a",
            risk_tier="medium",
            verdict="review",
            trust_score=0.75,
            confidence=0.90,
            last_seen=now,
        ),
        McpServerRegistry(
            server_id="registry-3",
            name="Registry Three",
            description="Third registry server",
            registry_source="source-a",
            risk_tier="high",
            verdict="blocked",
            trust_score=0.20,
            confidence=0.85,
            last_seen=now,
        ),
        McpServerRegistry(
            server_id="registry-4",
            name="Registry Four",
            description="Fourth registry server",
            registry_source="source-b",
            risk_tier="low",
            verdict="trusted",
            trust_score=0.90,
            confidence=0.92,
            last_seen=now,
        ),
        McpServerRegistry(
            server_id="registry-5",
            name="Registry Five",
            description="Fifth registry server",
            registry_source="source-b",
            risk_tier="medium",
            verdict="review",
            trust_score=0.70,
            confidence=0.88,
            last_seen=now,
        ),
    ]
    db.add_all(seed_rows)
    db.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/facets")
    def registry_facets(
        q: Optional[str] = None,
        registry_source: Optional[str] = None,
        risk_tier: Optional[str] = None,
        verdict: Optional[str] = None,
        limit: int = 50,
        session: Session = Depends(get_session),
    ):
        return search_registry(
            session,
            q=q,
            registry_source=registry_source,
            risk_tier=risk_tier,
            verdict=verdict,
            limit=limit,
        )

    def override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/facets")
        assert response.status_code == 200
        payload = response.json()
        assert payload["count"] == 5
        assert sum(payload["facets"]["registry_source"].values()) == 5

        response = client.get(
            "/api/registry/facets",
            params={"registry_source": "source-a"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["count"] == 3
        assert len(payload["items"]) == 3
        assert all(
            item["registry_source"] == "source-a" for item in payload["items"]
        )

    print("PASS")