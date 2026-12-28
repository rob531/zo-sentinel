from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import daily_churn

router = APIRouter(prefix="/api", tags=["tool-snapshots"])


class DailyChurnPoint(BaseModel):
    date: str
    tool_rows: int
    servers: int
    distinct_sha: int
    added_tools: int
    removed_tools: int
    changed_tools: int


class DailyChurnTotals(BaseModel):
    changed_tools: int
    servers_touched: int


class DailyChurnResponse(BaseModel):
    days: int
    series: list[DailyChurnPoint]
    totals: DailyChurnTotals


@router.get("/tool-snapshots/daily-churn", response_model=DailyChurnResponse)
def get_daily_churn(
    days: int = 14,
    db: Session = Depends(get_session),
) -> DailyChurnResponse:
    days = max(1, min(90, days))
    return DailyChurnResponse(**daily_churn(db, days))


if __name__ == "__main__":
    from datetime import date, datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpToolListSnapshot

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    today = date.today()
    yesterday = today.fromordinal(today.toordinal() - 1)
    now = datetime.now(timezone.utc)

    with session_factory() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    tool_name="changing_tool",
                    tool_sha256="sha-old",
                    read_date=yesterday,
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-b",
                    tool_name="stable_tool",
                    tool_sha256="sha-stable",
                    read_date=yesterday,
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-a",
                    tool_name="changing_tool",
                    tool_sha256="sha-new",
                    read_date=today,
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-a",
                    tool_name="added_tool",
                    tool_sha256="sha-added",
                    read_date=today,
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=5,
                    server_id="server-b",
                    tool_name="stable_tool",
                    tool_sha256="sha-stable",
                    read_date=today,
                    observed_at=now,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/tool-snapshots/daily-churn", params={"days": 14})
        assert response.status_code == 200
        payload = response.json()
        assert payload["days"] == 14
        assert len(payload["series"]) == 2
        latest = max(payload["series"], key=lambda point: point["date"])
        assert latest["changed_tools"] == 1
        assert latest["added_tools"] == 1
        assert payload["totals"]["changed_tools"] == 1
        assert payload["totals"]["servers_touched"] == 2

    print("PASS")