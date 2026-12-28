"""Data and computation layer for MCP tool snapshot parameter coverage."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _parameter_names(value: Any) -> List[str]:
    """Normalize a JSON parameter-name value into a list of names."""
    if value is None:
        return []

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return [value] if value.strip() else []

    if isinstance(value, dict):
        value = value.get("names", value.get("param_names", []))

    if not isinstance(value, (list, tuple, set)):
        return []

    names: List[str] = []
    for item in value:
        if isinstance(item, str) and item.strip():
            names.append(item.strip())
    return names


def get_param_coverage(db: Session) -> Dict[str, Any]:
    """Return parameter coverage counts and the most frequent parameter names."""
    total_tools = int(
        db.execute(select(func.count(McpToolListSnapshot.id))).scalar() or 0
    )
    values = db.execute(select(McpToolListSnapshot.param_names)).scalars().all()

    frequency: Counter[str] = Counter()
    with_params = 0

    for value in values:
        names = _parameter_names(value)
        if names:
            with_params += 1
            frequency.update(names)

    without_params = total_tools - with_params
    coverage_pct = round((with_params / total_tools) * 100.0, 2) if total_tools else 0.0
    top_params = [
        {"name": name, "count": int(count)}
        for name, count in sorted(frequency.items(), key=lambda item: (-item[1], item[0]))
    ]

    return {
        "total_tools": total_tools,
        "with_params": with_params,
        "without_params": without_params,
        "coverage_pct": float(coverage_pct),
        "top_params": top_params,
    }


def param_coverage(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for the param-coverage endpoint."""
    return get_param_coverage(db)


def compute_param_coverage(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for the param-coverage endpoint."""
    return get_param_coverage(db)


def build_param_coverage(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for the param-coverage endpoint."""
    return get_param_coverage(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    with TestingSession() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    server_id="selftest-server",
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool_one",
                    param_names=["alpha", "beta"],
                ),
                McpToolListSnapshot(
                    server_id="selftest-server",
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool_two",
                    param_names=["alpha"],
                ),
                McpToolListSnapshot(
                    server_id="selftest-server",
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool_three",
                    param_names=["beta", "gamma"],
                ),
                McpToolListSnapshot(
                    server_id="selftest-server",
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool_four",
                    param_names=["alpha", "gamma"],
                ),
                McpToolListSnapshot(
                    server_id="selftest-server",
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool_five",
                    param_names=[],
                ),
                McpToolListSnapshot(
                    server_id="selftest-server",
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool_six",
                    param_names=[],
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        with TestingSession() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/mcp/tool-snapshots/param-coverage")
    def param_coverage_endpoint(db: Session = Depends(get_session)):
        return get_param_coverage(db)

    response = TestClient(that_app).get("/api/mcp/tool-snapshots/param-coverage")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_tools"] == 6
    assert payload["with_params"] == 4
    assert payload["without_params"] == 2
    assert payload["top_params"][0]["name"] == "alpha"
    print("PASS")