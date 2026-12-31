"""router.py -- handshake instructions-presence API surface.

Exposes the service router and delegates all data access to the relative
logic module.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Generator

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import instructions_presence_metrics

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class ProtocolVersionPresence(BaseModel):
    protocol_version: str | None
    count: int
    with_instructions: int
    presence_pct: float


class InstructionsPresenceResponse(BaseModel):
    days: int
    servers_seen: int
    with_instructions: int
    without_instructions: int
    presence_pct: float
    median_instructions_len: float | int | None
    by_protocol_version: list[ProtocolVersionPresence]


@router.get(
    "/instructions-presence",
    response_model=InstructionsPresenceResponse,
)
def instructions_presence(
    days: int = Query(default=30, ge=1, le=3650),
    db: Session = Depends(get_session),
) -> InstructionsPresenceResponse:
    metrics = instructions_presence_metrics(db, days)
    return InstructionsPresenceResponse.model_validate(metrics)


def _self_test() -> None:
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(bind=engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)()

    long_instructions = "x" * 40
    now = datetime.utcnow()
    today = date.today()

    testing_session.add_all(
        [
            McpHandshakeReading(
                server_id="self-test-server-empty",
                observed_at=now,
                read_date=today,
                instructions="",
                server_name="Empty Instructions Server",
                protocol_version="1.0",
                tool_count=1,
            ),
            McpHandshakeReading(
                server_id="self-test-server-long",
                observed_at=now,
                read_date=today,
                instructions=long_instructions,
                server_name="Long Instructions Server",
                protocol_version="1.0",
                tool_count=2,
            ),
        ]
    )
    testing_session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session() -> Generator[Session, None, None]:
        yield testing_session

    test_app.dependency_overrides[get_session] = override_get_session

    try:
        with TestClient(test_app) as client:
            response = client.get(
                "/api/handshake/instructions-presence?days=30"
            )
            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload["with_instructions"] == 1, payload
            assert payload["median_instructions_len"] == len(long_instructions), payload
    finally:
        testing_session.close()
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _self_test()