"""Data and computation layer for the standing-orders evaluation API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.db import get_session
from app.models import McpHandshakeReading, McpServerRegistry, McpToolListSnapshot


_MAX_ITEMS = 200
_MAX_SERVERS = 200
_MAX_SNAPSHOT_ROWS = 301


def _parse_date(value: Optional[str], field: str) -> Optional[date]:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError(f"{field} must be YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be YYYY-MM-DD")
    return parsed


def _parse_server_ids(server_id: Optional[str], server_ids: Optional[str]) -> List[str]:
    raw: List[str] = []
    for value in (server_id, server_ids):
        if not value:
            continue
        if not isinstance(value, str):
            raise ValueError("server_id must be a string")
        raw.extend(part.strip() for part in value.split(",") if part.strip())
    ordered: List[str] = []
    seen = set()
    for value in raw:
        if value not in seen:
            seen.add(value)
            ordered.append(value)
    if len(ordered) > _MAX_SERVERS:
        raise ValueError(f"at most {_MAX_SERVERS} server_id values may be requested")
    return ordered


def _parse_limit(value: Any) -> int:
    if value is None or value == "":
        return _MAX_SERVERS
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("max_servers must be an integer") from exc
    if parsed < 1 or parsed > _MAX_SERVERS:
        raise ValueError(f"max_servers must be between 1 and {_MAX_SERVERS}")
    return parsed


# Two spellings of one rule: only one of them may carry a value.
_RULE_SPELLINGS = (
    ("required_tools", "must_include_tools"),
    ("forbidden_tools", "must_not_include_tools"),
    ("allowed_init_statuses", "required_init_status"),
)
_RULE_NAMES = frozenset(name for pair in _RULE_SPELLINGS for name in pair) | {
    "required_param_names",
    "required_parameters",
    "required_description_contains",
    "forbidden_description_contains",
    "required_annotations",
    "required_hints",
    "min_tool_count",
    "max_tool_count",
}
_WRAPPERS = ("rules", "rule_set")


def _rule_set(rules: Optional[Mapping[str, Any]], rule_set: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    if rules is not None and not isinstance(rules, Mapping):
        raise ValueError("rules must be an object")
    if rule_set is not None and not isinstance(rule_set, Mapping):
        raise ValueError("rule_set must be an object")
    if rules is not None and rule_set is not None:
        raise ValueError("provide either rules or rule_set, not both")
    selected = rules if rules is not None else rule_set
    if selected is None:
        return {}
    wrapper = next((name for name in _WRAPPERS if name in selected), None)
    while wrapper is not None:
        siblings = sorted(str(key) for key in selected if key != wrapper)
        if siblings:
            raise ValueError(f"unexpected keys beside {wrapper}: {', '.join(siblings)}")
        selected = selected[wrapper]
        if not isinstance(selected, Mapping):
            raise ValueError(f"{wrapper} must be an object")
        wrapper = next((name for name in _WRAPPERS if name in selected), None)

    unknown = sorted(str(key) for key in selected if key not in _RULE_NAMES)
    if unknown:
        raise ValueError(
            f"unknown rules: {', '.join(unknown)}; known rules: {', '.join(sorted(_RULE_NAMES))}"
        )
    result = dict(selected)
    for pair in _RULE_SPELLINGS:
        given = [name for name in pair if result.get(name) is not None]
        if len(given) > 1:
            raise ValueError(f"{given[0]} and {given[1]} are the same rule: provide one of them")
        for name in pair:
            if name in result and result[name] is None:
                del result[name]
    return result


def _server_candidates(session: Session, requested: Sequence[str], limit: int) -> Tuple[List[str], bool]:
    if requested:
        # Session repair 2026-12-30: return the (ids, truncated) pair, not list(a, b).
        return list(requested[:limit]), len(requested) > limit

    registry_ids = session.execute(
        select(McpServerRegistry.server_id)
        .order_by(McpServerRegistry.server_id)
        .limit(limit + 1)
    ).scalars().all()
    snapshot_ids = session.execute(
        select(McpToolListSnapshot.server_id)
        .group_by(McpToolListSnapshot.server_id)
        .order_by(McpToolListSnapshot.server_id)
        .limit(limit + 1)
    ).scalars().all()
    candidates = sorted(set(registry_ids) | set(snapshot_ids))
    return candidates[:limit], len(candidates) > limit


def _read_dates(
    session: Session,
    server_ids: Sequence[str],
    cutoff: Optional[date],
) -> Dict[str, List[str]]:
    if not server_ids:
        return {}

    ranking = func.row_number().over(
        partition_by=McpToolListSnapshot.server_id,
        order_by=McpToolListSnapshot.read_date.desc(),
    )
    counted = (
        select(
            McpToolListSnapshot.server_id.label("server_id"),
            McpToolListSnapshot.read_date.label("read_date"),
            func.count().label("tool_count"),
            ranking.label("date_rank"),
        )
        .where(McpToolListSnapshot.server_id.in_(server_ids))
        .group_by(McpToolListSnapshot.server_id, McpToolListSnapshot.read_date)
    )
    if cutoff is not None:
        counted = counted.where(McpToolListSnapshot.read_date <= cutoff.isoformat())
    counted_subquery = counted.subquery()

    rows = session.execute(
        select(counted_subquery)
        .where(counted_subquery.c.date_rank <= 2)
        .order_by(
            counted_subquery.c.server_id,
            counted_subquery.c.date_rank,
        )
    ).mappings().all()

    dates: Dict[str, List[str]] = {}
    for row in rows:
        dates.setdefault(str(row["server_id"]), []).append(str(row["read_date"]))

    # A handshake newer than the newest tool list is the newest reading: judge that one.
    newest_handshakes = (
        select(McpHandshakeReading.server_id, func.max(McpHandshakeReading.read_date))
        .where(McpHandshakeReading.server_id.in_(server_ids))
        .group_by(McpHandshakeReading.server_id)
    )
    if cutoff is not None:
        newest_handshakes = newest_handshakes.where(
            McpHandshakeReading.read_date <= cutoff.isoformat()
        )
    for server_id, newest in session.execute(newest_handshakes).all():
        listed = dates.get(str(server_id), [])
        if not listed or str(newest) > listed[0]:
            dates[str(server_id)] = [str(newest), *listed[:1]]
    return dates


def _date_filter(
    model: Any,
    server_dates: Mapping[str, Sequence[str]],
) -> Optional[Any]:
    clauses = []
    for server_id, dates in server_dates.items():
        for read_date in dates:
            clauses.append(
                and_(
                    model.server_id == server_id,
                    model.read_date == read_date,
                )
            )
    return or_(*clauses) if clauses else None


def _snapshot_rows(
    session: Session,
    server_dates: Mapping[str, Sequence[str]],
) -> List[McpToolListSnapshot]:
    # Session repair 2026-12-30: the filter must be built on the aliased model that the
    # query selects from; built on the base model it produced a cartesian product.
    ranked_model = aliased(McpToolListSnapshot)
    condition = _date_filter(ranked_model, server_dates)
    if condition is None:
        return []

    rank = func.row_number().over(
        partition_by=(ranked_model.server_id, ranked_model.read_date),
        order_by=ranked_model.tool_name,
    )
    inner = (
        select(ranked_model, rank.label("row_rank"))
        .where(condition)
        .subquery()
    )
    statement = (
        select(ranked_model)
        .join(inner, ranked_model.id == inner.c.id)
        .where(inner.c.row_rank <= _MAX_SNAPSHOT_ROWS)
        .order_by(
            ranked_model.server_id,
            ranked_model.read_date,
            ranked_model.tool_name,
        )
    )
    return list(session.execute(statement).scalars().all())


def _handshake_rows(
    session: Session,
    server_dates: Mapping[str, Sequence[str]],
) -> List[McpHandshakeReading]:
    condition = _date_filter(McpHandshakeReading, server_dates)
    if condition is None:
        return []
    statement = (
        select(McpHandshakeReading)
        .where(condition)
        .order_by(
            McpHandshakeReading.server_id,
            McpHandshakeReading.read_date,
        )
    )
    return list(session.execute(statement).scalars().all())


def _json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, set):
        return sorted(value)
    return value


def _snapshot_evidence(row: McpToolListSnapshot) -> Dict[str, Any]:
    return {
        "id": int(row.id),
        "server_id": row.server_id,
        "read_date": row.read_date,
        "source": row.source,
        "tool_name": row.tool_name,
        "title": row.title,
        "description": row.description,
        "param_names": _json_value(row.param_names),
        "annotations": _json_value(row.annotations),
        "tool_sha256": row.tool_sha256,
        "observed_at": _json_value(row.observed_at),
    }


def _handshake_evidence(row: McpHandshakeReading) -> Dict[str, Any]:
    return {
        "id": int(row.id),
        "server_id": row.server_id,
        "read_date": row.read_date,
        "init_status": row.init_status,
        "tools_status": row.tools_status,
        "protocol_version": row.protocol_version,
        "server_name": row.server_name,
        "server_version": row.server_version,
        "instructions": row.instructions,
        "capabilities": _json_value(row.capabilities),
        "www_auth": row.www_auth,
        "tool_count": row.tool_count,
        "tools_sha256": row.tools_sha256,
        "source": row.source,
        "observed_at": _json_value(row.observed_at),
    }


def _is_detailed(row: McpToolListSnapshot) -> bool:
    return bool(row.source and row.source.startswith("mcpsec_"))


def _tool_maps(rows: Iterable[McpToolListSnapshot]) -> Dict[str, McpToolListSnapshot]:
    result: Dict[str, McpToolListSnapshot] = {}
    for row in rows:
        if not _is_detailed(row) or row.tool_name not in result:
            result[row.tool_name] = row
    return result


def _names(rows: Iterable[McpToolListSnapshot]) -> set[str]:
    return {row.tool_name for row in rows if row.tool_name is not None}


def _complete_name_set(rows: Sequence[McpToolListSnapshot]) -> bool:
    # Session repair 2026-12-30: a reading cut by this module's own row cap is not a
    # complete name set, so it must not produce ADDED or REMOVED findings.
    # No rows means no list was recorded for the reading, not an empty list.
    if not rows or len(rows) >= _MAX_SNAPSHOT_ROWS:
        return False
    if any(row.source and row.source.startswith("a2ui_") for row in rows):
        return True
    return len(rows) < 300


def _finding(status: str, message: str, **details: Any) -> Dict[str, Any]:
    item: Dict[str, Any] = {"status": status, "message": message}
    item.update(details)
    return item


def _as_names(value: Any, field: str) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, Iterable):
        raise ValueError(f"{field} must be a list")
    names = list(value)
    if not all(isinstance(item, str) for item in names):
        raise ValueError(f"{field} must contain strings")
    return names


def _check(
    checks: List[Dict[str, Any]],
    status: str,
    rule: str,
    message: str,
    **details: Any,
) -> None:
    item: Dict[str, Any] = {"status": status, "rule": rule, "message": message}
    item.update(details)
    checks.append(item)


def _mapping_rules(
    rules: Mapping[str, Any],
    names: Sequence[str],
) -> Dict[str, Any]:
    for name in names:
        if name in rules and not isinstance(rules[name], Mapping):
            raise ValueError(f"rule {name} must be an object")
    return {name: rules[name] for name in names if name in rules}


def _required_param_names(value: Any, field: str) -> List[str]:
    if isinstance(value, str):
        return [value]
    return _as_names(value, field)


def _apply_rules(
    rules: Mapping[str, Any],
    latest_rows: Sequence[McpToolListSnapshot],
    latest_handshake: Optional[McpHandshakeReading],
    complete_names: bool,
    checks: List[Dict[str, Any]],
) -> None:
    required = _as_names(
        rules.get("required_tools", rules.get("must_include_tools")),
        "required_tools",
    )
    forbidden = _as_names(
        rules.get("forbidden_tools", rules.get("must_not_include_tools")),
        "forbidden_tools",
    )
    available = _names(latest_rows)

    for tool_name in required:
        if tool_name in available:
            _check(checks, "PASS", "required_tools", "required tool is present", tool_name=tool_name)
        elif complete_names:
            _check(checks, "FAIL", "required_tools", "required tool is absent", tool_name=tool_name)
        else:
            _check(checks, "UNKNOWN", "required_tools", "tool list is truncated or was not recorded", tool_name=tool_name)

    for tool_name in forbidden:
        if tool_name in available:
            _check(checks, "FAIL", "forbidden_tools", "forbidden tool is present", tool_name=tool_name)
        elif complete_names:
            _check(checks, "PASS", "forbidden_tools", "forbidden tool is absent", tool_name=tool_name)
        else:
            _check(checks, "UNKNOWN", "forbidden_tools", "tool list is truncated or was not recorded", tool_name=tool_name)

    def tool_row(rule: str, tool: str) -> Optional[McpToolListSnapshot]:
        # A rule maps tool names to what is required of that tool; the rule's own
        # name is never a tool. A tool with no row is absent or unrecorded.
        row = next((item for item in latest_rows if item.tool_name == tool), None)
        if row is None:
            _check(
                checks,
                "FAIL" if complete_names else "UNKNOWN",
                rule,
                "tool is absent",
                tool_name=tool,
            )
        return row

    param_rules = _mapping_rules(
        rules,
        [
            "required_param_names",
            "required_parameters",
        ],
    )
    for field, per_tool in param_rules.items():
        for tool, configured in per_tool.items():
            required_params = _required_param_names(configured, field)
            row = tool_row(field, tool)
            if row is None:
                continue
            if not _is_detailed(row) or row.param_names is None:
                _check(checks, "UNKNOWN", field, "parameters were not recorded", tool_name=tool)
                continue
            actual = row.param_names if isinstance(row.param_names, list) else list(row.param_names)
            missing = [name for name in required_params if name not in actual]
            _check(
                checks,
                "FAIL" if missing else "PASS",
                field,
                "required parameters are missing" if missing else "required parameters are present",
                tool_name=tool,
                missing=missing[:_MAX_ITEMS],
            )

    description_rules = _mapping_rules(
        rules,
        [
            "required_description_contains",
            "forbidden_description_contains",
        ],
    )
    for field, per_tool in description_rules.items():
        for tool, configured in per_tool.items():
            if not isinstance(configured, str):
                raise ValueError(f"rule {field} must map tools to strings")
            row = tool_row(field, tool)
            if row is None:
                continue
            if not _is_detailed(row) or row.description is None:
                _check(checks, "UNKNOWN", field, "description was not recorded", tool_name=tool)
                continue
            present = configured in row.description
            if field == "required_description_contains":
                status = "PASS" if present else "FAIL"
            else:
                status = "FAIL" if present else "PASS"
            _check(checks, status, field, "description rule evaluated", tool_name=tool)

    annotation_rules = _mapping_rules(
        rules,
        [
            "required_annotations",
            "required_hints",
        ],
    )
    for field, per_tool in annotation_rules.items():
        for tool, configured in per_tool.items():
            row = tool_row(field, tool)
            if row is None:
                continue
            if not _is_detailed(row) or row.annotations is None:
                _check(checks, "UNKNOWN", field, "annotations were not recorded", tool_name=tool)
                continue
            annotations = row.annotations if isinstance(row.annotations, Mapping) else {}
            if isinstance(configured, Mapping):
                missing = [key for key in configured if annotations.get(key) != configured[key]]
            else:
                missing = [] if annotations else ["*"]
            _check(
                checks,
                "FAIL" if missing else "PASS",
                field,
                "required annotations are missing" if missing else "required annotations are present",
                tool_name=tool,
                missing=missing[:_MAX_ITEMS],
            )

    statuses = rules.get("allowed_init_statuses", rules.get("required_init_status"))
    if statuses is not None:
        if isinstance(statuses, int):
            statuses = [statuses]
        if isinstance(statuses, str) or not isinstance(statuses, Iterable):
            raise ValueError("allowed_init_statuses must be a list")
        statuses = list(statuses)
        # A status is an HTTP code: a whole number, or its text form. Not a bool.
        if not all(
            isinstance(item, str) or (isinstance(item, int) and not isinstance(item, bool))
            for item in statuses
        ):
            raise ValueError("allowed_init_statuses must contain status codes")
        try:
            expected = {int(item) for item in statuses}
        except ValueError:
            raise ValueError("allowed_init_statuses must contain status codes") from None
        actual = latest_handshake.init_status if latest_handshake is not None else None
        if actual is None:
            _check(checks, "UNKNOWN", "allowed_init_statuses", "handshake status was not recorded")
        else:
            _check(
                checks,
                "PASS" if int(actual) in expected else "FAIL",
                "allowed_init_statuses",
                "handshake status rule evaluated",
                actual=int(actual),
            )

    for field, comparison in (
        ("min_tool_count", lambda actual, expected: actual >= expected),
        ("max_tool_count", lambda actual, expected: actual <= expected),
    ):
        if field not in rules:
            continue
        expected = rules[field]
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise ValueError(f"{field} must be an integer")
        actual = latest_handshake.tool_count if latest_handshake is not None else None
        if actual is None:
            _check(checks, "UNKNOWN", field, "tool count was not recorded")
        else:
            _check(
                checks,
                "PASS" if comparison(int(actual), expected) else "FAIL",
                field,
                "tool count rule evaluated",
                actual=int(actual),
            )


def _changes(
    previous_rows: Sequence[McpToolListSnapshot],
    latest_rows: Sequence[McpToolListSnapshot],
) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    if not previous_rows:
        return findings

    previous_names = _names(previous_rows)
    latest_names = _names(latest_rows)
    previous_complete = _complete_name_set(previous_rows)
    latest_complete = _complete_name_set(latest_rows)

    if previous_complete:
        for tool_name in sorted(latest_names - previous_names):
            findings.append(
                _finding("ADDED", "tool name was added", tool_name=tool_name)
            )
    if latest_complete:
        for tool_name in sorted(previous_names - latest_names):
            findings.append(
                _finding("REMOVED", "tool name was removed", tool_name=tool_name)
            )

    previous_detailed = _tool_maps(previous_rows)
    latest_detailed = _tool_maps(latest_rows)
    for tool_name in sorted(set(previous_detailed) & set(latest_detailed)):
        old = previous_detailed[tool_name]
        new = latest_detailed[tool_name]
        # Session repair 2026-12-30: a names-only row carries no details, and its hash
        # covers the name alone, so it cannot be compared with a detailed row.
        if not _is_detailed(old) or not _is_detailed(new):
            continue
        fields = (
            ("description", old.description, new.description),
            ("param_names", old.param_names, new.param_names),
            ("annotations", old.annotations, new.annotations),
            ("tool_sha256", old.tool_sha256, new.tool_sha256),
        )
        for field, old_value, new_value in fields:
            if old_value is not None and new_value is not None and old_value != new_value:
                findings.append(
                    _finding(
                        "CHANGED",
                        f"{field} changed",
                        tool_name=tool_name,
                        field=field,
                    )
                )
    return findings


def _evaluate_server(
    server_id: str,
    dates: Sequence[str],
    snapshot_rows: Sequence[McpToolListSnapshot],
    handshake_rows: Sequence[McpHandshakeReading],
    rules: Mapping[str, Any],
) -> Dict[str, Any]:
    latest_date = dates[0] if dates else None
    previous_date = dates[1] if len(dates) > 1 else None
    latest_rows = [row for row in snapshot_rows if row.read_date == latest_date]
    previous_rows = [row for row in snapshot_rows if row.read_date == previous_date]
    latest_handshakes = [row for row in handshake_rows if row.read_date == latest_date]
    previous_handshakes = [row for row in handshake_rows if row.read_date == previous_date]
    latest_handshake = latest_handshakes[-1] if latest_handshakes else None

    checks: List[Dict[str, Any]] = []
    findings = _changes(previous_rows, latest_rows)
    complete_names = _complete_name_set(latest_rows)
    _apply_rules(rules, latest_rows, latest_handshake, complete_names, checks)

    if not latest_rows and not checks:
        status = "UNKNOWN"
    elif any(item["status"] in {"ADDED", "REMOVED", "CHANGED"} for item in findings):
        status = "CHANGED"
    elif any(item["status"] == "FAIL" for item in checks):
        status = "FAIL"
    elif any(item["status"] == "UNKNOWN" for item in checks):
        status = "UNKNOWN"
    elif checks:
        status = "PASS"
    else:
        status = "UNCHANGED"

    evidence_rows = list(previous_rows) + list(latest_rows)
    evidence_handshakes = list(previous_handshakes) + list(latest_handshakes)
    truncated = len(evidence_rows) > _MAX_ITEMS or len(evidence_handshakes) > _MAX_ITEMS
    if len(checks) > _MAX_ITEMS or len(findings) > _MAX_ITEMS:
        truncated = True

    return {
        "server_id": server_id,
        "status": status,
        "verdict": status,
        "passed": status in {"PASS", "UNCHANGED"},
        "latest_read_date": latest_date,
        "previous_read_date": previous_date,
        "checks": checks[:_MAX_ITEMS],
        "findings": findings[:_MAX_ITEMS],
        "evidence": {
            "tool_snapshots": [
                _snapshot_evidence(row) for row in evidence_rows[:_MAX_ITEMS]
            ],
            "handshakes": [
                _handshake_evidence(row) for row in evidence_handshakes[:_MAX_ITEMS]
            ],
        },
        "truncated": truncated,
    }


def get_standing_orders_eval(
    session: Session,
    server_id: Optional[str] = None,
    server_ids: Optional[str] = None,
    read_date: Optional[str] = None,
    as_of: Optional[str] = None,
    date_value: Optional[str] = None,
    rules: Optional[Mapping[str, Any]] = None,
    rule_set: Optional[Mapping[str, Any]] = None,
    max_servers: Any = _MAX_SERVERS,
) -> Dict[str, Any]:
    """Evaluate the latest recorded standing-order evidence for requested servers."""
    requested = _parse_server_ids(server_id, server_ids)
    cutoff_values = [value for value in (read_date, as_of, date_value) if value not in (None, "")]
    if len(set(cutoff_values)) > 1:
        raise ValueError("date query parameters disagree")
    cutoff = _parse_date(cutoff_values[0] if cutoff_values else None, "read_date")
    limit = _parse_limit(max_servers)
    selected_rules = _rule_set(rules, rule_set)

    candidates, candidates_truncated = _server_candidates(session, requested, limit)
    dates = _read_dates(session, candidates, cutoff)
    snapshots = _snapshot_rows(session, dates)
    handshakes = _handshake_rows(session, dates)

    snapshots_by_server: Dict[str, List[McpToolListSnapshot]] = {}
    for row in snapshots:
        snapshots_by_server.setdefault(row.server_id, []).append(row)
    handshakes_by_server: Dict[str, List[McpHandshakeReading]] = {}
    for row in handshakes:
        handshakes_by_server.setdefault(row.server_id, []).append(row)

    results = [
        _evaluate_server(
            server_id,
            dates.get(server_id, []),
            snapshots_by_server.get(server_id, []),
            handshakes_by_server.get(server_id, []),
            selected_rules,
        )
        for server_id in candidates
    ]

    truncated = candidates_truncated
    if len(results) > _MAX_ITEMS:
        results = results[:_MAX_ITEMS]
        truncated = True
    if any(result["truncated"] for result in results):
        truncated = True

    if results:
        statuses = {result["status"] for result in results}
        if "CHANGED" in statuses:
            overall = "CHANGED"
        elif "FAIL" in statuses:
            overall = "FAIL"
        elif "UNKNOWN" in statuses:
            overall = "UNKNOWN"
        elif "PASS" in statuses:
            overall = "PASS"
        else:
            overall = "UNCHANGED"
    else:
        overall = "UNKNOWN"

    response: Dict[str, Any] = {
        "status": overall,
        "read_date": cutoff.isoformat() if cutoff is not None else None,
        "servers": results,
        "truncated": truncated,
    }
    if len(results) == 1:
        response["server_id"] = results[0]["server_id"]
        response["result"] = results[0]["status"]
    return response


if __name__ == "__main__":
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
    local_session = sessionmaker(bind=engine)

    with local_session() as session:
        session.add(
            McpToolListSnapshot(
                id=1,
                server_id="standing-test",
                read_date="2026-12-17",
                tool_name="alpha",
                title=None,
                description="alpha tool",
                param_names=["value"],
                annotations={"hint": "present"},
                tool_sha256="a" * 64,
                source="mcpsec_test",
            )
        )
        session.add(
            McpToolListSnapshot(
                id=2,
                server_id="standing-test",
                read_date="2026-12-23",
                tool_name="beta",
                title=None,
                description=None,
                param_names=None,
                annotations=None,
                tool_sha256="b" * 64,
                source="a2ui_test",
            )
        )
        session.add(
            McpHandshakeReading(
                id=1,
                server_id="standing-test",
                read_date="2026-12-23",
                init_status=200,
                tools_status=200,
                tool_count=2,
                source="a2ui_test",
            )
        )
        session.commit()

    local_app = FastAPI()

    @local_app.post("/evaluate")
    def local_evaluate(
        server_id: str | None = None,
        db=Depends(get_session),
    ):
        return get_standing_orders_eval(db, server_id=server_id)

    def override_session():
        with local_session() as db:
            yield db

    local_app.dependency_overrides[get_session] = override_session
    with TestClient(local_app) as client:
        response = client.post("/evaluate", params={"server_id": "missing-server"})
        assert response.status_code == 200
        payload = response.json()
        assert payload["servers"][0]["status"] == "UNKNOWN"
    print("PASS")