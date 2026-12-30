"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over rows fetched from
the real handshake readings table so the router stays thin and the contract can
exercise the computation directly.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def fetch_capability_rows(
    db: Session, days: int = 30, limit: int = 50
) -> List[Dict[str, Any]]:
    """Read handshake readings (no writes) for the capability profile."""
    stmt = select(
        McpHandshakeReading.server_id,
        McpHandshakeReading.read_date,
        McpHandshakeReading.protocol_version,
        McpHandshakeReading.capabilities,
        McpHandshakeReading.tool_count,
        McpHandshakeReading.observed_at,
    )
    if days and int(days) > 0:
        cutoff = date.today() - timedelta(days=int(days))
        stmt = stmt.where(McpHandshakeReading.read_date >= cutoff)
    if limit and int(limit) > 0:
        stmt = stmt.limit(int(limit))
    stmt = stmt.order_by(McpHandshakeReading.observed_at.desc())
    rows = db.execute(stmt).all()
    return [dict(row._mapping) for row in rows]


def _capability_keys(blob: Any) -> Optional[List[str]]:
    """Top-level keys of a capabilities blob; None when absent/empty."""
    if blob is None:
        return None
    data = blob
    if isinstance(data, (bytes, bytearray)):
        try:
            data = data.decode("utf-8")
        except Exception:
            return None
    if isinstance(data, str):
        text = data.strip()
        if not text or text.lower() == "null":
            return None
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            return None
    if not isinstance(data, dict):
        return None
    keys = [str(k) for k in data.keys()]
    return keys


def compute_capability_profile(
    rows: List[Dict[str, Any]], days: int = 30
) -> Dict[str, Any]:
    """Flatten capability keys across readings; never invent keys."""
    scanned = len(rows or [])
    counts: Dict[str, int] = {}
    servers: Dict[str, set] = {}
    without = 0
    for row in rows or []:
        row = row or {}
        keys = _capability_keys(row.get("capabilities"))
        if not keys:
            without += 1
            continue
        server_id = row.get("server_id")
        for key in keys:
            counts[key] = counts.get(key, 0) + 1
            servers.setdefault(key, set()).add(str(server_id))
    capabilities = []
    for key, readings in counts.items():
        capabilities.append(
            {
                "key": key,
                "readings": int(readings),
                "servers": len(servers[key]),
                "pct_of_readings": round(readings * 100.0 / scanned, 2)
                if scanned
                else 0.0,
            }
        )
    capabilities.sort(key=lambda item: (-item["readings"], item["key"]))
    return {
        "days": int(days),
        "capabilities": capabilities,
        "readings_scanned": int(scanned),
        "readings_without_capabilities": int(without),
    }


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import sqlalchemy as sa

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        McpHandshakeReading.__table__.create(engine)
    except Exception:
        # Postgres-flavoured JSON on a SQLite test store: widen to generic JSON.
        McpHandshakeReading.__table__.c.capabilities.type = sa.JSON()
        McpHandshakeReading.__table__.create(engine)

    TestingSession = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    today = date.today()
    now = datetime.utcnow()
    with TestingSession() as db:
        db.add(
            McpHandshakeReading(
                server_id="srv-a",
                read_date=today,
                observed_at=now,
                protocol_version="2024-11-05",
                capabilities={"tools": {}, "logging": {}},
                tool_count=2,
            )
        )
        db.add(
            McpHandshakeReading(
                server_id="srv-b",
                read_date=today,
                observed_at=now,
                protocol_version="2024-11-05",
                capabilities={"tools": {}},
                tool_count=1,
            )
        )
        db.add(
            McpHandshakeReading(
                server_id="srv-c",
                read_date=today,
                observed_at=now,
                protocol_version="2024-11-05",
                capabilities=None,
                tool_count=0,
            )
        )
        db.commit()

    app = FastAPI()

    @app.get("/api/handshake/capability-flags")
    def capability_flags(
        days: int = 30, limit: int = 50, db: Session = Depends(get_session)
    ) -> Dict[str, Any]:
        rows = fetch_capability_rows(db, days=days, limit=limit)
        return compute_capability_profile(rows, days=days)

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_session] = _override
    client = TestClient(app)
    resp = client.get("/api/handshake/capability-flags")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "capabilities" in data, data
    assert data["readings_scanned"] == 3, data
    assert data["readings_without_capabilities"] == 1, data
    tools = [c for c in data["capabilities"] if c["key"] == "tools"]
    assert tools and tools[0]["readings"] == 2, data
    print("PASS")


if __name__ == "__main__":
    _self_test()