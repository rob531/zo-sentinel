"""logic.py -- aggregate MCP tool annotation flags over tool-list snapshots.

Reads the REAL app data layer (app.db / app.models) and aggregates the
`annotations` payload of mcp_tool_list_snapshots over a rolling window.

Defensive parsing: the annotations column may hold a dict, a JSON string,
NULL, or an empty object. No writes, no network, no inline models.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set

from sqlalchemy import Date, DateTime, Integer, String, Text, select
from sqlalchemy.orm import Session

from app.db import get_session  # noqa: F401  -- real app session dependency
from app.models import McpToolListSnapshot

KNOWN_FLAGS = ("destructiveHint", "readOnlyHint", "openWorldHint")

_TRUTHY_STRINGS = ("true", "1", "yes", "y", "on")


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _column_datetime(column: Any, value: datetime) -> Any:
    """Adapt a datetime to the column's declared type/timezone."""
    ctype = column.type
    if isinstance(ctype, DateTime):
        if getattr(ctype, "timezone", False):
            return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return value.replace(tzinfo=None) if value.tzinfo is not None else value
    if isinstance(ctype, Date):
        return value.date()
    if isinstance(ctype, (String, Text)):
        return value.isoformat()
    return value


def _cutoff_value(days: int) -> Any:
    """Lower bound for observed_at: now - N days."""
    column = McpToolListSnapshot.__table__.c.observed_at
    span = timedelta(days=max(int(days or 0), 0))
    return _column_datetime(column, _now_utc() - span)


def parse_annotations(raw: Any) -> Optional[Dict[str, Any]]:
    """Defensively normalise the annotations column into a dict or None."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = raw.decode("utf-8")
        except Exception:
            return None
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            parsed = json.loads(text)
        except Exception:
            return None
        if isinstance(parsed, dict):
            return parsed
        return None
    return None


def _is_truthy(value: Any) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return value.strip().lower() in _TRUTHY_STRINGS
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, (list, tuple, dict, set)):
        return bool(value)
    return bool(value)


def fetch_tool_snapshots(db: Session, days: int = 30) -> List[Any]:
    """Tool-list snapshot rows observed within the last `days` days."""
    stmt = select(
        McpToolListSnapshot.server_id,
        McpToolListSnapshot.tool_name,
        McpToolListSnapshot.annotations,
        McpToolListSnapshot.observed_at,
        McpToolListSnapshot.read_date,
        McpToolListSnapshot.tool_sha256,
    ).where(McpToolListSnapshot.observed_at >= _cutoff_value(days))
    return list(db.execute(stmt).all())


def annotation_flag_summary(db: Session, days: int = 30) -> Dict[str, Any]:
    """Aggregate annotation flags across recent tool-list snapshots."""
    window = max(int(days or 0), 0)
    rows = fetch_tool_snapshots(db, window)

    flag_rows: Dict[str, int] = {}
    flag_servers: Dict[str, Set[Any]] = {}
    destructive_servers: Set[Any] = set()
    missing_annotations = 0

    for server_id, _tool_name, raw_annotations, _observed_at, _read_date, _sha in rows:
        parsed = parse_annotations(raw_annotations)
        if not parsed:
            missing_annotations += 1
            continue
        for key, value in parsed.items():
            if not _is_truthy(value):
                continue
            flag_rows[key] = flag_rows.get(key, 0) + 1
            flag_servers.setdefault(key, set()).add(server_id)
            if key == "destructiveHint":
                destructive_servers.add(server_id)

    names = list(KNOWN_FLAGS) + sorted(k for k in flag_rows if k not in KNOWN_FLAGS)
    flag_counts = [
        {
            "flag": name,
            "rows": int(flag_rows.get(name, 0)),
            "servers": len(flag_servers.get(name, set())),
        }
        for name in names
    ]

    return {
        "days": window,
        "generated_at": _now_utc().isoformat(),
        "total_tool_snapshots": len(rows),
        "flag_counts": flag_counts,
        "servers_with_destructive_tools": len(destructive_servers),
        "missing_annotations": missing_annotations,
    }


# Convenience aliases for thin routers.
get_annotation_flag_summary = annotation_flag_summary
summarize_annotation_flags = annotation_flag_summary


def _create_snapshot_table(engine: Any) -> None:
    """Create mcp_tool_list_snapshots on a scratch engine (self-test only)."""
    table = McpToolListSnapshot.__table__
    annotations_col = table.c.annotations
    original_type = annotations_col.type
    try:
        try:
            table.create(engine)
            return
        except Exception:
            from sqlalchemy import JSON

            annotations_col.type = JSON()
            table.create(engine)
    finally:
        annotations_col.type = original_type


def _seed_snapshots(session: Session) -> None:
    """Seed three tool-list snapshots (ORM objects only)."""
    now = _now_utc()
    table = McpToolListSnapshot.__table__
    id_col = table.c.id
    observed_col = table.c.observed_at
    read_date_col = table.c.read_date

    seeds = [
        (1, "srv-alpha", "delete_everything", {"destructiveHint": True}, "a" * 64),
        (2, "srv-beta", "list_tools", {"readOnlyHint": True}, "b" * 64),
        (3, "srv-gamma", "noop_tool", None, "c" * 64),
    ]

    objects = []
    for ident, server_id, tool_name, annotations, sha in seeds:
        kwargs: Dict[str, Any] = {
            "server_id": server_id,
            "tool_name": tool_name,
            "observed_at": _column_datetime(observed_col, now),
            "read_date": _column_datetime(read_date_col, now),
            "tool_sha256": sha,
            "annotations": None if annotations is None else json.dumps(annotations),
        }
        kwargs["id"] = ident if isinstance(id_col.type, Integer) else f"snap-{ident}"
        objects.append(McpToolListSnapshot(**kwargs))

    session.add_all(objects)
    session.commit()


def _load_router() -> Any:
    """Best-effort lookup of the sibling router (self-test only)."""
    try:
        from .router import router as _router  # type: ignore

        return _router
    except Exception:
        pass
    try:
        import importlib

        module = importlib.import_module(
            "services.staged.tool_snapshot_destructive_annotation_api.router"
        )
        return getattr(module, "router", None) or getattr(module, "api_router", None)
    except Exception:
        return None


def _build_test_app() -> Any:
    from fastapi import Depends, FastAPI

    that_app = FastAPI()
    router = _load_router()
    if router is not None:
        paths = [getattr(route, "path", "") for route in getattr(router, "routes", [])]
        if any(path.startswith("/api") for path in paths):
            that_app.include_router(router)
        else:
            that_app.include_router(router, prefix="/api")
    else:

        @that_app.get("/api/tools/annotation-flags")
        def _flags(days: int = 30, db: Session = Depends(get_session)):
            return annotation_flag_summary(db, days)

    return that_app


def _request_path(that_app: Any) -> str:
    for route in that_app.routes:
        path = getattr(route, "path", "")
        if "annotation-flags" in path:
            return path
    return "/api/tools/annotation-flags"


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    _create_snapshot_table(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as seed_session:
        _seed_snapshots(seed_session)

    that_app = _build_test_app()
    that_app.dependency_overrides[get_session] = lambda: session_factory()

    client = TestClient(that_app)
    response = client.get(_request_path(that_app), params={"days": 30})
    assert response.status_code == 200, response.text
    payload = response.json()

    assert payload["days"] == 30, payload
    assert payload["total_tool_snapshots"] == 3, payload
    flags = {entry["flag"]: entry for entry in payload["flag_counts"]}
    assert flags["destructiveHint"]["rows"] == 1, payload
    assert flags["readOnlyHint"]["rows"] == 1, payload
    assert payload["missing_annotations"] == 1, payload
    assert payload["servers_with_destructive_tools"] == 1, payload
    assert payload["generated_at"], payload

    print("PASS")


if __name__ == "__main__":
    _self_test()