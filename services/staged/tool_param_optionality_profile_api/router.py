"""router.py -- HTTP surface for tool_param_optionality_profile_api.

Thin APIRouter over the real app DB session via Depends(get_session).
Intra-service imports are relative so the module works at staged and active.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import tool_param_optionality_profile as _logic_profile
except ImportError:
    try:
        from .logic import param_optionality_profile as _logic_profile
    except ImportError:
        from .logic import get_param_optionality_profile as _logic_profile

router = APIRouter(prefix="/api", tags=["tools"])


class ToolParamCount(BaseModel):
    tool_name: str
    param_count: int


class ParamOptionalityProfileResponse(BaseModel):
    server_id: str | None = None
    total_tools: int
    zero_param_tools: int
    all_required_tools: int
    all_optional_tools: int
    mixed_tools: int
    mean_param_count: float
    top_tools: list[ToolParamCount]


@router.get(
    "/tools/param-optionality-profile",
    response_model=ParamOptionalityProfileResponse,
)
def get_param_optionality_profile(
    server_id: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> ParamOptionalityProfileResponse:
    filter_server = server_id or None
    profile = _logic_profile(db, filter_server)
    if isinstance(profile, dict):
        profile = {**profile}
        profile.setdefault("server_id", filter_server)
        return ParamOptionalityProfileResponse(**profile)
    return profile


if __name__ == "__main__":
    from datetime import date, datetime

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
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def _row(i: int, server_id: str, tool_name: str, param_names, annotations):
        return McpToolListSnapshot(
            id=str(i),
            server_id=server_id,
            read_date=date(2026, 1, 1),
            observed_at=datetime(2026, 1, 1),
            tool_name=tool_name,
            param_names=param_names,
            annotations=annotations,
            source="test",
        )

    with SessionLocal() as session:
        session.add_all(
            [
                _row(1, "srv-a", "empty_tool", [], {}),
                _row(2, "srv-a", "all_required", ["a", "b"], {"required": ["a", "b"]}),
                _row(3, "srv-a", "all_optional", ["a", "b"], {"required": []}),
                _row(4, "srv-a", "mixed", ["a", "b"], {"required": ["a"]}),
                _row(5, "srv-b", "other", ["x"], {"required": ["x"]}),
            ]
        )
        session.commit()

    def _override_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = _override_session
    client = TestClient(test_app)

    response = client.get("/api/tools/param-optionality-profile")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_tools"] == 5, body
    assert body["zero_param_tools"] == 1, body
    assert body["mixed_tools"] == 1, body

    filtered = client.get(
        "/api/tools/param-optionality-profile",
        params={"server_id": "srv-a"},
    )
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["total_tools"] == 4, filtered.text

    print("PASS")