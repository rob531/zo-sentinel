# deps: sqlalchemy
"""registry_event_type_mix_report.py -- which registry event types the feed carries.

Pure layer  : summarize(events) / build_report(events) -> event-type mix report.
Data seam   : load_event_rows(db) reads the REAL app table
               (mcp_registry_events) through app.db.get_session and
               app.models.McpRegistryEvent.

Read-only: no DB writes, no network calls. The pure layer is standard library
only and never mutates the events it is given.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional

from app.db import get_session
from app.models import McpRegistryEvent

UNKNOWN = "unknown"


# ---------------------------------------------------------------- pure layer

def _text(value: Any) -> str:
    """Normalise a possibly-missing label to a stripped string."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _as_datetime(value: Any) -> Optional[datetime]:
    """Best-effort parse of an observed_at value (datetime or ISO-8601 string)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = _text(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _as_iso(value: Any) -> Optional[str]:
    """ISO-8601 rendering of an observed_at value, or None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    text = _text(value)
    return text or None


def summarize(events: List[dict]) -> Dict[str, Any]:
    """Mix registry events by registry_type and by ecosystem.

    events: dicts with keys 'registry_name', 'registry_type', 'ecosystem',
    'package', 'server_id', 'published_at', 'observed_at' (any may be
    missing/empty).

    Returns {"total_events": int,
             "distinct_registry_types": int,
             "by_type": [{"registry_type": str,
                          "events": int,
                          "servers": int}],
             "by_ecosystem": [{"ecosystem": str,
                               "events": int}],
             "latest_observed_at": str | None}

    Missing/empty registry_type and ecosystem values are bucketed under the
    literal key 'unknown'. The input events are never mutated.
    """
    events = list(events or [])

    type_events: Dict[str, int] = {}
    type_servers: Dict[str, set] = {}
    eco_events: Dict[str, int] = {}
    latest_dt: Optional[datetime] = None
    latest_iso: Optional[str] = None

    for event in events:
        if not isinstance(event, dict):
            continue

        registry_type = _text(event.get("registry_type")) or UNKNOWN
        ecosystem = _text(event.get("ecosystem")) or UNKNOWN
        server_id = _text(event.get("server_id"))

        type_events[registry_type] = type_events.get(registry_type, 0) + 1
        type_servers.setdefault(registry_type, set())
        if server_id:
            type_servers[registry_type].add(server_id)
        eco_events[ecosystem] = eco_events.get(ecosystem, 0) + 1

        observed = event.get("observed_at")
        dt = _as_datetime(observed)
        if dt is not None and (latest_dt is None or dt > latest_dt):
            latest_dt = dt
            latest_iso = _as_iso(observed)

    by_type = [
        {"registry_type": rt, "events": type_events[rt], "servers": len(type_servers[rt])}
        for rt in sorted(type_events, key=lambda k: (-type_events[k], k))
    ]
    by_ecosystem = [
        {"ecosystem": eco, "events": eco_events[eco]}
        for eco in sorted(eco_events, key=lambda k: (-eco_events[k], k))
    ]

    return {
        "total_events": len(events),
        "distinct_registry_types": len(type_events),
        "by_type": by_type,
        "by_ecosystem": by_ecosystem,
        "latest_observed_at": latest_iso,
    }


def build_report(rows: List[dict]) -> Dict[str, Any]:
    """Same shape as summarize(); the report-builder entry point."""
    return summarize(rows)


# ------------------------------------------------------------- real data layer

def load_event_rows(db, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Read mcp_registry_events via the app session -> report rows."""
    q = db.query(
        McpRegistryEvent.registry_name,
        McpRegistryEvent.registry_type,
        McpRegistryEvent.ecosystem,
        McpRegistryEvent.package,
        McpRegistryEvent.server_id,
        McpRegistryEvent.published_at,
        McpRegistryEvent.observed_at,
    )
    if limit:
        q = q.limit(int(limit))
    out: List[Dict[str, Any]] = []
    for registry_name, registry_type, ecosystem, package, server_id, published_at, observed_at in q.all():
        out.append({
            "registry_name": registry_name or "",
            "registry_type": registry_type or "",
            "ecosystem": ecosystem or "",
            "package": package or "",
            "server_id": server_id or "",
            "published_at": published_at.isoformat() if published_at else None,
            "observed_at": observed_at.isoformat() if observed_at else None,
        })
    return out


# ----------------------------------------------------------------------- run

def run(db=None) -> Dict[str, Any]:
    """Read the real registry events and print the mix report as JSON."""
    if db is None:
        gen = get_session()
        db = next(gen)
        try:
            rows = load_event_rows(db)
        finally:
            try:
                gen.close()
            except Exception:
                pass
    else:
        rows = load_event_rows(db)
    report = build_report(rows)
    print(json.dumps(report, indent=2))
    return report


# ----------------------------------------------------------------- self-test

def _self_test() -> int:
    events = [
        {"registry_name": "npmjs", "registry_type": "official", "ecosystem": "npm",
         "package": "stripe-mcp", "server_id": "srv1",
         "published_at": "2026-01-01T00:00:00+00:00",
         "observed_at": "2026-01-01T00:05:00+00:00"},
        {"registry_name": "npmjs", "registry_type": "official", "ecosystem": "npm",
         "package": "stripe-mcp", "server_id": "srv1",
         "published_at": "2026-01-02T00:00:00+00:00",
         "observed_at": "2026-01-02T00:05:00+00:00"},
        {"registry_name": "someuser", "registry_type": "community", "ecosystem": "pypi",
         "package": "cool-mcp", "server_id": "srv2",
         "published_at": "2026-01-03T00:00:00+00:00",
         "observed_at": "2026-01-03T00:05:00+00:00"},
        {"registry_name": "other", "registry_type": "community", "ecosystem": "",
         "package": "mystery-mcp", "server_id": "srv3",
         "published_at": "2026-01-04T00:00:00+00:00",
         "observed_at": "2026-01-04T00:05:00+00:00"},
    ]
    frozen = json.dumps(events, sort_keys=True)

    rep = build_report(events)
    assert set(rep) == {"total_events", "distinct_registry_types", "by_type",
                         "by_ecosystem", "latest_observed_at"}, rep
    assert rep["total_events"] == 4, rep
    assert rep["distinct_registry_types"] == 2, rep
    official = [b for b in rep["by_type"] if b["registry_type"] == "official"][0]
    assert official["events"] == 2, rep
    assert official["servers"] == 1, rep
    community = [b for b in rep["by_type"] if b["registry_type"] == "community"][0]
    assert community["events"] == 2, rep
    assert community["servers"] == 2, rep
    unknown_eco = [b for b in rep["by_ecosystem"] if b["ecosystem"] == "unknown"][0]
    assert unknown_eco["events"] == 1, rep
    assert rep["latest_observed_at"] == "2026-01-04T00:05:00+00:00", rep
    assert json.dumps(rep) == json.dumps(rep), "report must be JSON-serialisable"
    assert json.dumps(events, sort_keys=True) == frozen, "input events were mutated"

    empty = build_report([])
    assert empty["total_events"] == 0, empty
    assert empty["distinct_registry_types"] == 0, empty
    assert empty["by_type"] == [], empty
    assert empty["by_ecosystem"] == [], empty
    assert empty["latest_observed_at"] is None, empty

    assert summarize(events) == rep, "summarize must return the build_report shape"

    # real data layer: mcp_registry_events over SQLite
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    try:
        s.add(McpRegistryEvent(id=1, registry_name="npmjs", version="1.0.0",
                                registry_type="official", ecosystem="npm",
                                package="stripe-mcp", server_id="srv1"))
        s.add(McpRegistryEvent(id=2, registry_name="someuser", version="2.0.0",
                                registry_type="community", ecosystem="",
                                package="cool-mcp", server_id="srv2"))
        s.commit()
        loaded = load_event_rows(s)
        assert len(loaded) == 2, loaded
        db_rep = build_report(loaded)
        assert db_rep["total_events"] == 2, db_rep
        assert db_rep["distinct_registry_types"] == 2, db_rep
        assert db_rep["by_ecosystem"][0]["ecosystem"] in ("npm", "unknown"), db_rep
    finally:
        s.close()

    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(_self_test())
