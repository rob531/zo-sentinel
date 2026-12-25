from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpRegistryEvent


def get_registry_type_profile(db: Session) -> Dict[str, Any]:
    """Return the publication profile grouped by registry type."""
    total = int(
        db.execute(
            select(func.count())
            .select_from(McpRegistryEvent)
        ).scalar_one()
    )

    registry_type = func.coalesce(McpRegistryEvent.registry_type, "unknown")
    rows = db.execute(
        select(
            registry_type.label("registry_type"),
            func.count().label("count"),
            func.count(func.distinct(McpRegistryEvent.ecosystem)).label("ecosystems"),
            func.max(McpRegistryEvent.published_at).label("latest_published_at"),
        )
        .group_by(registry_type)
        .order_by(registry_type)
    ).all()

    registry_types: List[Dict[str, Any]] = []
    for row in rows:
        latest = row.latest_published_at
        if latest is not None and not isinstance(latest, str):
            latest = latest.isoformat()

        count = int(row.count)
        registry_types.append(
            {
                "registry_type": str(row.registry_type),
                "count": count,
                "pct": round((count / total) * 100, 2) if total else 0.0,
                "ecosystems": int(row.ecosystems),
                "latest_published_at": latest,
            }
        )

    return {
        "total": total,
        "registry_types": registry_types,
    }


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    McpRegistryEvent.__table__.create(engine)

    with TestingSessionLocal() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="registry-alpha",
                    version="1.0.0",
                    server_id="server-1",
                    published_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    registry_type="npm",
                    ecosystem="javascript",
                    package="alpha",
                    source="test",
                    observed_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="registry-alpha",
                    version="1.1.0",
                    server_id="server-2",
                    published_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                    registry_type="npm",
                    ecosystem="javascript",
                    package="beta",
                    source="test",
                    observed_at=datetime(2024, 1, 4, tzinfo=timezone.utc),
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="registry-beta",
                    version="2.0.0",
                    server_id="server-3",
                    published_at=datetime(2024, 1, 5, tzinfo=timezone.utc),
                    registry_type="pypi",
                    ecosystem="python",
                    package="gamma",
                    source="test",
                    observed_at=datetime(2024, 1, 6, tzinfo=timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry-events/registry-type-profile")
    def registry_type_profile(db: Session = Depends(get_session)):
        return get_registry_type_profile(db)

    response = TestClient(test_app).get("/api/registry-events/registry-type-profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert len(payload["registry_types"]) == 2
    assert sum(item["count"] for item in payload["registry_types"]) == 3
    print("PASS")