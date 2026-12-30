"""HTTP surface for the MCP registry events ecosystem rollup API."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpRegistryEvent

from .logic import ecosystem_rollup


router = APIRouter(
    prefix="/api/registry-events",
    tags=["mcp-registry-events"],
)


class EcosystemRollupEntry(BaseModel):
    ecosystem: str
    event_count: int
    server_count: int
    last_observed_at: str


class EcosystemRollupResponse(BaseModel):
    ecosystems: list[EcosystemRollupEntry]
    total_events: int
    total_ecosystems: int


@router.get("/ecosystem-rollup", response_model=EcosystemRollupResponse)
def get_ecosystem_rollup(db: Session = Depends(get_session)) -> EcosystemRollupResponse:
    result = ecosystem_rollup(db)

    if isinstance(result, dict):
        payload = result
        entries = payload.get("ecosystems", [])
    else:
        entries = result
        payload = {
            "total_events": sum(entry["event_count"] for entry in entries),
            "total_ecosystems": len(entries),
        }

    normalized_entries: list[dict[str, Any]] = []
    for entry in entries:
        normalized = dict(entry)
        observed_at = normalized.get("last_observed_at")
        if observed_at is not None and not isinstance(observed_at, str):
            normalized["last_observed_at"] = str(observed_at)
        normalized_entries.append(normalized)

    payload["ecosystems"] = normalized_entries
    return EcosystemRollupResponse(**payload)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="example-python",
                    version="1.0.0",
                    ecosystem="python",
                    server_id="python-server-a",
                    observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="example-python",
                    version="1.1.0",
                    ecosystem="python",
                    server_id="python-server-b",
                    observed_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="example-node",
                    version="1.0.0",
                    ecosystem="node",
                    server_id="node-server-a",
                    observed_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/registry-events/ecosystem-rollup")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_events"] == 3
    assert body["total_ecosystems"] == 2

    python = next(entry for entry in body["ecosystems"] if entry["ecosystem"] == "python")
    assert python["event_count"] == 2
    assert python["server_count"] == 2

    print("PASS")