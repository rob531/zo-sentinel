#!/usr/bin/env python3
"""
axis_model_version_rollup_report.py -- read-only rollup of the scoring model /
decision-rule versions behind the current axis scores.

Reports which (model_version, decision_rule_version) pairs produced the
already-stored axis scores, with escalation share and recency per group.

Contract:
    build_report(rows: list[dict]) -> dict
    input row: {server_id, axis_name, model_version, decision_rule_version,
                escalated (bool), scored_at (datetime | ISO str)}
    output: {generated_at, groups: [{model_version, decision_rule_version,
                score_count, server_count, axis_count, first_scored_at,
                last_scored_at, escalated_share}],
             current_model_version, total_scores}

Pure read: no writes, no import-time side effects, no re-scoring and no
enricher logic -- this reports stored scores only. The scoring rows are read
from the REAL app data layer (app.db / app.models); build_report() itself is
pure over caller-supplied rows.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def _parse_dt(value: Any) -> Optional[datetime]:
    """scored_at may be a datetime (DB) or an ISO-8601 string (pre-fetched rows)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _text(value: Any) -> str:
    if value is None:
        return "unknown"
    raw = str(value).strip()
    return raw or "unknown"


def load_rows(db: Optional[Session] = None) -> list[dict]:
    """Stored axis-score rows from mcp_llm_axis_scores (app Postgres)."""
    if db is None:
        from app.db import SessionLocal
        session = SessionLocal()
        try:
            return load_rows(session)
        finally:
            session.close()
    stmt = select(McpLlmAxisScore.server_id,
                  McpLlmAxisScore.axis_name,
                  McpLlmAxisScore.model_version,
                  McpLlmAxisScore.decision_rule_version,
                  McpLlmAxisScore.escalated,
                  McpLlmAxisScore.scored_at)
    out: list[dict] = []
    for row in db.execute(stmt).all():
        server_id, axis_name, model_version, drv, escalated, scored_at = row
        out.append({"server_id": server_id, "axis_name": axis_name,
                    "model_version": model_version, "decision_rule_version": drv,
                    "escalated": bool(escalated), "scored_at": scored_at})
    return out


def load_rows_dep(db: Session = Depends(get_session)) -> list[dict]:
    """Dependency-injected variant (app.db session seam)."""
    return load_rows(db=db)


def build_report(rows: Optional[list] = None) -> dict:
    """Roll up scoring model / decision-rule versions from already-stored scores.

    rows: pre-fetched scoring rows; when None they are read from the scoring
    table through the app DB session.
    """
    if rows is None:
        rows = load_rows()

    now = datetime.now(timezone.utc)
    groups: dict[tuple, dict] = {}
    total = 0
    newest_at: Optional[datetime] = None
    current_model_version: Optional[str] = None

    for row in rows or []:
        if not isinstance(row, dict):
            continue
        scored_at = _parse_dt(row.get("scored_at"))
        if scored_at is None:
            continue
        total += 1
        model_version = _text(row.get("model_version"))
        drv = _text(row.get("decision_rule_version"))
        key = (model_version, drv)
        bucket = groups.get(key)
        if bucket is None:
            bucket = {"servers": set(), "axes": set(), "escalated": 0,
                      "count": 0, "first": scored_at, "last": scored_at}
            groups[key] = bucket
        bucket["servers"].add(_text(row.get("server_id")))
        bucket["axes"].add(_text(row.get("axis_name")))
        bucket["count"] += 1
        if row.get("escalated"):
            bucket["escalated"] += 1
        if scored_at < bucket["first"]:
            bucket["first"] = scored_at
        if scored_at > bucket["last"]:
            bucket["last"] = scored_at
        if newest_at is None or scored_at > newest_at:
            newest_at = scored_at
            current_model_version = model_version

    groups_out = []
    for (model_version, drv), bucket in groups.items():
        count = bucket["count"]
        groups_out.append({
            "model_version": model_version,
            "decision_rule_version": drv,
            "score_count": count,
            "server_count": len(bucket["servers"]),
            "axis_count": len(bucket["axes"]),
            "first_scored_at": _iso(bucket["first"]),
            "last_scored_at": _iso(bucket["last"]),
            "escalated_share": round(bucket["escalated"] / count, 4) if count else 0.0,
        })
    groups_out.sort(key=lambda g: (g["last_scored_at"] or "", g["model_version"]),
                    reverse=True)

    return {
        "generated_at": now.isoformat(),
        "groups": groups_out,
        "current_model_version": current_model_version or "unknown",
        "total_scores": total,
    }


def main() -> int:
    """Self-test: synthetic rows, edge cases, and the real app model over SQLite."""
    now = datetime.now(timezone.utc)
    older = now.replace(day=1)
    synthetic = [
        {"server_id": "srv1", "axis_name": "overall_risk",
         "model_version": "v3.0_40974559", "decision_rule_version": "dr-v3",
         "escalated": True, "scored_at": now},
        {"server_id": "srv1", "axis_name": "auth_strength",
         "model_version": "v3.0_40974559", "decision_rule_version": "dr-v3",
         "escalated": False, "scored_at": now},
        {"server_id": "srv2", "axis_name": "overall_risk",
         "model_version": "v3.0_40974559", "decision_rule_version": "dr-v3",
         "escalated": False, "scored_at": now},
        {"server_id": "srv3", "axis_name": "overall_risk",
         "model_version": "v2.9_40970000", "decision_rule_version": "dr-v2",
         "escalated": True, "scored_at": older},
        {"server_id": "srv4", "axis_name": "exploit_surface",
         "model_version": "v2.9_40970000", "decision_rule_version": "dr-v2",
         "escalated": False, "scored_at": older},
    ]

    rep = build_report(synthetic)
    assert rep["total_scores"] == 5, rep
    assert rep["current_model_version"] == "v3.0_40974559", rep
    assert len(rep["groups"]) == 2, rep
    for g in rep["groups"]:
        assert g["first_scored_at"] <= g["last_scored_at"], g
    assert sum(g["score_count"] for g in rep["groups"]) == rep["total_scores"], rep
    cur = [g for g in rep["groups"] if g["model_version"] == "v3.0_40974559"][0]
    assert cur["score_count"] == 3, cur
    assert cur["server_count"] == 2, cur
    assert cur["axis_count"] == 2, cur
    assert cur["escalated_share"] == round(1 / 3, 4), cur
    datetime.fromisoformat(rep["generated_at"])

    # edge case: no rows
    empty = build_report([])
    assert empty["total_scores"] == 0 and empty["groups"] == [], empty
    assert empty["current_model_version"] == "unknown", empty

    # DB path: real app models over SQLite
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpLlmAxisScore(id=1, server_id="db1", axis_name="overall_risk",
                          label="HIGH", model_version="v3.0_40974559"))
    s.add(McpLlmAxisScore(id=2, server_id="db2", axis_name="overall_risk",
                          label="LOW", model_version="v2.9_40970000"))
    s.commit()
    db_rows = load_rows(s)
    s.close()
    db_rep = build_report(db_rows)
    assert db_rep["total_scores"] == 2, db_rep
    assert len(db_rep["groups"]) == 2, db_rep
    assert all(g["score_count"] == 1 for g in db_rep["groups"]), db_rep

    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
