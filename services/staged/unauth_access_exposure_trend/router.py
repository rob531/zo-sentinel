"""HTTP surface for unauthenticated access exposure trends."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterator

from fastapi import APIRouter, Depends, FastAPI, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpUnauthAccess

from .logic import get_exposure_trend as fetch_exposure_trend

router = APIRouter(prefix="/api/unauth", tags=["unauth"])


class DailyExposure(BaseModel):
    date: str
    open: int
    closed: int
    unknown: int
    total: int


class ExposureTotals(BaseModel):
    open: int
    closed: int
    unknown: int
    total: int
    servers_with_exposure: int


class ExposureTrendResponse(BaseModel):
    days: int
    source: str | None
    series: list[DailyExposure]
    totals: ExposureTotals


@router.get("/exposure-trend", response_model=ExposureTrendResponse)
def get_exposure_trend(
    days: int = Query(30),
    source: str | None = Query(None),
    db: Session = Depends(get_session),
) -> ExposureTrendResponse:
    bounded_days = max(1, min(days, 365))
    return ExposureTrendResponse(
        **fetch_exposure_trend(db, days=bounded_days, source=source)
    )


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(bind=engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    now = datetime.utcnow()
    with session_factory() as session:
        session.add_all(
            [
                McpUnauthAccess(
                    server_id="server-open",
                    url="http://open.example",
                    unauth_access="yes",
                    source="agent",
                    updated_at=now - timedelta(days=1),
                ),
                McpUnauthAccess(
                    server_id="server-closed",
                    url="http://closed.example",
                    unauth_access="no",
                    source="agent",
                    updated_at=now - timedelta(days=2),
                ),
                McpUnauthAccess(
                    server_id="server-unknown",
                    url="http://unknown.example",
                    unauth_access="maybe",
                    source="agent",
                    updated_at=now - timedelta(days=2),
                ),
            ]
        )
        session.commit()

    local_app = FastAPI()
    local_app.include_router(router)
    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get(
            "/api/unauth/exposure-trend",
            params={"days": 30, "source": "agent"},
        )
        response.raise_for_status()
        payload = response.json()
        assert len(payload["series"]) >= 2
        assert sum(day["open"] for day in payload["series"]) == 1
        assert payload["totals"]["open"] == 1

    print("PASS")


if __name__ == "__main__":
    _self_test()