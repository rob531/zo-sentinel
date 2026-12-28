from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import tool_count_distribution

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class ToolCountBucket(BaseModel):
    bucket: str
    count: int


class ToolCountDistributionResponse(BaseModel):
    rows: int
    distinct_servers: int
    buckets: list[ToolCountBucket]
    min: int | None
    max: int | None
    mean: float | None
    zero_tool_share: float


@router.get(
    "/tool-count-distribution",
    response_model=ToolCountDistributionResponse,
)
def get_tool_count_distribution(
    db: Session = Depends(get_session),
) -> ToolCountDistributionResponse:
    return ToolCountDistributionResponse.model_validate(tool_count_distribution(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    that_app = FastAPI()
    that_app.include_router(router)

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    McpHandshakeReading.__table__.create(engine)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    with SessionLocal() as session:
        for row_id, server_id, tool_count in (
            (1, "server-a", 0),
            (2, "server-b", 0),
            (3, "server-c", 3),
            (4, "server-d", 40),
            (5, "server-e", 120),
        ):
            session.add(
                McpHandshakeReading(
                    id=row_id,
                    server_id=server_id,
                    read_date=date.today(),
                    tool_count=tool_count,
                )
            )
        session.commit()

    response = TestClient(that_app).get("/api/handshake/tool-count-distribution")
    response.raise_for_status()
    payload = response.json()

    assert sum(bucket["count"] for bucket in payload["buckets"]) == 5
    assert payload["zero_tool_share"] == 0.4
    assert payload["max"] == 120

    print("PASS")