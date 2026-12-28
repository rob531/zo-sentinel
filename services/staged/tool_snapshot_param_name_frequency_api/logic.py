"""Data and computation layer for the tool snapshot parameter-name frequency API."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Set

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot


def param_name_frequency(db: Session, limit: int = 50) -> Dict[str, Any]:
    """Return the most frequently declared parameter names across tool snapshots."""
    rows = db.execute(
        select(McpToolListSnapshot.server_id, McpToolListSnapshot.param_names)
    ).all()

    snapshot_counts: Counter[str] = Counter()
    servers_by_param: Dict[str, Set[Any]] = defaultdict(set)

    for server_id, raw_param_names in rows:
        if raw_param_names is None:
            continue
        if isinstance(raw_param_names, str):
            try:
                raw_param_names = json.loads(raw_param_names)
            except (TypeError, ValueError):
                raw_param_names = []

        if not isinstance(raw_param_names, (list, tuple, set)):
            continue

        names = {
            name
            for name in raw_param_names
            if isinstance(name, str) and name
        }
        for name in names:
            snapshot_counts[name] += 1
            if server_id is not None:
                servers_by_param[name].add(server_id)

    bounded_limit = max(0, min(int(limit), 100))
    params: List[Dict[str, Any]] = [
        {
            "param": name,
            "snapshots": snapshot_counts[name],
            "distinct_servers": len(servers_by_param[name]),
        }
        for name in sorted(
            snapshot_counts,
            key=lambda value: (-snapshot_counts[value], value),
        )[:bounded_limit]
    ]

    return {
        "total_snapshots": len(rows),
        "params": params,
    }


def get_param_name_frequency(db: Session, limit: int = 50) -> Dict[str, Any]:
    """Compatibility wrapper for the service router."""
    return param_name_frequency(db, limit)


def param_names_frequency(db: Session, limit: int = 50) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the plural service name."""
    return param_name_frequency(db, limit)


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    read_date=now,
                    tool_name="tool-a",
                    param_names=["shared", "only_a"],
                    annotations=[],
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-b",
                    read_date=now,
                    tool_name="tool-b",
                    param_names=["shared", "only_b"],
                    annotations=[],
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-c",
                    read_date=now,
                    tool_name="tool-c",
                    param_names=["only_c"],
                    annotations=[],
                    observed_at=now,
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/tool-snapshots/param-names")
    def get_tool_snapshot_param_names(
        db: Session = Depends(get_session),
        limit: int = 50,
    ):
        return param_name_frequency(db, limit)

    response = TestClient(that_app).get("/api/tool-snapshots/param-names")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_snapshots"] == 3
    assert payload["params"][0]["param"] == "shared"
    assert payload["params"][0]["snapshots"] == 2
    print("PASS")