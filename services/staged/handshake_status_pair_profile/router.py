"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine mounting and delegates all data access to the
injected application session through the relative logic-layer import.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import status_pair_profile

router = APIRouter(
    prefix="/api/handshake/status-pair-profile",
    tags=["handshake"],
)


class StatusPair(BaseModel):
    pair: tuple[int, int]
    server_count: int
    reading_count: int
    tool_count: int


class StatusPairProfileOut(BaseModel):
    profile: list[StatusPair]
    total_pairs: int
    total_readings: int


def _pair_value(row: dict[str, Any]) -> tuple[int, int]:
    value = row.get("pair", row.get("pair_key"))
    if isinstance(value, (tuple, list)) and len(value) == 2:
        return int(value[0]), int(value[1])
    if "init_status" in row and "tools_status" in row:
        return int(row["init_status"]), int(row["tools_status"])
    raise ValueError("status pair profile row has no pair key")


@router.get("", response_model=StatusPairProfileOut)
def get_status_pair_profile(db: Session = Depends(get_session)) -> StatusPairProfileOut:
    result = status_pair_profile(db)
    if isinstance(result, dict):
        rows = result.get("profile", result.get("pairs", []))
    else:
        rows = result

    profile: list[StatusPair] = []
    for row in rows:
        if not isinstance(row, dict):
            row = dict(row)
        profile.append(
            StatusPair(
                pair=_pair_value(row),
                server_count=int(row.get("server_count", 0)),
                reading_count=int(row.get("reading_count", 0)),
                tool_count=int(row.get("tool_count") or 0),
            )
        )

    if isinstance(result, dict):
        total_pairs = int(result.get("total_pairs", len(profile)))
        total_readings = int(
            result.get(
                "total_readings",
                sum(item.reading_count for item in profile),
            )
        )
    else:
        total_pairs = len(profile)
        total_readings = sum(item.reading_count for item in profile)

    return StatusPairProfileOut(
        profile=profile,
        total_pairs=total_pairs,
        total_readings=total_readings,
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with test_engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE mcp_handshake_readings (
                    server_id TEXT NOT NULL,
                    init_status INTEGER NOT NULL,
                    tools_status INTEGER NOT NULL,
                    tool_count INTEGER NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO mcp_handshake_readings
                    (server_id, init_status, tools_status, tool_count)
                VALUES
                    ('server-a', 200, 200, 2),
                    ('server-b', 200, 200, 3),
                    ('server-c', 100, 200, 1)
                """
            )
        )

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/handshake/status-pair-profile")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert len(payload["profile"]) == 2, payload
        assert payload["total_readings"] == 3, payload
        pair_200 = next(
            item for item in payload["profile"] if tuple(item["pair"]) == (200, 200)
        )
        assert pair_200["server_count"] == 2, payload

    print("PASS")