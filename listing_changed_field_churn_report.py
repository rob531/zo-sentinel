"""listing_changed_field_churn_report.py -- listing-field churn report (rug-pull signal).

Summarises which registry listing fields churn most across MCP servers by reading
the append-only `mcp_listing_history` table through the REAL app data layer
(app.db / app.models). A server whose description or url changes repeatedly is a
listing-instability (possible rug-pull) indicator.

Read-only: SELECTs against mcp_listing_history only; never writes an mcp_* table.

Interfaces:
    compute_field_churn(rows: list[dict]) -> dict   # pure helper
    build_report(db_session_or_query_fn) -> dict      # reads the real table
    main() -> int                                     # CLI entry point
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

app = FastAPI(title="listing_changed_field_churn_report")

TOP_SERVER_LIMIT = 20


def _parse_observed_at(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def _changed_field_names(row: Any) -> List[str]:
    raw = row.get("changed_fields") if isinstance(row, dict) else getattr(row, "changed_fields", None)
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        items = list(raw)
    else:
        items = str(raw).split(",")
    names: List[str] = []
    for item in items:
        if item is None:
            continue
        name = str(item).strip()
        if name and name not in names:
            names.append(name)
    return names


def _server_id(row: Any) -> Optional[str]:
    raw = row.get("server_id") if isinstance(row, dict) else getattr(row, "server_id", None)
    if raw is None:
        return None
    return str(raw)


def compute_field_churn(rows: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Pure churn computation over listing-history rows.

    Each row is a mapping with at least `server_id` and `changed_fields`
    (a comma separated string or a list). `observed_at` (datetime or ISO string)
    is optional and only used for the churn window.
    """
    materialised = list(rows or [])
    field_counts: Dict[str, int] = {}
    field_servers: Dict[str, set] = {}
    server_counts: Dict[str, int] = {}
    server_fields: Dict[str, set] = {}
    servers: set = set()
    stamps: List[datetime] = []

    for row in materialised:
        sid = _server_id(row)
        if sid is not None:
            servers.add(sid)
        observed = _parse_observed_at(
            row.get("observed_at") if isinstance(row, dict) else getattr(row, "observed_at", None)
        )
        if observed is not None:
            stamps.append(observed)
        for name in _changed_field_names(row):
            field_counts[name] = field_counts.get(name, 0) + 1
            if sid is not None:
                field_servers.setdefault(name, set()).add(sid)
            if sid is not None:
                server_counts[sid] = server_counts.get(sid, 0) + 1
                server_fields.setdefault(sid, set()).add(name)

    churn_by_field = [
        {
            "field": name,
            "change_count": count,
            "server_count": len(field_servers.get(name, ())),
        }
        for name, count in sorted(field_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    top_churn_servers = [
        {
            "server_id": sid,
            "change_count": count,
            "distinct_fields": len(server_fields.get(sid, ())),
        }
        for sid, count in sorted(server_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ][:TOP_SERVER_LIMIT]

    if stamps:
        span_days = (max(stamps) - min(stamps)).total_seconds() / 86400.0
        churn_window_days = int(math.ceil(span_days))
    else:
        churn_window_days = 0

    return {
        "total_listings": len(materialised),
        "servers": len(servers),
        "churn_by_field": churn_by_field,
        "top_churn_servers": top_churn_servers,
        "churn_window_days": churn_window_days,
    }


def _rows_from_session(session: Session) -> List[Dict[str, Any]]:
    records = session.query(McpListingHistory).all()
    return [
        {
            "server_id": record.server_id,
            "listing_sha256": record.listing_sha256,
            "name": record.name,
            "registry_source": record.registry_source,
            "url": record.url,
            "description": record.description,
            "changed_fields": record.changed_fields,
            "lane": record.lane,
            "observed_at": record.observed_at,
        }
        for record in records
    ]


def build_report(db_session_or_query_fn: Any = None) -> Dict[str, Any]:
    """Build the churn report.

    `db_session_or_query_fn` may be a SQLAlchemy Session (rows are read from the
    real mcp_listing_history table) or a zero-argument callable returning such a
    session. When omitted the app session dependency is used.
    """
    if db_session_or_query_fn is None:
        context = get_session()
        session = next(context)
        try:
            return compute_field_churn(_rows_from_session(session))
        finally:
            close = getattr(context, "close", None)
            if close is not None:
                close()

    source = db_session_or_query_fn
    if callable(source) and not hasattr(source, "query"):
        source = source()
    return compute_field_churn(_rows_from_session(source))


@app.get("/reports/listing-changed-field-churn")
def listing_changed_field_churn_report(session: Session = Depends(get_session)) -> Dict[str, Any]:
    return build_report(session)


def main() -> int:
    report = build_report()
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from fastapi.testclient import TestClient

    NOW = datetime(2026, 1, 15, tzinfo=timezone.utc)

    # --- pure helper: three known-good synthetic row sets ---
    set_a = [
        {"server_id": "srv-a", "changed_fields": "description",
         "observed_at": NOW},
        {"server_id": "srv-a", "changed_fields": "url,description",
         "observed_at": NOW},
        {"server_id": "srv-b", "changed_fields": "description",
         "observed_at": NOW},
    ]
    report_a = compute_field_churn(set_a)
    assert report_a["total_listings"] == 3
    assert report_a["servers"] == 2
    assert report_a["churn_by_field"][0] == {
        "field": "description", "change_count": 3, "server_count": 2}
    assert report_a["churn_by_field"][1] == {
        "field": "url", "change_count": 1, "server_count": 1}
    assert report_a["top_churn_servers"][0] == {
        "server_id": "srv-a", "change_count": 3, "distinct_fields": 2}
    assert report_a["top_churn_servers"][1] == {
        "server_id": "srv-b", "change_count": 1, "distinct_fields": 1}

    set_b = [
        {"server_id": "srv-c", "changed_fields": "name",
         "observed_at": NOW},
    ]
    report_b = compute_field_churn(set_b)
    assert report_b["total_listings"] == 1
    assert report_b["servers"] == 1
    assert report_b["churn_by_field"] == [
        {"field": "name", "change_count": 1, "server_count": 1}]
    assert report_b["top_churn_servers"] == [
        {"server_id": "srv-c", "change_count": 1, "distinct_fields": 1}]
    assert report_b["churn_window_days"] == 0

    set_c = [
        {"server_id": "srv-d", "changed_fields": "url,description",
         "observed_at": NOW},
        {"server_id": "srv-e", "changed_fields": "name",
         "observed_at": NOW.replace(day=10)},
    ]
    report_c = compute_field_churn(set_c)
    assert report_c["total_listings"] == 2
    assert report_c["servers"] == 2
    assert report_c["churn_window_days"] == 5
    counts = [f["change_count"] for f in report_c["churn_by_field"]]
    assert counts == sorted(counts, reverse=True)
    json.dumps(report_c)

    # --- real data layer: read the app table through the session dependency ---
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    McpListingHistory.__table__.create(engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = TestSession()
    db.add_all([
        McpListingHistory(id=1, server_id="srv-1", listing_sha256="sha-1",
                          name="One", registry_source="github",
                          url="https://example.test/1", description="first",
                          changed_fields="description", lane="lane-a",
                          observed_at=NOW),
        McpListingHistory(id=2, server_id="srv-1", listing_sha256="sha-2",
                          name="One v2", registry_source="github",
                          url="https://example.test/1b", description="second",
                          changed_fields="url,description", lane="lane-a",
                          observed_at=NOW),
        McpListingHistory(id=3, server_id="srv-2", listing_sha256="sha-3",
                          name="Two", registry_source="npm",
                          url="https://example.test/2", description="other",
                          changed_fields="name", lane="lane-b",
                          observed_at=NOW),
    ])
    db.commit()

    test_app = FastAPI()
    test_app.include_router(app.router)
    test_app.dependency_overrides[get_session] = lambda: db
    client = TestClient(test_app)
    response = client.get("/reports/listing-changed-field-churn")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total_listings"] == 3
    assert payload["servers"] == 2
    assert payload["churn_by_field"][0]["field"] == "description"
    assert payload["churn_by_field"][0]["change_count"] == 2
    assert payload["churn_by_field"][0]["server_count"] == 1
    assert payload["top_churn_servers"][0]["server_id"] == "srv-1"
    assert payload["top_churn_servers"][0]["change_count"] == 3
    assert payload["top_churn_servers"][0]["distinct_fields"] == 2
    json.dumps(payload)

    direct = build_report(db)
    assert direct["total_listings"] == 3
    assert build_report(lambda: db)["servers"] == 2

    print("PASS")
