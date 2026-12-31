"""HTTP surface for the handshake capability key mix service."""

from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import capability_key_mix

router = APIRouter(prefix="/api", tags=["handshake"])


class CapabilityKeyCount(BaseModel):
    key: str
    rows: int
    servers: int


class CapabilityKeyMixResponse(BaseModel):
    total_rows: int
    keys: list[CapabilityKeyCount]


@router.get(
    "/handshake/capability-key-mix",
    response_model=CapabilityKeyMixResponse,
)
def get_capability_key_mix(
    db: Session = Depends(get_session),
) -> CapabilityKeyMixResponse:
    result = capability_key_mix(db)
    keys = sorted(result["keys"], key=lambda item: item["rows"], reverse=True)
    return CapabilityKeyMixResponse(total_rows=result["total_rows"], keys=keys)


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id=101,
                    read_date=date.today(),
                    observed_at=datetime.now(timezone.utc),
                    capabilities={"tools": [], "resources": []},
                ),
                McpHandshakeReading(
                    id=2,
                    server_id=102,
                    read_date=date.today(),
                    observed_at=datetime.now(timezone.utc),
                    capabilities={"tools": [], "prompts": []},
                ),
                McpHandshakeReading(
                    id=3,
                    server_id=103,
                    read_date=date.today(),
                    observed_at=datetime.now(timezone.utc),
                    capabilities={"tools": []},
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    from fastapi.testclient import TestClient

    with TestClient(test_app) as client:
        response = client.get("/api/handshake/capability-key-mix")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_rows"] == 3, payload
        by_key = {item["key"]: item for item in payload["keys"]}
        assert by_key["tools"]["rows"] == 3, payload
        assert by_key["resources"]["rows"] == 1, payload
        assert payload["keys"] == sorted(
            payload["keys"], key=lambda item: item["rows"], reverse=True
        ), payload

    print("PASS")