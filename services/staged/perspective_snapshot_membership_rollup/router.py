from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Perspective, PerspectiveEvent, PerspectiveSnapshot

try:
    from .logic import perspective_snapshot_membership_rollup as _build_membership_rollup
except ImportError:
    try:
        from .logic import membership_rollup as _build_membership_rollup
    except ImportError:
        from .logic import get_membership_rollup as _build_membership_rollup

router = APIRouter(
    prefix="/api/perspectives",
    tags=["perspectives"],
)


class PerspectiveMembershipRollup(BaseModel):
    perspective_id: Any
    name: str
    membership_size: int
    previous_size: int
    delta: int
    events_by_change_type: dict[str, int]
    unseen_events: int


class PerspectiveMembershipRollupResponse(BaseModel):
    perspectives: list[PerspectiveMembershipRollup]


@router.get(
    "/membership-rollup",
    response_model=PerspectiveMembershipRollupResponse,
)
def get_membership_rollup(
    db: Session = Depends(get_session),
) -> PerspectiveMembershipRollupResponse:
    result = _build_membership_rollup(db)
    if isinstance(result, dict):
        perspectives = result.get("perspectives", [])
    else:
        perspectives = result

    return PerspectiveMembershipRollupResponse(
        perspectives=[
            PerspectiveMembershipRollup.model_validate(item)
            for item in perspectives
        ]
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    application = FastAPI()
    application.include_router(router)

    original_builder = _build_membership_rollup
    original_get_session = get_session

    class _Session:
        pass

    session = _Session()

    def override_get_session():
        return session

    def test_builder(_db):
        return {
            "perspectives": [
                {
                    "perspective_id": "perspective-1",
                    "name": "First perspective",
                    "membership_size": 5,
                    "previous_size": 3,
                    "delta": 2,
                    "events_by_change_type": {"added": 2, "removed": 0},
                    "unseen_events": 1,
                },
                {
                    "perspective_id": "perspective-2",
                    "name": "Second perspective",
                    "membership_size": 0,
                    "previous_size": 0,
                    "delta": 0,
                    "events_by_change_type": {},
                    "unseen_events": 0,
                },
            ]
        }

    application.dependency_overrides[get_session] = override_get_session

    try:
        globals()["_build_membership_rollup"] = test_builder
        response = TestClient(application).get("/api/perspectives/membership-rollup")
        assert response.status_code == 200
        perspectives = response.json()["perspectives"]
        assert perspectives[0]["membership_size"] == 5
        assert perspectives[0]["delta"] == 2
        assert isinstance(perspectives[0]["unseen_events"], int)
        assert perspectives[0]["unseen_events"] >= 0
    finally:
        globals()["_build_membership_rollup"] = original_builder
        application.dependency_overrides.pop(original_get_session, None)

    print("PASS")