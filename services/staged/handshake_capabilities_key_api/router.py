from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

try:
    from .logic import capability_key_counts
except ImportError:  # Allows the module's __main__ self-test to run directly.
    from logic import capability_key_counts

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class CapabilityKey(BaseModel):
    capability: str
    count: int
    server_count: int


class CapabilityKeysResponse(BaseModel):
    days: int
    rows_scanned: int
    empty_capabilities: int
    keys: list[CapabilityKey]


@router.get("/capability-keys", response_model=CapabilityKeysResponse)
def get_capability_keys(
    days: int = Query(default=30, ge=1, le=3650),
    db: Session = Depends(get_session),
) -> CapabilityKeysResponse:
    result = capability_key_counts(db, days)
    return CapabilityKeysResponse(
        days=result["days"],
        rows_scanned=result["rows_scanned"],
        empty_capabilities=result["empty_capabilities"],
        keys=[CapabilityKey(**key) for key in result["keys"]],
    )


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[McpHandshakeReading.__table__],
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    now = datetime.utcnow()
    with TestingSessionLocal() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="server-a",
                    server_name="Server A",
                    capabilities={"tools": {}, "prompts": {}},
                    observed_at=now,
                    read_date=now.date(),
                    source="self-test",
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="server-b",
                    server_name="Server B",
                    capabilities={"tools": {}},
                    observed_at=now,
                    read_date=now.date(),
                    source="self-test",
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="server-c",
                    server_name="Server C",
                    capabilities=None,
                    observed_at=now,
                    read_date=now.date(),
                    source="self-test",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/handshake/capability-keys?days=30")
    assert response.status_code == 200, response.text
    payload = response.json()
    tools = next(key for key in payload["keys"] if key["capability"] == "tools")
    assert tools["count"] == 2, payload
    assert payload["empty_capabilities"] == 1, payload
    print("PASS")


if __name__ == "__main__":
    _self_test()