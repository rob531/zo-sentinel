"""router.py -- the service's HTTP surface for tool parameter-count distribution.

Exposes `router` for the generate_spine/include_spine mount. The route is thin:
it injects the real application session and delegates to logic.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import param_count_distribution
except ImportError:
    from .logic import get_param_count_distribution as param_count_distribution


router = APIRouter(
    prefix="/api",
    tags=["tool-param-count-distribution"],
)


class ParamBandResponse(BaseModel):
    band: str
    count: int


class ParamCountDistributionResponse(BaseModel):
    total_tools: int
    servers_with_tools: int
    param_bands: list[ParamBandResponse]
    avg_params: float
    max_params: int
    tools_without_params: int


@router.get(
    "/tool-snapshots/param-count-distribution",
    response_model=ParamCountDistributionResponse,
)
def get_param_count_distribution_response(
    db: Session = Depends(get_session),
) -> ParamCountDistributionResponse:
    result = param_count_distribution(db)
    return ParamCountDistributionResponse(**result)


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
    TestingSession = sessionmaker(bind=test_engine)

    local_app = FastAPI()
    local_app.include_router(router)

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    local_app.dependency_overrides[get_session] = override_get_session

    with TestingSession() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id=1,
                    tool_name="tool_without_params",
                    read_date=datetime.now(timezone.utc),
                    param_names=[],
                    annotations=[],
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id=1,
                    tool_name="tool_one_param",
                    read_date=datetime.now(timezone.utc),
                    param_names=["alpha"],
                    annotations=[],
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id=1,
                    tool_name="tool_three_params",
                    read_date=datetime.now(timezone.utc),
                    param_names=["alpha", "beta", "gamma"],
                    annotations=[],
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id=2,
                    tool_name="tool_twelve_params",
                    read_date=datetime.now(timezone.utc),
                    param_names=[f"param_{index}" for index in range(12)],
                    annotations=[],
                ),
                McpToolListSnapshot(
                    id=5,
                    server_id=2,
                    tool_name="tool_two_params",
                    read_date=datetime.now(timezone.utc),
                    param_names=["alpha", "beta"],
                    annotations=[],
                ),
            ]
        )
        session.commit()

    response = TestClient(local_app).get(
        "/api/tool-snapshots/param-count-distribution"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_tools"] == 5
    assert payload["tools_without_params"] == 1
    assert next(
        band["count"]
        for band in payload["param_bands"]
        if band["band"] == "0"
    ) == 1
    print("PASS")