"""logic.py -- the service's data/computation layer (one concern, one file).

Registry listing events are read from the real app data layer: the
`mcp_registry_events` table when it is present in the bound database, otherwise
the real `McpServerRegistry` rows (one event per registry listing). From those
events it computes per-ecosystem counts, per-registry-type counts, the top
packages by event volume, and the share of events with a missing ecosystem.

Pure functions over a Session so the router stays thin and the contract can
exercise this directly.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import MetaData, Table, inspect, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

_EVENT_TABLE_NAMES: Tuple[str, ...] = ("mcp_registry_events",)

_EVENT_FIELDS: Dict[str, Tuple[str, ...]] = {
    "server_id": ("server_id",),
    "registry_name": ("registry_name",),
    "registry_type": ("registry_type",),
    "ecosystem": ("ecosystem",),
    "package": ("package", "package_name"),
    "published_at": ("published_at",),
    "observed_at": ("observed_at", "last_observed_at", "updated_at"),
}

_UNKNOWN = "unknown"


def _reflect_event_table(db: Session) -> Optional[Table]:
    """Return the registry-events table if the bound database has one."""
    try:
        bind = db.get_bind()
    except Exception:
        return None
    if bind is None:
        return None
    try:
        inspector = inspect(bind)
        for name in _EVENT_TABLE_NAMES:
            if inspector.has_table(name):
                metadata = MetaData()
                return Table(name, metadata, autoload_with=bind)
    except Exception:
        return None
    return None


def _pick_column(columns: Any, names: Sequence[str]) -> Optional[str]:
    for name in names:
        if name in columns:
            return name
    return None


def _value(obj: Any, names: Sequence[str]) -> Any:
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
    return None


def _events_from_table(db: Session, table: Table) -> List[Dict[str, Any]]:
    columns = table.c
    picked = {
        field: _pick_column(columns, names) for field, names in _EVENT_FIELDS.items()
    }
    rows = db.execute(select(table)).mappings().all()
    events: List[Dict[str, Any]] = []
    for row in rows:
        event: Dict[str, Any] = {}
        for field, column in picked.items():
            event[field] = row[column] if column else None
        events.append(event)
    return events


def _events_from_registry(db: Session) -> List[Dict[str, Any]]:
    rows = db.execute(select(McpServerRegistry)).scalars().all()
    events: List[Dict[str, Any]] = []
    for row in rows:
        event: Dict[str, Any] = {}
        for field, names in _EVENT_FIELDS.items():
            event[field] = _value(row, names)
        events.append(event)
    return events


def _collect_events(db: Session) -> List[Dict[str, Any]]:
    table = _reflect_event_table(db)
    if table is not None:
        return _events_from_table(db, table)
    return _events_from_registry(db)


def _as_utc(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _apply_days(
    events: List[Dict[str, Any]], days: Optional[int]
) -> List[Dict[str, Any]]:
    if not days or days <= 0:
        return list(events)
    cutoff = datetime.now(timezone.utc) - timedelta(days=int(days))
    kept: List[Dict[str, Any]] = []
    for event in events:
        stamp = _as_utc(event.get("observed_at")) or _as_utc(event.get("published_at"))
        if stamp is None or stamp >= cutoff:
            kept.append(event)
    return kept


def _label(value: Any) -> str:
    if value is None:
        return _UNKNOWN
    text = str(value).strip()
    return text or _UNKNOWN


def _counts(events: List[Dict[str, Any]], field: str) -> List[Dict[str, Any]]:
    buckets: Dict[str, int] = {}
    for event in events:
        key = _label(event.get(field))
        buckets[key] = buckets.get(key, 0) + 1
    return [
        {field: key, "count": count}
        for key, count in sorted(buckets.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def registry_event_ecosystem_profile(
    db: Session, days: int = 30
) -> Dict[str, Any]:
    """Ecosystem profile of registry events over the trailing `days` window."""
    events = _apply_days(_collect_events(db), days)
    total = len(events)

    ecosystems = _counts(events, "ecosystem")
    registry_types = _counts(events, "registry_type")

    package_buckets: Dict[str, int] = {}
    for event in events:
        raw = event.get("package")
        if raw is None:
            continue
        name = str(raw).strip()
        if not name:
            continue
        package_buckets[name] = package_buckets.get(name, 0) + 1
    limit = max(int(days or 0), 10)
    ordered_packages = sorted(
        package_buckets.items(), key=lambda kv: (-kv[1], kv[0])
    )[:limit]
    top_packages = [{"package": name, "count": count} for name, count in ordered_packages]

    missing = sum(
        1
        for event in events
        if event.get("ecosystem") is None or not str(event.get("ecosystem")).strip()
    )
    missing_ratio = float(missing) / float(total) if total else 0.0

    return {
        "days": int(days or 0),
        "ecosystems": ecosystems,
        "registry_types": registry_types,
        "top_packages": top_packages,
        "missing_ecosystem_ratio": missing_ratio,
    }


# Aliases kept for callers that prefer the shorter name.
ecosystem_profile = registry_event_ecosystem_profile
compute_ecosystem_profile = registry_event_ecosystem_profile


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata = MetaData()
    events_table = Table(
        "mcp_registry_events",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("server_id", String),
        Column("registry_name", String),
        Column("registry_type", String),
        Column("ecosystem", String),
        Column("package", String),
        Column("published_at", DateTime),
        Column("observed_at", DateTime),
    )
    metadata.create_all(engine)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    seeds = [
        {
            "server_id": "srv-a",
            "registry_name": "pypi",
            "registry_type": "pypi",
            "ecosystem": "pypi",
            "package": "requests",
            "published_at": now,
            "observed_at": now,
        },
        {
            "server_id": "srv-b",
            "registry_name": "npm",
            "registry_type": "npm",
            "ecosystem": "npm",
            "package": "left-pad",
            "published_at": now,
            "observed_at": now,
        },
        {
            "server_id": "srv-c",
            "registry_name": "npm",
            "registry_type": "npm",
            "ecosystem": None,
            "package": "express",
            "published_at": now,
            "observed_at": now,
        },
        {
            "server_id": "srv-a",
            "registry_name": "pypi-mirror",
            "registry_type": "pypi",
            "ecosystem": "pypi",
            "package": "requests",
            "published_at": now,
            "observed_at": now,
        },
    ]
    with engine.begin() as conn:
        for seed in seeds:
            conn.execute(events_table.insert().values(**seed))

    session_factory = sessionmaker(bind=engine)

    def _override_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = _override_session

    @test_app.get("/api/registry/events/ecosystem-profile")
    def ecosystem_profile_endpoint(
        days: int = 30, db: Session = Depends(get_session)
    ):
        return registry_event_ecosystem_profile(db, days=days)

    client = TestClient(test_app)
    response = client.get("/api/registry/events/ecosystem-profile", params={"days": 30})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["days"] == 30
    assert len(body["ecosystems"]) >= 2, body
    packages = {row["package"]: row["count"] for row in body["top_packages"]}
    assert packages.get("requests") == 2, body
    assert body["missing_ecosystem_ratio"] > 0, body
    print("PASS")


if __name__ == "__main__":
    _self_test()