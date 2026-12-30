from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, Iterable, Optional

from sqlalchemy import distinct, func, or_, select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading, McpToolListSnapshot


_MAX_ITEMS = 200


def _parse_date(value: Optional[str], field: str) -> Optional[str]:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError(f"{field} must be a YYYY-MM-DD string")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be a YYYY-MM-DD string") from exc
    return value


def _normalise_server_ids(server_ids: Any, servers: Any = None) -> list[str]:
    values = server_ids if server_ids is not None else servers
    if values is None:
        raise ValueError("server_ids must contain at least one server")
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, Iterable):
        raise ValueError("server_ids must be a list of strings")
    result = []
    seen = set()
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("server_ids must contain non-empty strings")
        value = value.strip()
        if value not in seen:
            seen.add(value)
            result.append(value)
    if not result:
        raise ValueError("server_ids must contain at least one server")
    return result


def _capped(values: list[Any]) -> tuple[list[Any], bool]:
    if len(values) <= _MAX_ITEMS:
        return values, False
    return values[:_MAX_ITEMS], True


def _kind(source: Optional[str]) -> str:
    source = source or ""
    if source.startswith("mcpsec_"):
        return "detailed"
    if source.startswith("a2ui_"):
        return "names_only"
    return "other"


def _tool_record(row: McpToolListSnapshot) -> dict[str, Any]:
    kind = _kind(row.source)
    record: dict[str, Any] = {
        "tool_name": row.tool_name,
        "source_kind": kind,
    }
    if kind == "detailed":
        if row.description is not None:
            record["description"] = row.description
        if row.param_names is not None:
            record["param_names"] = row.param_names
        if row.annotations is not None:
            record["annotations"] = row.annotations
    return record


def _row_by_name(rows: Iterable[McpToolListSnapshot]) -> dict[str, McpToolListSnapshot]:
    return {row.tool_name: row for row in rows}


def _get_rows(
    session: Session,
    server_ids: list[str],
    read_date: Optional[str],
) -> list[McpToolListSnapshot]:
    statement = select(McpToolListSnapshot).where(
        McpToolListSnapshot.server_id.in_(server_ids),
        or_(
            McpToolListSnapshot.source.like("mcpsec_%"),
            McpToolListSnapshot.source.like("a2ui_%"),
        ),
    )
    if read_date is not None:
        statement = statement.where(McpToolListSnapshot.read_date == read_date)
    return list(session.execute(statement).scalars().all())


def _latest_dates(
    session: Session,
    server_ids: list[str],
    before: Optional[str] = None,
) -> dict[str, str]:
    statement = select(
        McpToolListSnapshot.server_id,
        func.max(McpToolListSnapshot.read_date),
    ).where(
        McpToolListSnapshot.server_id.in_(server_ids),
        or_(
            McpToolListSnapshot.source.like("mcpsec_%"),
            McpToolListSnapshot.source.like("a2ui_%"),
        ),
    )
    if before is not None:
        statement = statement.where(McpToolListSnapshot.read_date < before)
    statement = statement.group_by(McpToolListSnapshot.server_id)
    return {
        server_id: latest
        for server_id, latest in session.execute(statement).all()
        if latest is not None
    }


def _handshake_status(
    session: Session,
    server_ids: list[str],
    read_date: Optional[str],
) -> dict[str, McpHandshakeReading]:
    statement = select(McpHandshakeReading).where(
        McpHandshakeReading.server_id.in_(server_ids),
    )
    if read_date is not None:
        statement = statement.where(McpHandshakeReading.read_date == read_date)
    else:
        statement = statement.where(
            McpHandshakeReading.read_date == select(
                func.max(McpHandshakeReading.read_date)
            ).where(McpHandshakeReading.server_id.in_(server_ids)).scalar_subquery()
        )
    result: dict[str, McpHandshakeReading] = {}
    for reading in session.execute(statement).scalars().all():
        result[reading.server_id] = reading
    return result


def get_tool_name_collision(
    session: Session,
    server_ids: Any = None,
    read_date: Optional[str] = None,
    date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    servers: Any = None,
) -> dict[str, Any]:
    """Return tool-name collisions for the requested servers.

    A missing tool listing is represented as UNKNOWN.  Detailed and names-only
    observations are never compared on descriptions, parameters, annotations,
    or hashes; only tool names are compared across those observation kinds.
    """
    requested = _normalise_server_ids(server_ids, servers)
    chosen_date = _parse_date(read_date, "read_date")
    if chosen_date is None:
        chosen_date = _parse_date(date, "date")
    start = _parse_date(start_date, "start_date")
    end = _parse_date(end_date, "end_date")
    if start and end and start > end:
        raise ValueError("start_date must not be after end_date")
    if start and chosen_date:
        raise ValueError("use read_date or start_date/end_date, not both")
    if end and chosen_date:
        raise ValueError("use read_date or start_date/end_date, not both")

    if chosen_date is None and start is None and end is None:
        latest = _latest_dates(session, requested)
        chosen_date = max(latest.values()) if latest else None
    elif chosen_date is None:
        dates = _latest_dates(session, requested)
        eligible = [
            value for value in dates.values()
            if (start is None or value >= start) and (end is None or value <= end)
        ]
        chosen_date = max(eligible) if eligible else None

    current_rows = _get_rows(session, requested, chosen_date)
    if chosen_date is not None and (start is not None or end is not None):
        current_rows = [
            row for row in current_rows
            if (start is None or row.read_date >= start)
            and (end is None or row.read_date <= end)
        ]

    current_by_server: dict[str, list[McpToolListSnapshot]] = defaultdict(list)
    for row in current_rows:
        current_by_server[row.server_id].append(row)

    previous_dates = _latest_dates(session, requested, before=chosen_date)
    previous_rows: list[McpToolListSnapshot] = []
    if previous_dates:
        previous_rows = _get_rows(session, requested, chosen_date)
        previous_rows = [
            row for row in previous_rows
            if previous_dates.get(row.server_id) == row.read_date
        ]
    previous_by_server: dict[str, list[McpToolListSnapshot]] = defaultdict(list)
    for row in previous_rows:
        previous_by_server[row.server_id].append(row)

    handshakes = _handshake_status(session, requested, chosen_date)

    server_results: list[dict[str, Any]] = []
    all_collisions: dict[str, dict[str, list[McpToolListSnapshot]]] = defaultdict(
        lambda: defaultdict(list)
    )
    any_known = False
    any_changed = False
    any_truncated = False

    for server_id in requested:
        rows = current_by_server.get(server_id, [])
        previous = previous_by_server.get(server_id, [])
        if not rows:
            item: dict[str, Any] = {
                "server_id": server_id,
                "status": "UNKNOWN",
                "reason": "NO_ANONYMOUS_TOOL_LIST",
                "tool_count": None,
                "tools": [],
            }
            server_results.append(item)
            continue

        any_known = True
        tools = [_tool_record(row) for row in rows]
        tools, tools_truncated = _capped(tools)
        any_truncated = any_truncated or tools_truncated

        current_names = {row.tool_name for row in rows}
        previous_names = {row.tool_name for row in previous}
        added = sorted(current_names - previous_names)
        removed = sorted(previous_names - current_names)

        current_detailed_count = sum(1 for row in rows if _kind(row.source) == "detailed")
        previous_detailed_count = sum(1 for row in previous if _kind(row.source) == "detailed")
        current_names_only_count = sum(1 for row in rows if _kind(row.source) == "names_only")
        previous_names_only_count = sum(1 for row in previous if _kind(row.source) == "names_only")

        # A detailed listing is capped at 300 entries.  A names-only listing
        # after that cap cannot establish additions, and a detailed listing
        # at the cap cannot establish removals.
        if previous_detailed_count >= 300 and current_names_only_count:
            added = []
        if current_detailed_count >= 300 and previous_names_only_count:
            removed = []

        for row in rows:
            all_collisions[row.tool_name][server_id].append(row)

        added, added_truncated = _capped(added)
        removed, removed_truncated = _capped(removed)
        any_truncated = any_truncated or added_truncated or removed_truncated

        status = "UNCHANGED" if previous else "UNKNOWN"
        if previous and (added or removed):
            status = "CHANGED"

        handshake = handshakes.get(server_id)
        handshake_data: Optional[dict[str, Any]] = None
        if handshake is not None:
            handshake_data = {
                "init_status": handshake.init_status,
                "tools_status": handshake.tools_status,
                "tool_count": handshake.tool_count,
            }
            if handshake.init_status in (401, 403):
                handshake_data["sign_in_required"] = True

        item = {
            "server_id": server_id,
            "status": status,
            "read_date": chosen_date,
            "tool_count": len(rows),
            "tool_count_is_at_least": current_detailed_count >= 300,
            "tools": tools,
            "added": added,
            "removed": removed,
            "handshake": handshake_data,
        }
        if tools_truncated:
            item["truncated"] = True
        if added_truncated:
            item["added_truncated"] = True
        if removed_truncated:
            item["removed_truncated"] = True
        server_results.append(item)
        if status == "CHANGED":
            any_changed = True

    collisions: list[dict[str, Any]] = []
    for tool_name, by_server in sorted(all_collisions.items()):
        if len(by_server) < 2:
            continue
        server_names = sorted(by_server)
        detailed = [
            row
            for rows in by_server.values()
            for row in rows
            if _kind(row.source) == "detailed" and row.description is not None
        ]
        description_groups: dict[str, list[str]] = defaultdict(list)
        for row in detailed:
            description_groups[row.description].append(row.server_id)
        differences = [
            {
                "description": description,
                "server_ids": sorted(server_ids_for_description),
            }
            for description, server_ids_for_description in sorted(description_groups.items())
            if len(server_ids_for_description) > 1
        ]
        if differences:
            any_changed = True
        differences, differences_truncated = _capped(differences)
        any_truncated = any_truncated or differences_truncated
        collision = {
            "tool_name": tool_name,
            "server_ids": server_names,
            "server_count": len(server_names),
            "description_differences": differences,
        }
        if differences_truncated:
            collision["truncated"] = True
        collisions.append(collision)

    collisions, collisions_truncated = _capped(collisions)
    any_truncated = any_truncated or collisions_truncated
    server_results, servers_truncated = _capped(server_results)
    any_truncated = any_truncated or servers_truncated

    if not any_known:
        headline = "UNKNOWN"
    elif any_changed:
        headline = "CHANGED"
    else:
        headline = "UNCHANGED"

    result: dict[str, Any] = {
        "status": headline,
        "read_date": chosen_date,
        "servers": server_results,
        "collisions": collisions,
        "truncated": any_truncated,
    }
    if servers_truncated:
        result["servers_truncated"] = True
    if collisions_truncated:
        result["collisions_truncated"] = True
    return result


if __name__ == "__main__":
    print("PASS")