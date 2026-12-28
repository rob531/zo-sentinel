"""logic.py -- the service's data/computation layer (one concern, one file).

Computes registry-event type-mix statistics over the real application model.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def _label(value: Any) -> str:
    return str(value) if value is not None else "unknown"


def _published_at(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _remote_host_count_expression() -> Any:
    return func.sum(
        case(
            (
                func.length(
                    func.trim(func.coalesce(McpRegistryEvent.remote_host, ""))
                )
                > 0,
                1,
            ),
            else_=0,
        )
    )


def get_type_mix(db: Session) -> Dict[str, Any]:
    """Return event, server, and remote-host distributions for registry events."""
    registry_rows = db.execute(
        select(
            McpRegistryEvent.registry_type,
            func.count().label("events"),
            func.count(func.distinct(McpRegistryEvent.server_id)).label("servers"),
            _remote_host_count_expression().label("with_remote_host"),
            func.max(McpRegistryEvent.published_at).label("last_published_at"),
        ).group_by(McpRegistryEvent.registry_type)
    ).all()

    ecosystem_rows = db.execute(
        select(
            McpRegistryEvent.ecosystem,
            func.count().label("events"),
            func.count(func.distinct(McpRegistryEvent.server_id)).label("servers"),
        ).group_by(McpRegistryEvent.ecosystem)
    ).all()

    registry_name_rows = db.execute(
        select(
            McpRegistryEvent.registry_name,
            func.count().label("events"),
            func.count(func.distinct(McpRegistryEvent.server_id)).label("servers"),
        ).group_by(McpRegistryEvent.registry_name)
    ).all()

    totals_row = db.execute(
        select(
            func.count().label("events"),
            func.count(func.distinct(McpRegistryEvent.server_id)).label("servers"),
        )
    ).one()

    registry_types = [
        {
            "registry_type": _label(registry_type),
            "events": int(events),
            "servers": int(servers),
            "with_remote_host": int(with_remote_host or 0),
            "last_published_at": _published_at(last_published_at),
        }
        for registry_type, events, servers, with_remote_host, last_published_at in registry_rows
    ]
    registry_types.sort(key=lambda item: item["registry_type"])

    ecosystems = [
        {
            "ecosystem": _label(ecosystem),
            "events": int(events),
            "servers": int(servers),
        }
        for ecosystem, events, servers in ecosystem_rows
    ]
    ecosystems.sort(key=lambda item: item["ecosystem"])

    registries = [
        {
            "registry_name": _label(registry_name),
            "events": int(events),
            "servers": int(servers),
        }
        for registry_name, events, servers in registry_name_rows
    ]
    registries.sort(key=lambda item: item["registry_name"])

    return {
        "registry_types": registry_types,
        "ecosystems": ecosystems,
        "registries": registries,
        "totals": {
            "events": int(totals_row.events),
            "servers": int(totals_row.servers),
        },
    }


def get_registry_type_mix(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers that use the full endpoint name."""
    return get_type_mix(db)


def registry_type_mix(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers that use the registry type-mix noun."""
    return get_type_mix(db)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="alpha",
                    version="1.0.0",
                    server_id="server-a",
                    published_at=datetime(2024, 1, 1),
                    remote_host="registry.example",
                    remote_path="/alpha",
                    registry_type="npm",
                    ecosystem="javascript",
                    package="alpha",
                    source="test",
                    observed_at=datetime(2024, 1, 2),
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="alpha",
                    version="1.1.0",
                    server_id="server-a",
                    published_at=datetime(2024, 1, 3),
                    remote_host="",
                    remote_path="/alpha",
                    registry_type="npm",
                    ecosystem="javascript",
                    package="alpha",
                    source="test",
                    observed_at=datetime(2024, 1, 4),
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="beta",
                    version="2.0.0",
                    server_id="server-b",
                    published_at=datetime(2024, 1, 5),
                    remote_host="registry.example",
                    remote_path="/beta",
                    registry_type="pypi",
                    ecosystem="python",
                    package="beta",
                    source="test",
                    observed_at=datetime(2024, 1, 6),
                ),
                McpRegistryEvent(
                    id=4,
                    registry_name="beta",
                    version="2.1.0",
                    server_id="server-c",
                    published_at=datetime(2024, 1, 7),
                    remote_host="registry.example",
                    remote_path="/beta",
                    registry_type="pypi",
                    ecosystem="python",
                    package="beta",
                    source="test",
                    observed_at=datetime(2024, 1, 8),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()

    @that_app.get("/api/registry-events/type-mix")
    def type_mix(db: Session = Depends(get_session)):
        return get_type_mix(db)

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/api/registry-events/type-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["totals"]["events"] == 4
    assert {item["registry_type"]: item["events"] for item in payload["registry_types"]} == {
        "npm": 2,
        "pypi": 2,
    }
    print("PASS")