"""Read-only computation and API for MCP handshake authentication challenges."""
from __future__ import annotations

from datetime import date
from typing import Dict, List

from fastapi import APIRouter, Depends, FastAPI, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading


class WwwAuthPresenceResponse(BaseModel):
    total: int
    present: int
    absent: int
    absent_ratio: float
    sample_values: List[str]


def www_auth_presence(db: Session, limit: int = 10) -> Dict[str, object]:
    """Summarize handshake rows and return a bounded sample of challenges."""
    sample_limit = max(1, min(int(limit), 50))
    has_www_auth = func.trim(func.coalesce(McpHandshakeReading.www_auth, "")) != ""

    total = int(db.execute(select(func.count()).select_from(McpHandshakeReading)).scalar_one())
    present = int(
        db.execute(
            select(func.count())
            .select_from(McpHandshakeReading)
            .where(has_www_auth)
        ).scalar_one()
    )
    absent = total - present
    sample_values = [
        str(value)
        for value in db.execute(
            select(McpHandshakeReading.www_auth)
            .where(has_www_auth)
            .order_by(McpHandshakeReading.id)
            .limit(sample_limit)
        ).scalars()
        .all()
    ]

    return {
        "total": total,
        "present": present,
        "absent": absent,
        "absent_ratio": float(absent / total) if total else 0.0,
        "sample_values": sample_values,
    }


router = APIRouter()


@router.get(
    "/api/handshake/www-auth-presence",
    response_model=WwwAuthPresenceResponse,
)
def get_www_auth_presence(
    limit: int = Query(default=10),
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    return www_auth_presence(db, limit)


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    read_date=date(2025, 1, 1),
                    server_id="self-test-1",
                    www_auth="Bearer token-one",
                ),
                McpHandshakeReading(
                    read_date=date(2025, 1, 2),
                    server_id="self-test-2",
                    www_auth="Basic realm=test",
                ),
                McpHandshakeReading(
                    read_date=date(2025, 1, 3),
                    server_id="self-test-3",
                    www_auth="",
                ),
                McpHandshakeReading(
                    read_date=date(2025, 1, 4),
                    server_id="self-test-4",
                    www_auth=None,
                ),
            ]
        )
        session.commit()

    local_app = FastAPI()
    local_app.include_router(router)

    def override_get_session():
        with testing_session() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get("/api/handshake/www-auth-presence")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert payload["present"] == 2
        assert payload["absent"] == 2
        assert 0 <= payload["absent_ratio"] <= 1

    print("PASS")