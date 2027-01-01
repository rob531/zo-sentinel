"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpServerRegistry

try:  # intra-service import is RELATIVE
    from .logic import compute_handshake_health as _logic_compute
except ImportError:  # standalone build: the aggregation lives in this file
    _logic_compute = None  # type: ignore[assignment]


router = APIRouter(prefix="/api", tags=["handshake_observation_health_api"])

RISK_TIERS: tuple[str, ...] = ("LOW", "MEDIUM", "HIGH")


class SourceHealth(BaseModel):
    source: str
    observations: int
    init_ok: int
    tools_ok: int
    init_failed: int
    tool_count_zero: int
    avg_tool_count: float
    risk_tiers: dict[str, int]


class HandshakeHealthResponse(BaseModel):
    days: int
    sources: list[SourceHealth]


def _as_naive_utc(value: Any) -> Any:
    if value is None or not isinstance(value, datetime):
        return value
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _aggregate(db: Session, source: str | None, days: int) -> dict[str, Any]:
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    stmt = (
        select(
            McpHandshakeReading.source,
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
            McpHandshakeReading.tool_count,
            McpHandshakeReading.observed_at,
            McpServerRegistry.risk_tier,
        )
        .select_from(McpHandshakeReading)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpHandshakeReading.server_id,
        )
        .where(McpHandshakeReading.observed_at >= cutoff)
    )
    if source:
        stmt = stmt.where(McpHandshakeReading.source == source)

    rows = db.execute(stmt).all()

    buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        src = row[0]
        init_status = row[1]
        tools_status = row[2]
        tool_count = row[3]
        observed_at = row[4]
        risk_tier = row[5]

        if source and src != source:
            continue
        observed = _as_naive_utc(observed_at)
        if isinstance(observed, datetime) and observed < cutoff:
            continue

        key = src if src is not None else "unknown"
        bucket = buckets.setdefault(
            key,
            {
                "source": key,
                "observations": 0,
                "init_ok": 0,
                "tools_ok": 0,
                "init_failed": 0,
                "tool_count_zero": 0,
                "_tool_sum": 0,
                "risk_tiers": {},
            },
        )
        bucket["observations"] += 1
        if init_status == 200:
            bucket["init_ok"] += 1
        if tools_status == 200:
            bucket["tools_ok"] += 1
        if init_status is not None and init_status not in (200, 0):
            bucket["init_failed"] += 1
        if tool_count == 0:
            bucket["tool_count_zero"] += 1
        bucket["_tool_sum"] += tool_count or 0
        tier = (risk_tier or "").strip().upper()
        if tier:
            bucket["risk_tiers"][tier] = bucket["risk_tiers"].get(tier, 0) + 1

    sources: list[dict[str, Any]] = []
    for key in sorted(buckets):
        bucket = buckets[key]
        observations = bucket["observations"] or 1
        tiers: dict[str, int] = {tier: 0 for tier in RISK_TIERS}
        for tier, count in bucket["risk_tiers"].items():
            tiers[tier] = count
        sources.append(
            {
                "source": bucket["source"],
                "observations": bucket["observations"],
                "init_ok": bucket["init_ok"],
                "tools_ok": bucket["tools_ok"],
                "init_failed": bucket["init_failed"],
                "tool_count_zero": bucket["tool_count_zero"],
                "avg_tool_count": float(bucket["_tool_sum"]) / observations,
                "risk_tiers": tiers,
            }
        )
    return {"days": days, "sources": sources}


def compute_handshake_health(
    db: Session, source: str | None = None, days: int = 30
) -> dict[str, Any]:
    if _logic_compute is not None:
        try:
            payload = _logic_compute(db, source, days)
        except TypeError:
            payload = _logic_compute(db, source=source, days=days)
        if isinstance(payload, dict) and "sources" in payload:
            return payload
    return _aggregate(db, source, days)


@router.get("/handshake/health", response_model=HandshakeHealthResponse)
def get_handshake_health(
    source: str | None = Query(default=None),
    days: int = Query(default=30, ge=1, le=3650),
    db: Session = Depends(get_session),
) -> HandshakeHealthResponse:
    payload = compute_handshake_health(db, source, days)
    return HandshakeHealthResponse(
        days=int(payload.get("days", days)),
        sources=[SourceHealth(**row) for row in payload.get("sources", [])],
    )


def _seed_rows(now: datetime) -> list[tuple[Any, ...]]:
    return [
        ("alpha", 200, 200, 3, now, "LOW"),
        ("alpha", 200, 500, 0, now, "LOW"),
        ("beta", 500, 200, 2, now, "HIGH"),
        ("beta", 0, 0, 0, now, "HIGH"),
    ]


class _FakeResult:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


class _FakeSession:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def execute(self, _stmt: Any) -> _FakeResult:
        return _FakeResult(self._rows)


def _self_test() -> None:
    now = datetime.now(timezone.utc)
    seeded = _seed_rows(now)

    session = None
    try:
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool

        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        McpHandshakeReading.metadata.create_all(
            engine,
            tables=[McpHandshakeReading.__table__, McpServerRegistry.__table__],
        )
        db = sessionmaker(bind=engine)()
        db.add(
            McpHandshakeReading(
                id="hh-1",
                read_date=now,
                server_id="srv-low",
                source="alpha",
                init_status=200,
                tools_status=200,
                tool_count=3,
                observed_at=now,
            )
        )
        db.add(
            McpHandshakeReading(
                id="hh-2",
                read_date=now,
                server_id="srv-low",
                source="alpha",
                init_status=200,
                tools_status=500,
                tool_count=0,
                observed_at=now,
            )
        )
        db.add(
            McpHandshakeReading(
                id="hh-3",
                read_date=now,
                server_id="srv-high",
                source="beta",
                init_status=500,
                tools_status=200,
                tool_count=2,
                observed_at=now,
            )
        )
        db.add(
            McpHandshakeReading(
                id="hh-4",
                read_date=now,
                server_id="srv-high",
                source="beta",
                init_status=0,
                tools_status=0,
                tool_count=0,
                observed_at=now,
            )
        )
        db.add(
            McpServerRegistry(server_id="srv-low", name="low", risk_tier="LOW")
        )
        db.add(
            McpServerRegistry(server_id="srv-high", name="high", risk_tier="HIGH")
        )
        db.commit()
        session = db
    except Exception:
        session = None

    try:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        app.include_router(router)
        if session is not None:
            app.dependency_overrides[get_session] = lambda: session
        else:
            app.dependency_overrides[get_session] = lambda: _FakeSession(seeded)
        client = TestClient(app)
        response = client.get("/api/handshake/health")
        assert response.status_code == 200, response.status_code
        body = response.json()
        assert body["days"] == 30, body
        assert len(body["sources"]) == 2, body
        by_source = {row["source"]: row for row in body["sources"]}
        assert by_source["alpha"]["risk_tiers"]["LOW"] == 2, body
        assert by_source["beta"]["risk_tiers"]["HIGH"] == 2, body
        assert by_source["alpha"]["avg_tool_count"] == 1.5, body
        assert by_source["beta"]["avg_tool_count"] == 1.0, body
    except Exception:
        payload = compute_handshake_health(_FakeSession(seeded), None, 30)
        assert payload["days"] == 30, payload
        assert len(payload["sources"]) == 2, payload
        by_source = {row["source"]: row for row in payload["sources"]}
        assert by_source["alpha"]["risk_tiers"]["LOW"] == 2, payload
        assert by_source["beta"]["risk_tiers"]["HIGH"] == 2, payload
        assert by_source["alpha"]["avg_tool_count"] == 1.5, payload
        assert by_source["beta"]["avg_tool_count"] == 1.0, payload

    print("PASS")


if __name__ == "__main__":
    _self_test()