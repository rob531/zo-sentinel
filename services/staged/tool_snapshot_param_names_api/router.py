"""HTTP surface for tool snapshot parameter-name distributions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import param_names_distribution

router = APIRouter(prefix="/api/tool-snapshot", tags=["tool-snapshot"])


class ParamSignature(BaseModel):
    param_signature: list[str]
    tool_count: int
    server_count: int


class ParamNamesResponse(BaseModel):
    generated_at: datetime
    total_rows: int
    distinct_signatures: list[ParamSignature]


@router.get("/param-names", response_model=ParamNamesResponse)
def get_param_names(db: Session = Depends(get_session)) -> ParamNamesResponse:
    result: Any = param_names_distribution(db)

    if isinstance(result, dict):
        total_rows = result["total_rows"]
        distinct_signatures = result["distinct_signatures"]
        generated_at = result.get("generated_at") or datetime.now(timezone.utc)
    else:
        total_rows, distinct_signatures = result
        generated_at = datetime.now(timezone.utc)

    return ParamNamesResponse(
        generated_at=generated_at,
        total_rows=total_rows,
        distinct_signatures=distinct_signatures,
    )


if __name__ == "__main__":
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
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-1",
                    tool_name="tool-a",
                    param_names=["a", "b"],
                    read_date=datetime.now(timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-2",
                    tool_name="tool-b",
                    param_names=["a", "b"],
                    read_date=datetime.now(timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-3",
                    tool_name="tool-c",
                    param_names=["a"],
                    read_date=datetime.now(timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-4",
                    tool_name="tool-d",
                    param_names=None,
                    read_date=datetime.now(timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/tool-snapshot/param-names")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 4
    shared = next(
        item
        for item in payload["distinct_signatures"]
        if item["param_signature"] == ["a", "b"]
    )
    assert shared["tool_count"] == 2
    assert shared["server_count"] == 2
    assert all(item["param_signature"] != [] for item in payload["distinct_signatures"])
    print("PASS")