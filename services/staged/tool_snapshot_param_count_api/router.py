"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the tool snapshot parameter-count API.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_param_count_buckets


router = APIRouter(prefix="/api/tools", tags=["tools"])


class ParamCountBucket(BaseModel):
    bucket: str
    tools: int
    servers: int


class ParamCountSource(BaseModel):
    source: str | None = None
    total_tools: int


class ParamCountResponse(BaseModel):
    buckets: list[ParamCountBucket]
    total_tools: int
    total_servers: int
    by_source: list[ParamCountSource]


@router.get("/param-count-buckets", response_model=ParamCountResponse)
def get_param_count_bucket_report(
    source: str | None = None,
    db: Session = Depends(get_session),
) -> ParamCountResponse:
    result = get_param_count_buckets(db, source=source)
    return ParamCountResponse(**result)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpToolListSnapshot

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine)

    local_app = FastAPI()
    local_app.include_router(router)

    db = TestingSession()
    local_app.dependency_overrides[get_session] = lambda: db

    for index, (server_id, params) in enumerate(
        [(1, []), (2, ["a"]), (3, ["a", "b", "c"]), (4, [str(i) for i in range(12)])],
        start=1,
    ):
        db.add(
            McpToolListSnapshot(
                id=index,
                server_id=server_id,
                read_date=datetime.now(timezone.utc),
                tool_name=f"tool_{index}",
                param_names=params,
                source="registry",
            )
        )
    db.commit()

    response = TestClient(local_app).get("/api/tools/param-count-buckets")
    assert response.status_code == 200, response.text
    payload = response.json()
    buckets = {item["bucket"]: item for item in payload["buckets"]}
    assert buckets["0"]["tools"] == 1, payload
    assert buckets["10+"]["tools"] == 1, payload
    assert payload["total_tools"] == 4, payload
    print("PASS")