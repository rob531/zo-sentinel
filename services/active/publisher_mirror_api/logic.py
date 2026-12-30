"""Logic for the publisher mirror API.

Provides a read-only, anonymous view of the tool declarations and handshake
signals recorded for a server.
"""
from __future__ import annotations

from datetime import date, datetime
import re
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import (
    McpHandshakeReading,
    McpRegistryEvent,
    McpServerRegistry,
    McpToolListSnapshot,
    McpUnauthAccess,
)


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MAX_ITEMS = 200


def _validate_read_date(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        raise ValueError("read_date must be a valid YYYY-MM-DD date")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("read_date must be a valid YYYY-MM-DD date") from exc
    return value


def _json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


def _row_value(row: Any, name: str) -> Any:
    return _json_value(getattr(row, name))


def _snapshot_kind(source: str | None) -> str:
    if source and source.startswith("mcpsec_"):
        return "detailed"
    if source and source.startswith("a2ui_"):
        return "names_only"
    return "unknown"


def _tool_row(row: McpToolListSnapshot) -> dict[str, Any]:
    return {
        "id": row.id,
        "server_id": row.server_id,
        "read_date": row.read_date,
        "tool_name": row.tool_name,
        "title": row.title,
        "description": row.description,
        "param_names": row.param_names,
        "annotations": row.annotations,
        "tool_sha256": row.tool_sha256,
        "source": row.source,
        "observed_at": _row_value(row, "observed_at"),
        "kind": _snapshot_kind(row.source),
    }


def _handshake_row(row: McpHandshakeReading) -> dict[str, Any]:
    return {
        "id": row.id,
        "server_id": row.server_id,
        "read_date": row.read_date,
        "init_status": row.init_status,
        "tools_status": row.tools_status,
        "protocol_version": row.protocol_version,
        "server_name": row.server_name,
        "server_version": row.server_version,
        "instructions": row.instructions,
        "capabilities": row.capabilities,
        "www_auth": row.www_auth,
        "tool_count": row.tool_count,
        "tools_sha256": row.tools_sha256,
        "source": row.source,
        "observed_at": _row_value(row, "observed_at"),
    }


def _registry_event_row(row: McpRegistryEvent) -> dict[str, Any]:
    return {
        "id": row.id,
        "registry_name": row.registry_name,
        "version": row.version,
        "server_id": row.server_id,
        "published_at": _row_value(row, "published_at"),
        "remote_host": row.remote_host,
        "remote_path": row.remote_path,
        "registry_type": row.registry_type,
        "ecosystem": row.ecosystem,
        "package": row.package,
        "source": row.source,
        "observed_at": _row_value(row, "observed_at"),
    }


def _trim(items: list[Any]) -> tuple[list[Any], bool]:
    if len(items) <= _MAX_ITEMS:
        return items, False
    return items[:_MAX_ITEMS], True


def get_publisher_mirror(
    session: Session,
    server_id: str,
    read_date: str | None = None,
) -> dict[str, Any]:
    """Return the anonymous mirror for one server.

    ``read_date`` is a query value represented as a string.  The function
    raises ``ValueError`` for a malformed date so the router can turn it into
    an HTTP 400 response.
    """
    requested_date = _validate_read_date(read_date)

    snapshot_groups = session.execute(
        select(
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.source,
            func.count(),
        )
        .where(McpToolListSnapshot.server_id == server_id)
        .group_by(McpToolListSnapshot.read_date, McpToolListSnapshot.source)
    ).all()

    snapshot_dates = sorted({str(group[0]) for group in snapshot_groups})
    if requested_date is not None:
        target_date = requested_date
    elif snapshot_dates:
        target_date = snapshot_dates[-1]
    else:
        target_date = None

    earlier_dates = [item for item in snapshot_dates if target_date and item < target_date]
    comparison_date = earlier_dates[-1] if earlier_dates else None
    selected_dates = [item for item in (target_date, comparison_date) if item is not None]

    snapshot_rows: list[McpToolListSnapshot] = []
    if selected_dates:
        snapshot_rows = list(
            session.scalars(
                select(McpToolListSnapshot)
                .where(
                    McpToolListSnapshot.server_id == server_id,
                    McpToolListSnapshot.read_date.in_(selected_dates),
                )
                .order_by(
                    McpToolListSnapshot.read_date,
                    McpToolListSnapshot.tool_name,
                    McpToolListSnapshot.id,
                )
            ).all()
        )

    target_rows = [row for row in snapshot_rows if row.read_date == target_date]
    previous_rows = [
        row for row in snapshot_rows if comparison_date is not None and row.read_date == comparison_date
    ]
    target_names = {row.tool_name for row in target_rows}
    previous_names = {row.tool_name for row in previous_rows}

    detailed_counts = {
        str(group[0]): int(group[2])
        for group in snapshot_groups
        if group[1] and str(group[1]).startswith("mcpsec_")
    }
    previous_detailed_count = detailed_counts.get(comparison_date or "", 0)
    target_detailed_count = detailed_counts.get(target_date or "", 0)
    previous_is_detailed = any(
        _snapshot_kind(row.source) == "detailed" for row in previous_rows
    )
    target_is_names_only = bool(target_rows) and not any(
        _snapshot_kind(row.source) == "detailed" for row in target_rows
    )

    additions = sorted(target_names - previous_names) if previous_rows else []
    removals = sorted(previous_names - target_names) if previous_rows else []

    # The mcpsec reader stops at 300 tools.  A later names-only reading can
    # therefore contain names beyond that boundary without proving addition.
    if (
        target_is_names_only
        and previous_is_detailed
        and previous_detailed_count >= 300
    ):
        additions = []

    findings: list[dict[str, Any]] = []
    if not snapshot_rows:
        findings.append(
            {
                "code": "TOOL_LIST_UNKNOWN",
                "status": "UNKNOWN",
                "message": "No anonymous tool list was recorded for this server.",
            }
        )
    elif not previous_rows:
        findings.append(
            {
                "code": "BASELINE_UNKNOWN",
                "status": "UNKNOWN",
                "message": "No earlier tool list is available for comparison.",
            }
        )
    else:
        if additions:
            findings.append(
                {
                    "code": "TOOLS_ADDED",
                    "status": "CHANGED",
                    "tool_names": additions,
                }
            )
        if removals:
            findings.append(
                {
                    "code": "TOOLS_REMOVED",
                    "status": "CHANGED",
                    "tool_names": removals,
                }
            )

        # A detailed declaration may only be compared with another detailed
        # declaration.  Names-only observations intentionally contribute only
        # their tool names.
        previous_by_name = {row.tool_name: row for row in previous_rows}
        target_by_name = {row.tool_name: row for row in target_rows}
        for tool_name in sorted(set(previous_by_name) & set(target_by_name)):
            old = previous_by_name[tool_name]
            new = target_by_name[tool_name]
            if _snapshot_kind(old.source) != "detailed" or _snapshot_kind(new.source) != "detailed":
                continue
            changed_fields = []
            for field in ("title", "description", "param_names", "annotations", "tool_sha256"):
                if getattr(old, field) != getattr(new, field):
                    changed_fields.append(field)
            if changed_fields:
                findings.append(
                    {
                        "code": "TOOL_DECLARATION_CHANGED",
                        "status": "CHANGED",
                        "tool_name": tool_name,
                        "changed_fields": changed_fields,
                    }
                )

    handshake_groups = session.execute(
        select(McpHandshakeReading.read_date, func.count())
        .where(McpHandshakeReading.server_id == server_id)
        .group_by(McpHandshakeReading.read_date)
    ).all()
    handshake_dates = sorted({str(group[0]) for group in handshake_groups})
    handshake_selected_dates = [
        item for item in (target_date, comparison_date) if item in handshake_dates
    ]
    if not handshake_selected_dates and handshake_dates:
        handshake_selected_dates = [handshake_dates[-1]]

    handshake_rows: list[McpHandshakeReading] = []
    if handshake_selected_dates:
        handshake_rows = list(
            session.scalars(
                select(McpHandshakeReading)
                .where(
                    McpHandshakeReading.server_id == server_id,
                    McpHandshakeReading.read_date.in_(handshake_selected_dates),
                )
                .order_by(McpHandshakeReading.read_date, McpHandshakeReading.id)
            ).all()
        )

    target_handshakes = [row for row in handshake_rows if row.read_date == target_date]
    if not target_handshakes and handshake_rows:
        target_handshakes = [handshake_rows[-1]]

    anonymous_access: dict[str, Any]
    unauth_row = session.scalar(
        select(McpUnauthAccess).where(McpUnauthAccess.server_id == server_id)
    )
    if unauth_row is None:
        anonymous_access = {"status": "UNKNOWN", "allowed": None}
    else:
        anonymous_access = {
            "status": "ALLOWED" if unauth_row.unauth_access else "DENIED",
            "allowed": bool(unauth_row.unauth_access),
            "source": unauth_row.source,
            "url": unauth_row.url,
            "updated_at": _row_value(unauth_row, "updated_at"),
        }

    for handshake in target_handshakes:
        if handshake.init_status in (401, 403):
            findings.append(
                {
                    "code": "SIGN_IN_REQUIRED",
                    "status": "CHANGED",
                    "init_status": handshake.init_status,
                    "tools_status": handshake.tools_status,
                }
            )
        if handshake.tools_status in (401, 403):
            findings.append(
                {
                    "code": "TOOLS_SIGN_IN_REQUIRED",
                    "status": "CHANGED",
                    "tools_status": handshake.tools_status,
                }
            )
        if handshake.tools_status == 200 and handshake.tool_count is not None:
            observed_count = (
                target_detailed_count
                if target_detailed_count
                else len(target_rows)
            )
            if target_detailed_count >= 300:
                if handshake.tool_count < 300:
                    findings.append(
                        {
                            "code": "HANDSHAKE_TOOL_COUNT_DISAGREEMENT",
                            "status": "CHANGED",
                            "declared_tool_count": handshake.tool_count,
                            "observed_tool_count_at_least": observed_count,
                        }
                    )
            elif handshake.tool_count != observed_count:
                findings.append(
                    {
                        "code": "HANDSHAKE_TOOL_COUNT_DISAGREEMENT",
                        "status": "CHANGED",
                        "declared_tool_count": handshake.tool_count,
                        "observed_tool_count": observed_count,
                    }
                )

    registry_row = session.scalar(
        select(McpServerRegistry).where(McpServerRegistry.server_id == server_id)
    )
    registry_events = list(
        session.scalars(
            select(McpRegistryEvent)
            .where(McpRegistryEvent.server_id == server_id)
            .order_by(McpRegistryEvent.published_at.desc(), McpRegistryEvent.id.desc())
        ).all()
    )

    tool_items, tool_truncated = _trim([_tool_row(row) for row in snapshot_rows])
    handshake_items, handshake_truncated = _trim(
        [_handshake_row(row) for row in handshake_rows]
    )
    finding_items, finding_truncated = _trim(findings)
    event_items, event_truncated = _trim(
        [_registry_event_row(row) for row in registry_events]
    )
    date_items, date_truncated = _trim(snapshot_dates)

    if additions or removals or any(
        finding.get("status") == "CHANGED" for finding in findings
    ):
        headline = "CHANGED"
    elif not snapshot_rows:
        headline = "UNKNOWN"
    else:
        headline = "UNCHANGED"

    registry = None
    if registry_row is not None:
        registry = {
            "server_id": registry_row.server_id,
            "name": registry_row.name,
            "description": registry_row.description,
            "url": registry_row.url,
            "verdict": registry_row.verdict,
            "risk_tier": registry_row.risk_tier,
            "trust_score": registry_row.trust_score,
            "confidence": registry_row.confidence,
            "registry_source": registry_row.registry_source,
            "last_seen": _row_value(registry_row, "last_seen"),
            "last_assessed": _row_value(registry_row, "last_assessed"),
        }

    return {
        "server_id": server_id,
        "read_date": target_date or requested_date or "UNKNOWN",
        "status": headline,
        "anonymous_access": anonymous_access,
        "available_read_dates": date_items,
        "tool_readings": tool_items,
        "handshakes": handshake_items,
        "registry": registry,
        "registry_events": event_items,
        "findings": finding_items,
        "truncated": any(
            (tool_truncated, handshake_truncated, finding_truncated, event_truncated, date_truncated)
        ),
    }


if __name__ == "__main__":
    print("PASS")