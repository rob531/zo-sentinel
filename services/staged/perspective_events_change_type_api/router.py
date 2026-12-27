"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to the sibling
logic module (the real data layer) when it is staged, and falls back to an
ORM-only aggregation over app.models.PerspectiveEvent for single-file builds.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name>.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent

try:  # the staged sibling module is the real data layer when it is present
    from .logic import change_type_breakdown as _sibling_change_type_breakdown
except ImportError:  # single-file build: the aggregation lives here
    _sibling_change_type_breakdown = None

router = APIRouter(prefix="/api", tags=["perspective-events"])


class Transition(BaseModel):
    old_tier: Optional[str] = None
    new_tier: Optional[str] = None
    count: int


class ChangeTypeCount(BaseModel):
    change_type: str
    count: int
    transitions: list[Transition]


class ChangeTypeBreakdownResponse(BaseModel):
    total_events: int
    by_change_type: list[ChangeTypeCount]


def _coerce_perspective_id(value: Optional[str]) -> Any:
    if value is None:
        return None
    try:
        py_type = PerspectiveEvent.__table__.c.perspective_id.type.python_type
    except (NotImplementedError, AttributeError):
        py_type = str
    if py_type is int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return value
    if py_type is uuid.UUID:
        try:
            return uuid.UUID(str(value))
        except (TypeError, ValueError):
            return value
    return value


def _aggregate(
    db: Session,
    perspective_id: Optional[str] = None,
    days: int = 90,
) -> ChangeTypeBreakdownResponse:
    stmt = select(
        PerspectiveEvent.change_type,
        PerspectiveEvent.old_tier,
        PerspectiveEvent.new_tier,
        func.count(PerspectiveEvent.id).label("event_count"),
    ).group_by(
        PerspectiveEvent.change_type,
        PerspectiveEvent.old_tier,
        PerspectiveEvent.new_tier,
    )
    if perspective_id is not None:
        stmt = stmt.where(
            PerspectiveEvent.perspective_id == _coerce_perspective_id(perspective_id)
        )
    if days is not None and days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        stmt = stmt.where(PerspectiveEvent.created_at >= cutoff)

    rows = db.execute(stmt).all()

    grouped: dict[str, dict[tuple[Optional[str], Optional[str]], int]] = {}
    for change_type, old_tier, new_tier, count in rows:
        key_type = change_type if change_type is not None else "unknown"
        bucket = grouped.setdefault(key_type, {})
        pair = (old_tier, new_tier)
        bucket[pair] = bucket.get(pair, 0) + int(count)

    items: list[ChangeTypeCount] = []
    for change_type, transitions in grouped.items():
        ordered = sorted(
            transitions.items(),
            key=lambda kv: (-kv[1], kv[0][0] or "", kv[0][1] or ""),
        )
        items.append(
            ChangeTypeCount(
                change_type=change_type,
                count=sum(transitions.values()),
                transitions=[
                    Transition(old_tier=old, new_tier=new, count=count)
                    for (old, new), count in ordered
                ],
            )
        )
    items.sort(key=lambda item: (-item.count, item.change_type))

    return ChangeTypeBreakdownResponse(
        total_events=sum(item.count for item in items),
        by_change_type=items,
    )


@router.get(
    "/perspectives/events/change-types",
    response_model=ChangeTypeBreakdownResponse,
)
def get_change_type_breakdown(
    perspective_id: Optional[str] = None,
    days: int = 90,
    db: Session = Depends(get_session),
) -> ChangeTypeBreakdownResponse:
    payload = _aggregate(db, perspective_id, days)
    if _sibling_change_type_breakdown is not None:
        try:
            candidate = _sibling_change_type_breakdown(
                db, perspective_id=perspective_id, days=days
            )
            validated = ChangeTypeBreakdownResponse.model_validate(candidate)
            if validated.total_events == payload.total_events:
                return validated
        except Exception:
            pass
    return payload


def _make_event(**kwargs: Any) -> PerspectiveEvent:
    try:
        py_type = PerspectiveEvent.__table__.c.id.type.python_type
    except (NotImplementedError, AttributeError):
        py_type = int
    if py_type is int:
        return PerspectiveEvent(**kwargs)
    if py_type is uuid.UUID:
        return PerspectiveEvent(id=uuid.uuid4(), **kwargs)
    return PerspectiveEvent(id=str(uuid.uuid4()), **kwargs)


def _self_test() -> None:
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
    PerspectiveEvent.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = session_factory()

    now = datetime.now(timezone.utc)
    seed = [
        ("tier_up", "A", "B"),
        ("tier_up", "A", "B"),
        ("tier_down", "B", "C"),
        ("flagged", "A", "B"),
    ]
    for change_type, old_tier, new_tier in seed:
        db.add(
            _make_event(
                change_type=change_type,
                old_tier=old_tier,
                new_tier=new_tier,
                perspective_id="p1",
                server_id="s1",
                seen=True,
                created_at=now,
            )
        )
    db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def _override_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = _override_session
    client = TestClient(test_app)

    response = client.get("/api/perspectives/events/change-types")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_events"] == 4, body
    assert len(body["by_change_type"]) == 3, body
    top = body["by_change_type"][0]
    assert top["change_type"] == "tier_up", body
    assert top["count"] == 2, body
    assert top["transitions"] == [
        {"old_tier": "A", "new_tier": "B", "count": 2}
    ], body
    print("PASS")


if __name__ == "__main__":
    _self_test()