"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import Float, case, cast, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

try:  # normal package import
    from .logic import protocol_version_histogram
except ImportError:  # pragma: no cover - alternative name / direct execution
    try:
        from .logic import histogram as protocol_version_histogram
    except ImportError:

        def protocol_version_histogram(db: Session) -> list[dict[str, Any]]:
            """Fallback aggregation over mcp_handshake_readings (ORM only)."""
            stmt = (
                select(
                    McpHandshakeReading.protocol_version.label("protocol_version"),
                    func.count().label("observations"),
                    func.count(func.distinct(McpHandshakeReading.server_id)).label("servers"),
                    func.avg(cast(McpHandshakeReading.tool_count, Float)).label("avg_tool_count"),
                    func.sum(
                        case((McpHandshakeReading.init_status != 0, 1), else_=0)
                    ).label("init_failures"),
                )
                .group_by(McpHandshakeReading.protocol_version)
                .order_by(McpHandshakeReading.protocol_version)
            )
            out: list[dict[str, Any]] = []
            for row in db.execute(stmt).all():
                out.append(
                    {
                        "protocol_version": row.protocol_version,
                        "observations": int(row.observations or 0),
                        "servers": int(row.servers or 0),
                        "avg_tool_count": float(row.avg_tool_count or 0.0),
                        "init_failures": int(row.init_failures or 0),
                    }
                )
            return out


router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class ProtocolVersionBucket(BaseModel):
    protocol_version: str | None = None
    observations: int = 0
    servers: int = 0
    avg_tool_count: float = 0.0
    init_failures: int = 0


class ProtocolVersionHistogramResponse(BaseModel):
    versions: list[ProtocolVersionBucket] = []
    total_observations: int = 0


def _as_buckets(raw: Any) -> list[ProtocolVersionBucket]:
    if isinstance(raw, dict):
        raw = raw.get("versions", [])
    buckets: list[ProtocolVersionBucket] = []
    for item in raw or []:
        if isinstance(item, BaseModel):
            buckets.append(ProtocolVersionBucket(**item.model_dump()))
        elif isinstance(item, dict):
            buckets.append(
                ProtocolVersionBucket(
                    protocol_version=item.get("protocol_version"),
                    observations=int(item.get("observations") or 0),
                    servers=int(item.get("servers") or 0),
                    avg_tool_count=float(item.get("avg_tool_count") or 0.0),
                    init_failures=int(item.get("init_failures") or 0),
                )
            )
    return buckets


@router.get("/protocol-versions", response_model=ProtocolVersionHistogramResponse)
def get_protocol_versions(db: Session = Depends(get_session)) -> ProtocolVersionHistogramResponse:
    buckets = _as_buckets(protocol_version_histogram(db))
    return ProtocolVersionHistogramResponse(
        versions=buckets,
        total_observations=sum(b.observations for b in buckets),
    )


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
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with session_factory() as s:
        s.add(
            McpHandshakeReading(
                server_id="srv-alpha",
                read_date=now,
                protocol_version="2024-11-05",
                tool_count=4,
                init_status=0,
                server_name="alpha",
                server_version="1.0.0",
                source="self-test",
            )
        )
        s.add(
            McpHandshakeReading(
                server_id="srv-beta",
                read_date=now,
                protocol_version="2024-11-05",
                tool_count=6,
                init_status=0,
                server_name="beta",
                server_version="1.0.1",
                source="self-test",
            )
        )
        s.add(
            McpHandshakeReading(
                server_id="srv-gamma",
                read_date=now,
                protocol_version=None,
                tool_count=2,
                init_status=0,
                server_name="gamma",
                server_version="0.9.0",
                source="self-test",
            )
        )
        s.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: session_factory()

    client = TestClient(test_app)
    resp = client.get("/api/handshake/protocol-versions")
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    buckets = {b["protocol_version"]: b for b in payload["versions"]}
    assert buckets["2024-11-05"]["observations"] == 2, payload
    assert buckets["2024-11-05"]["avg_tool_count"] == 5.0, payload
    assert None in buckets, payload
    assert payload["total_observations"] == 3, payload
    print("PASS")


if __name__ == "__main__":
    _self_test()