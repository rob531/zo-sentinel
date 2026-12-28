"""HTTP surface for MCP tool-list snapshot read-date distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import read_date_distribution

router = APIRouter(
    prefix="/api/mcp/tool-list-snapshots",
    tags=["mcp", "tool-list-snapshots"],
)


class ReadDatePoint(BaseModel):
    read_date: str
    count: int


class ReadDateResponse(BaseModel):
    total: int
    servers: int
    newest_read_date: str | None
    oldest_read_date: str | None
    series: list[ReadDatePoint]


@router.get("/read-date", response_model=ReadDateResponse)
def get_read_date_distribution(
    db: Session = Depends(get_session),
) -> ReadDateResponse:
    distribution = read_date_distribution(db)
    return ReadDateResponse(**distribution)


if __name__ == "__main__":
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
    McpToolListSnapshot.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    with TestSession() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=900001,
                    server_id=901,
                    read_date="2025-01-01",
                    tool_name="selftest_tool_1",
                ),
                McpToolListSnapshot(
                    id=900002,
                    server_id=901,
                    read_date="2025-01-01",
                    tool_name="selftest_tool_2",
                ),
                McpToolListSnapshot(
                    id=900003,
                    server_id=902,
                    read_date="2025-01-01",
                    tool_name="selftest_tool_3",
                ),
                McpToolListSnapshot(
                    id=900004,
                    server_id=903,
                    read_date="2025-01-02",
                    tool_name="selftest_tool_4",
                ),
                McpToolListSnapshot(
                    id=900005,
                    server_id=903,
                    read_date="2025-01-02",
                    tool_name="selftest_tool_5",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get(
        "/api/mcp/tool-list-snapshots/read-date"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 5
    assert payload["servers"] == 3
    assert payload["newest_read_date"] == "2025-01-02"
    assert payload["oldest_read_date"] == "2025-01-01"
    assert len(payload["series"]) == 2
    print("PASS")