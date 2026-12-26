"""HTTP surface for perspective event change-type distribution."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import change_type_distribution

router = APIRouter(
    prefix="/api/perspectives/events",
    tags=["perspectives", "events"],
)


class ChangeTypeDistributionItem(BaseModel):
    change_type: str
    count: int
    distinct_servers: int
    first_created_at: datetime | None = None
    last_created_at: datetime | None = None


class ChangeTypeDistributionResponse(BaseModel):
    total: int
    change_types: list[ChangeTypeDistributionItem]


def _item_value(item: Any, *names: str, default: Any = None) -> Any:
    if isinstance(item, Mapping):
        for name in names:
            if name in item:
                return item[name]
    for name in names:
        if hasattr(item, name):
            return getattr(item, name)
    return default


def _normalise_distribution(distribution: Any) -> tuple[int | None, list[dict[str, Any]]]:
    if isinstance(distribution, Mapping):
        raw_items = distribution.get("change_types", distribution.get("items", []))
        total = distribution.get("total")
    elif isinstance(distribution, tuple) and len(distribution) == 2:
        total, raw_items = distribution
    else:
        total = None
        raw_items = distribution

    items: list[dict[str, Any]] = []
    for item in raw_items or []:
        items.append(
            {
                "change_type": _item_value(item, "change_type", default=""),
                "count": _item_value(item, "count", default=0),
                "distinct_servers": _item_value(
                    item,
                    "distinct_servers",
                    "distinct_server_count",
                    "server_count",
                    default=0,
                ),
                "first_created_at": _item_value(
                    item,
                    "first_created_at",
                    "first_created",
                    default=None,
                ),
                "last_created_at": _item_value(
                    item,
                    "last_created_at",
                    "last_created",
                    default=None,
                ),
            }
        )

    return total, items


@router.get(
    "/change-type",
    response_model=ChangeTypeDistributionResponse,
)
def get_change_type_distribution(
    db: Session = Depends(get_session),
) -> ChangeTypeDistributionResponse:
    distribution = change_type_distribution(db)
    supplied_total, raw_items = _normalise_distribution(distribution)
    total = supplied_total if supplied_total is not None else sum(
        int(item["count"]) for item in raw_items
    )
    return ChangeTypeDistributionResponse(
        total=int(total),
        change_types=[ChangeTypeDistributionItem(**item) for item in raw_items],
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import PerspectiveEvent

    test_app = FastAPI()
    test_app.include_router(router)

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    PerspectiveEvent.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    with TestSession() as session:
        session.add_all(
            [
                PerspectiveEvent(
                    id=1,
                    perspective_id=1,
                    server_id="server-a",
                    change_type="upgrade",
                    old_tier="low",
                    new_tier="medium",
                ),
                PerspectiveEvent(
                    id=2,
                    perspective_id=1,
                    server_id="server-b",
                    change_type="upgrade",
                    old_tier="medium",
                    new_tier="high",
                ),
                PerspectiveEvent(
                    id=3,
                    perspective_id=1,
                    server_id="server-a",
                    change_type="upgrade",
                    old_tier="medium",
                    new_tier="high",
                ),
                PerspectiveEvent(
                    id=4,
                    perspective_id=1,
                    server_id="server-c",
                    change_type="downgrade",
                    old_tier="high",
                    new_tier="medium",
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/perspectives/events/change-type")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    upgrade = next(
        item for item in payload["change_types"] if item["change_type"] == "upgrade"
    )
    assert upgrade["count"] == 3
    assert upgrade["distinct_servers"] == 2
    print("PASS")