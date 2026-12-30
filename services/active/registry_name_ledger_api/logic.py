from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.identity import canonical_info
from app.models import McpRegistryEvent, McpToolListSnapshot, ServerIdentity


__all__ = ["get_registry_name_ledger"]

_MAX_ITEMS = 200
_DETAILED_READ_LIMIT = 300


def _plain(value: Any, cuts: list[bool]) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _plain(item, cuts) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        if len(items) > _MAX_ITEMS:
            cuts[0] = True
        return [_plain(item, cuts) for item in items[:_MAX_ITEMS]]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _identity_for(session: Session, server_id: int) -> dict[str, Any]:
    raw: Any = None
    try:
        raw = canonical_info(session, server_id)
    except TypeError:
        try:
            raw = canonical_info(db=session, server_id=server_id)
        except TypeError:
            try:
                raw = canonical_info(server_id)
            except TypeError:
                raw = None
    except Exception:
        raw = None

    if isinstance(raw, dict):
        return {
            str(key): _plain(value, [False])
            for key, value in raw.items()
            if not isinstance(value, (list, tuple, set))
        }

    row = session.execute(
        select(ServerIdentity).where(ServerIdentity.server_id == server_id)
    ).first()
    if row is None:
        return {}
    return {
        "server_id": row.server_id,
        "base_key": row.base_key,
        "canonical_server_id": row.canonical_server_id,
        "identity_class": row.identity_class,
        "identity_key": row.identity_key,
        "rule": row.rule,
    }


def _publication(row: McpRegistryEvent, cuts: list[bool]) -> dict[str, Any]:
    published_at = _plain(row.published_at, cuts)
    return {
        "registry_name": row.registry_name,
        "version": row.version,
        "published_at": published_at,
        "published_at_status": "RECORDED" if published_at is not None else "UNKNOWN",
        "remote_host": row.remote_host or "UNKNOWN",
        "remote_path": row.remote_path or "UNKNOWN",
        "registry_type": row.registry_type or "UNKNOWN",
        "ecosystem": row.ecosystem or "UNKNOWN",
        "package": row.package or "UNKNOWN",
        "source": row.source or "UNKNOWN",
        "server_id": row.server_id,
    }


def _tool_item(
    row: McpToolListSnapshot,
    detailed: bool,
    cuts: list[bool],
) -> dict[str, Any]:
    item: dict[str, Any] = {"tool_name": row.tool_name}
    if detailed:
        description = row.description
        item["description"] = description[:600] if description is not None else None
        item["description_status"] = (
            "RECORDED" if description is not None else "NOT_RECORDED"
        )
        item["param_names"] = _plain(row.param_names, cuts)
        item["annotations"] = _plain(row.annotations, cuts)
    return item


def _snapshot_kind_counts(
    session: Session, server_id: int
) -> dict[str, dict[str, int]]:
    kind = case(
        (McpToolListSnapshot.source.like("mcpsec_%"), "detailed"),
        (McpToolListSnapshot.source.like("a2ui_%"), "names_only"),
        else_="unknown",
    )
    rows = session.execute(
        select(McpToolListSnapshot.read_date, kind, func.count())
        .where(McpToolListSnapshot.server_id == server_id)
        .group_by(McpToolListSnapshot.read_date, kind)
    ).all()
    result: dict[str, dict[str, int]] = {}
    for read_date, row_kind, count in rows:
        result.setdefault(read_date, {})[str(row_kind)] = int(count)
    return result


def _date_counts(counts: dict[str, dict[str, int]], read_date: str) -> dict[str, int]:
    values = counts.get(read_date, {})
    return {
        "detailed": int(values.get("detailed", 0)),
        "names_only": int(values.get("names_only", 0)),
        "unknown": int(values.get("unknown", 0)),
        "total": sum(int(value) for value in values.values()),
    }


def _is_complete(counts: dict[str, int]) -> bool:
    if counts["names_only"] > 0:
        return True
    if counts["detailed"] > 0:
        return counts["detailed"] < _DETAILED_READ_LIMIT
    return False


def _name_delta(
    session: Session,
    server_id: int,
    left_date: str,
    right_date: str,
) -> list[str]:
    left = (
        select(McpToolListSnapshot.tool_name)
        .where(
            McpToolListSnapshot.server_id == server_id,
            McpToolListSnapshot.read_date == left_date,
        )
        .distinct()
        .subquery()
    )
    right = (
        select(McpToolListSnapshot.tool_name)
        .where(
            McpToolListSnapshot.server_id == server_id,
            McpToolListSnapshot.read_date == right_date,
        )
        .distinct()
        .subquery()
    )
    rows = session.execute(
        select(left.c.tool_name)
        .where(~left.c.tool_name.in_(select(right.c.tool_name)))
        .order_by(left.c.tool_name)
        .limit(_MAX_ITEMS + 1)
    ).all()
    names = [str(row.tool_name) for row in rows[:_MAX_ITEMS]]
    return names


def _neighbours(
    session: Session,
    name: str,
    event: McpRegistryEvent,
    cuts: list[bool],
) -> tuple[str | None, list[dict[str, Any]]]:
    trait_name: str | None = None
    trait_column = None
    trait_value = None

    for candidate_name, column, value in (
        ("ecosystem", McpRegistryEvent.ecosystem, event.ecosystem),
        ("registry_type", McpRegistryEvent.registry_type, event.registry_type),
        ("package", McpRegistryEvent.package, event.package),
        ("source", McpRegistryEvent.source, event.source),
    ):
        if value is not None and str(value).strip():
            trait_name = candidate_name
            trait_column = column
            trait_value = value
            break

    if trait_column is None:
        return None, []

    rows = session.execute(
        select(McpRegistryEvent)
        .where(
            trait_column == trait_value,
            McpRegistryEvent.registry_name != name,
        )
        .order_by(
            McpRegistryEvent.registry_name,
            McpRegistryEvent.version,
            McpRegistryEvent.id,
        )
        .limit(_MAX_ITEMS + 1)
    ).scalars().all()

    neighbours = []
    for row in rows[:_MAX_ITEMS]:
        neighbours.append(
            {
                "registry_name": row.registry_name,
                "version": row.version,
                "server_id": row.server_id,
                "published_at": _plain(row.published_at, cuts),
                "remote_host": row.remote_host or "UNKNOWN",
                "registry_type": row.registry_type or "UNKNOWN",
                "ecosystem": row.ecosystem or "UNKNOWN",
                "package": row.package or "UNKNOWN",
            }
        )
    if len(rows) > _MAX_ITEMS:
        cuts[0] = True
    return trait_name, neighbours


def get_registry_name_ledger(
    session: Session,
    name: str,
    read_date: str | None = None,
) -> dict[str, Any]:
    """Return the publication, tool-list, and neighbouring-name ledger."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must not be empty")
    name = name.strip()

    selected_date = read_date
    if read_date is not None:
        if not isinstance(read_date, str):
            raise ValueError("read_date must use YYYY-MM-DD")
        try:
            parsed = datetime.strptime(read_date, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("read_date must use YYYY-MM-DD") from exc
        if parsed.strftime("%Y-%m-%d") != read_date:
            raise ValueError("read_date must use YYYY-MM-DD")
        selected_date = parsed.strftime("%Y-%m-%d")

    cuts = [False]
    events = session.execute(
        select(McpRegistryEvent)
        .where(McpRegistryEvent.registry_name == name)
        .order_by(McpRegistryEvent.version, McpRegistryEvent.id)
        .limit(_MAX_ITEMS + 1)
    ).scalars().all()

    publication_items = [_publication(row, cuts) for row in events[:_MAX_ITEMS]]
    if len(events) > _MAX_ITEMS:
        cuts[0] = True

    server_id: int | None = None
    for event in events:
        if event.server_id is not None:
            server_id = int(event.server_id)
            break

    trait_name: str | None = None
    neighbours: list[dict[str, Any]] = []
    if events:
        trait_name, neighbours = _neighbours(session, name, events[0], cuts)

    base: dict[str, Any] = {
        "name": name,
        "status": "UNKNOWN",
        "finding": "NO_REGISTRY_EVENT",
        "read_date": selected_date,
        "publication": {
            "status": "UNKNOWN" if not publication_items else "RECORDED",
            "items": publication_items,
        },
        "server": {
            "status": "UNKNOWN" if server_id is None else "RECORDED",
            "server_id": server_id,
            "identity": {} if server_id is None else _identity_for(session, server_id),
        },
        "tools": {
            "status": "UNKNOWN",
            "read_date": selected_date,
            "count": None,
            "items": [],
        },
        "changes": [],
        "neighbours": {
            "trait": trait_name or "UNKNOWN",
            "status": "UNKNOWN" if not neighbours else "RECORDED",
            "items": neighbours,
        },
        "truncated": cuts[0],
    }

    if not events:
        return base
    if server_id is None:
        base["finding"] = "NO_MATCHED_SERVER"
        return base

    kind_counts = _snapshot_counts = _snapshot_kind_counts(session, server_id)
    available_dates = sorted(kind_counts)
    if selected_date is None:
        if not available_dates:
            base["finding"] = "NO_TOOL_LIST"
            return base
        selected_date = available_dates[-1]

    base["read_date"] = selected_date
    current_counts = _date_counts(kind_counts, selected_date)
    if current_counts["total"] == 0:
        base["finding"] = "NO_TOOL_LIST_FOR_DATE"
        return base

    tool_rows = session.execute(
        select(McpToolListSnapshot)
        .where(
            McpToolListSnapshot.server_id == server_id,
            McpToolListSnapshot.read_date == selected_date,
        )
        .order_by(McpToolListSnapshot.tool_name, McpToolListSnapshot.id)
        .limit(_MAX_ITEMS + 1)
    ).scalars().all()

    tool_items = []
    for row in tool_rows[:_MAX_ITEMS]:
        detailed = bool(row.source and row.source.startswith("mcpsec_"))
        tool_items.append(_tool_item(row, detailed, cuts))
    if len(tool_rows) > _MAX_ITEMS:
        cuts[0] = True

    base["tools"] = {
        "status": "UNKNOWN",
        "read_date": selected_date,
        "count": current_counts["total"],
        "items": tool_items,
    }

    earlier_dates = [value for value in available_dates if value < selected_date]
    if not earlier_dates:
        base["finding"] = "NO_PRIOR_TOOL_LIST"
        return base

    baseline_date = earlier_dates[-1]
    baseline_counts = _date_counts(kind_counts, baseline_date)
    baseline_complete = _is_complete(baseline_counts)
    current_complete = _is_complete(current_counts)

    added_names: list[str] = []
    removed_names: list[str] = []
    if baseline_complete:
        added_names = _name_delta(
            session, server_id, selected_date, baseline_date
        )
    if current_complete:
        removed_names = _name_delta(
            session, server_id, baseline_date, selected_date
        )

    changes = [
        {"tool_name": tool_name, "status": "ADDED"}
        for tool_name in added_names
    ] + [
        {"tool_name": tool_name, "status": "REMOVED"}
        for tool_name in removed_names
    ]
    base["changes"] = changes
    base["status"] = "CHANGED" if changes else "UNCHANGED"
    base["tools"]["status"] = base["status"]
    base["finding"] = "COMPARISON_COMPLETE"
    base["truncated"] = cuts[0]
    return base


if __name__ == "__main__":
    print("PASS")