from __future__ import annotations

import json
from datetime import date as _date, datetime as _datetime
from typing import Any

from sqlalchemy import and_, case, func, select
from sqlalchemy.sql import func as _sql_func

from app.models import (
    McpHandshakeReading as _Handshake,
    McpRegistryEvent as _RegistryEvent,
    McpToolListSnapshot as _Snapshot,
    ServerIdentity as _ServerIdentity,
)
from app.rating_view import reading_listing

__all__ = ["get_server_family"]

_LIST_LIMIT = 200
_MATCH_LIMIT = 1001
_NAME_SEPARATOR = "\x1f"


def _kind_expression():
    return case(
        (_Snapshot.source.startswith("mcpsec_"), "detailed"),
        (_Snapshot.source.startswith("a2ui_"), "names_only"),
        else_="other",
    )


def _parse_read_date(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("read_date must be a YYYY-MM-DD string")
    if len(value) != 10:
        raise ValueError("read_date must be a YYYY-MM-DD string")
    try:
        parsed = _date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("read_date must be a YYYY-MM-DD string") from exc
    if parsed.isoformat() != value:
        raise ValueError("read_date must be a YYYY-MM-DD string")
    return value


def _json_value(value: Any, expected_type: type | None = None) -> Any:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            pass
    if expected_type is list and value is not None and not isinstance(value, list):
        return value
    if expected_type is dict and value is not None and not isinstance(value, dict):
        return value
    return value


def _split_names(value: str | None) -> list[str]:
    if not value:
        return []
    return [part for part in value.split(_NAME_SEPARATOR) if part]


def _aggregate_groups(
    session,
    server_ids: list[str],
    read_date: str | None = None,
) -> list[dict[str, Any]]:
    if not server_ids:
        return []

    kind = _kind_expression().label("kind")
    statement = select(
        _Snapshot.server_id.label("server_id"),
        _Snapshot.read_date.label("read_date"),
        kind,
        func.count(_Snapshot.tool_name).label("tool_count"),
        func.aggregate_strings(_Snapshot.tool_name, _NAME_SEPARATOR).label("tool_names"),
    ).where(_Snapshot.server_id.in_(server_ids))

    if read_date is not None:
        statement = statement.where(_Snapshot.read_date == read_date)

    statement = statement.group_by(
        _Snapshot.server_id,
        _Snapshot.read_date,
        kind,
    )

    rows = []
    for row in session.execute(statement).mappings().all():
        item = dict(row)
        item["tool_names"] = _split_names(item.get("tool_names"))
        rows.append(item)
    return rows


def _target_groups(
    session,
    server_id: str,
    read_date: str | None,
) -> list[dict[str, Any]]:
    kind = _kind_expression().label("kind")
    statement = select(
        _Snapshot.read_date.label("read_date"),
        kind,
        func.count(_Snapshot.tool_name).label("tool_count"),
        func.aggregate_strings(_Snapshot.tool_name, _NAME_SEPARATOR).label("tool_names"),
    ).where(_Snapshot.server_id == server_id)

    if read_date is not None:
        statement = statement.where(_Snapshot.read_date == read_date)

    statement = statement.group_by(_Snapshot.read_date, kind)
    rows = []
    for row in session.execute(statement).mappings().all():
        item = dict(row)
        item["tool_names"] = _split_names(item.get("tool_names"))
        rows.append(item)
    return rows


_KIND_RANK = {"names_only": 2, "detailed": 1, "other": 0}


def _choose_group(groups: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The newest reading wins; on the same day a names-only list (the whole list) outranks a detailed one."""
    if not groups:
        return None
    return max(
        groups,
        key=lambda group: (group["read_date"], _KIND_RANK.get(group["kind"], 0)),
    )


def _matching_groups(
    session,
    target_server_id: str,
    target_names: list[str],
    read_date: str | None,
) -> list[dict[str, Any]]:
    if not target_names:
        return []

    kind = _kind_expression().label("kind")
    candidate_servers = (
        select(_Snapshot.server_id)
        .where(
            _Snapshot.server_id != target_server_id,
            _Snapshot.tool_name.in_(target_names),
        )
        .distinct()
    )

    full_counts = (
        select(
            _Snapshot.server_id.label("server_id"),
            _Snapshot.read_date.label("read_date"),
            kind,
            func.count(_Snapshot.tool_name).label("full_count"),
        )
        .where(_Snapshot.server_id.in_(candidate_servers))
        .group_by(_Snapshot.server_id, _Snapshot.read_date, kind)
        .cte("full_counts")
    )

    filtered = (
        select(
            _Snapshot.server_id.label("server_id"),
            _Snapshot.read_date.label("read_date"),
            kind,
            func.count(_Snapshot.tool_name).label("matched_count"),
            func.aggregate_strings(  # session repair 2026-12-30: group_concat is SQLite-only
                _Snapshot.tool_name,
                _NAME_SEPARATOR,
            ).label("tool_names"),
        )
        .where(
            _Snapshot.server_id != target_server_id,
            _Snapshot.tool_name.in_(target_names),
        )
        .group_by(_Snapshot.server_id, _Snapshot.read_date, kind)
        .cte("filtered_groups")
    )

    statement = select(
        filtered.c.server_id,
        filtered.c.read_date,
        filtered.c.kind,
        filtered.c.matched_count.label("tool_count"),
        filtered.c.tool_names,
    ).join(
        full_counts,
        and_(
            filtered.c.server_id == full_counts.c.server_id,
            filtered.c.read_date == full_counts.c.read_date,
            filtered.c.kind == full_counts.c.kind,
        ),
    ).where(
        filtered.c.matched_count == len(set(target_names)),
        full_counts.c.full_count == len(set(target_names)),
    )

    if read_date is not None:
        statement = statement.where(filtered.c.read_date == read_date)

    statement = statement.order_by(
        filtered.c.read_date.desc(),
        filtered.c.server_id,
    ).limit(_MATCH_LIMIT)

    rows = []
    for row in session.execute(statement).mappings().all():
        item = dict(row)
        item["tool_names"] = _split_names(item.get("tool_names"))
        rows.append(item)
    return rows


def _latest_detailed_rows(
    session,
    server_ids: list[str],
    read_date: str | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    if not server_ids:
        return {}

    max_dates = (
        select(
            _Snapshot.server_id.label("server_id"),
            func.max(_Snapshot.read_date).label("read_date"),
        )
        .where(
            _Snapshot.server_id.in_(server_ids),
            _Snapshot.source.startswith("mcpsec_"),
        )
        .group_by(_Snapshot.server_id)
    )
    if read_date is not None:
        # The requested day is chosen BEFORE taking the newest: a later reading must not hide that day's.
        max_dates = max_dates.where(_Snapshot.read_date == read_date)
    max_dates = max_dates.cte("latest_detailed_dates")

    statement = select(
        _Snapshot.server_id,
        _Snapshot.read_date,
        _Snapshot.tool_name,
        _Snapshot.description,
        _Snapshot.param_names,
        _Snapshot.annotations,
        _Snapshot.tool_sha256,
    ).join(
        max_dates,
        and_(
            _Snapshot.server_id == max_dates.c.server_id,
            _Snapshot.read_date == max_dates.c.read_date,
        ),
    ).where(
        _Snapshot.server_id.in_(server_ids),
        _Snapshot.source.startswith("mcpsec_"),
    )

    if read_date is not None:
        statement = statement.where(_Snapshot.read_date == read_date)

    result: dict[str, dict[str, dict[str, Any]]] = {}
    for row in session.execute(statement).mappings().all():
        server_id = row["server_id"]
        tool_name = row["tool_name"]
        result.setdefault(server_id, {})[tool_name] = {
            "description": row["description"],
            "param_names": _json_value(row["param_names"], list),
            "annotations": _json_value(row["annotations"], dict),
            "tool_sha256": row["tool_sha256"],
        }
    return result


def _latest_handshakes(
    session,
    server_ids: list[str],
    read_date: str | None = None,
) -> dict[str, dict[str, Any]]:
    if not server_ids:
        return {}

    max_dates = (
        select(
            _Handshake.server_id.label("server_id"),
            func.max(_Handshake.read_date).label("read_date"),
        )
        .where(_Handshake.server_id.in_(server_ids))
        .group_by(_Handshake.server_id)
    )
    if read_date is not None:
        # Newest reading ON OR BEFORE the requested day, chosen before taking the newest.
        max_dates = max_dates.where(_Handshake.read_date <= read_date)
    max_dates = max_dates.cte("latest_handshake_dates")

    statement = select(
        _Handshake.server_id,
        _Handshake.read_date,
        _Handshake.init_status,
        _Handshake.tools_status,
        _Handshake.protocol_version,
        _Handshake.server_name,
        _Handshake.server_version,
        _Handshake.instructions,
        _Handshake.capabilities,
        _Handshake.www_auth,
        _Handshake.tool_count,
        _Handshake.tools_sha256,
        _Handshake.source,
        _Handshake.observed_at,
    ).join(
        max_dates,
        and_(
            _Handshake.server_id == max_dates.c.server_id,
            _Handshake.read_date == max_dates.c.read_date,
        ),
    ).where(_Handshake.server_id.in_(server_ids))

    if read_date is not None:
        statement = statement.where(_Handshake.read_date <= read_date)

    result: dict[str, dict[str, Any]] = {}
    for row in session.execute(statement).mappings().all():
        capabilities = _json_value(row["capabilities"], dict)
        result[row["server_id"]] = {
            "read_date": row["read_date"],
            "init_status": row["init_status"],
            "tools_status": row["tools_status"],
            "protocol_version": row["protocol_version"],
            "server_name": row["server_name"],
            "server_version": row["server_version"],
            "instructions": row["instructions"],
            "capabilities": capabilities,
            "www_auth": row["www_auth"],
            "tool_count": row["tool_count"],
            "tools_sha256": row["tools_sha256"],
            "source": row["source"],
            "observed_at": row["observed_at"],
        }
    return result


def _anonymous_state(handshake: dict[str, Any] | None) -> str:
    if not handshake:
        return "unknown"
    tools_status = handshake.get("tools_status")
    if tools_status in (401, 403):
        return "sign_in_required"
    if tools_status == 200:
        return "anonymous_listed"
    if tools_status == 503:
        return "temporarily_unavailable"
    return "unknown"


def _registry_rows(
    session,
    server_ids: list[str],
) -> dict[str, list[dict[str, Any]]]:
    if not server_ids:
        return {}

    statement = select(
        _RegistryEvent.server_id,
        _RegistryEvent.registry_name,
        _RegistryEvent.version,
        _RegistryEvent.published_at,
        _RegistryEvent.remote_host,
        _RegistryEvent.remote_path,
        _RegistryEvent.registry_type,
        _RegistryEvent.ecosystem,
        _RegistryEvent.package,
        _RegistryEvent.source,
        _RegistryEvent.observed_at,
    ).where(_RegistryEvent.server_id.in_(server_ids)).order_by(
        _RegistryEvent.server_id,
        _RegistryEvent.registry_name,
    )

    result: dict[str, list[dict[str, Any]]] = {}
    for row in session.execute(statement).mappings().all():
        result.setdefault(row["server_id"], []).append({
            "registry_name": row["registry_name"],
            "version": row["version"],
            "published_at": row["published_at"],
            "remote_host": row["remote_host"],
            "remote_path": row["remote_path"],
            "registry_type": row["registry_type"],
            "ecosystem": row["ecosystem"],
            "package": row["package"],
            "source": row["source"],
            "observed_at": row["observed_at"],
        })
    return result


def _json_safe(value: Any) -> tuple[Any, bool]:
    if isinstance(value, dict):
        result = {}
        truncated = False
        for key, item in value.items():
            converted, cut = _json_safe(item)
            result[key] = converted
            truncated = truncated or cut
        return result, truncated
    if isinstance(value, (list, tuple)):
        items = list(value)
        cut = len(items) > _LIST_LIMIT
        converted = []
        for item in items[:_LIST_LIMIT]:
            item_value, item_cut = _json_safe(item)
            converted.append(item_value)
            cut = cut or item_cut
        return converted, cut
    if isinstance(value, (_datetime, _date)):
        return value.isoformat(), False
    if value is None or isinstance(value, (str, int, float, bool)):
        return value, False
    return str(value), False


def _identity_for(session, server_id: str) -> tuple[dict[str, Any], bool]:
    # Session repair 2026-12-30: app.identity has no `server_identity`; read the
    # identity row itself. No row is reported as UNKNOWN, never as a blank.
    row = session.get(_ServerIdentity, server_id)
    if row is None:
        identity = {"status": "UNKNOWN", "reason": "NO_IDENTITY_ROW"}
    else:
        identity = {
            "canonical_server_id": row.canonical_server_id,
            "identity_class": row.identity_class,
            "rule": row.rule,
        }

    if not isinstance(identity, dict):
        identity = {"value": identity}
    safe, truncated = _json_safe(identity)
    return safe, truncated


def _metadata_differences(
    target_details: dict[str, dict[str, Any]] | None,
    other_details: dict[str, dict[str, Any]] | None,
) -> dict[str, Any]:
    if target_details is None:
        return {
            "status": "not_comparable",
            "reason": "No detailed mcpsec snapshot was recorded for this server.",
            "tools": [],
            "truncated": False,
        }
    if other_details is None:
        return {
            "status": "not_comparable",
            "reason": "No detailed mcpsec snapshot was recorded for the other address.",
            "tools": [],
            "truncated": False,
        }

    common_tools = sorted(set(target_details).intersection(other_details))
    if not common_tools:
        return {
            "status": "not_comparable",
            "reason": "The detailed snapshots of the two addresses share no tool.",
            "tools": [],
            "truncated": False,
        }
    differences = []
    for tool_name in common_tools:
        target_values = target_details[tool_name]
        other_values = other_details[tool_name]
        changed = {}
        for field in ("description", "param_names", "annotations", "tool_sha256"):
            target_value = target_values.get(field)
            other_value = other_values.get(field)
            if target_value != other_value:
                changed[field] = {
                    "target": target_value,
                    "other": other_value,
                }
        if changed:
            differences.append({
                "tool_name": tool_name,
                "fields": changed,
            })

    truncated = len(differences) > _LIST_LIMIT
    return {
        "status": "differences" if differences else "no_recorded_differences",
        "tools": differences[:_LIST_LIMIT],
        "truncated": truncated,
    }


def get_server_family(
    session,
    server_id: str,
    read_date: str | None = None,
    **kwargs,
) -> dict[str, Any]:
    if not isinstance(server_id, str) or not server_id.strip():
        raise ValueError("server_id must be a non-empty string")
    server_id = server_id.strip()

    if read_date is None:
        for alias in ("date", "as_of_date", "observation_date"):
            if alias in kwargs:
                read_date = kwargs.pop(alias)
                break
    if kwargs:
        unexpected = ", ".join(sorted(kwargs))
        raise TypeError(f"Unexpected keyword argument(s): {unexpected}")

    read_date = _parse_read_date(read_date)
    # Readings are stored per listing: every listing of a server answers with the same one's.
    server_id = reading_listing(session, server_id, _Snapshot, _Handshake, _RegistryEvent, read_date=read_date)

    target_groups = _target_groups(session, server_id, read_date)
    target_group = _choose_group(target_groups)
    target_names = sorted(set(target_group["tool_names"])) if target_group else []

    matched_groups = _matching_groups(
        session,
        server_id,
        target_names,
        read_date,
    )
    matched_server_ids = sorted({row["server_id"] for row in matched_groups})

    candidate_groups = _aggregate_groups(
        session,
        matched_server_ids,
        read_date,
    )
    groups_by_server: dict[str, list[dict[str, Any]]] = {}
    for group in candidate_groups:
        groups_by_server.setdefault(group["server_id"], []).append(group)

    selected_groups: dict[str, dict[str, Any]] = {}
    for candidate_id, groups in groups_by_server.items():
        selected = _choose_group(groups)
        if selected and set(selected["tool_names"]) == set(target_names):
            selected_groups[candidate_id] = selected

    selected_ids = sorted(selected_groups)
    all_server_ids = [server_id] + selected_ids
    detailed_rows = _latest_detailed_rows(session, all_server_ids, read_date)
    handshakes = _latest_handshakes(session, all_server_ids, read_date)
    registries = _registry_rows(session, all_server_ids)

    target_identity, identity_truncated = _identity_for(session, server_id)
    target_details = detailed_rows.get(server_id)
    target_handshake = handshakes.get(server_id)

    addresses = []
    address_truncated = False
    for candidate_id in selected_ids:
        selected = selected_groups[candidate_id]
        candidate_identity, candidate_identity_truncated = _identity_for(
            session,
            candidate_id,
        )
        candidate_details = detailed_rows.get(candidate_id)
        differences = _metadata_differences(
            target_details,
            candidate_details,
        )
        if candidate_details is None:
            differences["status"] = "not_comparable"
            differences["reason"] = (
                "Detailed and names-only observations are not compared "
                "for metadata or hashes."
            )

        tool_count = selected["tool_count"]
        lower_bound = selected["kind"] == "detailed" and tool_count == 300
        addresses.append({
            "server_id": candidate_id,
            "read_date": selected["read_date"],
            "source_kind": selected["kind"],
            "tool_count": tool_count,
            "tool_count_is_lower_bound": lower_bound,
            "identity": candidate_identity,
            "anonymous_state": _anonymous_state(handshakes.get(candidate_id)),
            "handshake": handshakes.get(candidate_id),
            "differences": differences,
        })
        identity_truncated = identity_truncated or candidate_identity_truncated

    if len(addresses) > _LIST_LIMIT:
        addresses = addresses[:_LIST_LIMIT]
        address_truncated = True

    registry_entries = []
    registry_truncated = False
    for registry_server_id in all_server_ids:
        entries = registries.get(registry_server_id, [])
        registry_entries.extend({
            "server_id": registry_server_id,
            **entry,
        } for entry in entries)
    if len(registry_entries) > _LIST_LIMIT:
        registry_entries = registry_entries[:_LIST_LIMIT]
        registry_truncated = True

    tools_truncated = len(target_names) > _LIST_LIMIT
    displayed_tools = target_names[:_LIST_LIMIT]
    target_count = target_group["tool_count"] if target_group else None
    target_lower_bound = bool(
        target_group
        and target_group["kind"] == "detailed"
        and target_count == 300
    )

    if target_group is None:
        status = "unknown"
        tool_set_status = "unknown"
    elif target_lower_bound:
        status = "ok"
        tool_set_status = "at_least_300"
    else:
        status = "ok"
        tool_set_status = "recorded"

    response_truncated = any((
        tools_truncated,
        address_truncated,
        registry_truncated,
        identity_truncated,
    ))

    return {
        "server_id": server_id,
        "status": status,
        "read_date": read_date,
        "tool_set": {
            "status": tool_set_status,
            "read_date": target_group["read_date"] if target_group else None,
            "source_kind": target_group["kind"] if target_group else None,
            "count": target_count,
            "count_is_lower_bound": target_lower_bound,
            "tools": displayed_tools,
            "truncated": tools_truncated,
        },
        "tool_names": displayed_tools,
        "family_size": len(selected_ids) + 1,
        "addresses": addresses,
        "other_addresses": addresses,
        "identity": target_identity,
        "anonymous_state": _anonymous_state(target_handshake),
        "handshake": target_handshake,
        "registry": registry_entries,
        "truncated": response_truncated,
    }


def _self_test() -> None:
    assert _parse_read_date("2026-12-28") == "2026-12-28"
    try:
        _parse_read_date("2026-02-30")
    except ValueError:
        pass
    else:
        raise AssertionError("invalid dates must be rejected")
    try:
        _parse_read_date("12/28/2026")
    except ValueError:
        pass
    else:
        raise AssertionError("non-ISO dates must be rejected")


if __name__ == "__main__":
    _self_test()
    print("PASS")