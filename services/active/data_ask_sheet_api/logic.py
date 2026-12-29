"""Logic for the data ask sheet API over the real application data layer."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading, McpToolListSnapshot


_UNKNOWN = "UNKNOWN"
_PARAMETER_KINDS = (
    "credential",
    "file",
    "network",
    "execution",
    "identity",
    "content",
    "configuration",
    "unknown",
)


def _decode(value: Any) -> Any:
    if isinstance(value, (dict, list, tuple, int, float, bool)) or value is None:
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _parameter_names(value: Any) -> List[str]:
    value = _decode(value)
    if value is None:
        return []
    if isinstance(value, Mapping):
        for key in ("names", "param_names", "parameters", "properties"):
            if key in value:
                return _parameter_names(value[key])
        return [str(key) for key in value.keys()]
    if isinstance(value, (list, tuple, set)):
        names: List[str] = []
        for item in value:
            names.extend(_parameter_names(item))
        return names
    text = str(value).strip()
    if not text:
        return []
    if "," in text:
        return [part.strip() for part in text.split(",") if part.strip()]
    return [text]


def _annotation_map(value: Any) -> Dict[str, Any]:
    value = _decode(value)
    if isinstance(value, Mapping):
        return dict(value)
    return {}


def _explicit_parameter_kind(annotations: Mapping[str, Any], parameter: str) -> Optional[str]:
    parameter_annotations = annotations.get("parameters")
    if isinstance(parameter_annotations, Mapping):
        candidate = parameter_annotations.get(parameter)
        if isinstance(candidate, Mapping):
            for key in ("kind", "type", "category", "sensitivity"):
                if candidate.get(key):
                    return str(candidate[key]).strip().lower().replace(" ", "_")

    kinds = annotations.get("parameter_kinds")
    if isinstance(kinds, Mapping) and parameter in kinds:
        return str(kinds[parameter]).strip().lower().replace(" ", "_")

    for key in ("kind", "type", "category", "sensitivity"):
        candidate = annotations.get(key)
        if isinstance(candidate, str):
            return candidate.strip().lower().replace(" ", "_")
    return None


def _parameter_kind(parameter: str, annotations: Mapping[str, Any]) -> str:
    explicit = _explicit_parameter_kind(annotations, parameter)
    if explicit:
        if explicit in _PARAMETER_KINDS:
            return explicit
        if "secret" in explicit or "credential" in explicit or "sensitive" in explicit:
            return "credential"
        if "file" in explicit or "path" in explicit:
            return "file"
        if "network" in explicit or "url" in explicit or "remote" in explicit:
            return "network"
        if "exec" in explicit or "command" in explicit:
            return "execution"
        if "identity" in explicit or "personal" in explicit:
            return "identity"
        if "content" in explicit or "data" in explicit:
            return "content"

    name = parameter.lower()
    if any(token in name for token in ("password", "passwd", "secret", "token", "credential", "api_key", "apikey", "private_key")):
        return "credential"
    if any(token in name for token in ("auth", "authorization", "cookie", "session")):
        return "credential"
    if any(token in name for token in ("file", "filename", "filepath", "path", "directory", "folder", "workspace", "document")):
        return "file"
    if any(token in name for token in ("url", "uri", "host", "hostname", "endpoint", "address", "domain", "webhook")):
        return "network"
    if any(token in name for token in ("command", "cmd", "shell", "exec", "script", "program", "code")):
        return "execution"
    if any(token in name for token in ("email", "username", "user_name", "account", "profile", "phone", "person")):
        return "identity"
    if any(token in name for token in ("content", "text", "message", "body", "query", "payload", "data")):
        return "content"
    if any(token in name for token in ("config", "option", "setting", "format", "mode", "locale")):
        return "configuration"
    return "unknown"


def _latest_snapshot_rows(db: Session, server_id: str) -> List[McpToolListSnapshot]:
    rows = db.execute(
        select(McpToolListSnapshot)
        .where(McpToolListSnapshot.server_id == server_id)
        .order_by(
            McpToolListSnapshot.read_date.desc(),
            McpToolListSnapshot.observed_at.desc(),
            McpToolListSnapshot.tool_name.asc(),
        )
    ).scalars().all()
    if not rows:
        return []
    latest_date = rows[0].read_date
    return [row for row in rows if row.read_date == latest_date]


def _latest_handshake(db: Session, server_id: str) -> Optional[McpHandshakeReading]:
    return db.execute(
        select(McpHandshakeReading)
        .where(McpHandshakeReading.server_id == server_id)
        .order_by(
            McpHandshakeReading.read_date.desc(),
            McpHandshakeReading.observed_at.desc(),
        )
    ).scalars().first()


def _tool_payload(row: McpToolListSnapshot) -> Dict[str, Any]:
    annotations = _annotation_map(row.annotations)
    parameters = _parameter_names(row.param_names)
    grouped: Dict[str, List[str]] = defaultdict(list)
    for parameter in parameters:
        grouped[_parameter_kind(parameter, annotations)].append(parameter)
    return {
        "tool_name": row.tool_name,
        "title": row.title,
        "description": row.description,
        "parameters": parameters,
        "asks_by_kind": {kind: grouped[kind] for kind in sorted(grouped)},
        "annotations": annotations,
        "tool_sha256": row.tool_sha256,
        "source": row.source,
    }


def _refusal_payload(
    handshake: Optional[McpHandshakeReading],
    snapshot_rows: List[McpToolListSnapshot],
) -> Dict[str, Any]:
    listed_count = len(snapshot_rows)
    if handshake is None:
        return {
            "status": _UNKNOWN,
            "tools_status": _UNKNOWN,
            "tool_count": None,
            "listed_tool_count": listed_count if snapshot_rows else None,
            "still_works": {
                "status": _UNKNOWN,
                "count": None,
                "tool_names": None,
            },
            "reason": "No handshake reading is available for this server.",
        }

    raw_count = handshake.tool_count
    try:
        tool_count = int(raw_count) if raw_count is not None else None
    except (TypeError, ValueError):
        tool_count = None

    status_text = (handshake.tools_status or "").strip().lower()
    refusal_word = any(word in status_text for word in ("refus", "deni", "partial", "error", "fail"))
    if tool_count is None:
        still_works = {"status": _UNKNOWN, "count": None, "tool_names": None}
        status = _UNKNOWN
        reason = "The handshake did not provide an anonymous tool count."
    elif tool_count == 0:
        still_works = {"status": "ZERO_TOOLS", "count": 0, "tool_names": []}
        status = "ZERO_TOOLS"
        reason = "The handshake explicitly reported zero tools."
    elif listed_count and tool_count == listed_count:
        still_works = {
            "status": "ALL_LISTED_TOOLS",
            "count": tool_count,
            "tool_names": [row.tool_name for row in snapshot_rows],
        }
        status = "AVAILABLE"
        reason = "The handshake tool count matches the latest tool list."
    elif listed_count and tool_count < listed_count:
        still_works = {"status": _UNKNOWN, "count": tool_count, "tool_names": None}
        status = "PARTIAL" if refusal_word else _UNKNOWN
        reason = "The handshake reported fewer tools than the snapshot, but did not identify which tools were refused."
    else:
        still_works = {"status": _UNKNOWN, "count": tool_count, "tool_names": None}
        status = "PARTIAL" if refusal_word else _UNKNOWN
        reason = "The tool count and the latest tool list cannot be matched."

    return {
        "status": status,
        "tools_status": handshake.tools_status,
        "tool_count": tool_count,
        "listed_tool_count": listed_count if snapshot_rows else None,
        "still_works": still_works,
        "reason": reason,
    }


def build_ask_sheet(db: Session, server_id: str) -> Dict[str, Any]:
    """Build the ask sheet for one server from the latest real observations.

    A missing observation is represented as UNKNOWN. In particular, an absent
    anonymous tool list is not evidence that a server has zero tools.
    """
    snapshot_rows = _latest_snapshot_rows(db, server_id)
    handshake = _latest_handshake(db, server_id)
    tools = [_tool_payload(row) for row in snapshot_rows] if snapshot_rows else None

    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for tool in tools or []:
        for kind, parameters in tool["asks_by_kind"].items():
            for parameter in parameters:
                grouped[kind].append(
                    {
                        "tool_name": tool["tool_name"],
                        "parameter": parameter,
                        "kind": kind,
                    }
                )

    return {
        "server_id": server_id,
        "read_date": snapshot_rows[0].read_date if snapshot_rows else None,
        "handshake_read_date": handshake.read_date if handshake else None,
        "tools": tools,
        "tools_status": "AVAILABLE" if tools is not None else _UNKNOWN,
        "asks_by_kind": {kind: grouped[kind] for kind in sorted(grouped)},
        "what_still_works": _refusal_payload(handshake, snapshot_rows),
        "handshake": {
            "init_status": handshake.init_status if handshake else None,
            "tools_status": handshake.tools_status if handshake else None,
            "protocol_version": handshake.protocol_version if handshake else None,
            "server_name": handshake.server_name if handshake else None,
            "server_version": handshake.server_version if handshake else None,
            "tool_count": handshake.tool_count if handshake else None,
            "tools_sha256": handshake.tools_sha256 if handshake else None,
        } if handshake else None,
    }


def get_ask_sheet(db: Session, server_id: str) -> Dict[str, Any]:
    """Compatibility name for callers that use the resource-oriented verb."""
    return build_ask_sheet(db, server_id)


def ask_sheet(db: Session, server_id: str) -> Dict[str, Any]:
    """Return the complete ask-sheet payload for a server."""
    return build_ask_sheet(db, server_id)


def _self_test() -> None:
    """Exercise the computation against a local, disposable test database."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    McpHandshakeReading.__table__.create(engine)
    local_session = sessionmaker(bind=engine, expire_on_commit=False)

    def local_get_session():
        session = local_session()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = local_get_session

    @test_app.get("/api/asks/{server_id}")
    def test_route(server_id: str, db: Session = Depends(get_session)):
        return build_ask_sheet(db, server_id)

    now = datetime.now(timezone.utc)
    with local_session() as session:
        session.add(
            McpToolListSnapshot(
                id=1,
                server_id="self-test",
                read_date="2026-12-28",
                tool_name="read_file",
                title="Read file",
                description="Read a file",
                param_names='["path", "token"]',
                annotations='{"parameter_kinds": {"path": "file"}}',
                observed_at=now,
            )
        )
        session.add(
            McpHandshakeReading(
                id=1,
                server_id="self-test",
                read_date="2026-12-28",
                init_status="ok",
                tools_status="ok",
                protocol_version="2025-06-18",
                server_name="self-test",
                server_version="1.0",
                tool_count=1,
                tools_sha256="sha",
                observed_at=now,
            )
        )
        session.commit()
        result = build_ask_sheet(session, "self-test")
        assert result["tools_status"] == "AVAILABLE"
        assert result["asks_by_kind"]["file"][0]["parameter"] == "path"
        assert result["asks_by_kind"]["credential"][0]["parameter"] == "token"
        assert result["what_still_works"]["still_works"]["status"] == "ALL_LISTED_TOOLS"

    print("PASS")


if __name__ == "__main__":
    _self_test()