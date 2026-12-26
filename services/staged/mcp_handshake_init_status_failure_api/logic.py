"""Read-only MCP handshake health aggregation over the real app models."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading


def _is_ok(status: Any) -> bool:
    try:
        return int(status) == 200
    except (TypeError, ValueError):
        return False


def _date_string(value: Any) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def compute_init_status_summary(db: Session) -> Dict[str, Any]:
    """Summarise handshake statuses, including failures grouped by read date."""
    rows = db.execute(
        select(
            McpHandshakeReading.read_date,
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
            func.count(McpHandshakeReading.id),
        )
        .group_by(
            McpHandshakeReading.read_date,
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
        )
    ).all()

    total = 0
    init_ok = 0
    tools_ok = 0
    by_date: Dict[str, Dict[str, int]] = {}

    for read_date, init_status, tools_status, count in rows:
        count = int(count)
        total += count
        init_ok += count if _is_ok(init_status) else 0
        tools_ok += count if _is_ok(tools_status) else 0

        date_key = _date_string(read_date)
        entry = by_date.setdefault(date_key, {"date": date_key, "failed": 0, "total": 0})
        entry["total"] += count
        if not _is_ok(init_status):
            entry["failed"] += count

    init_failed = total - init_ok
    tools_failed = total - tools_ok
    failure_rate = round(init_failed / total, 4) if total else 0.0

    return {
        "total": total,
        "init_ok": init_ok,
        "init_failed": init_failed,
        "tools_ok": tools_ok,
        "tools_failed": tools_failed,
        "failure_rate": failure_rate,
        "by_date": sorted(by_date.values(), key=lambda item: item["date"]),
    }


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = session_factory()
    session.add_all(
        [
            McpHandshakeReading(
                id=1,
                server_id="server-a",
                read_date=date(2025, 1, 1),
                observed_at=datetime(2025, 1, 1, 12, 0, 0),
                init_status=200,
                tools_status=200,
            ),
            McpHandshakeReading(
                id=2,
                server_id="server-b",
                read_date=date(2025, 1, 1),
                observed_at=datetime(2025, 1, 1, 12, 1, 0),
                init_status=500,
                tools_status=200,
            ),
            McpHandshakeReading(
                id=3,
                server_id="server-c",
                read_date=date(2025, 1, 2),
                observed_at=datetime(2025, 1, 2, 12, 0, 0),
                init_status=200,
                tools_status=404,
            ),
        ]
    )
    session.commit()

    def override_get_session():
        yield session

    that_app = FastAPI()

    @that_app.get("/api/handshake/init-status-summary")
    def init_status_summary(db: Session = Depends(get_session)):
        return compute_init_status_summary(db)

    that_app.dependency_overrides[get_session] = override_get_session

    try:
        with TestClient(that_app) as client:
            response = client.get("/api/handshake/init-status-summary")
            assert response.status_code == 200
            payload = response.json()
            assert payload["total"] == 3
            assert payload["init_failed"] == 1
            assert payload["tools_failed"] == 1
            assert payload["by_date"]
    finally:
        session.close()
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _self_test()