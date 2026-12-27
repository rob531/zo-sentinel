from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy import case, desc, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent

try:
    from .logic import get_registry_type_mix
except ModuleNotFoundError as exc:
    if exc.name != f"{__name__}.logic":
        raise

    def get_registry_type_mix(session: Session) -> dict[str, Any]:
        missing_package = or_(
            McpRegistryEvent.package.is_(None),
            func.trim(McpRegistryEvent.package) == "",
        )
        missing_remote_host = or_(
            McpRegistryEvent.remote_host.is_(None),
            func.trim(McpRegistryEvent.remote_host) == "",
        )

        statement = (
            select(
                McpRegistryEvent.registry_type.label("registry_type"),
                func.count(McpRegistryEvent.id).label("events"),
                func.count(func.distinct(McpRegistryEvent.server_id)).label(
                    "distinct_servers"
                ),
                func.sum(case((missing_package, 1), else_=0)).label(
                    "missing_package"
                ),
                func.sum(case((missing_remote_host, 1), else_=0)).label(
                    "missing_remote_host"
                ),
            )
            .group_by(McpRegistryEvent.registry_type)
            .order_by(desc("events"))
        )

        rows = session.execute(statement).mappings().all()
        return {
            "total_events": sum(int(row["events"]) for row in rows),
            "by_registry_type": [
                {
                    "registry_type": row["registry_type"] or "unknown",
                    "events": int(row["events"]),
                    "distinct_servers": int(row["distinct_servers"] or 0),
                    "missing_package": int(row["missing_package"] or 0),
                    "missing_remote_host": int(row["missing_remote_host"] or 0),
                }
                for row in rows
            ],
        }


router = APIRouter(prefix="/api")


@router.get("/registry/events/registry-type-mix")
def registry_type_mix(session: Session = Depends(get_session)) -> dict[str, Any]:
    return get_registry_type_mix(session)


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
    TestingSessionLocal = sessionmaker(bind=engine)

    with TestingSessionLocal() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    registry_name="registry-a",
                    version="1.0.0",
                    server_id="server-1",
                    published_at=datetime(2024, 1, 1),
                    remote_host="host-1",
                    remote_path="/package-a",
                    registry_type="npm",
                    ecosystem="javascript",
                    package="package-a",
                    source="test",
                    observed_at=datetime(2024, 1, 1),
                ),
                McpRegistryEvent(
                    registry_name="registry-a",
                    version="1.0.1",
                    server_id="server-1",
                    published_at=datetime(2024, 1, 2),
                    remote_host="",
                    remote_path="/package-b",
                    registry_type="npm",
                    ecosystem="javascript",
                    package="package-b",
                    source="test",
                    observed_at=datetime(2024, 1, 2),
                ),
                McpRegistryEvent(
                    registry_name="registry-b",
                    version="2.0.0",
                    server_id="server-2",
                    published_at=datetime(2024, 1, 3),
                    remote_host="host-2",
                    remote_path="/package-c",
                    registry_type="pypi",
                    ecosystem="python",
                    package=None,
                    source="test",
                    observed_at=datetime(2024, 1, 3),
                ),
                McpRegistryEvent(
                    registry_name="registry-b",
                    version="2.0.1",
                    server_id="server-3",
                    published_at=datetime(2024, 1, 4),
                    remote_host="host-3",
                    remote_path="/package-d",
                    registry_type="pypi",
                    ecosystem="python",
                    package="package-d",
                    source="test",
                    observed_at=datetime(2024, 1, 4),
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()
    that_app.include_router(router)

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get(
        "/api/registry/events/registry-type-mix"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_events"] == 4
    assert len(payload["by_registry_type"]) == 2
    assert sum(item["missing_package"] for item in payload["by_registry_type"]) == 1
    print("PASS")