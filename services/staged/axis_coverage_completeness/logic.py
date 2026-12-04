"""logic.py -- axis coverage completeness data/computation layer.

Computes per-axis server coverage from the authoritative application database.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


_AXIS_COLUMN_CANDIDATES = (
    "axis",
    "axis_name",
    "axis_key",
    "dimension",
    "dimension_name",
)
_SCORE_SERVER_ID_CANDIDATES = (
    "server_id",
    "mcp_server_id",
    "mcp_server_registry_id",
    "registry_id",
)
_REGISTRY_ID_CANDIDATES = ("id", "server_id", "registry_id")
_REGISTRY_NAME_CANDIDATES = (
    "name",
    "server_name",
    "hostname",
    "server_id",
)


def _column_name(model: Any, candidates: Iterable[str]) -> Optional[str]:
    columns = set(model.__table__.columns.keys())
    for candidate in candidates:
        if candidate in columns:
            return candidate
    return None


def _axis_value(score: Any, axis_column: str) -> Optional[str]:
    value = getattr(score, axis_column, None)
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _server_identifier(server: Any) -> Any:
    for name in _REGISTRY_ID_CANDIDATES:
        if hasattr(server, name):
            value = getattr(server, name)
            if value is not None:
                return value
    return None


def _server_name(server: Any) -> Optional[str]:
    for name in _REGISTRY_NAME_CANDIDATES:
        if hasattr(server, name):
            value = getattr(server, name)
            if value is not None:
                return str(value)
    return None


def _server_keys(server: Any) -> set[str]:
    keys: set[str] = set()
    for name in _REGISTRY_ID_CANDIDATES:
        if hasattr(server, name):
            value = getattr(server, name)
            if value is not None:
                keys.add(str(value))
    return keys


def _server_summary(server: Any) -> Dict[str, Any]:
    identifier = _server_identifier(server)
    name = _server_name(server)
    summary: Dict[str, Any] = {"id": identifier}
    if name is not None:
        summary["name"] = name
    if hasattr(server, "server_id") and getattr(server, "server_id") is not None:
        summary["server_id"] = getattr(server, "server_id")
    return summary


def axis_coverage_report(db: Session) -> Dict[str, Any]:
    """Return per-axis score coverage and servers with no score rows."""
    registry_rows = db.execute(select(McpServerRegistry)).scalars().all()
    score_rows = db.execute(select(McpLlmAxisScore)).scalars().all()

    axis_column = _column_name(McpLlmAxisScore, _AXIS_COLUMN_CANDIDATES)
    score_server_column = _column_name(
        McpLlmAxisScore, _SCORE_SERVER_ID_CANDIDATES
    )
    if axis_column is None or score_server_column is None:
        raise ValueError(
            "McpLlmAxisScore must expose an axis and server identifier column"
        )

    servers: List[Any] = list(registry_rows)
    server_by_key: Dict[str, Any] = {}
    for server in servers:
        for key in _server_keys(server):
            server_by_key[key] = server

    score_servers_by_axis: Dict[str, set[str]] = {}
    for score in score_rows:
        axis = _axis_value(score, axis_column)
        if axis is None:
            continue
        server_id = getattr(score, score_server_column, None)
        if server_id is None:
            continue
        key = str(server_id)
        if key not in server_by_key:
            continue
        score_servers_by_axis.setdefault(axis, set()).add(key)

    axes = sorted(score_servers_by_axis)
    total_servers = len(servers)
    axis_coverage: List[Dict[str, Any]] = []
    missing_axis_servers: set[str] = set()

    for axis in axes:
        covered_keys = score_servers_by_axis[axis]
        missing = [
            _server_summary(server)
            for server in servers
            if not (_server_keys(server) & covered_keys)
        ]
        missing_axis_servers.update(
            key
            for server in servers
            if not (_server_keys(server) & covered_keys)
            for key in _server_keys(server)
        )
        count = total_servers - len(missing)
        axis_coverage.append(
            {
                "axis": axis,
                "servers_with_score": count,
                "total_servers": total_servers,
                "missing_servers": missing,
                "completeness_percent": (
                    round(count * 100.0 / total_servers, 2)
                    if total_servers
                    else 0.0
                ),
            }
        )

    servers_without_scores = [
        _server_summary(server)
        for server in servers
        if not any(
            _server_keys(server) & score_servers_by_axis.get(axis, set())
            for axis in axes
        )
    ]

    return {
        "total_servers": total_servers,
        "axis_count": len(axes),
        "axes": axis_coverage,
        "servers_missing_axis_rows": servers_without_scores,
    }


def get_axis_coverage(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for the axis coverage API."""
    return axis_coverage_report(db)


def get_axis_coverage_completeness(db: Session) -> Dict[str, Any]:
    """Return the axis coverage completeness report."""
    return axis_coverage_report(db)


def coverage_report(db: Session) -> Dict[str, Any]:
    """Return the axis coverage completeness report."""
    return axis_coverage_report(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as TestSession
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    McpLlmAxisScore.__table__.create(test_engine)

    test_session = TestSession(test_engine)
    that_app = FastAPI()

    def override_get_session():
        yield test_session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/axis/coverage")
    def axis_coverage(session: TestSession = Depends(get_session)):
        return get_axis_coverage(session)

    result = get_axis_coverage(test_session)
    assert result["total_servers"] == 0
    assert result["axes"] == []
    assert result["servers_missing_axis_rows"] == []
    test_session.close()
    test_engine.dispose()
    print("PASS")