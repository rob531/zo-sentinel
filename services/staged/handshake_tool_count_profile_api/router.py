"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading

try:
    from .logic import tool_count_profile as _tool_count_profile
except ImportError:
    try:
        from .logic import get_tool_count_profile as _tool_count_profile
    except ImportError:
        from .logic import handshake_tool_count_profile as _tool_count_profile


router = APIRouter(
    prefix="/api/handshake/tool-count-profile",
    tags=["handshake"],
)


class ToolCountBucket(BaseModel):
    label: str
    count: int


class ProtocolVersionCount(BaseModel):
    protocol_version: str | None
    count: int


class ToolCountProfileResponse(BaseModel):
    total_observations: int
    distinct_servers: int
    buckets: list[ToolCountBucket]
    protocol_versions: list[ProtocolVersionCount]
    mean_tool_count: float | None


@router.get("", response_model=ToolCountProfileResponse)
def get_tool_count_profile(
    db: Session = Depends(get_session),
) -> ToolCountProfileResponse:
    profile = _tool_count_profile(db)
    return ToolCountProfileResponse.parse_obj(profile)


def _run_self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False)

    with session_factory() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="server-a",
                    read_date=date(2025, 1, 1),
                    tool_count=0,
                    protocol_version="2024-11-05",
                    init_status="initialized",
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="server-a",
                    read_date=date(2025, 1, 2),
                    tool_count=7,
                    protocol_version="2024-11-05",
                    init_status="initialized",
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="server-b",
                    read_date=date(2025, 1, 3),
                    tool_count=120,
                    protocol_version="2025-03-26",
                    init_status="initialized",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()
    that_app.include_router(router)

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/handshake/tool-count-profile")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total_observations"] == 3
    assert payload["distinct_servers"] == 2
    assert sum(bucket["count"] for bucket in payload["buckets"]) == payload[
        "total_observations"
    ]
    assert next(
        bucket["count"]
        for bucket in payload["buckets"]
        if bucket["label"] == "100+"
    ) == 1
    assert abs(payload["mean_tool_count"] - (127 / 3)) < 1e-9
    print("PASS")


if __name__ == "__main__":
    _run_self_test()