from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent

from .logic import tier_shift_counts

router = APIRouter(prefix="/api/perspectives", tags=["perspective-events"])


class TierShift(BaseModel):
    old_tier: str
    new_tier: str
    count: int


class TierShiftCountsResponse(BaseModel):
    shifts: list[TierShift]
    total: int
    window_days: int
    perspectives_affected: int


def _normalise_result(result):
    if isinstance(result, dict):
        shifts = result.get("shifts", result.get("counts", result.get("pairs", [])))
        total = result.get("total")
        affected = result.get(
            "perspectives_affected",
            result.get("perspective_count", result.get("affected_perspectives")),
        )
    elif isinstance(result, (tuple, list)) and len(result) == 3:
        shifts, total, affected = result
    else:
        shifts = result
        total = None
        affected = None

    normalised = []
    for shift in shifts or []:
        if isinstance(shift, dict):
            old_tier = shift.get("old_tier")
            new_tier = shift.get("new_tier")
            count = shift.get("count", 0)
        else:
            old_tier, new_tier, count = shift
        normalised.append(
            TierShift(
                old_tier="none" if old_tier is None else str(old_tier),
                new_tier="none" if new_tier is None else str(new_tier),
                count=int(count),
            )
        )

    if total is None:
        total = sum(shift.count for shift in normalised)
    if affected is None:
        affected = 0
    elif not isinstance(affected, int):
        affected = len(set(affected))

    return normalised, int(total), int(affected)


@router.get(
    "/tier-shifts",
    response_model=TierShiftCountsResponse,
    summary="Count perspective tier transitions",
)
def get_tier_shifts(
    days: int = Query(default=30, ge=1, le=3650),
    db: Session = Depends(get_session),
) -> TierShiftCountsResponse:
    result = tier_shift_counts(db, days)
    shifts, total, perspectives_affected = _normalise_result(result)
    return TierShiftCountsResponse(
        shifts=shifts,
        total=total,
        window_days=days,
        perspectives_affected=perspectives_affected,
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_app = FastAPI()
    test_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    PerspectiveEvent.__table__.create(engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_get_session():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    session = TestingSessionLocal()
    try:
        session.add_all(
            [
                PerspectiveEvent(
                    change_type="tier_shift",
                    old_tier="A",
                    new_tier="B",
                    perspective_id="perspective-1",
                    server_id="server-1",
                ),
                PerspectiveEvent(
                    change_type="tier_shift",
                    old_tier="A",
                    new_tier="B",
                    perspective_id="perspective-1",
                    server_id="server-1",
                ),
                PerspectiveEvent(
                    change_type="tier_shift",
                    old_tier="B",
                    new_tier="A",
                    perspective_id="perspective-2",
                    server_id="server-1",
                ),
                PerspectiveEvent(
                    change_type="tier_shift",
                    old_tier=None,
                    new_tier="C",
                    perspective_id="perspective-2",
                    server_id="server-1",
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    response = TestClient(test_app).get("/api/perspectives/tier-shifts?days=30")
    assert response.status_code == 200
    payload = response.json()
    assert any(
        shift["old_tier"] == "A"
        and shift["new_tier"] == "B"
        and shift["count"] == 2
        for shift in payload["shifts"]
    )
    assert payload["total"] == 4
    assert payload["perspectives_affected"] == 2
    print("PASS")