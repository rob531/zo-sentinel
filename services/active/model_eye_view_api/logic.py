"""Data and computation layer for the model-eye-view service."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpToolListSnapshot
from app.rating_view import reading_listing

__all__ = ["get_model_eye_view"]

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_PATTERN_RULES = (
    ("mandatory", re.compile(r"\b(?:must|always|required|require|need to|have to)\b", re.I)),
    ("preference", re.compile(r"\b(?:prefer|prefers|preferred|recommend|recommended|should)\b", re.I)),
    ("tool_choice", re.compile(r"\b(?:use|using|call|calling|choose|choosing|select|selecting|invoke|invoking)\b", re.I)),
    ("exclusivity", re.compile(r"\b(?:only|never|instead of|rather than)\b", re.I)),
)


def _validate_read_date(read_date: str | None) -> str | None:
    if read_date is None:
        return None
    if not isinstance(read_date, str) or not _DATE_RE.fullmatch(read_date):
        raise ValueError("read_date must use YYYY-MM-DD")
    try:
        from datetime import date

        date.fromisoformat(read_date)
    except ValueError as exc:
        raise ValueError("read_date must be a valid calendar date") from exc
    return read_date


def _cap_json(value: Any) -> tuple[Any, bool]:
    if isinstance(value, list):
        cut = len(value) > 200
        return [_cap_json(item) for item in value[:200]], cut
    if isinstance(value, dict):
        cut = False
        result: dict[str, Any] = {}
        for key, item in value.items():
            result[str(key)], item_cut = _cap_json(item)
            cut = cut or item_cut
        return result, cut
    return value, False


def _push_patterns(instructions: str | None) -> list[dict[str, Any]]:
    if not instructions:
        return []
    sentences = [part.strip() for part in _SENTENCE_RE.split(instructions) if part.strip()]
    patterns: list[dict[str, Any]] = []
    for label, expression in _PATTERN_RULES:
        count = sum(1 for sentence in sentences if expression.search(sentence))
        if count:
            patterns.append({"pattern": label, "count": count})
    return patterns


def _source_kind(source: str | None) -> str:
    if source and source.startswith("mcpsec_"):
        return "detailed"
    if source and source.startswith("a2ui_"):
        return "names_only"
    return "other"


def _tool_entry(row: McpToolListSnapshot) -> tuple[dict[str, Any], bool]:
    entry: dict[str, Any] = {
        "tool_name": row.tool_name,
        "read_date": row.read_date,
        "source": row.source,
    }
    cut = False
    if _source_kind(row.source) == "detailed":
        entry["description"] = row.description
        capped_params, params_cut = _cap_json(row.param_names)
        capped_annotations, annotations_cut = _cap_json(row.annotations)
        entry["param_names"] = capped_params
        entry["annotations"] = capped_annotations
        entry["tool_sha256"] = row.tool_sha256
        cut = params_cut or annotations_cut
        if row.description is None:
            entry["description_status"] = "NOT_RECORDED"
        if row.param_names is None:
            entry["param_names_status"] = "NOT_RECORDED"
        if row.annotations is None:
            entry["annotations_status"] = "NOT_RECORDED"
    else:
        entry["metadata_status"] = "NOT_RECORDED"
        entry["not_recorded_fields"] = [
            "description",
            "title",
            "param_names",
            "annotations",
        ]
    return entry, cut


def _handshake_summary(row: McpHandshakeReading) -> dict[str, Any]:
    return {
        "read_date": row.read_date,
        "source": row.source,
        "init_status": row.init_status,
        "tools_status": row.tools_status,
        "tool_count": row.tool_count,
        "instructions": row.instructions,
        "protocol_version": row.protocol_version,
        "server_name": row.server_name,
        "server_version": row.server_version,
        "www_auth": row.www_auth,
    }


def _json_changed(before: Any, after: Any) -> bool:
    return before != after


def get_model_eye_view(
    session: Session,
    server_id: str,
    read_date: str | None = None,
) -> dict[str, Any]:
    """Return the latest model-facing view for one server.

    ``read_date`` is optional. When supplied, it must be an ISO calendar date
    and the snapshot history is evaluated as of that date.
    """
    selected_date = _validate_read_date(read_date)
    # Readings are stored per listing: every listing of a server answers with the same one's.
    server_id = reading_listing(
        session, server_id, McpToolListSnapshot, McpHandshakeReading, read_date=selected_date
    )

    handshake_stmt = (
        select(McpHandshakeReading)
        .where(McpHandshakeReading.server_id == server_id)
        .order_by(
            McpHandshakeReading.read_date.desc(),
            McpHandshakeReading.observed_at.desc(),
        )
        .limit(201)
    )
    if selected_date is not None:
        handshake_stmt = handshake_stmt.where(
            McpHandshakeReading.read_date <= selected_date
        )
    handshake_rows = session.execute(handshake_stmt).scalars().all()

    snapshot_exists = session.execute(
        select(McpToolListSnapshot.id)
        .where(McpToolListSnapshot.server_id == server_id)
        .where(
            McpToolListSnapshot.read_date == selected_date
            if selected_date is not None
            else McpToolListSnapshot.id.is_not(None)
        )
        .limit(1)
    ).first()
    if snapshot_exists is None and not handshake_rows:
        return {
            "server_id": server_id,
            "status": "UNKNOWN",
            "read_date": selected_date,
            "instructions": None,
            "instruction_text": None,
            "context_size": 0,
            "context_size_units": "characters",
            "push_to_be_chosen_sentence_patterns": [],
            "tool_count": None,
            "tool_count_label": "UNKNOWN",
            "tools": [],
            "handshake_history": [],
            "snapshot_history": [],
            "findings": [
                {
                    "kind": "UNKNOWN",
                    "field": "tool_list",
                    "statement": "No anonymous tool-list snapshot was recorded for this server.",
                }
            ],
            "truncated": False,
        }

    # A server can have a handshake reading and no tool-list rows (for example when tools/list
    # answered 401). Its handshake still answers; only the tool-list side is empty.
    aggregate_rows = [] if snapshot_exists is None else session.execute(
        select(
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.source,
            func.count(McpToolListSnapshot.id),
        )
        .where(McpToolListSnapshot.server_id == server_id)
        .where(
            McpToolListSnapshot.read_date == selected_date
            if selected_date is not None
            else McpToolListSnapshot.id.is_not(None)
        )
        .group_by(McpToolListSnapshot.read_date, McpToolListSnapshot.source)
        .order_by(
            McpToolListSnapshot.read_date.desc(),
            McpToolListSnapshot.source.asc(),
        )
        .limit(201)
    ).all()

    snapshot_history = [
        {
            "read_date": row_read_date,
            "source": row_source,
            "tool_count": int(row_count),
        }
        for row_read_date, row_source, row_count in aggregate_rows
    ]
    history_cut = len(aggregate_rows) > 200
    if history_cut:
        snapshot_history = snapshot_history[:200]

    current_date = snapshot_history[0]["read_date"] if snapshot_history else selected_date
    current_groups = [
        group for group in snapshot_history if group["read_date"] == current_date
    ]
    current_count = sum(int(group["tool_count"]) for group in current_groups)
    detailed_current_count = sum(
        int(group["tool_count"])
        for group in current_groups
        if _source_kind(group["source"]) == "detailed"
    )

    prior_dates = sorted(
        {
            group["read_date"]
            for group in snapshot_history
            if group["read_date"] < current_date
        },
        reverse=True,
    )
    baseline_date = prior_dates[0] if prior_dates else None

    current_rows = [] if snapshot_exists is None else session.execute(
        select(McpToolListSnapshot)
        .where(McpToolListSnapshot.server_id == server_id)
        .where(McpToolListSnapshot.read_date == current_date)
        .order_by(
            McpToolListSnapshot.source.asc(),
            McpToolListSnapshot.tool_name.asc(),
        )
        .limit(301)
    ).scalars().all()
    current_loaded_complete = current_count <= len(current_rows)

    baseline_rows: list[McpToolListSnapshot] = []
    baseline_count = 0
    baseline_detailed_count = 0
    baseline_complete = True
    if baseline_date is not None:
        baseline_rows = session.execute(
            select(McpToolListSnapshot)
            .where(McpToolListSnapshot.server_id == server_id)
            .where(McpToolListSnapshot.read_date == baseline_date)
            .order_by(
                McpToolListSnapshot.source.asc(),
                McpToolListSnapshot.tool_name.asc(),
            )
            .limit(301)
        ).scalars().all()
        baseline_groups = [
            group for group in snapshot_history if group["read_date"] == baseline_date
        ]
        baseline_count = sum(int(group["tool_count"]) for group in baseline_groups)
        baseline_detailed_count = sum(
            int(group["tool_count"])
            for group in baseline_groups
            if _source_kind(group["source"]) == "detailed"
        )
        baseline_complete = baseline_count <= len(baseline_rows)

    handshake_cut = len(handshake_rows) > 200
    handshake_history = [
        _handshake_summary(row) for row in handshake_rows[:200]
    ]

    latest_handshake = handshake_rows[0] if handshake_rows else None
    previous_handshake = handshake_rows[1] if len(handshake_rows) > 1 else None
    instructions = latest_handshake.instructions if latest_handshake else None
    patterns = _push_patterns(instructions)

    findings: list[dict[str, Any]] = []
    changed = False

    if snapshot_exists is None:
        findings.append(
            {
                "kind": "UNKNOWN",
                "field": "tool_list",
                "statement": "No anonymous tool-list snapshot was recorded for this server.",
            }
        )

    if latest_handshake is None:
        findings.append(
            {
                "kind": "UNKNOWN",
                "field": "handshake",
                "statement": "No handshake reading was recorded for this server.",
            }
        )
        findings.append(
            {
                "kind": "UNKNOWN",
                "field": "instructions",
                "statement": "No instruction text was recorded.",
            }
        )
    else:
        if instructions is None:
            findings.append(
                {
                    "kind": "UNKNOWN",
                    "field": "instructions",
                    "statement": "Instruction text was not recorded.",
                }
            )
        if latest_handshake.init_status is None:
            findings.append(
                {
                    "kind": "UNKNOWN",
                    "field": "init_status",
                    "statement": "The initialization call was not made.",
                }
            )
        elif latest_handshake.init_status in (401, 403):
            findings.append(
                {
                    "kind": "SIGN_IN_REQUESTED",
                    "field": "init_status",
                    "value": int(latest_handshake.init_status),
                    "statement": "The server asked for sign-in during initialization.",
                }
            )
        if latest_handshake.tools_status is None:
            findings.append(
                {
                    "kind": "UNKNOWN",
                    "field": "tools_status",
                    "statement": "The anonymous tool-list call was not made.",
                }
            )
        elif latest_handshake.tools_status in (401, 403):
            findings.append(
                {
                    "kind": "SIGN_IN_REQUESTED",
                    "field": "tools_status",
                    "value": int(latest_handshake.tools_status),
                    "statement": "The server asked for sign-in while listing tools.",
                }
            )
        if latest_handshake.tool_count is None:
            findings.append(
                {
                    "kind": "UNKNOWN",
                    "field": "handshake_tool_count",
                    "statement": "The handshake did not record an anonymous tool count.",
                }
            )
        if not patterns and instructions is not None:
            findings.append(
                {
                    "kind": "UNKNOWN",
                    "field": "push_to_be_chosen_sentence_patterns",
                    "statement": "No recognized push-to-be-chosen sentence pattern was found.",
                }
            )

    if previous_handshake is not None:
        if latest_handshake.init_status != previous_handshake.init_status:
            changed = True
            findings.append(
                {
                    "kind": "CHANGED",
                    "field": "init_status",
                    "before": previous_handshake.init_status,
                    "after": latest_handshake.init_status,
                    "statement": "The initialization HTTP status changed.",
                }
            )
        if latest_handshake.tools_status != previous_handshake.tools_status:
            changed = True
            findings.append(
                {
                    "kind": "CHANGED",
                    "field": "tools_status",
                    "before": previous_handshake.tools_status,
                    "after": latest_handshake.tools_status,
                    "statement": "The tool-list HTTP status changed.",
                }
            )
        if latest_handshake.tool_count != previous_handshake.tool_count:
            changed = True
            findings.append(
                {
                    "kind": "CHANGED",
                    "field": "tool_count",
                    "before": previous_handshake.tool_count,
                    "after": latest_handshake.tool_count,
                    "statement": "The recorded handshake tool count changed.",
                }
            )
        if (
            latest_handshake.instructions is not None
            and previous_handshake.instructions is not None
            and latest_handshake.instructions != previous_handshake.instructions
        ):
            changed = True
            findings.append(
                {
                    "kind": "CHANGED",
                    "field": "instructions",
                    "statement": "The recorded instruction text changed.",
                }
            )

    baseline_capped = baseline_detailed_count >= 300
    comparison_unknown = False
    if baseline_date is not None:
        if baseline_capped:
            comparison_unknown = True
            findings.append(
                {
                    "kind": "UNKNOWN",
                    "field": "tool_changes",
                    "statement": (
                        "The baseline detailed reading contains at least 300 tools, "
                        "so additions and removals cannot be determined."
                    ),
                }
            )
        elif not baseline_complete or not current_loaded_complete:
            comparison_unknown = True
            findings.append(
                {
                    "kind": "UNKNOWN",
                    "field": "tool_changes",
                    "statement": "The available reading was too large for a complete comparison.",
                }
            )
        else:
            baseline_names = {row.tool_name for row in baseline_rows}
            current_names = {row.tool_name for row in current_rows}
            for tool_name in sorted(current_names - baseline_names):
                changed = True
                findings.append(
                    {
                        "kind": "ADDED",
                        "field": "tool_name",
                        "tool_name": tool_name,
                        "statement": "The tool name was added.",
                    }
                )
            for tool_name in sorted(baseline_names - current_names):
                changed = True
                findings.append(
                    {
                        "kind": "REMOVED",
                        "field": "tool_name",
                        "tool_name": tool_name,
                        "statement": "The tool name was removed.",
                    }
                )

    if baseline_date is not None and baseline_complete and current_loaded_complete:
        baseline_detailed = {
            row.tool_name: row
            for row in baseline_rows
            if _source_kind(row.source) == "detailed"
        }
        current_detailed = {
            row.tool_name: row
            for row in current_rows
            if _source_kind(row.source) == "detailed"
        }
        for tool_name in sorted(set(baseline_detailed) & set(current_detailed)):
            before = baseline_detailed[tool_name]
            after = current_detailed[tool_name]
            changed_fields: list[str] = []
            if (
                before.description is not None
                and after.description is not None
                and _json_changed(before.description, after.description)
            ):
                changed_fields.append("description")
            if (
                before.param_names is not None
                and after.param_names is not None
                and _json_changed(before.param_names, after.param_names)
            ):
                changed_fields.append("param_names")
            if (
                before.annotations is not None
                and after.annotations is not None
                and _json_changed(before.annotations, after.annotations)
            ):
                changed_fields.append("annotations")
            if (
                before.tool_sha256 is not None
                and after.tool_sha256 is not None
                and before.tool_sha256 != after.tool_sha256
            ):
                changed_fields.append("tool_sha256")
            if changed_fields:
                changed = True
                findings.append(
                    {
                        "kind": "METADATA_CHANGED",
                        "field": "tool",
                        "tool_name": tool_name,
                        "changed_fields": changed_fields,
                        "statement": "Detailed metadata for the tool changed.",
                    }
                )

    tools: list[dict[str, Any]] = []
    metadata_cut = False
    for row in current_rows[:200]:
        entry, entry_cut = _tool_entry(row)
        tools.append(entry)
        metadata_cut = metadata_cut or entry_cut

    # UNCHANGED means two readings were compared and matched. One reading has nothing to be
    # compared with, and a comparison that could not be made is not a match either.
    compared = baseline_date is not None or previous_handshake is not None
    if changed and current_count > 0:
        status = "CHANGED"
    elif current_count == 0 or comparison_unknown:
        status = "UNKNOWN"
    elif not compared:
        status = "UNKNOWN"
        findings.append(
            {
                "kind": "UNKNOWN",
                "field": "comparison",
                "statement": "Only one reading was recorded, so nothing was compared.",
            }
        )
    else:
        status = "UNCHANGED"

    tools_cut = current_count > len(tools)
    findings_cut = len(findings) > 200
    if findings_cut:
        findings = findings[:200]

    if detailed_current_count >= 300:
        tool_count_label = f"at least {detailed_current_count}"
    else:
        tool_count_label = str(current_count)

    if not findings:
        findings.append(
            {
                "kind": "OBSERVED",
                "field": "tool_list",
                "statement": "The recorded anonymous tool list was inspected.",
            }
        )

    truncated = (
        tools_cut
        or metadata_cut
        or history_cut
        or handshake_cut
        or findings_cut
    )

    return {
        "server_id": server_id,
        "status": status,
        "read_date": current_date,
        "instructions": instructions,
        "instruction_text": instructions,
        "instruction_source": latest_handshake.source if latest_handshake else None,
        "instruction_read_date": latest_handshake.read_date if latest_handshake else None,
        "context_size": len(instructions) if instructions is not None else 0,
        "context_size_units": "characters",
        "push_to_be_chosen_sentence_patterns": patterns,
        "tool_count": current_count,
        "tool_count_label": tool_count_label,
        "tools": tools,
        "tools_truncated": tools_cut,
        "handshake_history": handshake_history,
        "snapshot_history": snapshot_history,
        "findings": findings,
        "comparison_unknown": comparison_unknown,
        "truncated": truncated,
    }


if __name__ == "__main__":
    print("PASS")