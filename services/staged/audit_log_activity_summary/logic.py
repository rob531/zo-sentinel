"""Read-only audit activity summaries over the real application database."""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, Literal, Set, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import MetaData, Table, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

router = APIRouter(prefix="/api")


def _utc_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, time.min)
    elif isinstance(value, (int, float)):
        parsed = datetime.fromtimestamp(value, tz=timezone.utc)
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _bucket_start(value: datetime, bucket: str) -> datetime:
    value = value.astimezone(timezone.utc)
    if bucket == "week":
        return datetime.combine(
            value.date() - timedelta(days=value.weekday()),
            time.min,
            tzinfo=timezone.utc,
        )
    return datetime.combine(value.date(), time.min, tzinfo=timezone.utc)


def activity_summary(
    db: Session,
    days: int = 30,
    bucket: Literal["day", "week"] = "day",
) -> Dict[str, Any]:
    """Summarize recent audit rows grouped by UTC time bucket and target."""
    days = max(1, min(365, int(days)))
    if bucket not in ("day", "week"):
        raise ValueError("bucket must be 'day' or 'week'")

    metadata = MetaData()
    audit_log = Table("audit_log", metadata, autoload_with=db.get_bind())
    rows = db.execute(
        select(audit_log.c.timestamp, audit_log.c.target_server_id)
    ).all()

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    bucket_counts: Dict[datetime, int] = {}
    bucket_targets: Dict[datetime, Set[str]] = {}
    target_counts: Dict[str, int] = {}
    target_last_event: Dict[str, datetime] = {}
    event_count = 0

    for timestamp, target_server_id in rows:
        event_at = _utc_datetime(timestamp)
        if event_at < cutoff or event_at > now:
            continue

        target = (
            "unknown"
            if target_server_id is None
            else str(target_server_id)
        )
        start = _bucket_start(event_at, bucket)

        event_count += 1
        bucket_counts[start] = bucket_counts.get(start, 0) + 1
        bucket_targets.setdefault(start, set()).add(target)
        target_counts[target] = target_counts.get(target, 0) + 1
        previous = target_last_event.get(target)
        if previous is None or event_at > previous:
            target_last_event[target] = event_at

    buckets = [
        {
            "bucket_start": _iso_utc(start),
            "event_count": bucket_counts[start],
            "distinct_targets": len(bucket_targets[start]),
        }
        for start in sorted(bucket_counts)
    ]
    top_targets = [
        {
            "target_server_id": target,
            "event_count": target_counts[target],
            "last_event_at": _iso_utc(target_last_event[target]),
        }
        for target in sorted(
            target_counts,
            key=lambda item: (-target_counts[item], target_last_event[item], item),
        )
    ]

    return {
        "days": days,
        "bucket": bucket,
        "totals": {
            "events": event_count,
            "distinct_targets": len(target_counts),
        },
        "buckets": buckets,
        "top_targets": top_targets,
    }


@router.get("/audit/activity-summary")
def audit_activity_summary(
    days: int = Query(default=30),
    bucket: Literal["day", "week"] = Query(default="day"),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return activity_summary(db, days=days, bucket=bucket)


if __name__ == "__main__":
    import asyncio

    from fastapi import FastAPI
    from sqlalchemy import Column, DateTime, String, create_engine, insert
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata = MetaData()
    audit_log = Table(
        "audit_log",
        metadata,
        Column("timestamp", DateTime(timezone=True), nullable=False),
        Column("target_server_id", String(), nullable=True),
    )
    metadata.create_all(engine)

    now = datetime.now(timezone.utc)
    with engine.begin() as connection:
        connection.execute(
            insert(audit_log),
            [
                {
                    "timestamp": now - timedelta(days=1, hours=1),
                    "target_server_id": "server-a",
                },
                {
                    "timestamp": now - timedelta(days=1, hours=2),
                    "target_server_id": "server-a",
                },
                {
                    "timestamp": now - timedelta(days=2, hours=1),
                    "target_server_id": "server-b",
                },
                {
                    "timestamp": now - timedelta(days=2, hours=2),
                    "target_server_id": "server-b",
                },
                {
                    "timestamp": now - timedelta(hours=3),
                    "target_server_id": None,
                },
            ],
        )

    SessionLocal = sessionmaker(bind=engine)
    test_db = SessionLocal()
    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: test_db

    async def request(path: str) -> Tuple[int, Dict[str, Any]]:
        messages = []

        async def receive() -> Dict[str, Any]:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: Dict[str, Any]) -> None:
            messages.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": [(b"host", b"testserver")],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        await that_app(scope, receive, send)
        status = next(
            message["status"]
            for message in messages
            if message["type"] == "http.response.start"
        )
        body = b"".join(
            message.get("body", b"")
            for message in messages
            if message["type"] == "http.response.body"
        )
        return status, json.loads(body)

    status, payload = asyncio.run(request("/api/audit/activity-summary"))
    assert status == 200
    assert payload["totals"]["events"] == 5
    assert payload["totals"]["distinct_targets"] == 3
    assert any(item["event_count"] >= 1 for item in payload["buckets"])
    assert any(
        item["target_server_id"] == "unknown"
        for item in payload["top_targets"]
    )
    test_db.close()
    print("PASS")