"""HTTP surface for tool snapshot parameter-name coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import param_name_coverage

router = APIRouter(
    prefix="/api/tool-snapshot",
    tags=["tool-snapshot"],
)


class ParamNameCoverageItem(BaseModel):
    param_name: str
    server_count: int
    snapshot_count: int
    last_seen: str


class ParamNameCoverageResponse(BaseModel):
    total_param_names: int
    names: list[ParamNameCoverageItem]


@router.get(
    "/param-name-coverage",
    response_model=ParamNameCoverageResponse,
)
def get_param_name_coverage(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_session),
) -> ParamNameCoverageResponse:
    result = param_name_coverage(db, limit)
    return ParamNameCoverageResponse(**result)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpToolListSnapshot

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    test_db = TestSession()
    test_db.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id=10,
                read_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
                tool_name="tool_one",
                param_names=["shared", "alpha"],
            ),
            McpToolListSnapshot(
                id=2,
                server_id=10,
                read_date=datetime(2025, 1, 2, tzinfo=timezone.utc),
                tool_name="tool_two",
                param_names=["shared", "beta"],
            ),
            McpToolListSnapshot(
                id=3,
                server_id=20,
                read_date=datetime(2025, 1, 3, tzinfo=timezone.utc),
                tool_name="tool_three",
                param_names=["shared", "alpha"],
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: test_db

    response = TestClient(test_app).get(
        "/api/tool-snapshot/param-name-coverage",
        params={"limit": 50},
    )
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"total_param_names", "names"}
    assert payload["names"][0]["param_name"] == "shared"
    assert payload["names"][0]["server_count"] == 2
    print("PASS")