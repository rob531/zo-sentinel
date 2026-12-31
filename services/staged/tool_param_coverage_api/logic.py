"""Data and computation layer for tool parameter coverage."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping

from fastapi import Depends, FastAPI, Query
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot


def _as_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed
    return None


def _param_names(value: Any) -> Iterable[str]:
    if value is None:
        return ()

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return ()

    if isinstance(value, Mapping):
        value = value.keys()
    if not isinstance(value, (list, tuple, set)):
        return ()

    return (str(item) for item in value if item is not None and str(item) != "")


def compute_param_coverage(db: Session, days: int = 90) -> Dict[str, Any]:
    """Compute distinct server and tool counts for each observed parameter."""
    try:
        days = int(days)
    except (TypeError, ValueError) as exc:
        raise ValueError("days must be an integer between 1 and 3650") from exc
    if not 1 <= days <= 3650:
        raise ValueError("days must be between 1 and 3650")

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.param_names,
            McpToolListSnapshot.observed_at,
        ).where(McpToolListSnapshot.observed_at.is_not(None))
    ).all()

    servers: Dict[str, set[str]] = defaultdict(set)
    tools: Dict[str, set[str]] = defaultdict(set)

    for server_id, tool_name, param_names, observed_at in rows:
        observed = _as_datetime(observed_at)
        if observed is None:
            continue
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=timezone.utc)
        if observed < cutoff:
            continue

        server_key = str(server_id) if server_id is not None else ""
        tool_key = str(tool_name) if tool_name is not None else ""
        for param in _param_names(param_names):
            if server_key:
                servers[param].add(server_key)
            if tool_key:
                tools[param].add(tool_key)

    ranked = sorted(
        (
            {
                "param": param,
                "server_count": len(servers[param]),
                "tool_count": len(tools[param]),
            }
            for param in set(servers) | set(tools)
        ),
        key=lambda item: (-item["server_count"], item["param"]),
    )

    return {
        "days": days,
        "param_count": len(ranked),
        "top_params": ranked[:200],
    }


def get_param_coverage(db: Session, days: int = 90) -> Dict[str, Any]:
    """Compatibility wrapper for the parameter coverage computation."""
    return compute_param_coverage(db, days)


def param_coverage(db: Session, days: int = 90) -> Dict[str, Any]:
    """Compatibility wrapper for the parameter coverage computation."""
    return compute_param_coverage(db, days)


def coverage(db: Session, days: int = 90) -> Dict[str, Any]:
    """Compatibility wrapper for the parameter coverage computation."""
    return compute_param_coverage(db, days)


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False)

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-1",
                    tool_name="tool-a",
                    param_names=["shared", "only-a"],
                    observed_at=now,
                    read_date=date.today(),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-2",
                    tool_name="tool-b",
                    param_names=["shared", "only-b"],
                    observed_at=now,
                    read_date=date.today(),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-3",
                    tool_name="tool-c",
                    param_names=["only-c"],
                    observed_at=now,
                    read_date=date.today(),
                ),
            ]
        )
        db.commit()

        test_app = FastAPI()

        @test_app.get("/api/tools/params/coverage")
        def _coverage_route(
            days: int = Query(90, ge=1, le=3650),
            db: Session = Depends(get_session),
        ) -> Dict[str, Any]:
            return compute_param_coverage(db, days)

        test_app.dependency_overrides[get_session] = lambda: db
        response = TestClient(test_app).get(
            "/api/tools/params/coverage", params={"days": 90}
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["days"] == 90
        assert payload["param_count"] == 4
        assert payload["top_params"]
        shared = next(item for item in payload["top_params"] if item["param"] == "shared")
        assert shared["server_count"] == 2
        assert shared["tool_count"] == 2


if __name__ == "__main__":
    _self_test()
    print("PASS")