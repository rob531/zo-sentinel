"""HTTP surface for the organization creation trend API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import org_creation_trend

router = APIRouter(prefix="/api", tags=["org_creation_trend"])


class TrendPoint(BaseModel):
    month: str
    count: int


class OrgCreationTrendResponse(BaseModel):
    months: int
    series: list[TrendPoint]
    total: int
    older_count: int


@router.get(
    "/orgs/creation-trend",
    response_model=OrgCreationTrendResponse,
)
def get_org_creation_trend(
    db: Session = Depends(get_session),
    months: int = Query(default=6, ge=1),
) -> OrgCreationTrendResponse:
    result = org_creation_trend(db, months)
    return OrgCreationTrendResponse(
        months=result["months"],
        series=result["series"],
        total=result["total"],
        older_count=result["older_count"],
    )


if __name__ == "__main__":
    from datetime import datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Org

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(test_engine)
    TestingSessionLocal = sessionmaker(bind=test_engine)

    def override_get_session():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    now = datetime.utcnow()
    current_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if current_month.month == 1:
        previous_month = current_month.replace(year=current_month.year - 1, month=12)
    else:
        previous_month = current_month.replace(month=current_month.month - 1)

    with TestingSessionLocal() as session:
        session.add_all(
            [
                Org(
                    id="org-trend-test-1",
                    name="Trend Test Organization 1",
                    created_at=current_month,
                ),
                Org(
                    id="org-trend-test-2",
                    name="Trend Test Organization 2",
                    created_at=current_month,
                ),
                Org(
                    id="org-trend-test-3",
                    name="Trend Test Organization 3",
                    created_at=previous_month,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/orgs/creation-trend?months=3")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 3, payload
    assert payload["months"] == 3, payload
    assert any(point["count"] == 2 for point in payload["series"]), payload
    assert any(point["count"] == 1 for point in payload["series"]), payload
    print("PASS")