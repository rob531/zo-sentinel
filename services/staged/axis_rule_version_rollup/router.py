from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

try:
    from .logic import axis_rule_version_rollup
except ImportError:
    from .logic import rule_version_rollup as axis_rule_version_rollup

router = APIRouter(prefix="/api", tags=["axis-rule-version-rollup"])


class RuleVersionRollup(BaseModel):
    decision_rule_version: str | None
    row_count: int
    server_count: int
    avg_p_top: float | None
    model_versions: int
    first_scored_at: datetime | None
    last_scored_at: datetime | None


class RuleVersionRollupResponse(BaseModel):
    total_versions: int
    versions: list[RuleVersionRollup]


@router.get(
    "/axis/rule-version-rollup",
    response_model=RuleVersionRollupResponse,
)
def get_axis_rule_version_rollup(
    db: Session = Depends(get_session),
) -> RuleVersionRollupResponse:
    result: Any = axis_rule_version_rollup(db)
    versions = result.get("versions", []) if isinstance(result, dict) else result
    return RuleVersionRollupResponse(
        total_versions=len(versions),
        versions=versions,
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_app = FastAPI()
    test_app.include_router(router)

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_db = TestSession()

    test_db.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id="server-1",
                axis_name="safety",
                model_version="model-a",
                decision_rule_version="v1",
                p_top=0.90,
                scored_at=datetime(2024, 1, 1, 12, 0, 0),
            ),
            McpLlmAxisScore(
                id=2,
                server_id="server-2",
                axis_name="safety",
                model_version="model-b",
                decision_rule_version="v1",
                p_top=0.70,
                scored_at=datetime(2024, 1, 2, 12, 0, 0),
            ),
            McpLlmAxisScore(
                id=3,
                server_id="server-3",
                axis_name="safety",
                model_version="model-a",
                decision_rule_version="v2",
                p_top=0.40,
                scored_at=datetime(2024, 1, 3, 12, 0, 0),
            ),
        ]
    )
    test_db.commit()

    def override_get_session():
        yield test_db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/axis/rule-version-rollup")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total_versions"] == 2, payload
    assert len(payload["versions"]) == 2, payload
    by_version = {
        item["decision_rule_version"]: item for item in payload["versions"]
    }
    assert by_version["v1"]["row_count"] == 2, payload
    assert by_version["v2"]["row_count"] == 1, payload

    print("PASS")