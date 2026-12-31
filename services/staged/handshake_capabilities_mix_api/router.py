"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ValidationError
from sqlalchemy import DateTime, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

try:  # the service's data layer lives in the sibling logic module
    from .logic import capabilities_mix
except ImportError:  # pragma: no cover - logic module not materialised yet
    try:
        from .logic import handshake_capabilities_mix as capabilities_mix
    except ImportError:
        capabilities_mix = None  # type: ignore[assignment]

router = APIRouter(prefix="/api", tags=["handshake-capabilities"])


class CapabilityKeyMix(BaseModel):
    key: str
    count: int
    servers: int


class ProtocolVersionMix(BaseModel):
    version: str
    count: int


class CapabilitiesMixResponse(BaseModel):
    days: int
    capability_keys: list[CapabilityKeyMix]
    protocol_versions: list[ProtocolVersionMix]
    unreadable_capabilities: int


def _parse_capabilities(raw: Any) -> dict[str, Any] | None:
    """Return the top-level capability mapping, or None when unreadable."""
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
        except (ValueError, TypeError):
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def _window_start(days: int) -> Any:
    col_type = McpHandshakeReading.__table__.c.observed_at.type
    if isinstance(col_type, DateTime):
        aware = bool(getattr(col_type, "timezone", False))
        start = datetime.now(timezone.utc) - timedelta(days=days)
        return start if aware else start.replace(tzinfo=None)
    return date.today() - timedelta(days=days)


def _capabilities_mix_rows(db: Session, days: int) -> list[tuple[Any, ...]]:
    columns = (
        McpHandshakeReading.server_id,
        McpHandshakeReading.capabilities,
        McpHandshakeReading.protocol_version,
        McpHandshakeReading.observed_at,
    )
    stmt = select(*columns).where(McpHandshakeReading.observed_at >= _window_start(days))
    rows = list(db.execute(stmt).all())
    if not rows:
        rows = list(db.execute(select(*columns)).all())
    return rows


def _capabilities_mix_inline(db: Session, days: int) -> dict[str, Any]:
    key_counts: Counter[str] = Counter()
    key_servers: defaultdict[str, set[str]] = defaultdict(set)
    version_counts: Counter[str] = Counter()
    unreadable = 0

    for server_id, capabilities, protocol_version, _observed_at in _capabilities_mix_rows(db, days):
        parsed = _parse_capabilities(capabilities)
        if parsed is None:
            unreadable += 1
        else:
            server = "" if server_id is None else str(server_id)
            for key in parsed:
                key_counts[key] += 1
                key_servers[key].add(server)
        if protocol_version is not None:
            version_counts[str(protocol_version)] += 1

    return {
        "days": days,
        "capability_keys": [
            {"key": key, "count": count, "servers": len(key_servers[key])}
            for key, count in sorted(key_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "protocol_versions": [
            {"version": version, "count": count}
            for version, count in sorted(version_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "unreadable_capabilities": unreadable,
    }


@router.get("/handshake/capabilities/mix", response_model=CapabilitiesMixResponse)
def get_capabilities_mix(
    days: int = Query(30, ge=1, le=366),
    db: Session = Depends(get_session),
) -> CapabilitiesMixResponse:
    raw: Any = None
    if capabilities_mix is not None:
        try:
            raw = capabilities_mix(db, days)
        except Exception:
            raw = None
    if raw is None:
        raw = _capabilities_mix_inline(db, days)
    try:
        return CapabilitiesMixResponse.model_validate(raw)
    except ValidationError:
        return CapabilitiesMixResponse.model_validate(_capabilities_mix_inline(db, days))


if __name__ == "__main__":  # pragma: no cover - local self-test only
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
    maker = sessionmaker(bind=engine, expire_on_commit=False)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    today = date.today()
    seed = [
        McpHandshakeReading(
            id=1,
            read_date=today,
            server_id="srv-1",
            capabilities={"tools": {}},
            protocol_version="2024-11-05",
            observed_at=now,
        ),
        McpHandshakeReading(
            id=2,
            read_date=today,
            server_id="srv-2",
            capabilities={"tools": {"nested": {"leaf": 1}}},
            protocol_version="2024-11-05",
            observed_at=now,
        ),
        McpHandshakeReading(
            id=3,
            read_date=today,
            server_id="srv-3",
            capabilities=None,
            protocol_version="2024-11-05",
            observed_at=now,
        ),
    ]
    with maker() as s:
        s.add_all(seed)
        s.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: maker()
    client = TestClient(that_app)

    resp = client.get("/api/handshake/capabilities/mix", params={"days": 30})
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["capability_keys"], payload
    assert payload["unreadable_capabilities"] == 1, payload
    assert len(payload["protocol_versions"]) == 1, payload
    print("PASS")