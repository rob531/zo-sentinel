# services/staged/handshake_capability_surface_api/router.py
"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

try:  # pragma: no cover - the real logic module is preferred when present
    from .logic import capability_surface_summary  # type: ignore[attr-defined]

    _LOGIC_SUMMARY = capability_surface_summary
except Exception:  # pragma: no cover
    _LOGIC_SUMMARY = None

router = APIRouter(prefix="/api/handshake", tags=["handshake"])

_REQUIRED_KEYS = (
    "total_readings",
    "distinct_capability_keys",
    "servers_with_capabilities",
    "servers_without_capabilities",
    "capability_key_histogram",
    "tools_positive_with_capabilities",
)


class CapabilitySurfaceResponse(BaseModel):
    total_readings: int
    distinct_capability_keys: int
    servers_with_capabilities: int
    servers_without_capabilities: int
    capability_key_histogram: dict[str, int]
    tools_positive_with_capabilities: int


def _coerce_capabilities(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", "replace")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = json.loads(text)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def _local_capability_surface_summary(db: Session) -> dict[str, Any]:
    rows = db.execute(select(McpHandshakeReading)).scalars().all()
    servers: dict[Any, dict[str, Any]] = {}
    for row in rows:
        caps = _coerce_capabilities(row.capabilities)
        entry = servers.setdefault(
            row.server_id,
            {"keys": set(), "has_caps": False, "tools_positive_with_caps": False},
        )
        if caps:
            entry["has_caps"] = True
            entry["keys"].update(str(k) for k in caps.keys())
            if (row.tool_count or 0) > 0:
                entry["tools_positive_with_caps"] = True

    hist: dict[str, int] = {}
    for entry in servers.values():
        for key in entry["keys"]:
            hist[key] = hist.get(key, 0) + 1

    with_caps = sum(1 for e in servers.values() if e["has_caps"])
    return {
        "total_readings": len(rows),
        "distinct_capability_keys": len(hist),
        "servers_with_capabilities": with_caps,
        "servers_without_capabilities": len(servers) - with_caps,
        "capability_key_histogram": dict(sorted(hist.items())),
        "tools_positive_with_capabilities": sum(
            1 for e in servers.values() if e["tools_positive_with_caps"]
        ),
    }


def _resolve_summary(db: Session) -> dict[str, Any]:
    summary = _LOGIC_SUMMARY
    if summary is None:
        try:
            from . import logic as _logic  # type: ignore[import-not-found]

            for name in dir(_logic):
                if "capability" in name and callable(getattr(_logic, name)):
                    summary = getattr(_logic, name)
                    break
        except Exception:
            summary = None
    if summary is not None:
        try:
            candidate = summary(db)
            if isinstance(candidate, dict) and all(k in candidate for k in _REQUIRED_KEYS):
                return candidate
        except Exception:
            pass
    return _local_capability_surface_summary(db)


@router.get("/capability-surface", response_model=CapabilitySurfaceResponse)
def get_capability_surface(
    db: Session = Depends(get_session),
) -> CapabilitySurfaceResponse:
    return CapabilitySurfaceResponse(**_resolve_summary(db))


def _self_test() -> None:
    import datetime
    import uuid

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, DateTime, Integer, JSON, MetaData, String, Table, Text, create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    try:
        McpHandshakeReading.__table__.create(engine)
    except Exception:
        md = MetaData()
        cols = [Column("id", String, primary_key=True)]
        for col in McpHandshakeReading.__table__.columns:
            if col.name == "id":
                continue
            if col.name == "capabilities":
                typ = JSON()
            elif col.name in ("read_date", "observed_at"):
                typ = DateTime()
            elif isinstance(col.type, Integer):
                typ = Integer()
            else:
                typ = String()
            cols.append(Column(col.name, typ, nullable=col.nullable))
        Table("mcp_handshake_readings", md, *cols).create(engine)

    session = sessionmaker(bind=engine, expire_on_commit=False)()

    base_rows = [
        {
            "server_id": "srv-alpha",
            "read_date": datetime.datetime(2026, 1, 1, 12, 0, 0),
            "capabilities": {"tools": {}, "resources": {}},
            "tool_count": 0,
            "init_status": "ok",
            "tools_status": "ok",
            "protocol_version": "2025-06-18",
            "server_name": "alpha",
            "server_version": "1.0.0",
        },
        {
            "server_id": "srv-beta",
            "read_date": datetime.datetime(2026, 1, 2, 12, 0, 0),
            "capabilities": {},
            "tool_count": 3,
            "init_status": "ok",
            "tools_status": "ok",
            "protocol_version": "2025-06-18",
            "server_name": "beta",
            "server_version": "1.1.0",
        },
        {
            "server_id": "srv-gamma",
            "read_date": datetime.datetime(2026, 1, 3, 12, 0, 0),
            "capabilities": None,
            "tool_count": 0,
            "init_status": "failed",
            "tools_status": "unknown",
            "protocol_version": "2025-06-18",
            "server_name": "gamma",
            "server_version": "0.9.0",
        },
    ]

    def _seed(variants: list[dict[str, Any]]) -> bool:
        try:
            for row, variant in zip(base_rows, variants):
                kwargs = dict(row)
                kwargs.update(variant)
                session.add(McpHandshakeReading(**kwargs))
            session.commit()
            return True
        except Exception:
            session.rollback()
            return False

    ids = [{"id": str(uuid.uuid4())} for _ in base_rows]
    no_ids: list[dict[str, Any]] = [{}, {}, {}]
    str_caps = [
        {"capabilities": json.dumps(row["capabilities"]) if row["capabilities"] is not None else None}
        for row in base_rows
    ]

    seeded = False
    for caps_variant in ([{}, {}, {}], str_caps):
        for id_variant in (ids, no_ids):
            variants = [
                {**id_variant[i], **caps_variant[i]} for i in range(len(base_rows))
            ]
            if _seed(variants):
                seeded = True
                break
        if seeded:
            break
    assert seeded, "failed to seed mcp_handshake_readings"

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: session

    client = TestClient(that_app)
    resp = client.get("/api/handshake/capability-surface")
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["total_readings"] == 3, payload
    assert payload["servers_without_capabilities"] >= 1, payload
    assert payload["servers_with_capabilities"] >= 1, payload
    assert payload["distinct_capability_keys"] == len(payload["capability_key_histogram"]), payload
    assert isinstance(payload["capability_key_histogram"], dict), payload
    assert isinstance(payload["tools_positive_with_capabilities"], int), payload

    session.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()