"""logic.py -- annotation coverage computation for the MCP tool catalogue."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


router = APIRouter()


def _is_annotated(annotations: Any) -> bool:
    """Return whether an annotations value contains a usable blob."""
    if annotations is None:
        return False

    if isinstance(annotations, Mapping):
        return bool(annotations)

    if isinstance(annotations, str):
        try:
            decoded = json.loads(annotations)
        except (TypeError, ValueError):
            return True
        if isinstance(decoded, Mapping):
            return bool(decoded)
        return decoded is not None

    return True


def annotation_coverage(db: Session, days: int) -> Dict[str, Any]:
    """Compute annotation coverage for snapshots observed within ``days``."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(
        select(McpToolListSnapshot).where(
            McpToolListSnapshot.read_date >= cutoff
        )
    ).scalars().all()

    servers: Dict[str, Dict[str, int]] = {}
    annotated = 0

    for row in rows:
        server_id = row.server_id
        server = servers.setdefault(
            server_id,
            {"total": 0, "annotated": 0},
        )
        server["total"] += 1

        if _is_annotated(row.annotations):
            annotated += 1
            server["annotated"] += 1

    total = len(rows)
    unannotated = total - annotated
    by_server: List[Dict[str, Any]] = []
    for server_id in sorted(servers):
        server = servers[server_id]
        server_total = server["total"]
        server_annotated = server["annotated"]
        by_server.append(
            {
                "server_id": server_id,
                "total": server_total,
                "annotated": server_annotated,
                "coverage_pct": (
                    round((server_annotated / server_total) * 100, 2)
                    if server_total
                    else 0.0
                ),
            }
        )

    return {
        "days": days,
        "total_tools": total,
        "annotated": annotated,
        "unannotated": unannotated,
        "coverage_pct": round((annotated / total) * 100, 2) if total else 0.0,
        "by_server": by_server,
    }


@router.get("/api/tools/annotation-coverage")
def get_annotation_coverage(
    days: int = Query(default=30, ge=0, le=3650),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Return annotation coverage for recently observed tool snapshots."""
    return annotation_coverage(db, days)


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")
    McpToolListSnapshot.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)
    session = TestingSession()

    now = datetime.now(timezone.utc)
    session.add_all(
        [
            McpToolListSnapshot(
                server_id="seeded-server",
                read_date=now,
                tool_name="tool_one",
                annotations={"readOnlyHint": True},
            ),
            McpToolListSnapshot(
                server_id="seeded-server",
                read_date=now,
                tool_name="tool_two",
                annotations={"destructiveHint": False},
            ),
            McpToolListSnapshot(
                server_id="seeded-server",
                read_date=now,
                tool_name="tool_three",
                annotations={},
            ),
            McpToolListSnapshot(
                server_id="seeded-server",
                read_date=now,
                tool_name="tool_four",
                annotations=None,
            ),
        ]
    )
    session.commit()

    result = annotation_coverage(session, 30)
    assert result["total_tools"] == 4
    assert result["annotated"] == 2
    assert result["unannotated"] == 2
    assert any(
        server["server_id"] == "seeded-server"
        for server in result["by_server"]
    )
    session.close()
    engine.dispose()
    print("PASS")