"""axis_score_coverage_rollup.py -- per-server LLM axis-score coverage + staleness rollup.

A scoring-consumer report module: it rolls up how many of the 7 assessment axes
each server actually has a scored row for, so the dashboard can say
"Unassayed: not enough evidence yet" instead of rendering blanks.

Pure core:
    compute_coverage(rows, as_of=None) -> dict
    render_report(rows, as_of=None) -> str

Both are pure functions over plain dicts (no DB writes, no network). The DB
loader below reads the REAL app tables through the app.db session dependency.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

from sqlalchemy import select

from app.db import get_session  # real data layer (no-hollow gate)
from app.models import McpLlmAxisScore  # real data layer (no-hollow gate)

AXES: tuple = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)
_AXIS_SET = frozenset(AXES)
STALE_AFTER_DAYS = 30


def _as_utc(value: Any) -> Optional[datetime]:
    """ISO-8601 str | datetime | None -> timezone-aware UTC datetime (or None)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if not text:
            return None
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_coverage(rows: Sequence[dict], as_of: Optional[datetime] = None) -> dict:
    """Roll up axis coverage + staleness over scored-axis rows.

    rows: dicts with server_id, axis_name, label, scored_at (ISO str|datetime), p_top.
    Unknown axis names are ignored for coverage but still identify their server.
    """
    now = _as_utc(as_of) if as_of is not None else datetime.now(timezone.utc)
    servers: set = set()
    axes_by_server: Dict[str, set] = defaultdict(set)
    stale = 0

    for row in rows or []:
        if not isinstance(row, dict):
            continue
        raw_sid = row.get("server_id")
        if raw_sid is None or str(raw_sid) == "":
            continue
        sid = str(raw_sid)
        servers.add(sid)
        raw_axis = row.get("axis_name")
        axis = str(raw_axis) if raw_axis is not None else ""
        if axis not in _AXIS_SET:
            continue
        axes_by_server[sid].add(axis)
        scored_at = _as_utc(row.get("scored_at"))
        if scored_at is not None and (now - scored_at) > timedelta(days=STALE_AFTER_DAYS):
            stale += 1

    total = len(servers)
    fully = 0
    partial = 0
    unscored = 0
    missing_by_server: Dict[str, List[str]] = {}
    servers_with_axis: Dict[str, set] = {a: set() for a in AXES}

    for sid in sorted(servers):
        have = axes_by_server.get(sid, set())
        for axis in have:
            servers_with_axis[axis].add(sid)
        n = len(have)
        if n == len(AXES):
            fully += 1
        elif n == 0:
            unscored += 1
        else:
            partial += 1
        missing_by_server[sid] = [a for a in AXES if a not in have]

    axes: Dict[str, Dict[str, int]] = {}
    for axis in AXES:
        scored = len(servers_with_axis[axis])
        axes[axis] = {"scored": scored, "missing": max(0, total - scored)}

    coverage_rate = (fully / total) if total else 0.0

    return {
        "servers": total,
        "fully_scored": fully,
        "partial": partial,
        "unscored": unscored,
        "coverage_rate": coverage_rate,
        "stale_over_30d": stale,
        "axes": axes,
        "missing_axes_by_server": missing_by_server,
    }


def render_report(rows: Sequence[dict], as_of: Optional[datetime] = None) -> str:
    """Deterministic text table of the coverage rollup, sorted by server_id."""
    now = _as_utc(as_of) if as_of is not None else datetime.now(timezone.utc)
    cov = compute_coverage(rows, as_of=now)

    lines: List[str] = []
    lines.append("AXIS SCORE COVERAGE ROLLUP")
    lines.append(f"as_of: {now.isoformat()}")
    lines.append(
        "servers: {servers}  fully_scored: {fully}  partial: {partial}  "
        "unscored: {unscored}  coverage_rate: {rate:.4f}  stale_over_30d: {stale}".format(
            servers=cov["servers"],
            fully=cov["fully_scored"],
            partial=cov["partial"],
            unscored=cov["unscored"],
            rate=cov["coverage_rate"],
            stale=cov["stale_over_30d"],
        )
    )
    lines.append("")
    lines.append(f"{'server_id':<40} {'status':<12} {'axes':<6} missing")
    for sid in sorted(cov["missing_axes_by_server"]):
        missing = cov["missing_axes_by_server"][sid]
        if not missing:
            status, scored = "fully_scored", len(AXES)
        elif len(AXES) - len(missing) == 0:
            status, scored = "unscored", 0
        else:
            status, scored = "partial", len(AXES) - len(missing)
        lines.append(
            f"{sid:<40} {status:<12} {str(scored) + '/' + str(len(AXES)):<6} "
            + (",".join(missing) if missing else "-")
        )
    lines.append("")
    lines.append("per-axis coverage:")
    for axis in AXES:
        info = cov["axes"][axis]
        lines.append(f"  {axis:<20} scored={info['scored']:<6} missing={info['missing']}")
    return "\n".join(lines)


def load_axis_rows(
    db,
    model_version: Optional[str] = None,
    server_ids: Optional[Iterable[str]] = None,
) -> List[dict]:
    """Read real mcp_llm_axis_scores rows into the compute_coverage() input shape."""
    stmt = select(
        McpLlmAxisScore.server_id,
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.label,
        McpLlmAxisScore.scored_at,
        McpLlmAxisScore.p_top,
    )
    if model_version:
        stmt = stmt.where(McpLlmAxisScore.model_version == model_version)
    if server_ids:
        stmt = stmt.where(McpLlmAxisScore.server_id.in_(list(server_ids)))
    out: List[dict] = []
    for r in db.execute(stmt).all():
        out.append(
            {
                "server_id": r.server_id,
                "axis_name": r.axis_name,
                "label": r.label,
                "scored_at": r.scored_at.isoformat() if r.scored_at else None,
                "p_top": r.p_top,
            }
        )
    return out


def coverage_from_db(
    db,
    model_version: Optional[str] = None,
    server_ids: Optional[Iterable[str]] = None,
    as_of: Optional[datetime] = None,
) -> dict:
    """Coverage rollup computed over the live app tables."""
    return compute_coverage(load_axis_rows(db, model_version, server_ids), as_of=as_of)


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite via dependency override
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    # ---- synthetic rows: one fully scored, one partial, one with no axes ----
    as_of = datetime(2026, 12, 27, 0, 0, 0, tzinfo=timezone.utc)
    fresh = (as_of - timedelta(days=2)).isoformat()
    stale_ts = (as_of - timedelta(days=45)).isoformat()

    full_rows = [
        {"server_id": "srv_full", "axis_name": a, "label": "X",
         "scored_at": fresh, "p_top": 0.5}
        for a in AXES
    ]
    partial_rows = [
        {"server_id": "srv_partial", "axis_name": a, "label": "X",
         "scored_at": fresh, "p_top": 0.5}
        for a in ("overall_risk", "auth_strength", "capability_breadth")
    ]
    # a server with ZERO scored axes (its only row carries an unknown axis name)
    none_rows = [
        {"server_id": "srv_none", "axis_name": "unknown_axis", "label": "X",
         "scored_at": fresh, "p_top": 0.5}
    ]
    rows = full_rows + partial_rows + none_rows

    cov = compute_coverage(rows, as_of=as_of)
    assert cov["servers"] == 3, cov
    assert cov["fully_scored"] == 1, cov
    assert cov["partial"] == 1, cov
    assert cov["unscored"] == 1, cov
    assert abs(cov["coverage_rate"] - (1 / 3)) < 1e-6, cov
    assert cov["stale_over_30d"] == 0, cov
    assert cov["axes"]["overall_risk"]["scored"] == 2, cov
    assert cov["axes"]["overall_risk"]["missing"] == 1, cov
    assert cov["axes"]["exploit_surface"]["scored"] == 1, cov
    missing = cov["missing_axes_by_server"]["srv_partial"]
    assert len(missing) == 4, missing
    assert set(missing) == {"data_sensitivity", "network_egress",
                            "maintainer_trust", "exploit_surface"}, missing

    report = render_report(rows, as_of=as_of)
    for sid in ("srv_full", "srv_partial", "srv_none"):
        assert sid in report, report

    # stale rows count toward stale_over_30d
    stale_rows = list(rows) + [
        {"server_id": "srv_full", "axis_name": "overall_risk", "label": "X",
         "scored_at": stale_ts, "p_top": 0.5}
    ]
    assert compute_coverage(stale_rows, as_of=as_of)["stale_over_30d"] == 1

    # ---- edge case: empty input ----
    empty = compute_coverage([], as_of=as_of)
    assert empty["servers"] == 0 and empty["coverage_rate"] == 0.0, empty

    # ---- real data layer: seed SQLite, read through app.db session ----
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpLlmAxisScore(id=1, server_id="srv_db", axis_name="overall_risk",
                          label="HIGH", model_version="v3.0_40974559"))
    s.add(McpLlmAxisScore(id=2, server_id="srv_db", axis_name="auth_strength",
                          label="STRONG", model_version="v3.0_40974559"))
    s.commit()
    s.close()

    app = FastAPI()

    @app.get("/coverage")
    def _coverage():
        db = next(_session_gen())
        return coverage_from_db(db)

    def _session_gen():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _session_gen
    c = TestClient(app)
    r = c.get("/coverage")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["servers"] == 1 and j["partial"] == 1 and j["fully_scored"] == 0, j
    assert len(j["missing_axes_by_server"]["srv_db"]) == 5, j

    print("PASS")
