"""router.py -- the service's HTTP surface (one concern, one file)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import www_auth_scheme_mix

router = APIRouter(
    prefix="/api/handshake/www-auth-scheme-mix",
    tags=["handshake"],
)


class SchemeCount(BaseModel):
    scheme: str
    count: int
    pct: float


class AuthSchemeMixResponse(BaseModel):
    schemes: list[SchemeCount]
    total: int
    servers_without_auth: int


@router.get("", response_model=AuthSchemeMixResponse)
def get_www_auth_scheme_mix(
    db: Session = Depends(get_session),
) -> AuthSchemeMixResponse:
    result: dict[str, Any] = www_auth_scheme_mix(db)
    schemes = result.get("schemes", [])
    total = int(result.get("total", sum(int(item["count"]) for item in schemes)))

    response_schemes = [
        SchemeCount(
            scheme=str(item["scheme"]),
            count=int(item["count"]),
            pct=float(item.get("pct", (int(item["count"]) / total * 100) if total else 0.0)),
        )
        for item in schemes
    ]

    return AuthSchemeMixResponse(
        schemes=response_schemes,
        total=total,
        servers_without_auth=int(
            result.get(
                "servers_without_auth",
                sum(item.count for item in response_schemes if item.scheme == "none"),
            )
        ),
    )


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    read_date=date.today(),
                    server_id="selftest-1",
                    www_auth="Bearer abc",
                ),
                McpHandshakeReading(
                    id=2,
                    read_date=date.today(),
                    server_id="selftest-2",
                    www_auth="bearer def",
                ),
                McpHandshakeReading(
                    id=3,
                    read_date=date.today(),
                    server_id="selftest-3",
                    www_auth="Basic xyz",
                ),
                McpHandshakeReading(
                    id=4,
                    read_date=date.today(),
                    server_id="selftest-4",
                    www_auth=None,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/handshake/www-auth-scheme-mix")
    assert response.status_code == 200
    payload = response.json()
    counts = {item["scheme"]: item["count"] for item in payload["schemes"]}
    assert counts["bearer"] == 2
    assert counts["none"] == 1
    assert payload["total"] == 4
    print("PASS")