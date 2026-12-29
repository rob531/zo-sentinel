from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpRegistryEvent


def _as_timestamp(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def registry_type_mix(db: Session) -> Dict[str, Any]:
    """Summarise registry events by registry type."""
    rows = db.execute(
        select(
            McpRegistryEvent.registry_type,
            func.count(McpRegistryEvent.id),
            func.count(func.distinct(McpRegistryEvent.server_id)),
            func.count(func.distinct(McpRegistryEvent.ecosystem)),
            func.max(McpRegistryEvent.observed_at),
        )
        .group_by(McpRegistryEvent.registry_type)
    ).all()

    types: List[Dict[str, Any]] = []
    for registry_type, row_count, server_count, ecosystem_count, last_observed_at in rows:
        types.append(
            {
                "registry_type": (
                    "unknown" if registry_type is None else str(registry_type)
                ),
                "rows": int(row_count or 0),
                "servers": int(server_count or 0),
                "ecosystems": int(ecosystem_count or 0),
                "last_observed_at": _as_timestamp(last_observed_at),
            }
        )

    types.sort(key=lambda item: item["registry_type"])
    return {
        "total": sum(item["rows"] for item in types),
        "types": types,
    }


get_registry_type_mix = registry_type_mix


def _self_test() -> None:
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(engine)
    local_session = sessionmaker(bind=engine)

    with local_session() as db:
        db.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="alpha",
                    registry_type="npm",
                    ecosystem="npm",
                    server_id="server-a",
                    observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    version="1.0.0",
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="beta",
                    registry_type="pypi",
                    ecosystem="pypi",
                    server_id="server-b",
                    observed_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                    version="1.0.0",
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="gamma",
                    registry_type=None,
                    ecosystem=None,
                    server_id=None,
                    observed_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                    version="1.0.0",
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with local_session() as db:
            yield db

    that_app = FastAPI()

    @that_app.get("/api/registry-events/registry-type-mix")
    def read_registry_type_mix(db: Session = Depends(get_session)):
        return registry_type_mix(db)

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/registry-events/registry-type-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert len(payload["types"]) == 3
        assert any(item["registry_type"] == "unknown" for item in payload["types"])
        assert sorted(item["rows"] for item in payload["types"]) == [1, 1, 1]

    print("PASS")


if __name__ == "__main__":
    _self_test()