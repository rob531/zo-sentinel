"""HTTP surface for registry event remote-host distribution reporting."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import fetch_remote_host_mix

router = APIRouter(prefix="/api/registry/events", tags=["registry-events"])


class RemoteHostEntry(BaseModel):
    remote_host: str
    event_count: int
    servers: int
    ecosystems: list[str]
    last_published_at: datetime | None


class RemoteHostMixResponse(BaseModel):
    total_events: int
    hosts: list[RemoteHostEntry]
    host_count: int
    generated_at: datetime
    null_host_events: int


@router.get("/remote-host-mix", response_model=RemoteHostMixResponse)
def get_remote_host_mix(
    db: Session = Depends(get_session),
) -> RemoteHostMixResponse:
    return RemoteHostMixResponse(**fetch_remote_host_mix(db))


if __name__ == "__main__":
    from datetime import timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.models import McpRegistryEvent

    test_app = FastAPI()
    test_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(engine)

    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        db.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="example-python",
                    version="1.0.0",
                    server_id="python-server",
                    published_at=now,
                    remote_host="github.com",
                    remote_path="/python/server",
                    registry_type="github",
                    ecosystem="python",
                    package="example-python",
                    source="registry",
                    observed_at=now,
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="example-node",
                    version="1.0.0",
                    server_id="node-server",
                    published_at=now,
                    remote_host="github.com",
                    remote_path="/node/server",
                    registry_type="github",
                    ecosystem="node",
                    package="example-node",
                    source="registry",
                    observed_at=now,
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="example-rust",
                    version="1.0.0",
                    server_id="rust-server",
                    published_at=now,
                    remote_host=None,
                    remote_path="/rust/server",
                    registry_type="github",
                    ecosystem="rust",
                    package="example-rust",
                    source="registry",
                    observed_at=now,
                ),
            ]
        )
        db.commit()

        test_app.dependency_overrides[get_session] = lambda: db
        with TestClient(test_app) as client:
            response = client.get("/api/registry/events/remote-host-mix")
            assert response.status_code == 200
            payload = response.json()
            assert payload["total_events"] == 3
            assert payload["host_count"] == 1
            assert payload["hosts"][0]["remote_host"] == "github.com"
            assert payload["hosts"][0]["event_count"] == 2
            assert payload["null_host_events"] == 1

    print("PASS")