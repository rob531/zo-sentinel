"""HTTP surface for handshake WWW-Authenticate presence reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_www_auth_present_rate

router = APIRouter(prefix="/api", tags=["handshake"])


class SourceWwwAuthRate(BaseModel):
    source: str | None
    total: int
    present_rate: float


class WwwAuthPresentRateResponse(BaseModel):
    days: int
    total_readings: int
    with_www_auth: int
    without_www_auth: int
    present_rate: float
    by_source: list[SourceWwwAuthRate]


@router.get(
    "/handshake/www-auth-present-rate",
    response_model=WwwAuthPresentRateResponse,
)
def get_handshake_www_auth_present_rate(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> WwwAuthPresentRateResponse:
    result = get_www_auth_present_rate(db, days)
    return WwwAuthPresentRateResponse(**result)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpHandshakeReading

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    rows = [
        McpHandshakeReading(
            server_id=1,
            read_date=now,
            source="alpha",
            www_auth='Bearer realm="alpha"',
        ),
        McpHandshakeReading(
            server_id=2,
            read_date=now,
            source="alpha",
            www_auth=None,
        ),
        McpHandshakeReading(
            server_id=3,
            read_date=now,
            source="beta",
            www_auth='Bearer realm="beta"',
        ),
        McpHandshakeReading(
            server_id=4,
            read_date=now,
            source="beta",
            www_auth=None,
        ),
    ]

    with TestSession() as session:
        session.add_all(rows)
        session.commit()

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = lambda: session

        response = TestClient(test_app).get(
            "/api/handshake/www-auth-present-rate",
            params={"days": 30},
        )
        response.raise_for_status()
        payload = response.json()

        assert payload["total_readings"] == 4
        assert payload["with_www_auth"] == 2
        assert payload["present_rate"] == 0.5
        assert len(payload["by_source"]) == 2

    print("PASS")