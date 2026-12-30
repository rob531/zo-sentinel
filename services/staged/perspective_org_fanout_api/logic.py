"""logic.py -- perspective org-fanout data and computation layer."""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Perspective, PerspectiveEvent


def get_org_fanout(db: Session) -> List[Dict[str, Any]]:
    """Aggregate perspectives and events by organisation."""
    summary_rows = db.execute(
        select(
            Perspective.org_id,
            func.count(distinct(Perspective.id)).label("perspective_count"),
            func.count(PerspectiveEvent.id).label("event_count"),
            func.coalesce(
                func.sum(
                    case((PerspectiveEvent.seen.is_(False), 1), else_=0)
                ),
                0,
            ).label("unseen_event_count"),
            func.count(distinct(PerspectiveEvent.change_type)).label(
                "distinct_change_types"
            ),
            func.max(PerspectiveEvent.created_at).label("last_event_at"),
        )
        .outerjoin(
            PerspectiveEvent,
            PerspectiveEvent.perspective_id == Perspective.id,
        )
        .where(Perspective.org_id.is_not(None))
        .group_by(Perspective.org_id)
        .order_by(Perspective.org_id)
    ).all()

    change_type_rows = db.execute(
        select(
            Perspective.org_id,
            PerspectiveEvent.change_type,
            func.count(PerspectiveEvent.id).label("count"),
        )
        .join(
            PerspectiveEvent,
            PerspectiveEvent.perspective_id == Perspective.id,
        )
        .where(Perspective.org_id.is_not(None))
        .group_by(Perspective.org_id, PerspectiveEvent.change_type)
        .order_by(Perspective.org_id, PerspectiveEvent.change_type)
    ).all()

    change_types_by_org: Dict[Any, List[Dict[str, Any]]] = {}
    for org_id, change_type, count in change_type_rows:
        change_types_by_org.setdefault(org_id, []).append(
            {"change_type": change_type, "count": int(count)}
        )

    orgs: List[Dict[str, Any]] = []
    for (
        org_id,
        perspective_count,
        event_count,
        unseen_event_count,
        distinct_change_types,
        last_event_at,
    ) in summary_rows:
        orgs.append(
            {
                "org_id": org_id,
                "perspective_count": int(perspective_count),
                "event_count": int(event_count),
                "unseen_event_count": int(unseen_event_count),
                "distinct_change_types": int(distinct_change_types),
                "change_types": change_types_by_org.get(org_id, []),
                "last_event_at": last_event_at,
            }
        )

    return orgs


def org_fanout(db: Session) -> List[Dict[str, Any]]:
    return get_org_fanout(db)


def perspective_org_fanout(db: Session) -> List[Dict[str, Any]]:
    return get_org_fanout(db)