"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Injects the real Session via Depends(get_session)
and delegates to the service logic.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import List

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session
from .logic import org_created_timeline

router = APIRouter(prefix="/api", tags=["org_created_timeline"])


class SeriesEntry(BaseModel):
    date: str = Field(..., description="ISO‑8601 calendar date (YYYY‑MM‑DD)")
    new_orgs: int = Field(..., ge=0)
    cumulative_orgs: int = Field(..., ge=0)


class OrgCreatedTimelineResponse(BaseModel):
    total_orgs: int
    window_days: int
    series: List[SeriesEntry]


@router.get(
    "/created-timeline",
    response_model=OrgCreatedTimelineResponse,
    summary="Timeline of organization creation activity",
)
def get_created_timeline(
    days: int = Query(90, ge=1, description="Number of days to look back"),
    db: Session = Depends(get_session),
) -> OrgCreatedTimelineResponse:
    """Return organization creation statistics for the past ``days`` days."""
    result = org_created_timeline(db, days=days)
    return OrgCreatedTimelineResponse(**result)


# --------------------------------------------------------------------------- #
# Self‑test (executed when the module is run directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import sys
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base
    from app.models import Org

    # Build an in‑memory SQLite engine compatible with the app's Base metadata
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine)

    # Dependency override that yields a fresh session bound to the in‑memory DB
    def get_test_session() -> Session:  # pragma: no cover
        return TestSession()

    # Seed test data: three orgs on two distinct dates
    now = datetime.utcnow()
    day1 = (now - timedelta(days=5)).replace(hour=0, minute=0, second=0, microsecond=0)
    day2 = (now - timedelta(days=3)).replace(hour=0, minute=0, second=0, microsecond=0)

    with TestSession() as sess:
        sess.add_all(
            [
                Org(id="org-1", name="Org One", created_at=day1),
                Org(id="org-2", name="Org Two", created_at=day1),
                Org(id="org-3", name="Org Three", created_at=day2),
            ]
        )
        sess.commit()

    # Assemble FastAPI app with router and override
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = get_test_session

    client = TestClient(app)

    resp = client.get("/api/created-timeline")
    if resp.status_code != 200:
        print(f"FAIL: unexpected status {resp.status_code}", file=sys.stderr)
        sys.exit(1)

    data = resp.json()
    # Basic contract checks
    if data.get("total_orgs") != 3:
        print("FAIL: total_orgs mismatch", file=sys.stderr)
        sys.exit(1)

    series = data.get("series", [])
    # Ensure series is sorted ascending by date
    dates = [entry["date"] for entry in series]
    if dates != sorted(dates):
        print("FAIL: series not sorted", file=sys.stderr)
        sys.exit(1)

    # Look for a date entry with new_orgs == 2
    if not any(entry.get("new_orgs") == 2 for entry in series):
        print("FAIL: expected a series entry with new_orgs == 2", file=sys.stderr)
        sys.exit(1)

    print("PASS")