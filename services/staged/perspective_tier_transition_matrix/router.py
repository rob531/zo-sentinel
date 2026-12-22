"""HTTP surface for the perspective tier transition matrix service."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent

from .logic import tier_transition_matrix

router = APIRouter(prefix="/api", tags=["perspective"])


class Transition(BaseModel):
    old_tier: str | None
    new_tier: str | None
    count: int


class TierTransitionMatrixResponse(BaseModel):
    total_events: int
    matrix: list[Transition]
    top_transitions: list[Transition]


@router.get(
    "/perspectives/tier-transition-matrix",
    response_model=TierTransitionMatrixResponse,
)
def get_tier_transition_matrix(
    db: Session = Depends(get_session),
    change_type: str = Query("tier_change"),
) -> TierTransitionMatrixResponse:
    result = tier_transition_matrix(db, change_type=change_type)
    return TierTransitionMatrixResponse(
        total_events=result["total_events"],
        matrix=result["matrix"],
        top_transitions=result["top_transitions"],
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    PerspectiveEvent.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()

    seed_rows = [
        PerspectiveEvent(
            id=1,
            perspective_id=1,
            server_id=1,
            change_type="tier_change",
            old_tier="bronze",
            new_tier="silver",
            seen=True,
        ),
        PerspectiveEvent(
            id=2,
            perspective_id=1,
            server_id=2,
            change_type="tier_change",
            old_tier="bronze",
            new_tier="silver",
            seen=True,
        ),
        PerspectiveEvent(
            id=3,
            perspective_id=1,
            server_id=3,
            change_type="tier_change",
            old_tier="bronze",
            new_tier="silver",
            seen=True,
        ),
        PerspectiveEvent(
            id=4,
            perspective_id=1,
            server_id=4,
            change_type="tier_change",
            old_tier="silver",
            new_tier="gold",
            seen=True,
        ),
        PerspectiveEvent(
            id=5,
            perspective_id=1,
            server_id=5,
            change_type="tier_change",
            old_tier="silver",
            new_tier="gold",
            seen=True,
        ),
        PerspectiveEvent(
            id=6,
            perspective_id=1,
            server_id=6,
            change_type="tier_change",
            old_tier="gold",
            new_tier="platinum",
            seen=True,
        ),
    ]
    testing_session.add_all(seed_rows)
    testing_session.commit()

    def override_get_session():
        yield testing_session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get(
        "/api/perspectives/tier-transition-matrix"
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total_events"] == 6, payload
    assert len(payload["matrix"]) == 3, payload
    assert sum(item["count"] for item in payload["matrix"]) == 6, payload
    assert payload["top_transitions"] == sorted(
        payload["top_transitions"],
        key=lambda item: item["count"],
        reverse=True,
    ), payload
    print("PASS")