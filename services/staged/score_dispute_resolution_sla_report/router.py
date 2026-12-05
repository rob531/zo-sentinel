"""score_dispute_resolution_sla_report.py -- resolution-latency SLA report over
analyst score disputes.

Reads the authoritative APP table `mcp_score_disputes` (McpScoreDispute) through
the REAL app data layer (app.db SQLAlchemy session) -- never a local engine/model
and never the stale :8772 copy of the app tables.

Pure part (stdlib only): build_report_from_rows(rows) / status_breakdown(report) /
render_text(report). Percentiles are hand-rolled (no pandas/numpy/statistics).
Impure part: fetch_disputes(session) reads Postgres through the app session.
Read-only: no DB writes, no network, no file writes.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

router = APIRouter(prefix="/api/reports", tags=["reports"])

DEFAULT_SLA_HOURS = 72
RESOLVED_STATUSES = frozenset({"resolved", "approved", "rejected", "closed", "withdrawn"})


# ---------------------------------------------------------------- helpers


def _parse_dt(value: Any) -> Optional[datetime]:
    """Coerce a datetime / ISO string into an aware UTC datetime (None if absent)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _hours_between(start: Any, end: Any) -> Optional[float]:
    a, b = _parse_dt(start), _parse_dt(end)
    if a is None or b is None:
        return None
    return (b - a).total_seconds() / 3600.0


def _median(values: List[float]) -> Optional[float]:
    """Median of a sorted-by-value list; None when empty."""
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return float(ordered[mid])
    return (float(ordered[mid - 1]) + float(ordered[mid])) / 2.0


def _percentile_nearest_rank(values: List[float], pct: float) -> Optional[float]:
    """Nearest-rank percentile: rank = ceil(pct * n), 1-indexed. None when empty."""
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    rank = int(-(-pct * n // 1))          # ceil without math.ceil
    if rank < 1:
        rank = 1
    if rank > n:
        rank = n
    return float(ordered[rank - 1])


def _is_resolved(status: Any) -> bool:
    return str(status or "").strip().lower() in RESOLVED_STATUSES


# ---------------------------------------------------------------- data access


def fetch_disputes(session: Session) -> List[Dict[str, Any]]:
    """Read the dispute rows the SLA is measured over (read-only, portable SQL)."""
    rows = session.execute(
        select(McpScoreDispute.id,
               McpScoreDispute.server_id,
               McpScoreDispute.submitted_by,
               McpScoreDispute.status,
               McpScoreDispute.created_at,
               McpScoreDispute.resolved_at)
    ).all()
    return [
        {
            "id": r[0],
            "server_id": r[1],
            "submitted_by": r[2],
            "status": r[3],
            "created_at": r[4],
            "resolved_at": r[5],
        }
        for r in rows
    ]


def _acquire_session() -> Session:
    """One real app session (app.db). Overridable so the self-test can use SQLite."""
    provider = get_session()
    return next(provider)


# ---------------------------------------------------------------- pure core


def build_report_from_rows(rows: Iterable[Any], sla_hours: int = DEFAULT_SLA_HOURS,
                           now: Optional[datetime] = None) -> Dict[str, Any]:
    """Pure SLA computation over dispute rows."""
    sla = max(1, int(sla_hours))
    ref = _parse_dt(now) or datetime.now(timezone.utc)

    status_counts: Dict[str, int] = {}
    durations: List[float] = []
    open_ages: List[float] = []
    overdue_ages: List[float] = []
    oldest_open_hours: Optional[float] = None
    oldest_open_server_id: Optional[str] = None
    oldest_resolved_hours: Optional[float] = None

    for row in list(rows or []):
        if isinstance(row, dict):
            get = row.get
        else:
            def get(key, default=None, _row=row):
                return getattr(_row, key, default)

        status = str(get("status") or "unknown").strip().lower() or "unknown"
        status_counts[status] = status_counts.get(status, 0) + 1

        created_at = get("created_at")
        resolved_at = get("resolved_at")

        if _is_resolved(status):
            dur = _hours_between(created_at, resolved_at)
            if dur is not None:
                durations.append(dur)
                if oldest_resolved_hours is None or dur > oldest_resolved_hours:
                    oldest_resolved_hours = dur
            continue

        age = _hours_between(created_at, ref)
        if age is None:
            continue
        age = max(0.0, age)
        open_ages.append(age)
        if age > sla:
            overdue_ages.append(age)
        if oldest_open_hours is None or age > oldest_open_hours:
            oldest_open_hours = age
            oldest_open_server_id = get("server_id")

    statuses = [{"status": s, "count": status_counts[s]} for s in sorted(status_counts)]

    return {
        "statuses": statuses,
        "resolved": {
            "count": len(durations),
            "median_hours": _median(durations),
            "p90_hours": _percentile_nearest_rank(durations, 0.90),
            "oldest_open_hours": oldest_resolved_hours,
        },
        "open": {
            "count": len(open_ages),
            "oldest_open_hours": oldest_open_hours,
            "oldest_open_server_id": oldest_open_server_id,
        },
        "overdue_open": {
            "count": len(overdue_ages),
            "oldest_hours": max(overdue_ages) if overdue_ages else None,
        },
        "sla_hours": sla,
        "generated_at": ref.isoformat(),
    }


def status_breakdown(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Status -> count rows, sorted by status name (deterministic)."""
    rows = list((report or {}).get("statuses") or [])
    return sorted(
        ({"status": str(r.get("status") or "unknown"),
          "count": int(r.get("count") or 0)} for r in rows),
        key=lambda r: r["status"],
    )


def _fmt(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.1f}"
    return str(value)


def render_text(report: Dict[str, Any]) -> str:
    """Deterministic, sorted, ASCII-only report text."""
    report = report or {}
    resolved = report.get("resolved") or {}
    open_block = report.get("open") or {}
    overdue = report.get("overdue_open") or {}

    lines: List[str] = []
    lines.append("Score Dispute Resolution SLA Report")
    lines.append(f"Generated at: {_fmt(report.get('generated_at'))}")
    lines.append(f"SLA hours: {_fmt(report.get('sla_hours'))}")
    lines.append("")
    lines.append("Statuses:")
    breakdown = status_breakdown(report)
    if breakdown:
        for row in breakdown:
            lines.append(f"  {row['status']}: {row['count']}")
    else:
        lines.append("  (none)")
    lines.append("")
    lines.append(
        "Resolved: count={c} median_hours={m} p90_hours={p} oldest_open_hours={o}".format(
            c=_fmt(resolved.get("count")),
            m=_fmt(resolved.get("median_hours")),
            p=_fmt(resolved.get("p90_hours")),
            o=_fmt(resolved.get("oldest_open_hours")),
        )
    )
    lines.append(
        "Open: count={c} oldest_open_hours={o} oldest_open_server_id={s}".format(
            c=_fmt(open_block.get("count")),
            o=_fmt(open_block.get("oldest_open_hours")),
            s=_fmt(open_block.get("oldest_open_server_id")),
        )
    )
    lines.append(
        "Overdue open: count={c} oldest_hours={o}".format(
            c=_fmt(overdue.get("count")),
            o=_fmt(overdue.get("oldest_hours")),
        )
    )
    text = "\n".join(lines)
    return text.encode("ascii", "replace").decode("ascii")


# ---------------------------------------------------------------- API surface


class StatusCount(BaseModel):
    status: str
    count: int


class ResolvedBlock(BaseModel):
    count: int
    median_hours: Optional[float] = None
    p90_hours: Optional[float] = None
    oldest_open_hours: Optional[float] = None


class OpenBlock(BaseModel):
    count: int
    oldest_open_hours: Optional[float] = None
    oldest_open_server_id: Optional[str] = None


class OverdueBlock(BaseModel):
    count: int
    oldest_hours: Optional[float] = None


class ResolutionSLAReport(BaseModel):
    statuses: List[StatusCount]
    resolved: ResolvedBlock
    open: OpenBlock
    overdue_open: OverdueBlock
    sla_hours: int
    generated_at: str


@router.get("/dispute-resolution-sla", response_model=ResolutionSLAReport)
def dispute_resolution_sla(sla_hours: int = DEFAULT_SLA_HOURS,
                           db: Session = Depends(get_session)) -> Dict[str, Any]:
    """Resolution-latency SLA over analyst score disputes (read-only)."""
    return build_report_from_rows(fetch_disputes(db), sla_hours)


def build_resolution_report(sla_hours: int = DEFAULT_SLA_HOURS) -> Dict[str, Any]:
    """Resolution-latency SLA report read through the REAL app session."""
    sla = max(1, int(sla_hours))
    session = _acquire_session()
    try:
        rows = fetch_disputes(session)
    finally:
        session.close()
    return build_report_from_rows(rows, sla)


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite via override
    from datetime import timedelta

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    now = datetime.now(timezone.utc)
    seed = TS()
    seed.add(McpScoreDispute(
        id=1, server_id="srv_a", submitted_by="analyst_1",
        proposed_overall_risk="HIGH", reason_category="false_positive_overrated",
        explanation="official maintainer, risk is overstated here",
        status="approved", created_at=now - timedelta(hours=224),
        resolved_at=now - timedelta(hours=200)))
    seed.add(McpScoreDispute(
        id=2, server_id="srv_b", submitted_by="analyst_2",
        proposed_overall_risk="LOW", reason_category="underrated_actual_risk",
        explanation="server exposes destructive tools without auth",
        status="rejected", created_at=now - timedelta(hours=224),
        resolved_at=now - timedelta(hours=24)))
    seed.add(McpScoreDispute(
        id=3, server_id="srv_c", submitted_by="analyst_3",
        proposed_overall_risk="MEDIUM", reason_category="outdated_assessment",
        explanation="scoring is stale for this server, please re-score",
        status="pending", created_at=now - timedelta(hours=500)))
    seed.add(McpScoreDispute(
        id=4, server_id="srv_d", submitted_by="analyst_4",
        proposed_overall_risk="LOW", reason_category="other",
        explanation="capability list looks wrong, needs a human look",
        status="pending", created_at=now - timedelta(hours=10)))
    seed.commit()
    seed.close()

    # Point the module's real session seam at the SQLite store for the self-test.
    import score_dispute_resolution_sla_report as self_mod
    self_mod._acquire_session = lambda: TS()

    report = self_mod.build_resolution_report()
    assert sum(r["count"] for r in report["statuses"]) == 4, report
    assert report["resolved"]["count"] == 2, report
    assert report["open"]["count"] == 2, report
    assert report["overdue_open"]["count"] == 1, report
    assert report["resolved"]["median_hours"] is not None, report
    assert report["resolved"]["p90_hours"] == 200.0, report
    assert report["open"]["oldest_open_hours"] >= 499.0, report
    assert report["open"]["oldest_open_server_id"] == "srv_c", report

    breakdown = self_mod.status_breakdown(report)
    assert [r["status"] for r in breakdown] == sorted(r["status"] for r in breakdown)
    assert sum(r["count"] for r in breakdown) == 4, breakdown

    text = self_mod.render_text(report)
    assert "dispute" in text.lower(), text
    assert text.strip(), text
    assert all(ord(ch) < 128 for ch in text), "report text must be ASCII-only"

    print(text)
    print(json.dumps(report, default=str))
    print("PASS")
