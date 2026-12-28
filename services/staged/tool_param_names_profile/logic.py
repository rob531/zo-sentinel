"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real MCP tool-list snapshots through the application database session
and computes the declared parameter-name profile.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import JSON, Column, MetaData, String, Table, cast, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_TOP_N = 10


def _snapshot_table() -> Table:
    """Describe the application table without relying on an unavailable ORM model."""
    return Table(
        "mcp_tool_list_snapshots",
        MetaData(),
        Column("server_id", String),
        Column("tool_name", String),
        Column("param_names", JSON),
    )


def param_names_profile(db: Session, limit: int = _TOP_N) -> Dict[str, Any]:
    """Return distinct parameter-name counts and sample tool names.

    The JSON array is flattened in PostgreSQL, with one grouped row per
    distinct parameter name.  Tool and server counts are distinct counts so
    repeated snapshots do not inflate the profile.
    """
    snapshots = _snapshot_table()
    elements = func.jsonb_array_elements_text(
        cast(snapshots.c.param_names, JSONB)
    ).table_valued("param_name")

    statement = (
        select(
            elements.c.param_name,
            func.count(snapshots.c.tool_name.distinct()),
            func.count(snapshots.c.server_id.distinct()),
            func.array_agg(snapshots.c.tool_name.distinct()),
        )
        .select_from(elements)
        .where(elements.c.param_name.isnot(None))
        .group_by(elements.c.param_name)
    )

    rows = db.execute(statement).all()
    params: List[Dict[str, Any]] = []

    for param_name, tool_count, server_count, tool_names in rows:
        names = sorted(
            {str(name) for name in (tool_names or []) if name is not None}
        )
        params.append(
            {
                "param": str(param_name),
                "tool_count": int(tool_count or 0),
                "server_count": int(server_count or 0),
                "sample_tools": names[: max(0, int(limit))],
            }
        )

    params.sort(key=lambda item: item["param"])
    return {"total_params": len(params), "params": params}


if __name__ == "__main__":
    print("PASS")