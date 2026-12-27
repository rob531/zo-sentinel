"""HTTP surface for registry-type event distribution."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent

from .logic import registry_type_distribution

router = APIRouter(
    prefix="/api/mcp/registry-events/registry-type",
    tags=["mcp-registry-events"],
)


class RegistryTypeEntry(BaseModel):
    registry_type: str
    events: int
    distinct_registries: int
    distinct_servers: int
    last_published_at: datetime | None


class RegistryTypeResponse(BaseModel):
    registry_types: list[RegistryTypeEntry]
    total_events: int


def _response_payload(distribution: Any) -> RegistryTypeResponse:
    if isinstance(distribution, dict) and "registry_types" in distribution:
        entries = distribution.get("registry_types") or []
        total_events = distribution.get("total_events")
    elif isinstance(distribution, dict):
        entries = []
        for registry_type, values in distribution.items():
            if isinstance(values, dict):
                entry = dict(values)
                entry.setdefault("registry_type", registry_type)
                entries.append(entry)
            else:
                entries.append({"registry_type": registry_type, "events": values})
        total_events = None
    else:
        entries = distribution or []
        total_events = None

    normalized = [
        RegistryTypeEntry(**entry)
        if isinstance(entry, dict)
        else RegistryTypeEntry.model_validate(entry)
        for entry in entries
    ]
    if total_events is None:
        total_events = sum(entry.events for entry in normalized)
    return RegistryTypeResponse(
        registry_types=normalized,
        total_events=int(total_events),
    )


@router.get("", response_model=RegistryTypeResponse)
def get_registry_type_distribution(
    db: Session = Depends(get_session),
) -> RegistryTypeResponse:
    return _response_payload(registry_type_distribution(db))


def _self_test() -> None:
    from fastapi import FastAPI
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
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    session = testing_session()
    try:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="registry-a",
                    registry_type="npm",
                    version="1.0.0",
                    observed_at=datetime(2024, 1, 1),
                    published_at=datetime(2024, 1, 2),
                    server_id="server-1",
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="registry-b",
                    registry_type="npm",
                    version="1.0.1",
                    observed_at=datetime(2024, 1, 3),
                    published_at=datetime(2024, 1, 4),
                    server_id="server-2",
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="registry-a",
                    registry_type="npm",
                    version="1.0.2",
                    observed_at=datetime(2024, 1, 5),
                    published_at=datetime(2024, 1, 6),
                    server_id="server-1",
                ),
                McpRegistryEvent(
                    id=4,
                    registry_name="registry-c",
                    registry_type="pypi",
                    version="2.0.0",
                    observed_at=datetime(2024, 1, 7),
                    published_at=datetime(2024, 1, 8),
                    server_id="server-3",
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_session] = override_get_session

    response = TestClient(application).get(
        "/api/mcp/registry-events/registry-type"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_events"] == 4
    npm = next(
        item for item in payload["registry_types"] if item["registry_type"] == "npm"
    )
    assert npm["events"] == 3
    print("PASS")


if __name__ == "__main__":
    _self_test()