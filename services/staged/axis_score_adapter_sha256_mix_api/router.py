"""HTTP surface for the axis-score adapter SHA-256 mix."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import adapter_sha256_mix

router = APIRouter(prefix="/api", tags=["axis-score"])


class AdapterGroupResponse(BaseModel):
    adapter_sha256: str
    rows: int
    servers: int


class AdapterMixResponse(BaseModel):
    generated_at: str
    distinct_adapters: int
    groups: list[AdapterGroupResponse]


@router.get("/axis-score/adapter-mix", response_model=AdapterMixResponse)
def get_adapter_mix(db: Session = Depends(get_session)) -> AdapterMixResponse:
    result = adapter_sha256_mix(db)
    groups = result.get("groups", [])

    return AdapterMixResponse(
        generated_at=result["generated_at"],
        distinct_adapters=result.get(
            "distinct_adapters",
            result.get("distinct_adapter_count", len(groups)),
        ),
        groups=[
            AdapterGroupResponse(
                adapter_sha256=group["adapter_sha256"],
                rows=group.get("rows", group.get("row_count", 0)),
                servers=group.get("servers", group.get("distinct_server_count", 0)),
            )
            for group in groups
        ],
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpLlmAxisScore

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            McpLlmAxisScore(
                id=1,
                axis_name="safety",
                model_version="model-a",
                server_id="server-a",
                adapter_sha256="a" * 64,
            ),
            McpLlmAxisScore(
                id=2,
                axis_name="safety",
                model_version="model-a",
                server_id="server-b",
                adapter_sha256="a" * 64,
            ),
            McpLlmAxisScore(
                id=3,
                axis_name="safety",
                model_version="model-b",
                server_id="server-c",
                adapter_sha256="b" * 64,
            ),
            McpLlmAxisScore(
                id=4,
                axis_name="safety",
                model_version="model-c",
                server_id="server-d",
                adapter_sha256=None,
            ),
        ]
    )
    testing_session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield testing_session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/axis-score/adapter-mix")
    response.raise_for_status()
    payload = response.json()
    assert payload["distinct_adapters"] == 2
    repeated = next(
        group
        for group in payload["groups"]
        if group["adapter_sha256"] == "a" * 64
    )
    assert repeated["servers"] == 2
    assert repeated["rows"] == 2
    print("PASS")