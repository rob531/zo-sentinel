"""Logic for the tool snapshot annotations mix service."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Mapping

from fastapi import Depends, FastAPI
from sqlalchemy import cast, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _as_mapping(value: Any) -> Mapping[str, Any] | None:
    if isinstance(value, Mapping):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return None
        return decoded if isinstance(decoded, Mapping) else None
    return None


def _snapshot_filters(days: int, source: str | None):
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(0, days))
    filters = [McpToolListSnapshot.observed_at >= cutoff]
    if source is not None:
        filters.append(McpToolListSnapshot.source == source)
    return filters


def _postgres_key_counts(
    db: Session, days: int, source: str | None, limit: int
) -> tuple[Dict[str, int], int]:
    """Extract annotation keys with Postgres' lateral jsonb_object_keys."""
    snapshot_rows = (
        select(
            McpToolListSnapshot.annotations.label("annotations"),
            McpToolListSnapshot.source.label("source"),
        )
        .where(*_snapshot_filters(days, source))
        .limit(limit)
        .cte("snapshot_rows")
    )
    keys = func.jsonb_object_keys(
        cast(snapshot_rows.c.annotations, JSONB)
    ).table_valued("key")
    rows = db.execute(
        select(keys.c.key, func.count())
        .select_from(snapshot_rows, keys.lateral())
        .where(snapshot_rows.c.annotations.is_not(None))
        .group_by(keys.c.key)
    ).all()

    key_counts: Dict[str, int] = {}
    for key, count in rows:
        key_counts[str(key)] = int(count)

    empty = int(
        db.execute(
            select(func.count())
            .select_from(snapshot_rows)
            .where(
                or_(
                    snapshot_rows.c.annotations.is_(None),
                    func.jsonb_object_length(
                        cast(snapshot_rows.c.annotations, JSONB)
                    ) == 0,
                )
            )
        ).scalar_one()
    )
    total = int(
        db.execute(select(func.count()).select_from(snapshot_rows)).scalar_one()
    )
    return key_counts, empty


def annotations_mix(
    db: Session,
    days: int = 30,
    source: str | None = None,
    limit: int = 20,
) -> Dict[str, Any]:
    """Compute annotation-key and empty-annotation counts for snapshots."""
    days = max(0, int(days))
    limit = max(1, min(int(limit), 10000))

    dialect = db.get_bind().dialect.name
    annotations_type = getattr(McpToolListSnapshot.annotations, "type", None)
    use_postgres = dialect == "postgresql" and not isinstance(
        annotations_type, type(None)
    ) and annotations_type.__class__.__name__ not in {"TEXT", "String"}

    if use_postgres:
        key_counts, empty_annotations = _postgres_key_counts(
            db, days, source, limit
        )
        total_snapshots = sum(
            count for count in key_counts.values()
        ) + empty_annotations
    else:
        rows = db.execute(
            select(
                McpToolListSnapshot.annotations,
                McpToolListSnapshot.source,
            ).where(*_snapshot_filters(days, source))
            .limit(limit)
        ).all()
        key_counts: Dict[str, int] = {}
        empty_annotations = 0
        for annotations, _ in rows:
            mapping = _as_mapping(annotations)
            if not mapping:
                empty_annotations += 1
                continue
            for key in mapping:
                key_counts[key] = key_counts.get(key, 0) + 1
        total_snapshots = len(rows)

    keys = []
    for key, count in sorted(key_counts.items()):
        keys.append(
            {
                "key": key,
                "count": count,
                "pct": round(count / total_snapshots, 6) if total_snapshots else 0.0,
            }
        )

    return {
        "days": days,
        "source": source,
        "total_snapshots": total_snapshots,
        "keys": keys,
        "empty_annotations": empty_annotations,
    }


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            McpToolListSnapshot(
                server_id="server-1",
                tool_name="tool-1",
                annotations={"readOnlyHint": True},
                observed_at=now,
                read_date=now,
                source="test",
            ),
            McpToolListSnapshot(
                server_id="server-1",
                tool_name="tool-2",
                annotations={"readOnlyHint": True},
                observed_at=now,
                read_date=now,
                source="test",
            ),
            McpToolListSnapshot(
                server_id="server-2",
                tool_name="tool-1",
                annotations={"destructiveHint": True},
                observed_at=now,
                read_date=now,
                source="test",
            ),
            McpToolListSnapshot(
                server_id="server-3",
                tool_name="tool-1",
                annotations=None,
                observed_at=now,
                read_date=now,
                source="test",
            ),
        ]
    )
    session.commit()

    test_app = FastAPI()

    @test_app.get("/api/tool-snapshot/annotations-mix")
    def endpoint(
        days: int = 30,
        source: str | None = None,
        limit: int = 20,
        db: Session = Depends(get_session),
    ):
        return annotations_mix(db, days=days, source=source, limit=limit)

    test_app.dependency_overrides[get_session] = lambda: session
    response = TestClient(test_app).get(
        "/api/tool-snapshot/annotations-mix", params={"days": 30}
    )
    if response.status_code != 200:
        raise RuntimeError(response.text)
    payload = response.json()
    counts = {item["key"]: item["count"] for item in payload["keys"]}
    if counts.get("readOnlyHint") != 2 or payload["empty_annotations"] != 1:
        raise RuntimeError(payload)
    if "error" in payload:
        raise RuntimeError(payload)
    session.close()
    print("PASS")


if __name__ == "__main__":
    _self_test()