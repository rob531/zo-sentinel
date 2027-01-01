"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine
from fastapi.testclient import TestClient

from app.db import get_session
from app.models import McpRegistryEvent

from .logic import remote_host_depth

router = APIRouter(
    prefix="/api/registry/events",
    tags=["registry-events"],
)


class RemoteHostDepthEntry(BaseModel):
    remote_host: str
    path_count: int
    registry_types: list[str]
    ecosystems: list[str]
    first_published: str | None
    last_published: str | None


class RemoteHostDepthResponse(BaseModel):
    hosts: list[RemoteHostDepthEntry]
    total_hosts: int


@router.get("/remote-host-depth", response_model=RemoteHostDepthResponse)
def get_remote_host_depth(
    db: Session = Depends(get_session),
) -> RemoteHostDepthResponse:
    return RemoteHostDepthResponse(**remote_host_depth(db))


if __name__ == "__main__":
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(test_engine)

    with Session(test_engine) as test_session:
        test_session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="registry-a",
                    version="1.0.0",
                    published_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    remote_host="host-a",
                    remote_path="/one",
                    registry_type="npm",
                    ecosystem="node",
                    observed_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="registry-b",
                    version="1.0.0",
                    published_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                    remote_host="host-a",
                    remote_path="/two",
                    registry_type="pypi",
                    ecosystem="python",
                    observed_at=datetime(2024, 1, 4, tzinfo=timezone.utc),
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="registry-c",
                    version="1.0.0",
                    published_at=datetime(2024, 1, 5, tzinfo=timezone.utc),
                    remote_host="host-b",
                    remote_path="/three",
                    registry_type="npm",
                    ecosystem="node",
                    observed_at=datetime(2024, 1, 6, tzinfo=timezone.utc),
                ),
                McpRegistryEvent(
                    id=4,
                    registry_name="registry-d",
                    version="1.0.0",
                    published_at=datetime(2024, 1, 7, tzinfo=timezone.utc),
                    remote_host=None,
                    remote_path="/four",
                    registry_type="npm",
                    ecosystem="node",
                    observed_at=datetime(2024, 1, 8, tzinfo=timezone.utc),
                ),
            ]
        )
        test_session.commit()

    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: Session(test_engine)

    with TestClient(test_app) as client:
        response = client.get("/api/registry/events/remote-host-depth")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_hosts"] == 3
        hosts = {entry["remote_host"]: entry for entry in payload["hosts"]}
        assert "unknown" in hosts
        assert hosts["host-a"]["path_count"] == 2

    print("PASS")