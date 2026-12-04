"""freshness_surface_sla_report.py -- grade every freshness surface against its SLA.

Reads the real `freshness_stats` table (app.models.FreshnessStat) through the
app SQLAlchemy session (app.db) and grades each surface:

    OK    -- inside both bounds (payload age and recompute cost under the SLA)
    STALE -- the payload is OLDER than its SLA (consumers read old data)
    SLOW  -- the recompute took LONGER than its SLA

The grading logic is a pure function over the rows; the read path is the real
app data layer. No network, no writes, no file output.

    build_sla_report(sla_seconds=None, *, db=None, now=None) -> dict
    stale_only(report) -> list[dict]
    render_text(report) -> str
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal, get_session  # noqa: F401  (the real data layer)
from app.models import FreshnessStat

# Built-in SLA map (seconds). Unknown surfaces fall back to UNKNOWN_SLA_SECONDS.
DEFAULT_SLA_SECONDS: Dict[str, int] = {
    "server_registry": 900,
    "llm_axis_scores": 3600,
    "ask_corpus": 7200,
}
UNKNOWN_SLA_SECONDS = 3600

STATUS_OK = "OK"
STATUS_STALE = "STALE"
STATUS_SLOW = "SLOW"


def _naive_utc(value: Optional[datetime]) -> Optional[datetime]:
    """Any timestamp -> naive UTC datetime (the repo's tz-naive PG convention)."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            value = datetime.fromisoformat(text)
        except ValueError:
            return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _sla_for(surface: str, sla_seconds: Dict[str, int]) -> int:
    try:
        return int(sla_seconds.get(surface, UNKNOWN_SLA_SECONDS))
    except (TypeError, ValueError):
        return UNKNOWN_SLA_SECONDS


def _payload_keys(payload: Any) -> List[str]:
    """Top-level keys of the JSON payload column; [] when there is no payload."""
    if payload is None:
        return []
    if isinstance(payload, dict):
        return sorted(str(k) for k in payload.keys())
    if isinstance(payload, (bytes, bytearray)):
        try:
            payload = payload.decode("utf-8")
        except UnicodeDecodeError:
            return []
    if isinstance(payload, str):
        try:
            decoded = json.loads(payload)
        except (TypeError, ValueError):
            return []
        if isinstance(decoded, dict):
            return sorted(str(k) for k in decoded.keys())
        return []
    return []


def _read_rows(session: Session) -> List[Any]:
    stmt = select(
        FreshnessStat.surface,
        FreshnessStat.payload,
        FreshnessStat.computed_at,
        FreshnessStat.compute_seconds,
    ).order_by(FreshnessStat.surface.asc())
    return list(session.execute(stmt).all())


def build_sla_report(sla_seconds: Optional[Dict[str, int]] = None,
                     *,
                     db: Optional[Session] = None,
                     now: Optional[datetime] = None) -> dict:
    """Grade every freshness surface against its SLA.

    sla_seconds: optional override map (surface -> seconds). Merged over the
        built-in DEFAULT_SLA_SECONDS; unknown surfaces use 3600s.
    db: optional session; when omitted the app session factory is used.
    now: reference instant for the age computation (defaults to UTC now).
    """
    merged: Dict[str, int] = dict(DEFAULT_SLA_SECONDS)
    for k, v in (sla_seconds or {}).items():
        try:
            merged[str(k)] = int(v)
        except (TypeError, ValueError):
            continue

    reference = _naive_utc(now) or _utc_now()

    owns_session = db is None
    session = db if db is not None else SessionLocal()
    try:
        rows = _read_rows(session)
    finally:
        if owns_session:
            session.close()

    surfaces: List[Dict[str, Any]] = []
    for surface, payload, computed_at, compute_seconds in rows:
        name = str(surface or "")
        sla = _sla_for(name, merged)
        stamp = _naive_utc(computed_at)
        age_seconds: Optional[float] = None
        if stamp is not None:
            age_seconds = round((reference - stamp).total_seconds(), 3)
        cost: Optional[float] = None
        if compute_seconds is not None:
            try:
                cost = round(float(compute_seconds), 3)
            except (TypeError, ValueError):
                cost = None

        if age_seconds is not None and age_seconds > sla:
            status = STATUS_STALE
        elif cost is not None and cost > sla:
            status = STATUS_SLOW
        else:
            status = STATUS_OK

        surfaces.append({
            "surface": name,
            "computed_at": stamp.isoformat() if stamp is not None else None,
            "compute_seconds": cost,
            "age_seconds": age_seconds,
            "sla_seconds": sla,
            "status": status,
            "payload_keys": _payload_keys(payload),
        })

    surfaces.sort(key=lambda s: s["surface"])
    return {
        "surfaces": surfaces,
        "stale_surfaces": [s for s in surfaces if s["status"] == STATUS_STALE],
        "slow_surfaces": [s for s in surfaces if s["status"] == STATUS_SLOW],
        "generated_at": reference.isoformat(),
    }


def stale_only(report: dict) -> List[dict]:
    """Only the STALE surfaces of a report."""
    if not report:
        return []
    return [s for s in report.get("surfaces", []) if s.get("status") == STATUS_STALE]


def render_text(report: dict) -> str:
    """Deterministic, sorted, ASCII-only report text."""
    report = report or {}
    surfaces = sorted(report.get("surfaces", []),
                       key=lambda s: str(s.get("surface") or ""))
    stale = [s for s in surfaces if s.get("status") == STATUS_STALE]
    slow = [s for s in surfaces if s.get("status") == STATUS_SLOW]
    lines = [
        "Freshness surface SLA report",
        "generated_at: %s" % (report.get("generated_at") or ""),
        "surfaces: %d  stale: %d  slow: %d" % (len(surfaces), len(stale), len(slow)),
    ]
    for s in surfaces:
        lines.append(
            "  surface=%s status=%s age_seconds=%s compute_seconds=%s sla_seconds=%s keys=%d"
            % (s.get("surface") or "",
               s.get("status") or "",
               s.get("age_seconds"),
               s.get("compute_seconds"),
               s.get("sla_seconds"),
               len(s.get("payload_keys") or [])))
    return "\n".join(lines)


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite session override
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = _utc_now()
    session = TS()
    session.add(FreshnessStat(surface="fresh_surface", payload={"rows": 12},
                              computed_at=now, compute_seconds=1.5))
    session.add(FreshnessStat(surface="stale_surface", payload={"rows": 3},
                              computed_at=now.replace(microsecond=0) - __import__("datetime").timedelta(hours=2),
                              compute_seconds=2.0))
    session.add(FreshnessStat(surface="slow_surface", payload={"status": "ok"},
                              computed_at=now, compute_seconds=5000.0))
    session.commit()

    sla = {"fresh_surface": 3600, "stale_surface": 3600, "slow_surface": 3600}
    report = build_sla_report(sla, db=session, now=now)

    statuses = [s["status"] for s in report["surfaces"]]
    assert statuses.count(STATUS_STALE) == 1, report
    assert statuses.count(STATUS_SLOW) == 1, report
    assert statuses.count(STATUS_OK) == 1, report

    only_stale = stale_only(report)
    assert len(only_stale) == 1, report
    assert only_stale[0]["surface"] == "stale_surface", report

    for s in report["surfaces"]:
        assert isinstance(s["payload_keys"], list), s

    # Edge case: a NULL payload yields an empty key list, and a surface with
    # no compute_seconds is not judged SLOW.
    session.add(FreshnessStat(surface="null_payload_surface", payload=None,
                              computed_at=now, compute_seconds=None))
    session.commit()
    report2 = build_sla_report(sla, db=session, now=now)
    nulls = [s for s in report2["surfaces"] if s["surface"] == "null_payload_surface"]
    assert len(nulls) == 1 and nulls[0]["payload_keys"] == [], report2
    assert nulls[0]["status"] == STATUS_OK, report2

    text = render_text(report)
    assert text and "surface" in text, text
    text.encode("ascii")  # ASCII-only by contract
    assert render_text(report) == text  # deterministic

    print(text)
    print(json.dumps(report, sort_keys=True))
    print("PASS")
