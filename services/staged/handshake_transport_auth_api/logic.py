"""logic.py -- data/computation for the handshake_transport_auth_api service.

Provides a single pure function that operates over a SQLAlchemy Session.
The router layer can import and call this function, keeping the endpoint thin.
"""

from __future__ import annotations

import datetime
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading


def handshake_auth_posture(db: Session) -> Dict:
    """Summarise MCP handshake security posture.

    Returns a dictionary with:
        - total_readings: total rows in mcp_handshake_readings
        - init_failures: count where init_status != 200
        - tools_failures: count where tools_status != 200
        - www_auth_present: rows with a non‑empty www_auth value
        - www_auth_absent: rows where www_auth is NULL or empty
        - protocol_versions: list of {"protocol_version": str, "count": int}
        - tool_count: {"min": int, "max": int, "avg": float}
        - generated_at: ISO‑8601 timestamp of generation
    """
    # total rows
    total = db.execute(select(func.count()).select_from(McpHandshakeReading)).scalar_one()

    # init_status failures
    init_fail = db.execute(
        select(func.count())
        .where(McpHandshakeReading.init_status != 200)
    ).scalar_one()

    # tools_status failures
    tools_fail = db.execute(
        select(func.count())
        .where(McpHandshakeReading.tools_status != 200)
    ).scalar_one()

    # www_auth present (non‑NULL and non‑empty)
    www_present = db.execute(
        select(func.count())
        .where(
            McpHandshakeReading.www_auth.is_not(None),
            McpHandshakeReading.www_auth != "",
        )
    ).scalar_one()

    www_absent = total - www_present

    # protocol_version distribution (ignore NULL)
    proto_rows = db.execute(
        select(McpHandshakeReading.protocol_version, func.count())
        .where(McpHandshakeReading.protocol_version.is_not(None))
        .group_by(McpHandshakeReading.protocol_version)
    ).all()
    protocol_versions: List[Dict[str, int]] = [
        {"protocol_version": pv or "unknown", "count": int(cnt)} for pv, cnt in proto_rows
    ]

    # tool_count statistics
    stats_row = db.execute(
        select(
            func.min(McpHandshakeReading.tool_count),
            func.max(McpHandshakeReading.tool_count),
            func.avg(McpHandshakeReading.tool_count),
        )
    ).first()
    min_tc, max_tc, avg_tc = stats_row
    tool_count = {
        "min": int(min_tc) if min_tc is not None else None,
        "max": int(max_tc) if max_tc is not None else None,
        "avg": float(round(avg_tc, 2)) if avg_tc is not None else None,
    }

    return {
        "total_readings": int(total),
        "init_failures": int(init_fail),
        "tools_failures": int(tools_fail),
        "www_auth_present": int(www_present),
        "www_auth_absent": int(www_absent),
        "protocol_versions": protocol_versions,
        "tool_count": tool_count,
        "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
    }


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Import the Base metadata to create tables in the in‑memory DB
    from app.db import Base  # type: ignore

    # In‑memory SQLite engine
    engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    Base.metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine, future=True)

    # Seed three handshake rows as described in the contract
    with SessionLocal() as db:
        h1 = McpHandshakeReading(
            id=1,
            read_date=datetime.datetime.utcnow(),
            server_id=1,
            init_status=500,
            tools_status=200,
            protocol_version=None,
            www_auth=None,
            tool_count=5,
        )
        h2 = McpHandshakeReading(
            id=2,
            read_date=datetime.datetime.utcnow(),
            server_id=2,
            init_status=200,
            tools_status=200,
            protocol_version=None,
            www_auth="Basic abcdef",
            tool_count=3,
        )
        h3 = McpHandshakeReading(
            id=3,
            read_date=datetime.datetime.utcnow(),
            server_id=3,
            init_status=200,
            tools_status=200,
            protocol_version="2025-03-26",
            www_auth=None,
            tool_count=7,
        )
        db.add_all([h1, h2, h3])
        db.commit()

        result = handshake_auth_posture(db)

        assert result["total_readings"] == 3
        assert result["init_failures"] == 1
        assert result["www_auth_present"] == 1
        assert len(result["protocol_versions"]) == 1
        print("PASS")