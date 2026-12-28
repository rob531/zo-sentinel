"""HTTP surface for perspective event change-type analytics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import event_change_type_breakdown
except ImportError:
    from .logic import perspective_event_change_type_breakdown as event_change_type_breakdown

router = APIRouter(
    prefix="/api/perspectives",
    tags=["perspectives"],
)


class TierTransition(BaseModel):
    old_tier: str | None
    new_tier: str | None
    count: int


class ChangeTypeBreakdown(BaseModel):
    change_type: str
    event_count: int
    unseen_count: int
    tier_transitions: list[TierTransition]


class EventChangeTypeBreakdownResponse(BaseModel):
    change_types: list[ChangeTypeBreakdown]
    total_events: int
    perspectives_covered: int


@router.get(
    "/event-change-types",
    response_model=EventChangeTypeBreakdownResponse,
)
def get_event_change_types(
    db: Session = Depends(get_session),
) -> EventChangeTypeBreakdownResponse:
    return EventChangeTypeBreakdownResponse(
        **event_change_type_breakdown(db)
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import PerspectiveEvent

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    PerspectiveEvent.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                PerspectiveEvent(
                    id=1,
                    perspective_id=10,
                    server_id=20,
                    change_type="TIER_UPGRADE",
                    old_tier="TRUSTED_GENERAL",
                    new_tier="HIGH_RISK_ISOLATED",
                    seen=True,
                ),
                PerspectiveEvent(
                    id=2,
                    perspective_id=10,
                    server_id=21,
                    change_type="TIER_DOWNGRADE",
                    old_tier="HIGH_RISK_ISOLATED",
                    new_tier="TRUSTED_GENERAL",
                    seen=True,
                ),
                PerspectiveEvent(
                    id=3,
                    perspective_id=11,
                    server_id=22,
                    change_type="OTHER_CHANGE",
                    old_tier=None,
                    new_tier=None,
                    seen=False,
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

    response = TestClient(test_app).get(
        "/api/perspectives/event-change-types"
    )
    assert response.status_code == 200, response.text

    payload = response.json()
    assert len(payload["change_types"]) >= 3
    assert payload["total_events"] == 3

    by_type = {
        item["change_type"]: item for item in payload["change_types"]
    }
    assert by_type["OTHER_CHANGE"]["unseen_count"] >= 1

    upgrade = by_type["TIER_UPGRADE"]
    assert any(
        transition["old_tier"] == "TRUSTED_GENERAL"
        and transition["new_tier"] == "HIGH_RISK_ISOLATED"
        and transition["count"] == 1
        for transition in upgrade["tier_transitions"]
    )

    print("PASS")