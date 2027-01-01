"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for mounting and delegates all data access to `logic.py`.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import server_version_matrix

router = APIRouter(prefix="/api", tags=["handshake"])


class VersionMatrixCellResponse(BaseModel):
    server_version: str
    source: str
    readings: int
    distinct_servers: int


class ServerVersionMatrixResponse(BaseModel):
    total_readings: int
    distinct_servers: int
    cells: list[VersionMatrixCellResponse]


@router.get(
    "/handshake/server-version-matrix",
    response_model=ServerVersionMatrixResponse,
)
def get_server_version_matrix(
    db: Session = Depends(get_session),
) -> ServerVersionMatrixResponse:
    return ServerVersionMatrixResponse.model_validate(server_version_matrix(db))


if __name__ == "__main__":
    from datetime import date

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    server_id="server-1",
                    read_date=date(2025, 1, 1),
                    server_name="Server One",
                    server_version=" 1.0 ",
                    protocol_version="2024-11-05",
                    tool_count=3,
                    source="registry",
                ),
                McpHandshakeReading(
                    server_id="server-1",
                    read_date=date(2025, 1, 2),
                    server_name="Server One",
                    server_version="1.0",
                    protocol_version="2024-11-05",
                    tool_count=4,
                    source="registry",
                ),
                McpHandshakeReading(
                    server_id="server-2",
                    read_date=date(2025, 1, 3),
                    server_name="Server Two",
                    server_version="2.0",
                    protocol_version="2025-03-26",
                    tool_count=2,
                    source="mesh",
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/handshake/server-version-matrix")
    response.raise_for_status()
    payload = response.json()
    assert payload["total_readings"] == 3
    assert payload["distinct_servers"] == 2
    assert any(cell["readings"] > 0 for cell in payload["cells"])
    print("PASS")