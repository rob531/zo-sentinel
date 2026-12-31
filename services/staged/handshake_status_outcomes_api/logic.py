"""Logic for the handshake status outcomes service."""
from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional, Sequence, Tuple

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


StatusGroup = Tuple[Optional[int], int, int]
SourceGroup = Tuple[Optional[str], int]


def _status_groups(rows: Sequence[StatusGroup]) -> List[Dict[str, int]]:
    return [
        {"status": int(status), "readings": int(readings), "servers": int(servers)}
        for status, readings, servers in rows
        if status is not None
    ]


def _source_groups(rows: Sequence[SourceGroup]) -> List[Dict[str, object]]:
    return [
        {"source": source or "unknown", "readings": int(readings)}
        for source, readings in rows
    ]


def get_handshake_status_outcomes(
    db: Session, registry_source: Optional[str] = None
) -> Dict[str, object]:
    """Return handshake outcome counts, optionally scoped to one registry source."""
    conditions = []
    if registry_source is not None:
        conditions.append(McpHandshakeReading.source == registry_source)

    total_readings = db.execute(
        select(func.count())
        .select_from(McpHandshakeReading)
        .where(*conditions)
    ).scalar_one()

    init_rows = db.execute(
        select(
            McpHandshakeReading.init_status,
            func.count(),
            func.count(func.distinct(McpHandshakeReading.server_id)),
        )
        .where(*conditions)
        .group_by(McpHandshakeReading.init_status)
        .order_by(McpHandshakeReading.init_status)
    ).all()

    tools_rows = db.execute(
        select(
            McpHandshakeReading.tools_status,
            func.count(),
            func.count(func.distinct(McpHandshakeReading.server_id)),
        )
        .where(*conditions)
        .group_by(McpHandshakeReading.tools_status)
        .order_by(McpHandshakeReading.tools_status)
    ).all()

    source_rows = db.execute(
        select(McpHandshakeReading.source, func.count())
        .where(*conditions)
        .group_by(McpHandshakeReading.source)
        .order_by(McpHandshakeReading.source)
    ).all()

    return {
        "total_readings": int(total_readings),
        "by_init_status": _status_groups(init_rows),
        "by_tools_status": _status_groups(tools_rows),
        "sources": _source_groups(source_rows),
    }


def get_status_outcomes(
    db: Session, registry_source: Optional[str] = None
) -> Dict[str, object]:
    """Compatibility alias for the status outcome computation."""
    return get_handshake_status_outcomes(db, registry_source)


def _self_test() -> None:
    engine = create_engine("sqlite://")
    McpHandshakeReading.__table__.create(engine)

    with Session(engine) as db:
        readings = [
            McpHandshakeReading(
                id=1,
                read_date=date.today(),
                server_id="server-a",
                init_status=200,
                tools_status=200,
                source="registry",
            ),
            McpHandshakeReading(
                id=2,
                read_date=date.today(),
                server_id="server-b",
                init_status=200,
                tools_status=200,
                source="registry",
            ),
            McpHandshakeReading(
                id=3,
                read_date=date.today(),
                server_id="server-c",
                init_status=500,
                tools_status=500,
                source="registry",
            ),
            McpHandshakeReading(
                id=4,
                read_date=date.today(),
                server_id="server-d",
                init_status=500,
                tools_status=200,
                source=None,
            ),
            McpHandshakeReading(
                id=5,
                read_date=date.today(),
                server_id="server-e",
                init_status=500,
                tools_status=200,
                source="foreign",
            ),
            McpHandshakeReading(
                id=6,
                read_date=date.today(),
                server_id="server-f",
                init_status=500,
                tools_status=200,
                source="foreign",
            ),
        ]
        db.add_all(readings)
        db.commit()

        result = get_handshake_status_outcomes(db)
        assert result["total_readings"] == 6
        assert any(
            row["status"] == 200 and row["servers"] == 2
            for row in result["by_init_status"]
        )
        assert any(row["status"] == 500 for row in result["by_tools_status"])

    print("PASS")


if __name__ == "__main__":
    _self_test()