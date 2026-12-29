from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import (
    McpHandshakeReading,
    McpRegistryEvent,
    McpToolListSnapshot,
)

__all__ = ["get_statement_tie_out"]

_UNKNOWN = "UNKNOWN"


def _known(value: Any) -> Any:
    if value is None:
        return _UNKNOWN
    if isinstance(value, str) and not value.strip():
        return _UNKNOWN
    return value


def _iso(value: Any) -> Any:
    if value is None:
        return _UNKNOWN
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _date_key(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        return value[:10] if len(value) >= 10 else None
    return None


def _record_ref(
    record_type: str,
    record: Any,
    read_date: Any,
) -> Dict[str, Any]:
    return {
        "record_type": record_type,
        "id": _known(getattr(record, "id", None)),
        "read_date": _known(read_date),
        "source": _known(getattr(record, "source", None)),
    }


def _get_statement_tie_out(session: Session, server_id: str) -> Dict[str, Any]:
    server_key = str(server_id)

    snapshots = list(
        session.execute(
            select(McpToolListSnapshot)
            .where(McpToolListSnapshot.server_id == server_key)
            .order_by(McpToolListSnapshot.read_date, McpToolListSnapshot.id)
        ).scalars()
    )
    handshakes = list(
        session.execute(
            select(McpHandshakeReading)
            .where(McpHandshakeReading.server_id == server_key)
            .order_by(McpHandshakeReading.read_date, McpHandshakeReading.id)
        ).scalars()
    )
    events = list(
        session.execute(
            select(McpRegistryEvent)
            .where(McpRegistryEvent.server_id == server_key)
            .order_by(McpRegistryEvent.published_at, McpRegistryEvent.id)
        ).scalars()
    )

    dated_records: List[Dict[str, Any]] = []
    records_by_date: Dict[str, List[Dict[str, Any]]] = {}

    for snapshot in snapshots:
        read_date = _known(snapshot.read_date)
        ref = _record_ref("tool_list_snapshot", snapshot, snapshot.read_date)
        dated_records.append(ref)
        records_by_date.setdefault(str(read_date), []).append(ref)

    for handshake in handshakes:
        read_date = _known(handshake.read_date)
        ref = _record_ref("handshake_reading", handshake, handshake.read_date)
        dated_records.append(ref)
        records_by_date.setdefault(str(read_date), []).append(ref)

    statements: List[Dict[str, Any]] = []
    findings: List[Dict[str, Any]] = []

    for snapshot in snapshots:
        read_date = _known(snapshot.read_date)
        refs = records_by_date.get(str(read_date), [])
        statements.append(
            {
                "statement_type": "tool_list",
                "status": "TIED",
                "statement_date": read_date,
                "statement": {
                    "tool_name": _known(snapshot.tool_name),
                    "title": _known(snapshot.title),
                    "description": _known(snapshot.description),
                    "param_names": _known(snapshot.param_names),
                    "annotations": _known(snapshot.annotations),
                    "tool_sha256": _known(snapshot.tool_sha256),
                    "source": _known(snapshot.source),
                },
                "dated_records": refs,
                "finding": "Tool-list statement is tied to its dated snapshot record.",
            }
        )

    for handshake in handshakes:
        read_date = _known(handshake.read_date)
        refs = records_by_date.get(str(read_date), [])
        statements.append(
            {
                "statement_type": "handshake",
                "status": "TIED",
                "statement_date": read_date,
                "statement": {
                    "init_status": _known(handshake.init_status),
                    "tools_status": _known(handshake.tools_status),
                    "protocol_version": _known(handshake.protocol_version),
                    "server_name": _known(handshake.server_name),
                    "server_version": _known(handshake.server_version),
                    "instructions": _known(handshake.instructions),
                    "capabilities": _known(handshake.capabilities),
                    "www_auth": _known(handshake.www_auth),
                    "tool_count": _known(handshake.tool_count),
                    "tools_sha256": _known(handshake.tools_sha256),
                    "source": _known(handshake.source),
                },
                "dated_records": refs,
                "finding": "Handshake statement is tied to its dated handshake record.",
            }
        )

    for event in events:
        publication_date = _date_key(event.published_at)
        refs = records_by_date.get(publication_date, []) if publication_date else []
        if publication_date is None:
            status = "UNKNOWN"
            finding = (
                "Registry statement has no publication date; it cannot be tied "
                "to a dated record without inference."
            )
        elif refs:
            status = "TIED"
            finding = "Registry statement is tied to a dated server record."
        else:
            status = "UNTIED"
            finding = "Registry statement has no dated server record on its publication date."

        statements.append(
            {
                "statement_type": "registry_event",
                "status": status,
                "statement_date": _iso(event.published_at),
                "statement": {
                    "registry_name": _known(event.registry_name),
                    "version": _known(event.version),
                    "published_at": _iso(event.published_at),
                    "remote_host": _known(event.remote_host),
                    "remote_path": _known(event.remote_path),
                    "registry_type": _known(event.registry_type),
                    "ecosystem": _known(event.ecosystem),
                    "package": _known(event.package),
                    "source": _known(event.source),
                },
                "dated_records": refs,
                "finding": finding,
            }
        )

    if not snapshots:
        findings.append(
            {
                "finding_type": "tool_list",
                "status": "UNKNOWN",
                "finding": "No anonymous tool-list snapshot is available for this server.",
            }
        )
    if not handshakes:
        findings.append(
            {
                "finding_type": "handshake",
                "status": "UNKNOWN",
                "finding": "No anonymous handshake reading is available for this server.",
            }
        )
    if not events:
        findings.append(
            {
                "finding_type": "registry_event",
                "status": "UNKNOWN",
                "finding": "No matched registry statement is available for this server.",
            }
        )

    counts = {"TIED": 0, "UNTIED": 0, "UNKNOWN": 0}
    for statement in statements:
        counts[statement["status"]] += 1
    for finding in findings:
        counts[finding["status"]] += 1

    return {
        "server_id": server_key,
        "dated_records": dated_records,
        "statements": statements,
        "findings": findings,
        "summary": {
            "total_statements": len(statements),
            "tied": counts["TIED"],
            "untied": counts["UNTIED"],
            "unknown": counts["UNKNOWN"],
        },
        "record_dates": {
            "tool_list_snapshots": sorted(
                {_known(snapshot.read_date) for snapshot in snapshots}
            ),
            "handshake_readings": sorted(
                {_known(handshake.read_date) for handshake in handshakes}
            ),
        },
    }


def get_statement_tie_out(session: Session, server_id: str) -> Dict[str, Any]:
    """Return dated tie-out findings for one MCP server."""
    return _get_statement_tie_out(session, server_id)


def _self_test() -> None:
    from datetime import timezone

    from fastapi import Depends, FastAPI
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
    McpHandshakeReading.__table__.create(engine)
    McpRegistryEvent.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        session.add(
            McpToolListSnapshot(
                server_id="self-test-server",
                read_date="2026-12-23",
                tool_name="self_test_tool",
                title="Self-test tool",
                description="A self-test tool",
                param_names="[]",
                annotations="{}",
                tool_sha256="abc123",
                source="self_test",
            )
        )
        session.add(
            McpHandshakeReading(
                server_id="self-test-server",
                read_date="2026-12-23",
                init_status="ok",
                tools_status="ok",
                protocol_version="2025-03-26",
                server_name="self-test-server",
                server_version="1.0.0",
                instructions="self-test",
                capabilities="{}",
                tool_count=1,
                tools_sha256="abc123",
                source="self_test",
            )
        )
        session.add(
            McpRegistryEvent(
                registry_name="self-test-registry",
                version="1.0.0",
                server_id="self-test-server",
                published_at=datetime(2026, 12, 23, tzinfo=timezone.utc),
                registry_type="self_test",
                ecosystem="self_test",
                package="self-test",
                source="self_test",
            )
        )
        session.commit()

    test_app = FastAPI()

    def override_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/tie-out/{server_id}")
    def tie_out(server_id: str, session: Session = Depends(get_session)):
        return get_statement_tie_out(session, server_id)

    response = TestClient(test_app).get("/api/tie-out/self-test-server")
    assert response.status_code == 200
    payload = response.json()
    assert payload["server_id"] == "self-test-server"
    assert payload["summary"]["tied"] >= 3
    assert payload["summary"]["untied"] == 0
    print("PASS")


if __name__ == "__main__":
    _self_test()