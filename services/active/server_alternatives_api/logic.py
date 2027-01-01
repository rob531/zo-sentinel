"""logic.py -- evidence-only alternative-server computation over the app ORM."""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session, aliased

from app.db import get_session
from app.identity import canonical_map, identity_ids
from app.models import (
    McpHandshakeReading,
    McpRegistryEvent,
    McpServerRegistry,
    McpToolListSnapshot,
    McpUnauthAccess,
)
from app.rating_view import pool_safe_canonical, reading_listing

__all__ = ["get_server_alternatives"]

UNKNOWN = "UNKNOWN"
MAX_ITEMS = 200
MATCHES_PER_SERVER = 3
REGISTRY_OBSERVATIONS_PER_SERVER = 1
CAPABILITY_KEYS_PER_SERVER = 10
DETAILED_READ_LIMIT = 300
# Listings are read before they are merged into servers, so read past the page size.
CANDIDATE_READ_LIMIT = MAX_ITEMS * 2 + 1


def _validate_read_date(read_date: Optional[str]) -> Optional[str]:
    if read_date is None:
        return None
    if not isinstance(read_date, str) or len(read_date) != 10:
        raise ValueError("read_date must be a valid YYYY-MM-DD string")
    try:
        parsed = date.fromisoformat(read_date)
    except ValueError as exc:
        raise ValueError("read_date must be a valid YYYY-MM-DD string") from exc
    if parsed.isoformat() != read_date:
        raise ValueError("read_date must be a valid YYYY-MM-DD string")
    return read_date


def _source_kind(source: Optional[str]) -> str:
    if isinstance(source, str) and source.startswith("mcpsec_"):
        return "detailed"
    if isinstance(source, str) and source.startswith("a2ui_"):
        return "names_only"
    return "unknown"


def _kind_expression():
    return case(
        (McpToolListSnapshot.source.like("mcpsec_%"), "detailed"),
        (McpToolListSnapshot.source.like("a2ui_%"), "names_only"),
        else_="unknown",
    )


def _json_value(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _annotations(value: Any) -> Optional[Dict[str, Any]]:
    decoded = _json_value(value)
    return decoded if isinstance(decoded, dict) else None


def _param_names(value: Any) -> Optional[List[str]]:
    decoded = _json_value(value)
    if not isinstance(decoded, (list, tuple)):
        return None
    names: List[str] = []
    for item in decoded:
        if not isinstance(item, str) or not item.strip():
            return None
        names.append(item.strip())
    return sorted(names)


def _stored_text_equal(left: Any, right: Any) -> Any:
    if not isinstance(left, str) or not isinstance(right, str):
        return UNKNOWN
    if not left.strip() or not right.strip():
        return UNKNOWN
    return " ".join(left.split()) == " ".join(right.split())


def _detail_comparison(
    target_source: Optional[str],
    alternative_source: Optional[str],
    target_description: Any,
    alternative_description: Any,
    target_params: Any,
    alternative_params: Any,
    target_annotations: Any,
    alternative_annotations: Any,
    target_hash: Any,
    alternative_hash: Any,
) -> Any:
    if _source_kind(target_source) != "detailed" or _source_kind(alternative_source) != "detailed":
        return "NOT_COMPARABLE"

    target_param_list = _param_names(target_params)
    alternative_param_list = _param_names(alternative_params)
    target_annotation_map = _annotations(target_annotations)
    alternative_annotation_map = _annotations(alternative_annotations)

    if target_param_list is None or alternative_param_list is None:
        params_equal: Any = UNKNOWN
    else:
        params_equal = target_param_list == alternative_param_list

    if target_annotation_map is None or alternative_annotation_map is None:
        annotations_equal: Any = UNKNOWN
    else:
        annotations_equal = target_annotation_map == alternative_annotation_map

    if (
        not isinstance(target_hash, str)
        or not target_hash.strip()
        or not isinstance(alternative_hash, str)
        or not alternative_hash.strip()
    ):
        hashes_equal: Any = UNKNOWN
    else:
        hashes_equal = target_hash.strip().lower() == alternative_hash.strip().lower()

    return {
        "stored_description_text_equal": _stored_text_equal(
            target_description, alternative_description
        ),
        "parameter_names_equal": params_equal,
        "annotations_equal": annotations_equal,
        "tool_hash_equal": hashes_equal,
        "scope": "stored detailed-row fields only; descriptions may be truncated",
    }


def _bounded_string(value: Any, limit: int = 256) -> Tuple[str, bool]:
    if value is None:
        return UNKNOWN, False
    text = str(value)
    if not text.strip():
        return UNKNOWN, False
    if len(text) > limit:
        return text[:limit], True
    return text, False


def _iso(value: Any) -> str:
    if value is None:
        return UNKNOWN
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _server_metadata(session: Session, server_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    if not server_ids:
        return {}
    rows = session.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.url,
            McpServerRegistry.registry_source,
        ).where(McpServerRegistry.server_id.in_(server_ids))
    ).all()
    result: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        name, name_cut = _bounded_string(row.name, 256)
        url, url_cut = _bounded_string(row.url, 256)
        source, source_cut = _bounded_string(row.registry_source, 64)
        result[row.server_id] = {
            "server_id": row.server_id,
            "name": name,
            "url": url,
            "registry_source": source,
            "metadata_truncated": name_cut or url_cut or source_cut,
        }
    return result


def _unknown_metadata(server_id: str) -> Dict[str, Any]:
    return {
        "server_id": server_id,
        "name": UNKNOWN,
        "url": UNKNOWN,
        "registry_source": UNKNOWN,
        "metadata_truncated": False,
    }


def _handshake_payload(row: Any) -> Tuple[Dict[str, Any], bool]:
    if row is None:
        return (
            {
                "status": UNKNOWN,
                "read_date": UNKNOWN,
                "source": UNKNOWN,
                "init_status": UNKNOWN,
                "tools_status": UNKNOWN,
                "tool_count": UNKNOWN,
                "protocol_version": UNKNOWN,
                "instructions_recorded": UNKNOWN,
                "instructions_char_count": UNKNOWN,
                "capability_keys": UNKNOWN,
                "capabilities_truncated": False,
                "www_auth_present": UNKNOWN,
            },
            False,
        )

    capabilities = _annotations(row.capabilities)
    if capabilities is None:
        capability_keys: Any = UNKNOWN
        capability_truncated = False
    else:
        keys = sorted(str(key) for key in capabilities.keys())
        capability_truncated = len(keys) > CAPABILITY_KEYS_PER_SERVER
        capability_keys = [key[:64] for key in keys[:CAPABILITY_KEYS_PER_SERVER]]

    instructions = row.instructions
    if instructions is None:
        instructions_recorded: Any = UNKNOWN
        instructions_length: Any = UNKNOWN
    else:
        instructions_recorded = True
        instructions_length = len(instructions) if isinstance(instructions, str) else UNKNOWN

    protocol_version, _ = _bounded_string(row.protocol_version, 64)
    source, _ = _bounded_string(row.source, 64)
    init_status = int(row.init_status) if row.init_status is not None else UNKNOWN
    tools_status = int(row.tools_status) if row.tools_status is not None else UNKNOWN
    tool_count = int(row.tool_count) if row.tool_count is not None else UNKNOWN
    www_auth_present = UNKNOWN if row.www_auth is None else bool(str(row.www_auth).strip())

    return (
        {
            "status": "KNOWN",
            "read_date": row.read_date or UNKNOWN,
            "source": source,
            "init_status": init_status,
            "tools_status": tools_status,
            "tool_count": tool_count,
            "protocol_version": protocol_version,
            "instructions_recorded": instructions_recorded,
            "instructions_char_count": instructions_length,
            "capability_keys": capability_keys,
            "capabilities_truncated": capability_truncated,
            "www_auth_present": www_auth_present,
        },
        capability_truncated,
    )


def _latest_handshakes(session: Session, server_ids: List[str]) -> Dict[str, Tuple[Dict[str, Any], bool]]:
    if not server_ids:
        return {}
    latest = (
        select(
            McpHandshakeReading.server_id.label("server_id"),
            func.max(McpHandshakeReading.read_date).label("read_date"),
        )
        .where(McpHandshakeReading.server_id.in_(server_ids))
        .group_by(McpHandshakeReading.server_id)
        .subquery()
    )
    rows = session.execute(
        select(McpHandshakeReading)
        .join(
            latest,
            and_(
                McpHandshakeReading.server_id == latest.c.server_id,
                McpHandshakeReading.read_date == latest.c.read_date,
            ),
        )
        .where(McpHandshakeReading.server_id.in_(server_ids))
    ).scalars().all()
    result: Dict[str, Tuple[Dict[str, Any], bool]] = {}
    for row in rows:
        result[row.server_id] = _handshake_payload(row)
    return result


def _unauth_access(session: Session, server_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    if not server_ids:
        return {}
    rows = session.execute(
        select(
            McpUnauthAccess.server_id,
            McpUnauthAccess.unauth_access,
            McpUnauthAccess.source,
            McpUnauthAccess.updated_at,
        ).where(McpUnauthAccess.server_id.in_(server_ids))
    ).all()
    result: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        status, _ = _bounded_string(row.unauth_access, 64)
        source, _ = _bounded_string(row.source, 64)
        result[row.server_id] = {
            "status": status,
            "source": source,
            "updated_at": _iso(row.updated_at),
        }
    return result


def _registry_observations(
    session: Session, server_ids: List[str]
) -> Tuple[Dict[str, List[Dict[str, str]]], Dict[str, bool]]:
    if not server_ids:
        return {}, {}

    counts = session.execute(
        select(McpRegistryEvent.server_id, func.count(McpRegistryEvent.id))
        .where(McpRegistryEvent.server_id.in_(server_ids))
        .group_by(McpRegistryEvent.server_id)
    ).all()
    truncated = {server_id: int(count) > REGISTRY_OBSERVATIONS_PER_SERVER for server_id, count in counts}

    ranked = (
        select(
            McpRegistryEvent.server_id.label("server_id"),
            McpRegistryEvent.registry_name.label("registry_name"),
            McpRegistryEvent.version.label("version"),
            McpRegistryEvent.ecosystem.label("ecosystem"),
            McpRegistryEvent.package.label("package"),
            McpRegistryEvent.registry_type.label("registry_type"),
            McpRegistryEvent.source.label("source"),
            McpRegistryEvent.observed_at.label("observed_at"),
            McpRegistryEvent.published_at.label("published_at"),
            func.row_number()
            .over(
                partition_by=McpRegistryEvent.server_id,
                order_by=(McpRegistryEvent.observed_at.desc(), McpRegistryEvent.registry_name.asc()),
            )
            .label("position"),
        )
        .where(McpRegistryEvent.server_id.in_(server_ids))
        .subquery()
    )
    rows = session.execute(
        select(ranked)
        .where(ranked.c.position <= REGISTRY_OBSERVATIONS_PER_SERVER)
        .order_by(ranked.c.server_id)
        .limit(len(server_ids) * REGISTRY_OBSERVATIONS_PER_SERVER)
    ).all()

    observations: Dict[str, List[Dict[str, str]]] = {}
    for row in rows:
        registry_name, registry_name_cut = _bounded_string(row.registry_name, 128)
        version, version_cut = _bounded_string(row.version, 64)
        ecosystem, ecosystem_cut = _bounded_string(row.ecosystem, 32)
        package, package_cut = _bounded_string(row.package, 128)
        registry_type, registry_type_cut = _bounded_string(row.registry_type, 32)
        source, source_cut = _bounded_string(row.source, 32)
        truncated[row.server_id] = truncated.get(row.server_id, False) or any(
            (registry_name_cut, version_cut, ecosystem_cut, package_cut, registry_type_cut, source_cut)
        )
        observations.setdefault(row.server_id, []).append(
            {
                "registry_name": registry_name,
                "version": version,
                "ecosystem": ecosystem,
                "package": package,
                "registry_type": registry_type,
                "source": source,
                "observed_at": _iso(row.observed_at),
                "published_at": _iso(row.published_at),
            }
        )
    return observations, truncated


def _latest_snapshot_date(session: Session, server_id: str) -> Optional[str]:
    value = session.execute(
        select(func.max(McpToolListSnapshot.read_date)).where(
            McpToolListSnapshot.server_id == server_id
        )
    ).scalar_one_or_none()
    return str(value) if value is not None else None


def _tool_list_summary(session: Session, server_id: str, read_date: str) -> Dict[str, Any]:
    kind_expression = _kind_expression()
    counts = session.execute(
        select(kind_expression, func.count(McpToolListSnapshot.id))
        .where(
            McpToolListSnapshot.server_id == server_id,
            McpToolListSnapshot.read_date == read_date,
        )
        .group_by(kind_expression)
    ).all()
    by_kind = {str(kind): int(count) for kind, count in counts}
    observed_rows = sum(by_kind.values())
    if observed_rows == 0:
        return {
            "status": UNKNOWN,
            "read_date": read_date,
            "tool_count": UNKNOWN,
            "observed_rows": UNKNOWN,
            "observed_detailed_rows": UNKNOWN,
            "observed_names_only_rows": UNKNOWN,
            "observed_other_source_rows": UNKNOWN,
            "detailed_rows_are_lower_bound": UNKNOWN,
            "source_kinds": UNKNOWN,
        }

    detailed_rows = by_kind.get("detailed", 0)
    names_only_rows = by_kind.get("names_only", 0)
    other_rows = by_kind.get("unknown", 0)
    lower_bound = detailed_rows >= DETAILED_READ_LIMIT
    tool_count: Any = "AT_LEAST_300" if lower_bound else observed_rows
    source_kinds = [kind for kind in ("detailed", "names_only", "unknown") if by_kind.get(kind, 0)]
    return {
        "status": "KNOWN",
        "read_date": read_date,
        "tool_count": tool_count,
        "observed_rows": observed_rows,
        "observed_detailed_rows": detailed_rows,
        "observed_names_only_rows": names_only_rows,
        "observed_other_source_rows": other_rows,
        "detailed_rows_are_lower_bound": lower_bound,
        "source_kinds": source_kinds,
    }


def _candidate_match_counts(
    session: Session, server_id: str, read_date: str
) -> List[Tuple[str, int]]:
    target_names = (
        select(McpToolListSnapshot.tool_name.label("tool_name"))
        .where(
            McpToolListSnapshot.server_id == server_id,
            McpToolListSnapshot.read_date == read_date,
            McpToolListSnapshot.tool_name.is_not(None),
            func.trim(McpToolListSnapshot.tool_name) != "",
        )
        .distinct()
        .subquery()
    )
    latest_dates = (
        select(
            McpToolListSnapshot.server_id.label("server_id"),
            func.max(McpToolListSnapshot.read_date).label("latest_date"),
        )
        .group_by(McpToolListSnapshot.server_id)
        .subquery()
    )
    match_count = func.count(func.distinct(McpToolListSnapshot.tool_name)).label("match_count")
    rows = session.execute(
        select(McpToolListSnapshot.server_id, match_count)
        .join(
            latest_dates,
            and_(
                McpToolListSnapshot.server_id == latest_dates.c.server_id,
                McpToolListSnapshot.read_date == latest_dates.c.latest_date,
            ),
        )
        .join(target_names, McpToolListSnapshot.tool_name == target_names.c.tool_name)
        # Another listing of the same server is not an alternative to it.
        .where(McpToolListSnapshot.server_id.not_in([server_id, *identity_ids(session, server_id)]))
        .group_by(McpToolListSnapshot.server_id)
        .order_by(match_count.desc(), McpToolListSnapshot.server_id.asc())
        .limit(CANDIDATE_READ_LIMIT)
    ).all()
    return [(str(row[0]), int(row[1])) for row in rows]


def _one_per_server(session: Session, rows: List[Tuple[str, int]]) -> List[Tuple[str, int]]:
    """Merge candidate listings of one server into one row, so a server is offered once.

    The listing kept is the canonical when it is a candidate, else the listing with the most
    matches (then the lowest id). A listing that pool_safe_canonical keeps apart from its
    canonical stays its own row. Sorted as the query sorts: matches, then id."""
    canon = canonical_map(session, [server_id for server_id, _ in rows])
    groups: Dict[str, List[Tuple[str, int]]] = {}
    for server_id, count in rows:
        key = canon.get(server_id, server_id)
        if key != server_id and pool_safe_canonical(session, server_id) != key:
            key = server_id
        groups.setdefault(key, []).append((server_id, count))
    merged = []
    for key, members in groups.items():
        own = [m for m in members if m[0] == key]
        merged.append(own[0] if own else sorted(members, key=lambda m: (-m[1], m[0]))[0])
    return sorted(merged, key=lambda m: (-m[1], m[0]))


def _candidate_latest_detail_counts(session: Session, server_ids: List[str]) -> Dict[str, int]:
    if not server_ids:
        return {}
    latest_dates = (
        select(
            McpToolListSnapshot.server_id.label("server_id"),
            func.max(McpToolListSnapshot.read_date).label("latest_date"),
        )
        .where(McpToolListSnapshot.server_id.in_(server_ids))
        .group_by(McpToolListSnapshot.server_id)
        .subquery()
    )
    rows = session.execute(
        select(McpToolListSnapshot.server_id, func.count(McpToolListSnapshot.id))
        .join(
            latest_dates,
            and_(
                McpToolListSnapshot.server_id == latest_dates.c.server_id,
                McpToolListSnapshot.read_date == latest_dates.c.latest_date,
            ),
        )
        .where(
            McpToolListSnapshot.server_id.in_(server_ids),
            McpToolListSnapshot.source.like("mcpsec_%"),
        )
        .group_by(McpToolListSnapshot.server_id)
    ).all()
    return {str(server_id): int(count) for server_id, count in rows}


def _candidate_match_rows(
    session: Session, server_id: str, read_date: str, candidate_ids: List[str]
) -> Dict[str, List[Dict[str, Any]]]:
    if not candidate_ids:
        return {}

    target_names = (
        select(McpToolListSnapshot.tool_name.label("tool_name"))
        .where(
            McpToolListSnapshot.server_id == server_id,
            McpToolListSnapshot.read_date == read_date,
            McpToolListSnapshot.tool_name.is_not(None),
            func.trim(McpToolListSnapshot.tool_name) != "",
        )
        .distinct()
        .subquery()
    )
    latest_dates = (
        select(
            McpToolListSnapshot.server_id.label("server_id"),
            func.max(McpToolListSnapshot.read_date).label("latest_date"),
        )
        .where(McpToolListSnapshot.server_id.in_(candidate_ids))
        .group_by(McpToolListSnapshot.server_id)
        .subquery()
    )
    candidate = aliased(McpToolListSnapshot)
    target = aliased(McpToolListSnapshot)
    ranked = (
        select(
            candidate.server_id.label("candidate_id"),
            candidate.read_date.label("candidate_read_date"),
            candidate.tool_name.label("tool_name"),
            candidate.source.label("candidate_source"),
            candidate.description.label("candidate_description"),
            candidate.param_names.label("candidate_params"),
            candidate.annotations.label("candidate_annotations"),
            candidate.tool_sha256.label("candidate_hash"),
            target.source.label("target_source"),
            target.description.label("target_description"),
            target.param_names.label("target_params"),
            target.annotations.label("target_annotations"),
            target.tool_sha256.label("target_hash"),
            func.row_number()
            .over(partition_by=candidate.server_id, order_by=candidate.tool_name.asc())
            .label("position"),
        )
        .select_from(candidate)
        .join(
            latest_dates,
            and_(
                candidate.server_id == latest_dates.c.server_id,
                candidate.read_date == latest_dates.c.latest_date,
            ),
        )
        .join(target_names, candidate.tool_name == target_names.c.tool_name)
        .join(
            target,
            and_(
                target.server_id == server_id,
                target.read_date == read_date,
                target.tool_name == candidate.tool_name,
            ),
        )
        .where(candidate.server_id.in_(candidate_ids))
        .subquery()
    )
    rows = session.execute(
        select(ranked)
        .where(ranked.c.position <= MATCHES_PER_SERVER)
        .order_by(ranked.c.candidate_id, ranked.c.tool_name)
        .limit(len(candidate_ids) * MATCHES_PER_SERVER)
    ).all()

    result: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        result.setdefault(row.candidate_id, []).append(
            {
                "tool_name": row.tool_name,
                "candidate_read_date": row.candidate_read_date,
                "candidate_source": row.candidate_source,
                "candidate_description": row.candidate_description,
                "candidate_params": row.candidate_params,
                "candidate_annotations": row.candidate_annotations,
                "candidate_hash": row.candidate_hash,
                "target_source": row.target_source,
                "target_description": row.target_description,
                "target_params": row.target_params,
                "target_annotations": row.target_annotations,
                "target_hash": row.target_hash,
            }
        )
    return result


def _format_match(row: Dict[str, Any], lower_bound: bool) -> Dict[str, Any]:
    name, _ = _bounded_string(row["tool_name"], 256)
    target_kind = _source_kind(row["target_source"])
    candidate_kind = _source_kind(row["candidate_source"])
    return {
        "tool_name": name,
        "basis": "exact_tool_name",
        "target_source_kind": target_kind,
        "alternative_source_kind": candidate_kind,
        "details_comparison": _detail_comparison(
            row["target_source"],
            row["candidate_source"],
            row["target_description"],
            row["candidate_description"],
            row["target_params"],
            row["candidate_params"],
            row["target_annotations"],
            row["candidate_annotations"],
            row["target_hash"],
            row["candidate_hash"],
        ),
        "matching_count_is_lower_bound": lower_bound,
    }


def get_server_alternatives(
    session: Session,
    server_id: str,
    read_date: Optional[str] = None,
) -> dict:
    """Find servers with exact tool-name overlap; compare only recorded evidence."""
    if not isinstance(server_id, str) or not server_id.strip():
        raise ValueError("server_id is required")
    validated_date = _validate_read_date(read_date)
    # Readings are stored per listing: every listing of a server answers with the same one's.
    server_id = reading_listing(session, server_id, McpToolListSnapshot, read_date=validated_date)
    target_date = validated_date or _latest_snapshot_date(session, server_id)
    if target_date is None:
        return {
            "server_id": server_id,
            "status": UNKNOWN,
            "read_date": UNKNOWN,
            "tool_list": {
                "status": UNKNOWN,
                "read_date": UNKNOWN,
                "tool_count": UNKNOWN,
                "observed_rows": UNKNOWN,
                "source_kinds": UNKNOWN,
            },
            "match_status": UNKNOWN,
            "match_basis": "exact tool-name overlap only; this is not a semantic equivalence test",
            "alternatives": [],
            "truncated": False,
        }

    tool_list = _tool_list_summary(session, server_id, target_date)
    if tool_list["status"] == UNKNOWN:
        return {
            "server_id": server_id,
            "status": UNKNOWN,
            "read_date": target_date,
            "tool_list": tool_list,
            "match_status": UNKNOWN,
            "match_basis": "exact tool-name overlap only; this is not a semantic equivalence test",
            "alternatives": [],
            "truncated": False,
        }

    listing_rows = _candidate_match_counts(session, server_id, target_date)
    candidate_rows = _one_per_server(session, listing_rows)
    candidates_truncated = len(candidate_rows) > MAX_ITEMS or len(listing_rows) >= CANDIDATE_READ_LIMIT
    candidate_rows = candidate_rows[:MAX_ITEMS]
    candidate_ids = [candidate_id for candidate_id, _ in candidate_rows]
    detail_counts = _candidate_latest_detail_counts(session, candidate_ids)
    match_rows = _candidate_match_rows(session, server_id, target_date, candidate_ids)

    all_server_ids = [server_id] + candidate_ids
    metadata = _server_metadata(session, all_server_ids)
    handshakes = _latest_handshakes(session, all_server_ids)
    access = _unauth_access(session, all_server_ids)
    registry_observations, registry_truncated = _registry_observations(session, all_server_ids)

    def handshake_for(item_server_id: str) -> Dict[str, Any]:
        return handshakes.get(item_server_id, (_handshake_payload(None)[0], False))[0]

    def access_for(item_server_id: str) -> Dict[str, Any]:
        return access.get(
            item_server_id,
            {"status": UNKNOWN, "source": UNKNOWN, "updated_at": UNKNOWN},
        )

    def registry_for(item_server_id: str) -> Any:
        return registry_observations.get(item_server_id, UNKNOWN)

    truncated = candidates_truncated or any(registry_truncated.values())
    if any(flag for _, flag in handshakes.values()):
        truncated = True

    target_metadata = metadata.get(server_id, _unknown_metadata(server_id))
    target_handshake = handshake_for(server_id)
    target_registry_truncated = registry_truncated.get(server_id, False)
    target = {
        **target_metadata,
        "handshake": target_handshake,
        "unauth_access": access_for(server_id),
        "registry_observations": registry_for(server_id),
        "registry_observations_truncated": target_registry_truncated,
    }

    alternatives: List[Dict[str, Any]] = []
    target_list_lower_bound = bool(tool_list["detailed_rows_are_lower_bound"])
    for candidate_id, count in candidate_rows:
        candidate_matches = match_rows.get(candidate_id, [])
        candidate_detail_lower_bound = detail_counts.get(candidate_id, 0) >= DETAILED_READ_LIMIT
        match_lower_bound = target_list_lower_bound or candidate_detail_lower_bound
        formatted_matches = [
            _format_match(row, match_lower_bound) for row in candidate_matches[:MATCHES_PER_SERVER]
        ]
        matches_truncated = count > len(formatted_matches)
        candidate_metadata = metadata.get(candidate_id, _unknown_metadata(candidate_id))
        candidate_registry_truncated = registry_truncated.get(candidate_id, False)
        truncated = truncated or matches_truncated or candidate_metadata["metadata_truncated"]
        truncated = truncated or candidate_registry_truncated
        alternatives.append(
            {
                **candidate_metadata,
                "read_date": candidate_matches[0]["candidate_read_date"] if candidate_matches else UNKNOWN,
                "matching_tool_count": count,
                "matching_tool_count_is_lower_bound": match_lower_bound,
                "matched_tools": formatted_matches,
                "matched_tools_truncated": matches_truncated,
                "handshake": handshake_for(candidate_id),
                "unauth_access": access_for(candidate_id),
                "registry_observations": registry_for(candidate_id),
                "registry_observations_truncated": candidate_registry_truncated,
            }
        )

    if target_metadata["metadata_truncated"]:
        truncated = True

    return {
        "server_id": server_id,
        "status": "KNOWN",
        "read_date": target_date,
        "match_status": "EXACT_NAME_MATCHES_FOUND" if alternatives else "NO_EXACT_TOOL_NAME_MATCH_OBSERVED",
        "match_basis": "exact tool-name overlap only; this is not a semantic equivalence test",
        "tool_list": tool_list,
        "target": target,
        "alternatives": alternatives,
        "registry_observation_scope": (
            "one selected row per server from data containing one latest version per registry name; "
            "not a publish history"
        ),
        "truncated": bool(truncated),
    }


if __name__ == "__main__":
    assert _validate_read_date("2026-12-28") == "2026-12-28"
    assert _source_kind("mcpsec_read") == "detailed"
    assert _source_kind("a2ui_read") == "names_only"
    assert _source_kind(None) == "unknown"
    assert _stored_text_equal(None, None) == UNKNOWN
    assert _detail_comparison(
        "mcpsec_read", "a2ui_read", "description", None, ["q"], None,
        {"readOnlyHint": True}, None, "a" * 64, "b" * 64,
    ) == "NOT_COMPARABLE"
    print("PASS")
