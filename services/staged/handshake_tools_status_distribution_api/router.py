"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

import inspect
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import distribution_tools_status

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class ToolsStatusBucket(BaseModel):
    tools_status: int
    count: int
    share: float


class ToolsStatusDistributionResponse(BaseModel):
    total: int
    buckets: list[ToolsStatusBucket]


def _call_logic(db: Session, read_date: str | None) -> Any:
    fn = distribution_tools_status
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):  # pragma: no cover - defensive
        params = {}
    if "read_date" in params:
        return fn(db, read_date=read_date)
    return fn(db)


def _build_buckets(raw: Any) -> tuple[int, list[ToolsStatusBucket]]:
    if isinstance(raw, dict) and "buckets" in raw:
        raw_buckets = list(raw.get("buckets") or [])
        total = raw.get("total")
    elif isinstance(raw, dict):
        raw_buckets = [
            {"tools_status": key, "count": value} for key, value in raw.items()
        ]
        total = None
    else:
        raw_buckets = list(raw or [])
        total = None

    parsed: list[tuple[int, int]] = []
    for item in raw_buckets:
        if isinstance(item, dict):
            status = int(item.get("tools_status"))
            count = int(item.get("count"))
        else:
            status = int(getattr(item, "tools_status"))
            count = int(getattr(item, "count"))
        parsed.append((status, count))

    parsed.sort(key=lambda pair: pair[0])

    if total is None:
        total = sum(count for _, count in parsed)
    total = int(total)

    buckets = [
        ToolsStatusBucket(
            tools_status=status,
            count=count,
            share=round(count / total, 4) if total else 0.0,
        )
        for status, count in parsed
    ]
    return total, buckets


@router.get(
    "/tools-status-distribution",
    response_model=ToolsStatusDistributionResponse,
)
def get_tools_status_distribution(
    read_date: str | None = None,
    db: Session = Depends(get_session),
) -> ToolsStatusDistributionResponse:
    raw = _call_logic(db, read_date)
    total, buckets = _build_buckets(raw)
    return ToolsStatusDistributionResponse(total=total, buckets=buckets)


def _self_test() -> None:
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
    McpHandshakeReading.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = SessionLocal()

    now = datetime.now(timezone.utc)
    rows = [
        McpHandshakeReading(
            read_date="2024-01-01",
            server_id=f"server-{idx}",
            server_name=f"server-{idx}",
            observed_at=now,
            tools_status=status,
        )
        for idx, status in enumerate([0, 0, 0, 1])
    ]
    session.add_all(rows)
    session.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: session

    client = TestClient(that_app)
    resp = client.get("/api/handshake/tools-status-distribution")
    assert resp.status_code == 200, resp.status_code
    body = resp.json()
    assert body["total"] == 4, body
    buckets = {b["tools_status"]: b for b in body["buckets"]}
    assert buckets[0]["count"] == 3, body
    assert abs(buckets[0]["share"] - 0.75) < 1e-9, body
    assert list(buckets) == sorted(buckets), body

    session.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()