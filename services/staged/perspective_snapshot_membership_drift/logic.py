"""Data and computation layer for perspective snapshot membership drift."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent, PerspectiveSnapshot


class SnapshotTransition(BaseModel):
    from_taken_at: str
    to_taken_at: str
    added: int
    removed: int
    retained: int


class SnapshotDriftResponse(BaseModel):
    perspective_id: str
    snapshot_count: int
    transitions: List[SnapshotTransition]
    latest_members: int
    unacknowledged_events: int
    generated_at: str


def _member_ids(membership: Any) -> Set[str]:
    """Extract server identifiers from a JSON membership value."""
    value = membership
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return set()

    if isinstance(value, dict):
        for key in ("server_ids", "servers", "members"):
            if key in value:
                value = value[key]
                break
        else:
            value = value.get("server_id", [])

    if not isinstance(value, list):
        return set()

    members: Set[str] = set()
    for item in value:
        if isinstance(item, dict):
            item = item.get("server_id", item.get("id"))
        if item is not None:
            members.add(str(item))
    return members


def _iso(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def build_snapshot_drift(
    db: Session, perspective_id: str
) -> SnapshotDriftResponse:
    """Build membership drift and unacknowledged-event counts for a perspective."""
    snapshots = list(
        db.execute(
            select(PerspectiveSnapshot)
            .where(PerspectiveSnapshot.perspective_id == perspective_id)
            .order_by(PerspectiveSnapshot.taken_at, PerspectiveSnapshot.id)
        )
        .scalars()
        .all()
    )

    transitions: List[SnapshotTransition] = []
    previous_members: Optional[Set[str]] = None
    previous_taken_at: Optional[Any] = None

    for snapshot in snapshots:
        current_members = _member_ids(snapshot.membership)
        if previous_members is not None:
            transitions.append(
                SnapshotTransition(
                    from_taken_at=_iso(previous_taken_at),
                    to_taken_at=_iso(snapshot.taken_at),
                    added=len(current_members - previous_members),
                    removed=len(previous_members - current_members),
                    retained=len(current_members & previous_members),
                )
            )
        previous_members = current_members
        previous_taken_at = snapshot.taken_at

    event_ids = db.execute(
        select(PerspectiveEvent.id).where(
            PerspectiveEvent.perspective_id == perspective_id,
            PerspectiveEvent.seen == False,
        )
    ).scalars().all()

    return SnapshotDriftResponse(
        perspective_id=perspective_id,
        snapshot_count=len(snapshots),
        transitions=transitions,
        latest_members=len(previous_members or set()),
        unacknowledged_events=len(event_ids),
        generated_at=datetime.now(timezone.utc).isoformat(),
    )


router = APIRouter(prefix="/api")


@router.get(
    "/perspectives/snapshot-drift",
    response_model=SnapshotDriftResponse,
)
def snapshot_drift(
    perspective_id: str = Query(...),
    db: Session = Depends(get_session),
) -> SnapshotDriftResponse:
    return build_snapshot_drift(db, perspective_id)


app = FastAPI()
app.include_router(router)
application = app


def _self_test() -> None:
    assert _member_ids(["a", "b"]) == {"a", "b"}
    assert _member_ids('["a", "b"]') == {"a", "b"}
    assert _member_ids({"server_ids": ["a"]}) == {"a"}
    assert {route.path for route in app.routes}.issuperset(
        {"/api/perspectives/snapshot-drift"}
    )


if __name__ == "__main__":
    _self_test()
    print("PASS")