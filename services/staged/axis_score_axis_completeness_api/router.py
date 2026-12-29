"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the staged axis-completeness API. The real Session is
injected through `Depends(get_session)` and all data access is delegated to
`logic.py`.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

from .logic import axis_completeness

router = APIRouter(prefix="/api", tags=["scores"])


class AxisCountBucket(BaseModel):
    axis_count: int
    count: int


class MissingAxisCount(BaseModel):
    axis_name: str
    missing_count: int


class AxisCompletenessResponse(BaseModel):
    total_servers_scored: int
    complete_servers: int
    incomplete_servers: int
    buckets: list[AxisCountBucket]
    missing_axis_top: list[MissingAxisCount]


@router.get(
    "/scores/axis-completeness",
    response_model=AxisCompletenessResponse,
)
def get_axis_completeness(
    db: Session = Depends(get_session),
) -> AxisCompletenessResponse:
    result = axis_completeness(db)
    if hasattr(result, "__dict__"):
        result = result.__dict__
    return AxisCompletenessResponse(**result)


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)
    McpServerRegistry.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    local_app = FastAPI()
    local_app.include_router(router)

    def override_get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    local_app.dependency_overrides[get_session] = override_get_session

    axes = (
        "overall_risk",
        "auth_strength",
        "capability_breadth",
        "data_sensitivity",
        "network_egress",
        "maintainer_trust",
        "exploit_surface",
    )
    session = session_factory()
    try:
        session.add(McpServerRegistry(server_id="complete-server"))
        session.add(McpServerRegistry(server_id="incomplete-server"))
        for index, axis_name in enumerate(axes):
            session.add(
                McpLlmAxisScore(
                    id=f"complete-{index}",
                    server_id="complete-server",
                    axis_name=axis_name,
                    model_version="self-test",
                )
            )
        for index, axis_name in enumerate(axes[:3]):
            session.add(
                McpLlmAxisScore(
                    id=f"incomplete-{index}",
                    server_id="incomplete-server",
                    axis_name=axis_name,
                    model_version="self-test",
                )
            )
        session.commit()
    finally:
        session.close()

    with TestClient(local_app) as client:
        response = client.get("/api/scores/axis-completeness")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_servers_scored"] == 2, payload
        assert payload["complete_servers"] == 1, payload
        assert payload["incomplete_servers"] == 1, payload
        assert sum(bucket["count"] for bucket in payload["buckets"]) == 2, payload

    print("PASS")


if __name__ == "__main__":
    _self_test()