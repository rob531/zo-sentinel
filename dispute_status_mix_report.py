"""dispute_status_mix_report.py -- analyst-facing mix of MCP score disputes by
status (AssayMark admin surface).

PURE-OFFLINE report primitive: the caller supplies already-fetched dispute rows
(dicts with 'status', 'reason_category', 'created_at', 'resolved_at') and gets
back a status breakdown: count / open / resolved / avg resolution hours per
status, plus the unresolved rate. No HTTP router, no DB writes, no network,
no import-time side effects -- only the standard library is used for the
computation itself.

REAL data layer: `from app.db import get_session` + `from app.models import
McpScoreDispute` (mcp_score_disputes). `fetch_dispute_rows(db)` reads those
rows through the app's own SQLAlchemy session so callers can go straight from
the live table to the report without re-declaring any model.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session  # noqa: F401  (the app data-access seam)
from app.models import McpScoreDispute

__all__ = [
    "summarize",
    "build_report",
    "fetch_dispute_rows",
    "ROW_KEYS",
]

ROW_KEYS = ("status", "reason_category", "created_at", "resolved_at")

_DISPUTE_COLUMNS = (
    "id",
    "server_id",
    "submitted_by",
    "proposed_overall_risk",
    "reason_category",
    "status",
    "created_at",
    "resolved_at",
)


def fetch_dispute_rows(db: Session) -> List[dict]:
    """Read mcp_score_disputes through the app's real ORM model -> list of dicts."""
    stmt = select(*[getattr(McpScoreDispute, c) for c in _DISPUTE_COLUMNS])
    stmt = stmt.order_by(McpScoreDispute.created_at.desc(), McpScoreDispute.id.desc())
    return [{c: getattr(row, c) for c in _DISPUTE_COLUMNS} for row in db.execute(stmt).all()]


def _parse_dt(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _row_value(row: Any, key: str) -> Any:
    if isinstance(row, dict):
        return row.get(key)
    return getattr(row, key, None)


def summarize(rows: Iterable[Any]) -> Dict[str, Any]:
    """Summarise dispute rows by status. Pure: does not mutate the input rows.

    Returns {'total': int, 'by_status': {status: {'count', 'open', 'resolved',
    'avg_resolution_hours'}}, 'unresolved_rate': float}.
    """
    rows = list(rows or [])
    counts: Dict[str, int] = defaultdict(int)
    open_counts: Dict[str, int] = defaultdict(int)
    resolved_counts: Dict[str, int] = defaultdict(int)
    hours_by_status: Dict[str, List[float]] = defaultdict(list)

    unresolved = 0
    for row in rows:
        status = str(_row_value(row, "status") or "UNKNOWN").strip() or "UNKNOWN"
        counts[status] += 1

        created = _parse_dt(_row_value(row, "created_at"))
        resolved_at = _parse_dt(_row_value(row, "resolved_at"))

        if resolved_at is not None:
            resolved_counts[status] += 1
            if created is not None:
                delta = (resolved_at - created).total_seconds() / 3600.0
                if delta < 0:
                    delta = 0.0
                hours_by_status[status].append(delta)
        else:
            open_counts[status] += 1
            unresolved += 1

    by_status: Dict[str, Dict[str, Any]] = {}
    for status in sorted(counts):
        hours = hours_by_status.get(status) or []
        by_status[status] = {
            "count": counts[status],
            "open": open_counts.get(status, 0),
            "resolved": resolved_counts.get(status, 0),
            "avg_resolution_hours": round(sum(hours) / len(hours), 4) if hours else 0.0,
        }

    total = len(rows)
    return {
        "total": total,
        "by_status": by_status,
        "unresolved_rate": round(unresolved / total, 4) if total else 0.0,
    }


def build_report(rows: Iterable[Any]) -> Dict[str, Any]:
    """Public entry point: the dispute status mix report for the given rows."""
    return summarize(rows)


def _self_test() -> int:
    base = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    rows = [
        {
            "status": "OPEN",
            "reason_category": "axis_under_scored",
            "created_at": base.isoformat(),
            "resolved_at": None,
        },
        {
            "status": "OPEN",
            "reason_category": "axis_under_scored",
            "created_at": base.isoformat(),
            "resolved_at": None,
        },
        {
            "status": "OPEN",
            "reason_category": "axis_under_scored",
            "created_at": base.isoformat(),
            "resolved_at": None,
        },
        {
            "status": "RESOLVED",
            "reason_category": "axis_under_scored",
            "created_at": base.isoformat(),
            "resolved_at": (base + timedelta(hours=48)).isoformat(),
        },
        {
            "status": "SUBMITTED",
            "reason_category": "",
            "created_at": base.isoformat(),
            "resolved_at": None,
        },
    ]

    snapshot = [dict(r) for r in rows]
    report = summarize(rows)
    assert report["total"] == 5, report
    assert report["by_status"]["OPEN"]["count"] == 3, report
    assert report["by_status"]["RESOLVED"]["avg_resolution_hours"] == 48.0, report
    assert report["unresolved_rate"] == 0.8, report
    assert summarize([])["total"] == 0, report
    assert summarize([])["unresolved_rate"] == 0.0
    assert report["by_status"]["OPEN"]["open"] == 3, report
    assert report["by_status"]["RESOLVED"]["resolved"] == 1, report
    assert report["by_status"]["SUBMITTED"]["open"] == 1, report
    assert rows == snapshot, "summarize must not mutate its input"
    assert build_report(rows)["total"] == 5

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
            reason_category="axis_under_scored",
            explanation="too harsh",
            status="pending",
            created_at=base.replace(tzinfo=None),
            resolved_at=None,
        )
    )
    s.add(
        McpScoreDispute(
            id=2,
            server_id="srv_b",
            submitted_by="analyst2",
            proposed_overall_risk="HIGH",
            reason_category="axis_under_scored",
            explanation="fixed",
            status="resolved",
            created_at=base.replace(tzinfo=None),
            resolved_at=(base + timedelta(hours=24)).replace(tzinfo=None),
        )
    )
    s.commit()

    db_rows = fetch_dispute_rows(s)
    db_report = summarize(db_rows)
    assert db_report["total"] == 2, db_report
    assert db_report["by_status"]["pending"]["open"] == 1, db_report
    assert db_report["by_status"]["resolved"]["resolved"] == 1, db_report
    assert db_report["by_status"]["resolved"]["avg_resolution_hours"] == 24.0, db_report
    s.close()

    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(_self_test())
