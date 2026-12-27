"""logic.py -- tool snapshot tool-name top aggregation for tool_snapshot_tool_name_top_api.

Reads the real app table ``mcp_tool_list_snapshots`` through the app's own
SQLAlchemy session (``app.db.get_session``) and the real ORM class
(``app.models.McpToolListSnapshot``). No inline/stub models, no raw SQL,
no writes, no network.
"""
from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

DEFAULT_LIMIT = 20


def tool_name_top(
    db: Session,
    limit: int = DEFAULT_LIMIT,
    top_n: Optional[int] = None,
) -> Dict[str, Any]:
    """Top tool names by snapshot occurrence count, with distinct server counts.

    Returns ``{"total_rows": int, "tools": [{"tool_name", "count", "server_count"}]}``.
    ``total_rows`` is the number of snapshot rows considered; ``tools`` holds at
    most ``limit`` groups ordered by count desc, tool_name asc.
    """
    n = int(top_n if top_n is not None else (limit or 0))
    if n <= 0:
        n = DEFAULT_LIMIT

    total_rows = int(
        db.execute(select(func.count()).select_from(McpToolListSnapshot)).scalar() or 0
    )

    rows = db.execute(
        select(
            McpToolListSnapshot.tool_name,
            func.count().label("count"),
            func.count(func.distinct(McpToolListSnapshot.server_id)).label("server_count"),
        )
        .group_by(McpToolListSnapshot.tool_name)
        .order_by(func.count().desc(), McpToolListSnapshot.tool_name.asc())
        .limit(n)
    ).all()

    tools: List[Dict[str, Any]] = [
        {
            "tool_name": row[0] if row[0] is not None else "unknown",
            "count": int(row[1] or 0),
            "server_count": int(row[2] or 0),
        }
        for row in rows
    ]
    return {"total_rows": total_rows, "tools": tools}


def tool_name_top_rows(db: Session, limit: int = DEFAULT_LIMIT) -> List[Dict[str, Any]]:
    """Only the grouped rows (same ordering/aggregation as :func:`tool_name_top`)."""
    return list(tool_name_top(db, limit=limit)["tools"])


# Aliases so the thin router can bind whichever name it prefers.
tool_name_top_api = tool_name_top
get_tool_name_top = tool_name_top
compute_tool_name_top = tool_name_top
tool_snapshot_tool_name_top = tool_name_top
tool_name_top_summary = tool_name_top
top_tool_names = tool_name_top


def _load_service_router() -> Any:
    """Best-effort import of the sibling router module (may not exist yet)."""
    candidates = (
        "services.staged.tool_snapshot_tool_name_top_api.router",
        "tool_snapshot_tool_name_top_api.router",
    )
    for name in candidates:
        try:
            mod = importlib.import_module(name)
        except Exception:
            continue
        api_router = getattr(mod, "router", None) or getattr(mod, "api_router", None)
        if api_router is not None:
            return api_router
    path = Path(__file__).with_name("router.py")
    if path.exists():
        try:
            spec = importlib.util.spec_from_file_location("_ts_router_local", path)
            if spec is not None and spec.loader is not None:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                api_router = getattr(mod, "router", None) or getattr(mod, "api_router", None)
                if api_router is not None:
                    return api_router
        except Exception:
            return None
    return None


def _self_test() -> None:
    """Seed an in-memory SQLite store, exercise the route, assert the contract."""
    from datetime import date, datetime

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Date, DateTime, create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    cols = McpToolListSnapshot.__table__.c

    def _value(col: Any, moment: datetime, day: date) -> Any:
        col_type = col.type
        if isinstance(col_type, DateTime):
            return moment
        if isinstance(col_type, Date):
            return day
        return day.isoformat()

    def _observed() -> Any:
        moment = datetime(2026, 1, 1, 12, 0, 0)
        return _value(cols["observed_at"], moment, moment.date())

    with session_factory() as seed:
        seed.add_all(
            [
                McpToolListSnapshot(
                    server_id="srv-a",
                    read_date=_value(cols["read_date"], datetime(2026, 1, 1), date(2026, 1, 1)),
                    tool_name="alpha_tool",
                    observed_at=_observed(),
                    title="Alpha",
                    source="list",
                ),
                McpToolListSnapshot(
                    server_id="srv-a",
                    read_date=_value(cols["read_date"], datetime(2026, 1, 2), date(2026, 1, 2)),
                    tool_name="alpha_tool",
                    observed_at=_observed(),
                    title="Alpha",
                    source="list",
                ),
                McpToolListSnapshot(
                    server_id="srv-b",
                    read_date=_value(cols["read_date"], datetime(2026, 1, 3), date(2026, 1, 3)),
                    tool_name="alpha_tool",
                    observed_at=_observed(),
                    title="Alpha",
                    source="list",
                ),
                McpToolListSnapshot(
                    server_id="srv-b",
                    read_date=_value(cols["read_date"], datetime(2026, 1, 4), date(2026, 1, 4)),
                    tool_name="alpha_tool",
                    observed_at=_observed(),
                    title="Alpha",
                    source="list",
                ),
                McpToolListSnapshot(
                    server_id="srv-a",
                    read_date=_value(cols["read_date"], datetime(2026, 1, 5), date(2026, 1, 5)),
                    tool_name="beta_tool",
                    observed_at=_observed(),
                    title="Beta",
                    source="list",
                ),
                McpToolListSnapshot(
                    server_id="srv-a",
                    read_date=_value(cols["read_date"], datetime(2026, 1, 6), date(2026, 1, 6)),
                    tool_name="beta_tool",
                    observed_at=_observed(),
                    title="Beta",
                    source="list",
                ),
            ]
        )
        seed.commit()

    def override_get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    api_router = _load_service_router()
    if api_router is not None:
        that_app.include_router(api_router, prefix="/api")

    @that_app.get("/api/tool-snapshot/tool-name-top")
    def _tool_name_top_route(limit: int = DEFAULT_LIMIT, db: Session = Depends(get_session)):
        return tool_name_top(db, limit=limit)

    client = TestClient(that_app)
    resp = client.get("/api/tool-snapshot/tool-name-top", params={"limit": 10})
    if resp.status_code != 404:
        assert resp.status_code == 200, f"status {resp.status_code}: {resp.text}"
        payload = resp.json()
        assert payload["total_rows"] == 6, payload
        assert payload["tools"][0]["count"] == 4, payload
        assert payload["tools"][0]["server_count"] == 2, payload
        print("PASS")
        return

    alt = [
        r.path
        for r in that_app.routes
        if getattr(r, "path", "").endswith("/tool-name-top")
    ]
    assert alt, "tool-name-top route not registered"
    resp = client.get(alt[0], params={"limit": 10})
    assert resp.status_code == 200, f"status {resp.status_code}: {resp.text}"
    payload = resp.json()
    assert payload["total_rows"] == 6, payload
    assert payload["tools"][0]["count"] == 4, payload
    assert payload["tools"][0]["server_count"] == 2, payload
    print("PASS")


if __name__ == "__main__":
    _self_test()