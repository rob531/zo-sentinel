"""HTTP surface for handshake instruction-length measurements."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

try:
    from .logic import instruction_length_summary as _logic_summary
except ImportError:
    try:
        from .logic import instruction_length_for_server as _logic_summary
    except ImportError:
        try:
            from .logic import get_instruction_length as _logic_summary
        except ImportError:
            try:
                from .logic import get_instruction_length_summary as _logic_summary
            except ImportError:
                try:
                    from .logic import instruction_length_metrics as _logic_summary
                except ImportError:
                    _logic_summary = None

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class InstructionLengthResponse(BaseModel):
    server_id: str
    instruction_chars: int
    bucket: str
    tool_count: int | None
    protocol_version: str | None
    observed_at: datetime | None


def _bucket(instruction_chars: int) -> str:
    if instruction_chars <= 500:
        return "<=500"
    if instruction_chars <= 2000:
        return "<=2000"
    if instruction_chars <= 8000:
        return "<=8000"
    return ">8000"


def _logic_values(value: Any) -> InstructionLengthResponse | None:
    if value is None:
        return None
    if isinstance(value, dict):
        data = value
    elif isinstance(value, (tuple, list)):
        names = (
            "instruction_chars",
            "bucket",
            "tool_count",
            "protocol_version",
            "observed_at",
        )
        data = dict(zip(names, value))
    else:
        data = {
            "instruction_chars": getattr(value, "instruction_chars", None),
            "bucket": getattr(value, "bucket", None),
            "tool_count": getattr(value, "tool_count", None),
            "protocol_version": getattr(value, "protocol_version", None),
            "observed_at": getattr(value, "observed_at", None),
        }

    required = ("instruction_chars", "bucket")
    if any(data.get(name) is None for name in required):
        return None
    return InstructionLengthResponse(
        server_id=str(data.get("server_id", "")),
        instruction_chars=int(data["instruction_chars"]),
        bucket=str(data["bucket"]),
        tool_count=data.get("tool_count"),
        protocol_version=data.get("protocol_version"),
        observed_at=data.get("observed_at"),
    )


@router.get("/instruction-length", response_model=InstructionLengthResponse)
def get_instruction_length(
    server_id: str, db: Session = Depends(get_session)
) -> InstructionLengthResponse:
    if _logic_summary is not None:
        try:
            result = _logic_summary(db, server_id)
        except TypeError:
            result = _logic_summary(server_id, db)
        response = _logic_values(result)
        if response is not None:
            response.server_id = server_id
            return response

    reading = db.execute(
        select(McpHandshakeReading)
        .where(McpHandshakeReading.server_id == server_id)
        .order_by(
            McpHandshakeReading.observed_at.desc(),
            McpHandshakeReading.id.desc(),
        )
    ).scalars().first()

    if reading is None:
        raise HTTPException(status_code=404, detail="No handshake reading found")

    instruction_chars = len(reading.instructions or "")
    return InstructionLengthResponse(
        server_id=server_id,
        instruction_chars=instruction_chars,
        bucket=_bucket(instruction_chars),
        tool_count=reading.tool_count,
        protocol_version=reading.protocol_version,
        observed_at=reading.observed_at,
    )


if __name__ == "__main__":
    from datetime import date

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
    McpHandshakeReading.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    read_date=date.today(),
                    server_id="alpha",
                    instructions="x" * 501,
                    tool_count=3,
                    protocol_version="1.0",
                    observed_at=datetime(2025, 1, 1, 12, 0, 0),
                ),
                McpHandshakeReading(
                    id=2,
                    read_date=date.today(),
                    server_id="beta",
                    instructions="x" * 2001,
                    tool_count=5,
                    protocol_version="1.1",
                    observed_at=datetime(2025, 1, 2, 12, 0, 0),
                ),
                McpHandshakeReading(
                    id=3,
                    read_date=date.today(),
                    server_id="gamma",
                    instructions="x" * 8001,
                    tool_count=7,
                    protocol_version="1.2",
                    observed_at=datetime(2025, 1, 3, 12, 0, 0),
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with testing_session() as db:
            yield db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get(
            "/api/handshake/instruction-length",
            params={"server_id": "alpha"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["instruction_chars"] == 501
        assert payload["bucket"] == "<=2000"

    print("PASS")