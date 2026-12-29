"""HTTP surface for tool snapshot parameter-name shape reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import param_names_shape

router = APIRouter(
    prefix="/api/tool-snapshots",
    tags=["tool-snapshots"],
)


class ParamCountBucket(BaseModel):
    bucket: str
    count: int


class ParamNameFrequency(BaseModel):
    name: str
    count: int


class ParamNamesShapeResponse(BaseModel):
    total: int
    with_params: int
    without_params: int
    param_count_buckets: list[ParamCountBucket]
    top_param_names: list[ParamNameFrequency]
    distinct_tools_without_params: int


@router.get("/param-names-shape", response_model=ParamNamesShapeResponse)
def get_param_names_shape(
    db: Session = Depends(get_session),
) -> ParamNamesShapeResponse:
    return ParamNamesShapeResponse(**param_names_shape(db))


if __name__ == "__main__":
    from datetime import date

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
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        db.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-1",
                    tool_name="tool-a",
                    param_names=["a"],
                    annotations={},
                    read_date=date(2026, 1, 1),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-1",
                    tool_name="tool-b",
                    param_names=["a", "b"],
                    annotations={},
                    read_date=date(2026, 1, 2),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-1",
                    tool_name="tool-empty-1",
                    param_names=[],
                    annotations={},
                    read_date=date(2026, 1, 3),
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-1",
                    tool_name="tool-empty-2",
                    param_names=[],
                    annotations={},
                    read_date=date(2026, 1, 4),
                ),
                McpToolListSnapshot(
                    id=5,
                    server_id="server-1",
                    tool_name="tool-null",
                    param_names=None,
                    annotations={},
                    read_date=date(2026, 1, 5),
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

    with TestClient(test_app) as client:
        response = client.get("/api/tool-snapshots/param-names-shape")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 5
        assert payload["with_params"] == 2
        assert payload["without_params"] == 3
        assert any(
            str(bucket["bucket"]) == "0"
            for bucket in payload["param_count_buckets"]
        )

    print("PASS")