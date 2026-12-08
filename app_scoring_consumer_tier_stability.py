"""app_scoring_consumer_tier_stability.py -- per-server risk-tier stability over time.

Pure scoring consumer: it measures how volatile a server's published risk tier is
across scoring runs. `compute_tier_stability(rows)` groups rows into scoring runs
by (server_id, scored_at), derives each run's tier with the canonical thresholds
(overall_risk p_top >= 0.75 -> HIGH, >= 0.50 -> MEDIUM, else LOW) and reports the
number of tier transitions, the distinct tiers seen and the observed window.

Rows are {server_id, axis_name, p_top, scored_at}. The module also exposes
`load_tier_stability_rows(db, ...)` which reads the REAL app data layer
(app.db.get_session / app.models.McpLlmAxisScore) and returns rows in that shape.

No DB writes, no network, no import-time side effects.
"""
from __future__ import annotations

import datetime
import math
import statistics
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

# Tier thresholds (mirrored from app_scoring_consumer_risk_tier_map.py).
HIGH_THRESHOLD = 0.75
MEDIUM_THRESHOLD = 0.50

OVERALL_AXIS = "overall_risk"

TIERS = ("HIGH", "MEDIUM", "LOW")


def _to_datetime(value: Any) -> Optional[datetime.datetime]:
    """Parse an ISO-8601 string / datetime into an aware UTC datetime, or None."""
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        dt = value
    else:
        text = str(value).strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.datetime.fromisoformat(text)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _to_float(value: Any) -> Optional[float]:
    """Coerce to a finite float, or None when unusable."""
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return f


def tier_from_p_top(p_top: Any) -> str:
    """HIGH / MEDIUM / LOW from an overall_risk p_top value."""
    f = _to_float(p_top)
    if f is None:
        return "UNKNOWN"
    if f >= HIGH_THRESHOLD:
        return "HIGH"
    if f >= MEDIUM_THRESHOLD:
        return "MEDIUM"
    return "LOW"


def _run_tier(run_rows: List[dict]) -> Optional[str]:
    """Tier of one scoring run: the overall_risk p_top, else the median axis p_top."""
    overall = [_to_float(r.get("p_top")) for r in run_rows
               if r.get("axis_name") == OVERALL_AXIS]
    overall = [v for v in overall if v is not None]
    if overall:
        return tier_from_p_top(statistics.median(overall))
    others = [_to_float(r.get("p_top")) for r in run_rows]
    others = [v for v in others if v is not None]
    if not others:
        return None
    return tier_from_p_top(statistics.median(others))


def compute_tier_stability(rows: list[dict]) -> dict:
    """{server_id: {stability, transitions, distinct_tiers, runs, window_days}}.

    Rows are {server_id, axis_name, p_top, scored_at}. Rows sharing a
    (server_id, scored_at) form one scoring run; runs are ordered by scored_at.
    stability = 1.0 - transitions / max(1, runs - 1).
    """
    grouped: Dict[str, Dict[str, List[dict]]] = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        sid = row.get("server_id")
        if not sid:
            continue
        runs = grouped.setdefault(str(sid), {})
        runs.setdefault(str(row.get("scored_at") or ""), []).append(row)

    out: Dict[str, dict] = {}
    for sid, runs in grouped.items():
        ordered: List[tuple] = []
        for key, run_rows in runs.items():
            dt = _to_datetime(run_rows[0].get("scored_at"))
            tier = _run_tier(run_rows)
            if tier is None or dt is None:
                continue
            ordered.append((dt, tier))
        if not ordered:
            continue
        ordered.sort(key=lambda item: item[0])

        tiers = [tier for _, tier in ordered]
        transitions = sum(1 for i in range(1, len(tiers)) if tiers[i] != tiers[i - 1])
        distinct = len(set(tiers))
        runs_count = len(tiers)
        stability = 1.0 - transitions / max(1, runs_count - 1)
        stability = round(min(1.0, max(0.0, stability)), 6)
        window_seconds = (ordered[-1][0] - ordered[0][0]).total_seconds()
        window_days = int(window_seconds // 86400)

        out[sid] = {
            "stability": stability,
            "transitions": transitions,
            "distinct_tiers": distinct,
            "runs": runs_count,
            "window_days": window_days,
        }
    return out


def load_tier_stability_rows(db: Session, server_ids: Optional[Iterable[str]] = None,
                             since: Optional[datetime.datetime] = None) -> List[dict]:
    """Read stored axis scores from the REAL app data layer as stability rows."""
    stmt = select(McpLlmAxisScore)
    ids = [str(s) for s in server_ids] if server_ids else None
    if ids:
        stmt = stmt.where(McpLlmAxisScore.server_id.in_(ids))
    if since is not None:
        stmt = stmt.where(McpLlmAxisScore.scored_at >= since)
    stmt = stmt.order_by(McpLlmAxisScore.server_id, McpLlmAxisScore.scored_at)

    out: List[dict] = []
    for r in db.execute(stmt).scalars().all():
        scored_at = r.scored_at.isoformat() if r.scored_at else None
        out.append({
            "server_id": r.server_id,
            "axis_name": r.axis_name,
            "p_top": r.p_top,
            "scored_at": scored_at,
        })
    return out


def tier_stability_for_servers(db: Session, server_ids: Optional[Iterable[str]] = None,
                               since: Optional[datetime.datetime] = None) -> dict:
    """Load rows from the app data layer and compute stability for them."""
    return compute_tier_stability(load_tier_stability_rows(db, server_ids, since))


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite via dependency override
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TS()
    base = datetime.datetime(2026, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc)
    # srv_stable: three runs, all MEDIUM. srv_flap: LOW -> HIGH -> LOW.
    seed = [
        (1, "srv_stable", "overall_risk", 0.60, base),
        (2, "srv_stable", "auth_strength", 0.30, base),
        (3, "srv_stable", "overall_risk", 0.60,
         base + datetime.timedelta(days=1)),
        (4, "srv_stable", "auth_strength", 0.30,
         base + datetime.timedelta(days=1)),
        (5, "srv_stable", "overall_risk", 0.60,
         base + datetime.timedelta(days=2)),
        (6, "srv_stable", "auth_strength", 0.30,
         base + datetime.timedelta(days=2)),
        (7, "srv_flap", "overall_risk", 0.10, base),
        (8, "srv_flap", "overall_risk", 0.90,
         base + datetime.timedelta(days=1)),
        (9, "srv_flap", "overall_risk", 0.10,
         base + datetime.timedelta(days=2)),
    ]
    for rid, sid, axis, p_top, ts in seed:
        s.add(McpLlmAxisScore(id=rid, server_id=sid, axis_name=axis,
                              label="MEDIUM", model_version=f"v3.0_run{ts.day}",
                              p_top=p_top, scored_at=ts))
    s.commit()
    s.close()

    app = FastAPI()

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session

    import app_scoring_consumer_tier_stability as mod

    # --- pure computation ---
    assert mod.compute_tier_stability([]) == {}, "empty input -> {}"

    stable_rows = [
        {"server_id": "a", "axis_name": "overall_risk", "p_top": 0.6,
         "scored_at": "2026-01-01T00:00:00Z"},
        {"server_id": "a", "axis_name": "overall_risk", "p_top": 0.6,
         "scored_at": "2026-01-02T00:00:00Z"},
        {"server_id": "a", "axis_name": "overall_risk", "p_top": 0.6,
         "scored_at": "2026-01-03T00:00:00Z"},
    ]
    res = mod.compute_tier_stability(stable_rows)
    assert res["a"]["stability"] == 1.0, res
    assert res["a"]["transitions"] == 0 and res["a"]["runs"] == 3, res
    assert res["a"]["distinct_tiers"] == 1, res
    assert res["a"]["window_days"] == 2, res

    flap_rows = [
        {"server_id": "b", "axis_name": "overall_risk", "p_top": 0.1,
         "scored_at": "2026-01-01T00:00:00Z"},
        {"server_id": "b", "axis_name": "overall_risk", "p_top": 0.9,
         "scored_at": "2026-01-02T00:00:00Z"},
        {"server_id": "b", "axis_name": "overall_risk", "p_top": 0.1,
         "scored_at": "2026-01-03T00:00:00Z"},
    ]
    res = mod.compute_tier_stability(flap_rows)
    assert res["b"]["transitions"] == 2, res
    assert res["b"]["stability"] < 1.0, res
    assert res["b"]["distinct_tiers"] == 2, res

    for sid, entry in res.items():
        assert 0.0 <= entry["stability"] <= 1.0, (sid, entry)

    # threshold mirroring
    assert mod.tier_from_p_top(0.75) == "HIGH", "0.75 -> HIGH"
    assert mod.tier_from_p_top(0.5) == "MEDIUM", "0.50 -> MEDIUM"
    assert mod.tier_from_p_top(0.49) == "LOW", "< 0.50 -> LOW"

    # --- read from the real app data layer (SQLite test override) ---
    with TS() as db:
        db_res = mod.tier_stability_for_servers(db)
    assert set(db_res) == {"srv_stable", "srv_flap"}, db_res
    assert db_res["srv_stable"]["stability"] == 1.0, db_res
    assert db_res["srv_stable"]["runs"] == 3, db_res
    assert db_res["srv_flap"]["transitions"] == 2, db_res
    assert db_res["srv_flap"]["stability"] < 1.0, db_res
    assert db_res["srv_flap"]["window_days"] == 2, db_res
    for sid, entry in db_res.items():
        assert 0.0 <= entry["stability"] <= 1.0, (sid, entry)

    print("PASS")
