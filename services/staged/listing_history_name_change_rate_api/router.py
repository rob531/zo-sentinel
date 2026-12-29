"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine inclusion. Thin FastAPI layer over the real
SQLAlchemy data access implemented in `logic.py`.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterator

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

try:
    from .logic import compute_name_change_rate as _name_change_rate
except ImportError:
    from .logic import name_change_rate as _name_change_rate


router = APIRouter(prefix="/api/listing-history", tags=["listing-history"])


class LaneNameChangeRate(BaseModel):
    lane: str
    servers: int
    changed: int
    rate: float


class NameChangeRateResponse(BaseModel):
    days: int
    servers_observed: int
    name_changed_servers: int
    name_change_rate: float
    lanes: list[LaneNameChangeRate]


@router.get("/name-change-rate", response_model=NameChangeRateResponse)
def get_name_change_rate(
    days: int = Query(30, ge=1),
    db: Session = Depends(get_session),
) -> NameChangeRateResponse:
    result = _name_change_rate(db, days)
    lanes = result.get("lanes", result.get("lane_breakdown", []))
    return NameChangeRateResponse(
        days=result.get("days", days),
        servers_observed=result["servers_observed"],
        name_changed_servers=result["name_changed_servers"],
        name_change_rate=result["name_change_rate"],
        lanes=[
            LaneNameChangeRate(
                lane=lane["lane"],
                servers=lane["servers"],
                changed=lane["changed"],
                rate=lane["rate"],
            )
            for lane in lanes
        ],
    )


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    rows = [
        McpListingHistory(
            id=1,
            server_id="server-a",
            listing_sha256="a-1",
            name="Alpha",
            changed_fields=None,
            lane="registry",
            observed_at=now - timedelta(days=3),
        ),
        McpListingHistory(
            id=2,
            server_id="server-a",
            listing_sha256="a-2",
            name="Alpha renamed",
            changed_fields="name",
            lane="registry",
            observed_at=now - timedelta(days=2),
        ),
        McpListingHistory(
            id=3,
            server_id="server-a",
            listing_sha256="a-3",
            name="Alpha renamed",
            changed_fields="name",
            lane="registry",
            observed_at=now - timedelta(days=1),
        ),
        McpListingHistory(
            id=4,
            server_id="server-b",
            listing_sha256="b-1",
            name="Stable",
            changed_fields=None,
            lane="registry",
            observed_at=now - timedelta(days=3),
        ),
        McpListingHistory(
            id=5,
            server_id="server-b",
            listing_sha256="b-2",
            name="Stable",
            changed_fields=None,
            lane="registry",
            observed_at=now - timedelta(days=2),
        ),
        McpListingHistory(
            id=6,
            server_id="server-b",
            listing_sha256="b-3",
            name="Stable",
            changed_fields=None,
            lane="registry",
            observed_at=now - timedelta(days=1),
        ),
    ]

    with testing_session() as db:
        db.add_all(rows)
        db.commit()

    def override_get_session() -> Iterator[Session]:
        with testing_session() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    from fastapi.testclient import TestClient

    with TestClient(that_app) as client:
        response = client.get("/api/listing-history/name-change-rate", params={"days": 30})
        assert response.status_code == 200
        payload = response.json()
        assert payload["name_changed_servers"] == 1
        assert abs(payload["name_change_rate"] - 0.5) < 1e-6
        assert payload["lanes"]

    print("PASS")


if __name__ == "__main__":
    _self_test()