"""Diagnostic computation and router for proposed dispute axis cardinality."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date, datetime, time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import cast, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


class AxisCardinality(BaseModel):
    axis_name: str
    proposal_count: int
    distinct_servers: int


class ProposedAxisCardinalityResponse(BaseModel):
    total_disputes: int
    by_axis: List[AxisCardinality]
    unparsable_count: int


router = APIRouter(prefix="/api")


def _parse_since(value: Optional[str]) -> Optional[datetime]:
    if value is None or not value.strip():
        return None
    text = value.strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        parsed_date = date.fromisoformat(text)
        return datetime.combine(parsed_date, time.min)


def _axis_names(value: Any) -> Optional[List[str]]:
    if isinstance(value, Mapping):
        return [str(key) for key in value.keys()]
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return None
        if isinstance(decoded, Mapping):
            return [str(key) for key in decoded.keys()]
    return None


def _postgresql_counts(
    db: Session, since: Optional[datetime], limit: int
) -> Dict[str, Any]:
    query = select(
        McpScoreDispute.id,
        McpScoreDispute.server_id,
        McpScoreDispute.proposed_axes,
    )
    if since is not None:
        query = query.where(McpScoreDispute.created_at >= since)
    base = query.limit(limit).subquery()

    json_axes = cast(base.c.proposed_axes, JSONB)
    object_type = func.jsonb_typeof(json_axes) == "object"
    keys = func.jsonb_object_keys(json_axes).table_valued("axis_name").lateral()
    keyed = select(
        base.c.id,
        base.c.server_id,
        keys.c.axis_name,
    ).select_from(base, keys).where(object_type)

    total_disputes = int(
        db.execute(select(func.count()).select_from(base)).scalar_one()
    )
    unparsable_count = int(
        db.execute(
            select(func.count())
            .select_from(base)
            .where(or_(base.c.proposed_axes.is_(None), object_type.not_()))
        ).scalar_one()
    )
    rows = db.execute(
        select(
            keyed.c.axis_name,
            func.count(keyed.c.id),
            func.count(func.distinct(keyed.c.server_id)),
        )
        .group_by(keyed.c.axis_name)
        .order_by(func.count(keyed.c.id).desc())
    ).all()

    by_axis = [
        {
            "axis_name": str(axis_name),
            "proposal_count": int(proposal_count),
            "distinct_servers": int(distinct_servers),
        }
        for axis_name, proposal_count, distinct_servers in rows
    ]
    return {
        "total_disputes": total_disputes,
        "by_axis": by_axis,
        "unparsable_count": unparsable_count,
    }


def _python_counts(
    db: Session, since: Optional[datetime], limit: int
) -> Dict[str, Any]:
    query = select(
        McpScoreDispute.server_id,
        McpScoreDispute.proposed_axes,
    )
    if since is not None:
        query = query.where(McpScoreDispute.created_at >= since)
    rows = db.execute(query.limit(limit)).all()

    counts: Dict[str, Dict[str, Any]] = {}
    servers: Dict[str, set[Any]] = {}
    unparsable_count = 0

    for server_id, proposed_axes in rows:
        axes = _axis_names(proposed_axes)
        if axes is None:
            unparsable_count += 1
            continue
        for axis_name in axes:
            if axis_name not in counts:
                counts[axis_name] = {"proposal_count": 0}
                servers[axis_name] = set()
            counts[axis_name]["proposal_count"] += 1
            servers[axis_name].add(server_id)

    by_axis = [
        {
            "axis_name": axis_name,
            "proposal_count": int(counts[axis_name]["proposal_count"]),
            "distinct_servers": len(servers[axis_name]),
        }
        for axis_name in counts
    ]
    by_axis.sort(key=lambda item: (-item["proposal_count"], item["axis_name"]))

    return {
        "total_disputes": len(rows),
        "by_axis": by_axis,
        "unparsable_count": unparsable_count,
    }


def proposed_axis_cardinality(
    db: Session, since: Optional[str] = None, limit: int = 1000
) -> Dict[str, Any]:
    """Count proposed axes and the distinct servers proposing each axis."""
    since_value = _parse_since(since)
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        result = _postgresql_counts(db, since_value, limit)
    else:
        result = _python_counts(db, since_value, limit)
    return result


@router.get(
    "/disputes/proposed-axis-cardinality",
    response_model=ProposedAxisCardinalityResponse,
)
def get_proposed_axis_cardinality(
    limit: int = Query(default=1000, ge=1),
    since: Optional[str] = Query(default=None),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return proposed_axis_cardinality(db, since=since, limit=limit)


if __name__ == "__main__":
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
    McpScoreDispute.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    db.add_all(
        [
            McpScoreDispute(
                server_id=101,
                submitted_by=1,
                proposed_axes={"network": True, "identity": True},
                explanation="first",
                proposed_overall_risk=0.8,
                reason_category="general",
            ),
            McpScoreDispute(
                server_id=102,
                submitted_by=1,
                proposed_axes={"network": True},
                explanation="second",
                proposed_overall_risk=0.6,
                reason_category="general",
            ),
            McpScoreDispute(
                server_id=103,
                submitted_by=1,
                proposed_axes=None,
                explanation="third",
                proposed_overall_risk=0.4,
                reason_category="general",
            ),
        ]
    )
    db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/disputes/proposed-axis-cardinality")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_disputes"] == 3
        assert payload["unparsable_count"] == 1
        by_name = {item["axis_name"]: item for item in payload["by_axis"]}
        assert by_name["network"]["proposal_count"] == 2
        assert by_name["network"]["distinct_servers"] == 2
        assert by_name["identity"]["proposal_count"] == 1
        assert by_name["identity"]["distinct_servers"] == 1

    print("PASS")