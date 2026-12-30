"""HTTP surface for the tool parameter-name ranking service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import top_param_names

router = APIRouter(prefix="/api", tags=["tool-param-name-top"])


class ParamNameCount(BaseModel):
    param_name: str
    count: int
    server_count: int


class ToolParamNameTopResponse(BaseModel):
    limit: int
    total_params: int
    distinct_params: int
    top: list[ParamNameCount]


@router.get("/tools/param-names", response_model=ToolParamNameTopResponse)
def get_tool_param_names(
    db: Session = Depends(get_session),
    limit: int = Query(default=25, ge=1, le=200),
) -> ToolParamNameTopResponse:
    payload: dict[str, Any] = top_param_names(db, limit)
    return ToolParamNameTopResponse(
        limit=limit,
        total_params=payload["total_params"],
        distinct_params=payload["distinct_params"],
        top=payload["top"][:limit],
    )


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpToolListSnapshot

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        with session_factory() as session:
            yield session

    rows = [
        (1, "server-a", "tool-a", ["cursor", "limit"]),
        (2, "server-a", "tool-b", ["cursor"]),
        (3, "server-b", "tool-c", ["cursor"]),
        (4, "server-c", "tool-d", ["limit"]),
    ]
    with session_factory() as session:
        for row_id, server_id, tool_name, param_names in rows:
            session.add(
                McpToolListSnapshot(
                    id=row_id,
                    server_id=server_id,
                    read_date=datetime.now(timezone.utc),
                    tool_name=tool_name,
                    param_names=param_names,
                )
            )
        session.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/tools/param-names")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["distinct_params"] == 2, body
    assert any(
        item["param_name"] == "cursor"
        and item["count"] == 3
        and item["server_count"] == 2
        for item in body["top"]
    ), body
    print("PASS")


if __name__ == "__main__":
    _self_test()