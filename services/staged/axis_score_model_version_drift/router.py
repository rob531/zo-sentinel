"""HTTP surface for axis model-version drift reporting."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import model_version_drift

router = APIRouter(prefix="/api/axis", tags=["axis"])


class ModelVersionDriftGroup(BaseModel):
    model_version: str
    decision_rule_version: str | None
    rows: int
    servers: int
    axes: list[str]
    escalated: int
    last_scored_at: datetime | None


class ModelVersionDriftResponse(BaseModel):
    groups: list[ModelVersionDriftGroup]
    total_groups: int
    total_rows: int


@router.get(
    "/model-version-drift",
    response_model=ModelVersionDriftResponse,
)
def get_model_version_drift(
    db: Session = Depends(get_session),
) -> ModelVersionDriftResponse:
    result: Any = model_version_drift(db)

    if isinstance(result, Mapping):
        groups = list(result.get("groups", []))
        total_groups = int(result.get("total_groups", len(groups)))
        total_rows = int(
            result.get("total_rows", sum(int(group.get("rows", 0)) for group in groups))
        )
    else:
        groups = list(result)
        total_groups = len(groups)
        total_rows = sum(int(group.get("rows", 0)) for group in groups)

    return ModelVersionDriftResponse(
        groups=groups,
        total_groups=total_groups,
        total_rows=total_rows,
    )


def _self_test() -> None:
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as db:
        db.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    model_version="model-a",
                    decision_rule_version="v1",
                    server_id=101,
                    axis_name="critical",
                    escalated=True,
                ),
                McpLlmAxisScore(
                    id=2,
                    model_version="model-a",
                    decision_rule_version="v1",
                    server_id=102,
                    axis_name="danger",
                    escalated=False,
                ),
                McpLlmAxisScore(
                    id=3,
                    model_version="model-b",
                    decision_rule_version="v1",
                    server_id=201,
                    axis_name="critical",
                    escalated=False,
                ),
                McpLlmAxisScore(
                    id=4,
                    model_version="model-b",
                    decision_rule_version="v1",
                    server_id=202,
                    axis_name="danger",
                    escalated=False,
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with testing_session() as db:
            yield db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/axis/model-version-drift")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_groups"] == 2, payload

        group = next(
            item for item in payload["groups"] if item["model_version"] == "model-a"
        )
        assert group["rows"] == 2, payload
        assert group["servers"] == 2, payload
        assert len(group["axes"]) == 2, payload
        assert sum(item["escalated"] for item in payload["groups"]) == 1, payload

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()