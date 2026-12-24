"""HTTP surface for perspective snapshot membership growth."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import membership_growth

router = APIRouter(
    prefix="/api/perspectives/membership-growth",
    tags=["perspectives"],
)


class MembershipSnapshotResponse(BaseModel):
    taken_at: datetime
    member_count: int


class PerspectiveMembershipResponse(BaseModel):
    perspective_id: str
    name: str | None = None
    snapshots: list[MembershipSnapshotResponse]


class MembershipGrowthResponse(BaseModel):
    perspectives: list[PerspectiveMembershipResponse]
    generated_at: datetime


@router.get("", response_model=MembershipGrowthResponse)
def get_membership_growth(
    perspective_id: str | None = None,
    db: Session = Depends(get_session),
) -> MembershipGrowthResponse:
    result: Any = membership_growth(db, perspective_id=perspective_id)

    if isinstance(result, dict):
        payload = dict(result)
    else:
        payload = {"perspectives": result}

    payload.setdefault(
        "generated_at",
        datetime.now(timezone.utc),
    )
    return MembershipGrowthResponse.model_validate(payload)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Perspective, PerspectiveSnapshot

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Perspective.__table__.create(test_engine)
    PerspectiveSnapshot.__table__.create(test_engine)

    TestingSession = sessionmaker(bind=test_engine)
    with TestingSession() as db:
        first = Perspective(
            id="perspective-growth-a",
            created_by="test-user",
            description="",
            facet_filters={},
            name="Growing perspective",
        )
        second = Perspective(
            id="perspective-growth-b",
            created_by="test-user",
            description="",
            facet_filters={},
            name="Empty perspective",
        )
        db.add_all([first, second])
        db.flush()

        base_time = datetime(2025, 1, 1, tzinfo=timezone.utc)
        db.add_all(
            [
                PerspectiveSnapshot(
                    id=1,
                    perspective_id=first.id,
                    taken_at=base_time,
                    membership=["server-1"],
                ),
                PerspectiveSnapshot(
                    id=2,
                    perspective_id=first.id,
                    taken_at=base_time + timedelta(days=1),
                    membership=["server-1", "server-2", "server-3"],
                ),
                PerspectiveSnapshot(
                    id=3,
                    perspective_id=first.id,
                    taken_at=base_time + timedelta(days=2),
                    membership=["server-1", "server-2"],
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: TestingSession()

    with TestClient(test_app) as client:
        response = client.get("/api/perspectives/membership-growth")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["perspectives"]) == 2
        populated = next(
            item
            for item in payload["perspectives"]
            if item["perspective_id"] == "perspective-growth-a"
        )
        assert [snapshot["member_count"] for snapshot in populated["snapshots"]] == [
            1,
            3,
            2,
        ]

    test_engine.dispose()
    print("PASS")