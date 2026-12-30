"""logic.py – data/computation layer for the statement_tie_out_api service.

The public entry point is ``get_statement_tie_out`` which receives a SQLAlchemy
Session (produced by ``app.db.get_session``) and the ``server_id`` extracted
from the request path.  It returns a plain ``dict`` that can be JSON‑encoded
by FastAPI.

The implementation follows the exemplar pattern: real ORM models are used,
queries are performed in the database (no full‑table loads), and result lists
are capped at 200 items with a ``truncated`` flag when necessary.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.models import (
    McpHandshakeReading,
    McpRegistryEvent,
    McpToolListSnapshot,
)

# ---------------------------------------------------------------------------


def _limit_and_flag(items: List[Dict[str, Any]], limit: int = 200) -> Dict[str, Any]:
    """Return a dict with possibly truncated list and a flag."""
    if len(items) > limit:
        return {"items": items[:limit], "truncated": True}
    return {"items": items, "truncated": False}


def get_statement_tie_out(db: Session, server_id: str) -> Dict[str, Any]:
    """
    Assemble a statement‑tie‑out report for ``server_id``.

    The report contains three sections:

    * **tools** – snapshot rows from ``mcp_tool_list_snapshots``.
    * **handshake** – the most recent row from ``mcp_handshake_readings``.
    * **registry** – registry events from ``mcp_registry_events``.

    Each list is limited to 200 entries; when the limit is hit a ``truncated``
    flag is added.  If no data is found for the server the top‑level ``status``
    is ``"UNKNOWN"``, otherwise it is ``"CHANGED"`` (the service never emits
    ``"UNCHANGED"``).

    Parameters
    ----------
    db:
        An active SQLAlchemy Session.
    server_id:
        Identifier of the server whose statements are requested.

    Returns
    -------
    dict
        A JSON‑serialisable mapping describing the server's statements.
    """
    if not isinstance(server_id, str) or not server_id:
        raise ValueError("server_id must be a non‑empty string")

    # -----------------------------------------------------------------------
    # 1. Tool list snapshots
    # -----------------------------------------------------------------------
    tool_stmt = (
        select(
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.description,
            McpToolListSnapshot.param_names,
            McpToolListSnapshot.annotations,
            McpToolListSnapshot.tool_sha256,
            McpToolListSnapshot.source,
            McpToolListSnapshot.read_date,
        )
        .where(McpToolListSnapshot.server_id == server_id)
        .order_by(desc(McpToolListSnapshot.read_date))
    )
    tool_rows = db.execute(tool_stmt).all()
    tools: List[Dict[str, Any]] = []
    for (
        tool_name,
        description,
        param_names,
        annotations,
        tool_sha256,
        source,
        read_date,
    ) in tool_rows:
        tools.append(
            {
                "tool_name": tool_name,
                "description": description,
                "param_names": param_names,
                "annotations": annotations,
                "tool_sha256": tool_sha256,
                "source": source,
                "read_date": read_date,
            }
        )
    tools_section = _limit_and_flag(tools)

    # -----------------------------------------------------------------------
    # 2. Latest handshake reading
    # -----------------------------------------------------------------------
    handshake_stmt = (
        select(
            McpHandshakeReading.read_date,
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
            McpHandshakeReading.tool_count,
            McpHandshakeReading.tools_sha256,
            McpHandshakeReading.instructions,
            McpHandshakeReading.protocol_version,
            McpHandshakeReading.source,
        )
        .where(McpHandshakeReading.server_id == server_id)
        .order_by(desc(McpHandshakeReading.read_date))
        .limit(1)
    )
    handshake_row = db.execute(handshake_stmt).first()
    handshake: Optional[Dict[str, Any]] = None
    if handshake_row:
        (
            read_date,
            init_status,
            tools_status,
            tool_count,
            tools_sha256,
            instructions,
            protocol_version,
            source,
        ) = handshake_row
        handshake = {
            "read_date": read_date,
            "init_status": init_status,
            "tools_status": tools_status,
            "tool_count": tool_count,
            "tools_sha256": tools_sha256,
            "instructions": instructions,
            "protocol_version": protocol_version,
            "source": source,
        }

    # -----------------------------------------------------------------------
    # 3. Registry events
    # -----------------------------------------------------------------------
    registry_stmt = (
        select(
            McpRegistryEvent.registry_name,
            McpRegistryEvent.version,
            McpRegistryEvent.published_at,
            McpRegistryEvent.remote_host,
            McpRegistryEvent.remote_path,
            McpRegistryEvent.registry_type,
            McpRegistryEvent.ecosystem,
            McpRegistryEvent.package,
            McpRegistryEvent.source,
        )
        .where(McpRegistryEvent.server_id == server_id)
        .order_by(desc(McpRegistryEvent.version))
    )
    registry_rows = db.execute(registry_stmt).all()
    registry: List[Dict[str, Any]] = []
    for (
        registry_name,
        version,
        published_at,
        remote_host,
        remote_path,
        registry_type,
        ecosystem,
        package,
        source,
    ) in registry_rows:
        registry.append(
            {
                "registry_name": registry_name,
                "version": version,
                "published_at": published_at,
                "remote_host": remote_host,
                "remote_path": remote_path,
                "registry_type": registry_type,
                "ecosystem": ecosystem,
                "package": package,
                "source": source,
            }
        )
    registry_section = _limit_and_flag(registry)

    # -----------------------------------------------------------------------
    # 4. Overall status
    # -----------------------------------------------------------------------
    has_any_data = bool(tools) or handshake is not None or bool(registry)
    status = "CHANGED" if has_any_data else "UNKNOWN"

    # -----------------------------------------------------------------------
    # Assemble final payload
    # -----------------------------------------------------------------------
    result: Dict[str, Any] = {
        "status": status,
        "tools": tools_section["items"],
        "tools_truncated": tools_section["truncated"],
        "handshake": handshake,
        "registry": registry_section["items"],
        "registry_truncated": registry_section["truncated"],
    }
    return result


# ---------------------------------------------------------------------------
# Self‑test (executed when running the module directly)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    # Minimal in‑memory test using the real models.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Import the declarative base to create tables.
    from app.db import Base  # type: ignore

    engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)

    with SessionLocal() as sess:
        # Seed a detailed tool snapshot.
        sess.add(
            McpToolListSnapshot(
                id=1,
                server_id="srv1",
                read_date="2026-12-17",
                tool_name="toolA",
                description="A detailed description",
                param_names=["p1", "p2"],
                annotations={"hint": "example"},
                tool_sha256="deadbeef",
                source="mcpsec_test",
                title=None,
                observed_at=func.now(),
            )
        )
        # Seed a names‑only snapshot (description NULL).
        sess.add(
            McpToolListSnapshot(
                id=2,
                server_id="srv1",
                read_date="2026-12-23",
                tool_name="toolB",
                description=None,
                param_names=None,
                annotations=None,
                tool_sha256="cafebabe",
                source="a2ui_test",
                title=None,
                observed_at=func.now(),
            )
        )
        # Seed a handshake reading.
        sess.add(
            McpHandshakeReading(
                id=1,
                server_id="srv1",
                read_date="2026-12-23",
                init_status=200,
                tools_status=200,
                tool_count=5,
                tools_sha256="feedface",
                source="mcpx_test",
                observed_at=func.now(),
            )
        )
        sess.commit()

        out = get_statement_tie_out(sess, "srv1")
        # Very small sanity check – the service must report at least one tool.
        assert out["status"] == "CHANGED"
        assert len(out["tools"]) >= 1
        print("PASS")