"""Logic for the MCP tool annotation coverage API."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpToolListSnapshot


ANNOTATION_KEYS = (
    "readOnlyHint",
    "destructiveHint",
    "idempotentHint",
    "openWorldHint",
)


def _annotation_map(value: Any) -> Dict[str, Any]:
    """Return an annotation mapping, tolerating null, malformed, or empty values."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _pct(count: int, total: int) -> float:
    if not total:
        return 0.0
    return round((count / total) * 100.0, 2)


def annotation_coverage(
    days: int = 30,
    db: Session = Depends(get_session),
) -> dict:
    """Compute MCP annotation coverage over the requested observation window."""
    if not 1 <= days <= 365:
        raise ValueError("days must be between 1 and 365")

    generated_at = datetime.now(timezone.utc)
    window_start = generated_at - timedelta(days=days)

    rows = db.execute(
        select(
            McpToolListSnapshot.id,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.title,
            McpToolListSnapshot.description,
            McpToolListSnapshot.param_names,
            McpToolListSnapshot.annotations,
            McpToolListSnapshot.tool_sha256,
            McpToolListSnapshot.source,
            McpToolListSnapshot.observed_at,
            McpServerRegistry.name,
        )
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpToolListSnapshot.server_id,
        )
        .where(McpToolListSnapshot.observed_at >= window_start)
    ).all()

    total_snapshots = len(rows)
    annotation_counts = {key: 0 for key in ANNOTATION_KEYS}
    fully_annotated_snapshots = 0
    unannotated_snapshots = 0
    empty_description_count = 0

    source_counts: Dict[str, int] = defaultdict(int)
    source_annotated_counts: Dict[str, int] = defaultdict(int)
    server_snapshots: Dict[str, int] = defaultdict(int)
    server_annotated_counts: Dict[str, int] = defaultdict(int)
    server_names: Dict[str, str] = {}
    servers = set()

    for row in rows:
        (
            _snapshot_id,
            server_id,
            _read_date,
            _tool_name,
            _title,
            description,
            _param_names,
            raw_annotations,
            _tool_sha256,
            source,
            _observed_at,
            server_name,
        ) = row

        annotations = _annotation_map(raw_annotations)
        present = [key for key in ANNOTATION_KEYS if key in annotations]
        present_count = len(present)

        for key in present:
            annotation_counts[key] += 1

        if present_count == len(ANNOTATION_KEYS):
            fully_annotated_snapshots += 1
        if present_count == 0:
            unannotated_snapshots += 1
        if description is None or not str(description).strip():
            empty_description_count += 1

        source_key = source or "unknown"
        source_counts[source_key] += 1
        if present_count:
            source_annotated_counts[source_key] += 1

        if server_id is not None:
            servers.add(server_id)
            server_key = str(server_id)
            server_snapshots[server_key] += 1
            if present_count:
                server_annotated_counts[server_key] += 1
            if server_name is not None:
                server_names[server_key] = str(server_name)

    by_annotation = [
        {
            "annotation": key,
            "present_count": annotation_counts[key],
            "coverage_pct": _pct(annotation_counts[key], total_snapshots),
        }
        for key in ANNOTATION_KEYS
    ]

    by_source = [
        {
            "source": source,
            "count": source_counts[source],
            "annotated_pct": _pct(
                source_annotated_counts[source], source_counts[source]
            ),
        }
        for source in sorted(source_counts)
    ]

    top_servers = [
        {
            "server_id": server_id,
            "name": server_names.get(server_id),
            "snapshot_count": server_snapshots[server_id],
            "annotated_count": server_annotated_counts[server_id],
            "coverage_pct": _pct(
                server_annotated_counts[server_id], server_snapshots[server_id]
            ),
        }
        for server_id in server_snapshots
    ]
    top_servers.sort(
        key=lambda item: (
            item["coverage_pct"],
            item["server_id"],
        )
    )
    top_servers = top_servers[:10]

    return {
        "days": days,
        "window_start": window_start.isoformat(),
        "generated_at": generated_at.isoformat(),
        "total_snapshots": total_snapshots,
        "servers_covered": len(servers),
        "by_annotation": by_annotation,
        "fully_annotated_snapshots": fully_annotated_snapshots,
        "unannotated_snapshots": unannotated_snapshots,
        "empty_description_count": empty_description_count,
        "by_source": by_source,
        "top_servers_least_annotated": top_servers,
    }


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    local_db = SessionLocal()

    local_db.add_all(
        [
            McpToolListSnapshot(
                server_id="server-1",
                read_date=datetime.now(timezone.utc),
                tool_name="read_only",
                title="Read only",
                description="A tool",
                annotations={
                    "readOnlyHint": True,
                    "destructiveHint": False,
                    "idempotentHint": True,
                    "openWorldHint": False,
                },
                source="registry",
                observed_at=datetime.now(timezone.utc),
            ),
            McpToolListSnapshot(
                server_id="server-1",
                read_date=datetime.now(timezone.utc),
                tool_name="partial",
                title="Partial",
                description="A tool",
                annotations={"readOnlyHint": True},
                source="registry",
                observed_at=datetime.now(timezone.utc),
            ),
            McpToolListSnapshot(
                server_id="server-2",
                read_date=datetime.now(timezone.utc),
                tool_name="missing",
                title="Missing",
                description="A tool",
                annotations=None,
                source="scan",
                observed_at=datetime.now(timezone.utc),
            ),
            McpToolListSnapshot(
                server_id="server-2",
                read_date=datetime.now(timezone.utc),
                tool_name="empty",
                title="Empty",
                description=None,
                annotations={},
                source="scan",
                observed_at=datetime.now(timezone.utc),
            ),
        ]
    )
    local_db.commit()
    local_db.close()

    def override_get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/tools/annotation-coverage")
    def annotation_coverage_route(days: int = 30, db: Session = Depends(get_session)):
        return annotation_coverage(days=days, db=db)

    response = TestClient(test_app).get(
        "/api/tools/annotation-coverage", params={"days": 30}
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_snapshots"] == 4
    assert payload["fully_annotated_snapshots"] == 1
    assert payload["unannotated_snapshots"] == 2
    assert next(
        item for item in payload["by_annotation"]
        if item["annotation"] == "readOnlyHint"
    )["present_count"] == 2
    assert payload["empty_description_count"] == 1
    print("PASS")