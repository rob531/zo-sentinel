"""Router for the handshake www-auth profile API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import www_auth_profile

router = APIRouter(prefix="/api", tags=["handshake"])


class WwwAuthBucket(BaseModel):
    bucket: str
    count: int
    pct: float


class WwwAuthProfileResponse(BaseModel):
    total: int
    with_auth: int
    without_auth: int
    coverage_pct: float
    buckets: list[WwwAuthBucket]


@router.get(
    "/handshake/www-auth-profile",
    response_model=WwwAuthProfileResponse,
)
def get_www_auth_profile(
    db: Session = Depends(get_session),
) -> WwwAuthProfileResponse:
    return WwwAuthProfileResponse(**www_auth_profile(db))


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpHandshakeReading

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id=1,
                    read_date=datetime.now(timezone.utc),
                    www_auth='Bearer realm="x"',
                ),
                McpHandshakeReading(
                    id=2,
                    server_id=2,
                    read_date=datetime.now(timezone.utc),
                    www_auth=None,
                ),
                McpHandshakeReading(
                    id=3,
                    server_id=3,
                    read_date=datetime.now(timezone.utc),
                    www_auth="Basic",
                ),
            ]
        )
        db.commit()

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = lambda: db

        response = TestClient(test_app).get("/api/handshake/www-auth-profile")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert payload["with_auth"] == 2
        assert payload["without_auth"] == 1
        print("PASS")