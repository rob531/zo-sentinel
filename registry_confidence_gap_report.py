# deps: sqlalchemy
"""registry_confidence_gap_report.py -- deterministic assurance-gap report over the
AssayMark server registry (mcp_server_registry).

Offline operator report (NO HTTP route): which registered agent-protocol servers
carry a verdict but weak/missing model certainty, which carry certainty but no
verdict, and which assessments have gone stale.

Two layers (mirrors vuln_link_confidence_gap_report.py / tier_confidence_divergence_report.py):
  * pure layer -- build_report(db_session_or_callable) reads ONLY
    server_id, name, verdict, confidence, last_assessed, registry_source and does
    the report maths with stdlib only (datetime, json, pathlib).
  * data seam  -- load_db_rows(db) reads the REAL app table through the REAL app
    session dependency (app.db.get_session) and the REAL model
    (app.models.McpServerRegistry).

Interface:
    build_report(db_session_or_callable) -> dict
    render_report(report: dict) -> str
    write_report(report: dict, out_path: str) -> str

The module never opens a DB connection itself (the caller injects the session),
never imports duckdb, never writes to any mcp_* table and has no import-time
side effects.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

# A verdict resting on confidence below this is treated as resting on no usable
# certainty at all. A verdict with confidence exactly at the threshold still counts
# as evidenced.
WEAK_CONFIDENCE_THRESHOLD = 0.2
# An assessment older than this (relative to the newest assessment in the data) is stale.
STALE_DAYS = 30
# Below this a stated confidence is "weak" (surfaced in the summary counts only).
LOW_CONFIDENCE_THRESHOLD = 0.5

REPORT_TITLE = "AssayMark Registry Confidence Gap Report"


# ---------------------------------------------------------------- pure helpers

def _row_get(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def _as_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if f != f:  # NaN
        return None
    return f


def _as_dt(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _iso(value: Any) -> Optional[str]:
    dt = _as_dt(value)
    return dt.isoformat() if dt else None


def _present(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


# ------------------------------------------------------------------ data seam

def load_db_rows(db: Session) -> List[Dict[str, Any]]:
    """Read the REAL registry rows (read-only) into the report's row shape."""
    rows = db.execute(
        select(McpServerRegistry.server_id,
               McpServerRegistry.name,
               McpServerRegistry.verdict,
               McpServerRegistry.confidence,
               McpServerRegistry.last_assessed,
               McpServerRegistry.registry_source)
    ).all()
    out: List[Dict[str, Any]] = []
    for sid, name, verdict, confidence, last_assessed, registry_source in rows:
        out.append({
            "server_id": str(sid or ""),
            "name": name,
            "verdict": verdict,
            "confidence": confidence,
            "last_assessed": _iso(last_assessed),
            "registry_source": registry_source,
        })
    return out


def _resolve_session(db_session_or_callable: Any) -> Any:
    """Accept a Session, or a callable returning one (the caller's seam)."""
    if db_session_or_callable is None:
        raise ValueError("a session (or a callable returning one) is required")
    if hasattr(db_session_or_callable, "execute"):
        return db_session_or_callable
    if callable(db_session_or_callable):
        resolved = db_session_or_callable()
        if hasattr(resolved, "execute"):
            return resolved
        if hasattr(resolved, "__next__"):
            return next(resolved)
    raise TypeError("expected a SQLAlchemy Session or a callable returning one")


# ----------------------------------------------------------------- pure layer

def build_report(db_session_or_callable: Any) -> Dict[str, Any]:
    """Build the assurance-gap report over the registry.

    The session/callable is injected by the caller -- this module never opens a
    DB connection itself.
    """
    session = _resolve_session(db_session_or_callable)
    rows = load_db_rows(session)

    normalised: List[Dict[str, Any]] = []
    for row in rows or []:
        confidence = _as_float(_row_get(row, "confidence"))
        normalised.append({
            "server_id": str(_row_get(row, "server_id", "") or ""),
            "name": _row_get(row, "name"),
            "verdict": _row_get(row, "verdict"),
            "confidence": confidence,
            "last_assessed": _iso(_row_get(row, "last_assessed")),
            "registry_source": _row_get(row, "registry_source"),
        })

    stamps = [r["last_assessed"] for r in normalised if r["last_assessed"]]
    reference = _as_dt(max(stamps)) if stamps else datetime.now(timezone.utc)

    verdict_without_confidence: List[Dict[str, Any]] = []
    confidence_without_verdict: List[Dict[str, Any]] = []
    stale_assessments: List[Dict[str, Any]] = []
    weak_confidence_verdicts = 0

    for r in normalised:
        sid = r["server_id"]
        has_verdict = _present(r["verdict"])
        conf = r["confidence"]

        if has_verdict and (conf is None or conf < WEAK_CONFIDENCE_THRESHOLD):
            verdict_without_confidence.append({
                "server_id": sid,
                "name": r["name"],
                "verdict": r["verdict"],
                "confidence": conf,
                "last_assessed": r["last_assessed"],
            })
        elif has_verdict and conf is not None and conf < LOW_CONFIDENCE_THRESHOLD:
            weak_confidence_verdicts += 1

        if not has_verdict and conf is not None:
            confidence_without_verdict.append({
                "server_id": sid,
                "name": r["name"],
                "confidence": conf,
                "last_assessed": r["last_assessed"],
            })

        last = _as_dt(r["last_assessed"])
        if last is None or (reference - last) > timedelta(days=STALE_DAYS):
            stale_assessments.append({
                "server_id": sid,
                "name": r["name"],
                "verdict": r["verdict"],
                "last_assessed": r["last_assessed"],
            })

    verdict_without_confidence.sort(key=lambda e: e["server_id"])
    confidence_without_verdict.sort(key=lambda e: e["server_id"])
    stale_assessments.sort(key=lambda e: e["server_id"])

    return {
        "generated_at": reference.isoformat(),
        "total_servers": len(normalised),
        "verdict_without_confidence": verdict_without_confidence,
        "confidence_without_verdict": confidence_without_verdict,
        "stale_assessments": stale_assessments,
        "summary": {
            "total_servers": len(normalised),
            "verdict_without_confidence": len(verdict_without_confidence),
            "confidence_without_verdict": len(confidence_without_verdict),
            "stale_assessments": len(stale_assessments),
            "weak_confidence_verdicts": weak_confidence_verdicts,
        },
    }


def _rows_block(title: str, headers: List[str], entries: List[Dict[str, Any]],
                fields: List[str]) -> List[str]:
    lines = [f"## {title}", "", "| " + " | ".join(headers) + " |",
             "| " + " | ".join("---" for _ in headers) + " |"]
    for e in entries:
        cells = []
        for f in fields:
            value = e.get(f)
            cells.append("" if value is None else str(value))
        lines.append("| " + " | ".join(cells) + " |")
    if not entries:
        lines.append("| " + " | ".join("-" for _ in headers) + " |")
    lines.append("")
    return lines


def render_report(report: Dict[str, Any]) -> str:
    """Render the report as a deterministic plain-text/markdown table."""
    report = report or {}
    summary = report.get("summary") or {}
    total = report.get("total_servers", summary.get("total_servers", 0))

    lines = [f"# {REPORT_TITLE}", ""]
    lines.append(f"Generated at: {report.get('generated_at') or 'unknown'}")
    lines.append(f"Total servers: {total}")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append("| bucket | count |")
    lines.append("| --- | --- |")
    for key in ("total_servers", "verdict_without_confidence",
                "confidence_without_verdict", "stale_assessments",
                "weak_confidence_verdicts"):
        lines.append(f"| {key} | {summary.get(key, 0)} |")
    lines.append("")

    lines += _rows_block(
        "Verdict without confidence",
        ["server_id", "name", "verdict", "confidence", "last_assessed"],
        report.get("verdict_without_confidence") or [],
        ["server_id", "name", "verdict", "confidence", "last_assessed"])

    lines += _rows_block(
        "Confidence without verdict",
        ["server_id", "name", "confidence", "last_assessed"],
        report.get("confidence_without_verdict") or [],
        ["server_id", "name", "confidence", "last_assessed"])

    lines += _rows_block(
        "Stale assessments",
        ["server_id", "name", "verdict", "last_assessed"],
        report.get("stale_assessments") or [],
        ["server_id", "name", "verdict", "last_assessed"])

    return "\n".join(lines) + "\n"


def write_report(report: Dict[str, Any], out_path: str) -> str:
    """Write the rendered report as a UTF-8 text file; return the path."""
    target = Path(out_path)
    if target.parent and str(target.parent):
        target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_report(report), encoding="utf-8")
    return str(target)


def main(out_path: Optional[str] = None) -> int:
    """Run the gap report against the live app DB (read-only) and print it."""
    gen = get_session()
    session = next(gen)
    try:
        report = build_report(session)
    finally:
        try:
            gen.close()
        except Exception:
            pass
    rendered = render_report(report)
    print(rendered)
    if out_path:
        print(f"written: {write_report(report, out_path)}")
    else:
        print(json.dumps(report["summary"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite via StaticPool
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpServerRegistry(server_id="srv-novc", name="No Confidence MCP",
                            registry_source="github", verdict="HIGH",
                            confidence=None,
                            last_assessed=datetime(2026, 12, 20, tzinfo=timezone.utc)))
    s.add(McpServerRegistry(server_id="srv-weak", name="Weak Confidence MCP",
                            registry_source="github", verdict="MEDIUM",
                            confidence=0.2,
                            last_assessed=datetime(2026, 12, 20, tzinfo=timezone.utc)))
    s.add(McpServerRegistry(server_id="srv-novd", name="No Verdict MCP",
                            registry_source="github", verdict=None,
                            confidence=0.9,
                            last_assessed=datetime(2026, 12, 20, tzinfo=timezone.utc)))
    s.add(McpServerRegistry(server_id="srv-stale", name="Stale MCP",
                            registry_source="github", verdict="LOW",
                            confidence=0.95,
                            last_assessed=datetime(2020, 1, 1, tzinfo=timezone.utc)))
    s.commit()

    report = build_report(s)

    assert report["total_servers"] == 4, report
    assert len(report["verdict_without_confidence"]) == 1, report
    assert report["verdict_without_confidence"][0]["server_id"] == "srv-novc", report
    assert len(report["confidence_without_verdict"]) == 1, report
    assert report["confidence_without_verdict"][0]["server_id"] == "srv-novd", report
    assert len(report["stale_assessments"]) == 1, report
    assert report["stale_assessments"][0]["server_id"] == "srv-stale", report
    assert report["summary"]["total_servers"] == 4, report
    assert report["summary"]["verdict_without_confidence"] == 1, report
    assert report["summary"]["confidence_without_verdict"] == 1, report
    assert report["summary"]["stale_assessments"] == 1, report
    assert report["generated_at"], report

    rendered = render_report(report)
    assert "AssayMark" in rendered, rendered
    assert "Total servers: 4" in rendered, rendered
    assert rendered == render_report(report), "render must be deterministic"

    # the injected seam may also be a callable returning a session
    report2 = build_report(lambda: s)
    assert report2["summary"] == report["summary"], report2

    # writing is deterministic and idempotent
    out = Path("shared/outputs/goose/registry_confidence_gap_report.txt")
    p1 = write_report(report, str(out))
    p2 = write_report(report, str(out))
    assert p1 == p2, (p1, p2)
    assert Path(p1).read_text(encoding="utf-8") == rendered

    # empty registry -> empty buckets, no crash
    s.query(McpServerRegistry).delete()
    s.commit()
    empty = build_report(s)
    assert empty["total_servers"] == 0, empty
    assert empty["verdict_without_confidence"] == [], empty
    assert empty["confidence_without_verdict"] == [], empty
    assert empty["stale_assessments"] == [], empty
    assert "AssayMark" in render_report(empty)

    s.close()
    print("PASS")
