"""score_dispute_resolution_report.py -- analyst dispute backlog + resolution
throughput report (AssayMark admin surface).

PURE-OFFLINE report generator: the caller supplies dispute rows (shaped like
mcp_score_disputes) or a live app.db Session; this module never opens a
connection itself and never writes to the DB. No HTTP router -- it is a
reporting primitive consumed by admin tooling.

REAL data layer: `from app.db import get_session` + `from app.models import
McpScoreDispute` (mcp_score_disputes). Rows are read through the app's
SQLAlchemy session when a session is handed in.
"""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session  # noqa: F401  (the app data-access seam)
from app.models import McpScoreDispute

__all__ = [
    "build_report",
    "render_markdown",
    "main",
    "fetch_dispute_rows",
    "STALE_AFTER_DAYS",
    "OPEN_STATUSES",
    "RESOLVED_STATUSES",
]

STALE_AFTER_DAYS = 14
OPEN_STATUSES = frozenset({"pending", "open", "in_review", "review", "new"})
RESOLVED_STATUSES = frozenset(
    {"approved", "rejected", "resolved", "upheld", "overturned", "accepted", "closed"}
)

_DISPUTE_COLUMNS = (
    "id",
    "server_id",
    "submitted_by",
    "proposed_overall_risk",
    "proposed_axes",
    "reason_category",
    "explanation",
    "status",
    "admin_note",
    "created_at",
    "resolved_at",
)


def fetch_dispute_rows(db: Session) -> List[dict]:
    """Read mcp_score_disputes through the app's real ORM model -> list of dicts."""
    stmt = select(*[getattr(McpScoreDispute, c) for c in _DISPUTE_COLUMNS])
    stmt = stmt.order_by(McpScoreDispute.created_at.desc(), McpScoreDispute.id.desc())
    out: List[dict] = []
    for row in db.execute(stmt).all():
        out.append({c: getattr(row, c) for c in _DISPUTE_COLUMNS})
    return out


def _as_dict(row: Any) -> dict:
    if isinstance(row, dict):
        return dict(row)
    return {c: getattr(row, c, None) for c in _DISPUTE_COLUMNS}


def _coerce_rows(source: Any) -> List[dict]:
    """Accept a Session, an iterable of row dicts/ORM rows, or None."""
    if source is None:
        return []
    if hasattr(source, "execute"):          # a live app.db Session
        return fetch_dispute_rows(source)
    if isinstance(source, Iterable) and not isinstance(source, (str, bytes, dict)):
        return [_as_dict(r) for r in source]
    return [_as_dict(source)]


def _parse_dt(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _status_of(row: dict) -> str:
    return str(row.get("status") or "unknown").strip().lower()


def _is_resolved(status: str) -> bool:
    if status in RESOLVED_STATUSES:
        return True
    if status in OPEN_STATUSES:
        return False
    return status not in OPEN_STATUSES and status not in ("unknown", "")


def build_report(source: Any, now: Optional[datetime] = None) -> dict:
    """Build the dispute backlog / resolution-throughput report.

    source: a list of dispute-row dicts, an iterable of ORM rows, or an app.db
            Session (rows are then read from mcp_score_disputes).
    """
    rows = _coerce_rows(source)
    now = _parse_dt(now) or datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(days=STALE_AFTER_DAYS)

    by_status: Dict[str, int] = {}
    by_reason_category: Dict[str, int] = {}
    per_server: Dict[str, Dict[str, Any]] = {}
    resolution_hours: List[float] = []
    resolved_count = 0
    stale_open = 0

    for raw in rows:
        row = _as_dict(raw)
        status = _status_of(row)
        by_status[status] = by_status.get(status, 0) + 1

        reason = str(row.get("reason_category") or "unknown")
        by_reason_category[reason] = by_reason_category.get(reason, 0) + 1

        resolved = _is_resolved(status)
        if resolved:
            resolved_count += 1

        created = _parse_dt(row.get("created_at"))
        resolved_at = _parse_dt(row.get("resolved_at"))
        hours = None
        if created and resolved_at:
            hours = (resolved_at - created).total_seconds() / 3600.0
            if hours < 0:
                hours = None
        if resolved and hours is not None:
            resolution_hours.append(hours)

        is_open = not resolved
        age_hours = None
        if is_open and created:
            age_hours = (now - created).total_seconds() / 3600.0
            if created < stale_cutoff:
                stale_open += 1

        sid = str(row.get("server_id") or "unknown")
        s = per_server.setdefault(
            sid,
            {
                "server_id": sid,
                "total": 0,
                "open": 0,
                "resolved": 0,
                "stale_open": 0,
                "by_status": {},
                "median_hours_to_resolve": None,
                "oldest_open_age_hours": None,
            },
        )
        s["total"] += 1
        s["by_status"][status] = s["by_status"].get(status, 0) + 1
        if resolved:
            s["resolved"] += 1
        else:
            s["open"] += 1
            if age_hours is not None:
                prev = s["oldest_open_age_hours"]
                s["oldest_open_age_hours"] = age_hours if prev is None else max(prev, age_hours)
            if created is not None and created < stale_cutoff:
                s["stale_open"] += 1

    server_summaries = []
    for sid in sorted(per_server):
        s = per_server[sid]
        server_summaries.append(s)

    total = len(rows)
    median_hours = statistics.median(resolution_hours) if resolution_hours else None

    return {
        "generated_at": now.isoformat(),
        "total": total,
        "by_status": by_status,
        "by_reason_category": by_reason_category,
        "median_hours_to_resolve": median_hours,
        "resolution_rate": (resolved_count / total) if total else 0.0,
        "resolved": resolved_count,
        "open": total - resolved_count,
        "stale_open": stale_open,
        "servers": server_summaries,
    }


def _fmt_num(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def render_markdown(report: dict) -> str:
    """Human-readable markdown rendering of the report dict."""
    report = report or {}
    by_status = report.get("by_status") or {}
    by_reason = report.get("by_reason_category") or {}
    servers = report.get("servers") or []

    lines: List[str] = []
    lines.append("# Score dispute resolution report")
    lines.append("")
    lines.append(f"- generated_at: {report.get('generated_at')}")
    lines.append(f"- total disputes: {report.get('total', 0)}")
    lines.append(f"- resolved: {report.get('resolved', 0)}")
    lines.append(f"- open: {report.get('open', 0)}")
    lines.append(f"- resolution rate: {_fmt_num(report.get('resolution_rate'))}")
    lines.append(
        f"- median hours to resolve: {_fmt_num(report.get('median_hours_to_resolve'))}"
    )
    lines.append(f"- stale open (> {STALE_AFTER_DAYS}d): {report.get('stale_open', 0)}")
    lines.append("")
    lines.append("## Disputes by status")
    lines.append("")
    lines.append("| status | count |")
    lines.append("| --- | --- |")
    if by_status:
        for status in sorted(by_status):
            lines.append(f"| {status} | {by_status[status]} |")
    else:
        lines.append("| none | 0 |")
    lines.append("")
    lines.append("## Disputes by reason category")
    lines.append("")
    lines.append("| reason_category | count |")
    lines.append("| --- | --- |")
    if by_reason:
        for reason in sorted(by_reason):
            lines.append(f"| {reason} | {by_reason[reason]} |")
    else:
        lines.append("| none | 0 |")
    lines.append("")
    lines.append("## Per-server summary")
    lines.append("")
    lines.append("| server_id | total | open | resolved | stale_open | median_hours_to_resolve |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    if servers:
        for s in servers:
            lines.append(
                "| {sid} | {t} | {o} | {r} | {st} | {m} |".format(
                    sid=s.get("server_id"),
                    t=s.get("total", 0),
                    o=s.get("open", 0),
                    r=s.get("resolved", 0),
                    st=s.get("stale_open", 0),
                    m=_fmt_num(s.get("median_hours_to_resolve")),
                )
            )
    else:
        lines.append("| none | 0 | 0 | 0 | 0 | - |")
    lines.append("")
    return "\n".join(lines)


def main(source: Any = None) -> int:
    """CLI entry: render the markdown report for the supplied rows/session."""
    report = build_report(source)
    print(render_markdown(report))
    return 0


def _self_test() -> int:
    now = datetime.now(timezone.utc)
    synthetic = [
        {
            "id": 1,
            "server_id": "srv_a",
            "submitted_by": "analyst1",
            "proposed_overall_risk": "LOW",
            "proposed_axes": {"overall_risk": "LOW"},
            "reason_category": "false_positive_overrated",
            "explanation": "too harsh",
            "status": "approved",
            "admin_note": "ok",
            "created_at": now - timedelta(days=5),
            "resolved_at": now - timedelta(days=4),
        },
        {
            "id": 2,
            "server_id": "srv_b",
            "submitted_by": "analyst2",
            "proposed_overall_risk": "MEDIUM",
            "proposed_axes": None,
            "reason_category": "outdated_assessment",
            "explanation": "stale",
            "status": "pending",
            "admin_note": None,
            "created_at": now - timedelta(days=30),
            "resolved_at": None,
        },
        {
            "id": 3,
            "server_id": "srv_c",
            "submitted_by": "analyst3",
            "proposed_overall_risk": "HIGH",
            "proposed_axes": None,
            "reason_category": "underrated_actual_risk",
            "explanation": "fresh",
            "status": "pending",
            "admin_note": None,
            "created_at": now - timedelta(days=1),
            "resolved_at": None,
        },
    ]

    report = build_report(synthetic, now=now)
    assert report["total"] == 3, report
    assert abs(report["resolution_rate"] - 1 / 3) < 1e-9, report
    assert report["stale_open"] == 1, report
    assert report["median_hours_to_resolve"] == 24.0, report
    assert report["by_status"].get("pending") == 2, report
    assert report["by_reason_category"].get("false_positive_overrated") == 1, report
    assert len(report["servers"]) == 3, report

    md = render_markdown(report)
    assert "| status" in md, md

    empty = build_report([], now=now)
    assert empty["total"] == 0 and empty["resolution_rate"] == 0.0, empty
    assert empty["median_hours_to_resolve"] is None, empty
    assert "| status" in render_markdown(empty)

    # ---- real data layer: rows read from the app's own ORM model ----
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    eng = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(
        McpScoreDispute(
            id=1,
            server_id="srv_a",
            submitted_by="analyst1",
            proposed_overall_risk="LOW",
            reason_category="false_positive_overrated",
            explanation="too harsh",
            status="approved",
            created_at=now - timedelta(days=5),
            resolved_at=now - timedelta(days=4),
        )
    )
    s.add(
        McpScoreDispute(
            id=2,
            server_id="srv_b",
            submitted_by="analyst2",
            proposed_overall_risk="MEDIUM",
            reason_category="outdated_assessment",
            explanation="stale",
            status="pending",
            created_at=now - timedelta(days=30),
        )
    )
    s.add(
        McpScoreDispute(
            id=3,
            server_id="srv_c",
            submitted_by="analyst3",
            proposed_overall_risk="HIGH",
            reason_category="underrated_actual_risk",
            explanation="fresh",
            status="pending",
            created_at=now - timedelta(days=1),
        )
    )
    s.commit()

    db_report = build_report(s, now=now)
    assert db_report["total"] == 3, db_report
    assert abs(db_report["resolution_rate"] - 1 / 3) < 1e-9, db_report
    assert db_report["stale_open"] == 1, db_report
    assert db_report["median_hours_to_resolve"] == 24.0, db_report
    assert "| status" in render_markdown(db_report)
    s.close()

    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(_self_test())
