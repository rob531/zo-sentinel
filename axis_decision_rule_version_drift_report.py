# deps: sqlalchemy
"""axis_decision_rule_version_drift_report.py -- audits model-version / decision-rule
drift across the LLM student-model axis scores in mcp_llm_axis_scores.

Read-only reporting module: it answers "were these scores produced by stale rules?"
by grouping the corpus by decision_rule_version and model_version, and flagging
servers whose newest scores do not come from the newest model version in use.

Data comes from the REAL app data layer (app.db.get_session + app.models).
No HTTP route, no network, no file writes, no INSERT/UPDATE/DELETE on any mcp_* table.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

# The 7 axis names the scoring pipeline is allowed to emit. Unknown axis names in
# the corpus are REPORTED (flagged), never silently dropped.
VALID_AXES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)

_MIN_TS = datetime.min.replace(tzinfo=timezone.utc)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _as_utc(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value).strip()
        if not raw:
            return None
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _iso(value: Any) -> Optional[str]:
    dt = _as_utc(value)
    return dt.isoformat() if dt is not None else None


def _ts_key(value: Any) -> datetime:
    return _as_utc(value) or _MIN_TS


def _version(value: Any) -> str:
    text = "" if value is None else str(value).strip()
    return text or "unknown"


@contextmanager
def _session_scope() -> Iterator[Session]:
    provider = get_session()
    session = None
    try:
        if hasattr(provider, "__next__"):
            session = next(provider)
        elif hasattr(provider, "__enter__"):
            session = provider.__enter__()
        else:
            session = provider
        yield session
    finally:
        if session is not None and hasattr(session, "close"):
            session.close()
        if provider is not session and hasattr(provider, "close"):
            provider.close()


# ------------------------------------------------------------------- data seam

def load_axis_version_rows(session: Session) -> List[Dict[str, Any]]:
    """SELECT-only read of the 5 audited columns from mcp_llm_axis_scores."""
    stmt = select(
        McpLlmAxisScore.server_id,
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.decision_rule_version,
        McpLlmAxisScore.model_version,
        McpLlmAxisScore.scored_at,
    )
    return [
        {
            "server_id": server_id,
            "axis_name": axis_name,
            "decision_rule_version": rule,
            "model_version": model,
            "scored_at": scored_at,
        }
        for server_id, axis_name, rule, model, scored_at in session.execute(stmt).all()
    ]


# ----------------------------------------------------------------- pure layer

def build_version_drift_report(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Pure aggregation over axis-score rows (no DB, no network, no writes)."""
    by_rule: Dict[str, Dict[str, Any]] = {}
    by_model: Dict[str, Dict[str, Any]] = {}
    by_axis_rows: Dict[str, List[Dict[str, Any]]] = {}
    server_latest: Dict[str, Dict[str, Any]] = {}

    for row in rows or []:
        if not isinstance(row, dict):
            continue
        server_id = str(row.get("server_id") or "")
        axis_name = str(row.get("axis_name") or "")
        rule = _version(row.get("decision_rule_version"))
        model = _version(row.get("model_version"))
        ts = _as_utc(row.get("scored_at"))
        scored_at = ts.isoformat() if ts is not None else None

        for bucket, key, name in (
            (by_rule, rule, "decision_rule_version"),
            (by_model, model, "model_version"),
        ):
            entry = bucket.setdefault(key, {
                name: key,
                "score_count": 0,
                "servers": set(),
                "first_scored_at": None,
                "last_scored_at": None,
            })
            entry["score_count"] += 1
            entry["servers"].add(server_id)
            if scored_at is not None:
                if entry["first_scored_at"] is None or scored_at < entry["first_scored_at"]:
                    entry["first_scored_at"] = scored_at
                if entry["last_scored_at"] is None or scored_at > entry["last_scored_at"]:
                    entry["last_scored_at"] = scored_at

        by_axis_rows.setdefault(axis_name, []).append({
            "server_id": server_id,
            "model_version": model,
            "ts": ts,
        })

        prev = server_latest.get(server_id)
        if prev is None or (ts or _MIN_TS) > (prev["ts"] or _MIN_TS):
            server_latest[server_id] = {"ts": ts, "model_version": model}

    def _latest_model(entries: List[Dict[str, Any]]) -> str:
        best = ""
        best_key: Optional[datetime] = None
        for e in entries:
            key = e["ts"] or _MIN_TS
            if best_key is None or key > best_key or (key == best_key and e["model_version"] > best):
                best_key = key
                best = e["model_version"]
        return best

    global_latest_model = _latest_model([
        {"ts": _as_utc(r.get("scored_at")), "model_version": _version(r.get("model_version"))}
        for r in (rows or []) if isinstance(r, dict)
    ])

    stale_model_servers = sum(
        1 for s in server_latest.values() if s["model_version"] != global_latest_model
    )

    by_axis: List[Dict[str, Any]] = []
    for axis_name in sorted(by_axis_rows):
        entries = by_axis_rows[axis_name]
        models = {e["model_version"] for e in entries}
        axis_latest = _latest_model(entries)
        servers = {e["server_id"] for e in entries}
        stale_here = 0
        for server_id in servers:
            own = server_latest.get(server_id)
            if own is None or own["model_version"] != axis_latest:
                stale_here += 1
        by_axis.append({
            "axis_name": axis_name,
            "model_versions": len(models),
            "latest_model_version": axis_latest,
            "stale_model_servers": stale_here,
            "known_axis": axis_name in VALID_AXES,
        })

    def _finish(bucket: Dict[str, Dict[str, Any]], name: str) -> List[Dict[str, Any]]:
        out = []
        for key, entry in bucket.items():
            out.append({
                name: entry[name],
                "score_count": entry["score_count"],
                "server_count": len(entry["servers"]),
                "first_scored_at": entry["first_scored_at"],
                "last_scored_at": entry["last_scored_at"],
            })
        out.sort(key=lambda e: (-e["score_count"], e[name]))
        return out

    return {
        "generated_at": _now_iso(),
        "total_scores": sum(len(v) for v in by_axis_rows.values()),
        "by_decision_rule_version": _finish(by_rule, "decision_rule_version"),
        "by_model_version": _finish(by_model, "model_version"),
        "by_axis": by_axis,
        "stale_model_servers": stale_model_servers,
    }


# ------------------------------------------------------------------ public API

def build_axis_decision_rule_version_drift_report(session: Optional[Session] = None) -> Dict[str, Any]:
    """Audit model-version / decision-rule drift over mcp_llm_axis_scores.

    Uses the supplied session when given; otherwise opens its own read-only
    session from app.db.get_session and closes it. SELECT-only.
    """
    if session is not None:
        return build_version_drift_report(load_axis_version_rows(session))
    with _session_scope() as s:
        return build_version_drift_report(load_axis_version_rows(s))


def format_text_report(report: Dict[str, Any]) -> str:
    """Human-readable rendering of the drift report."""
    rep = report or {}
    lines = ["Axis model/decision-rule version drift", "=" * 42]
    lines.append(f"generated at        : {rep.get('generated_at')}")
    lines.append(f"total scores        : {rep.get('total_scores', 0)}")
    lines.append(f"stale model servers : {rep.get('stale_model_servers', 0)}")
    lines.append("")
    lines.append("by decision_rule_version:")
    for e in rep.get("by_decision_rule_version") or []:
        lines.append(f"  {e.get('decision_rule_version')}: scores={e.get('score_count')} "
                     f"servers={e.get('server_count')} "
                     f"first={e.get('first_scored_at')} last={e.get('last_scored_at')}")
    lines.append("")
    lines.append("by model_version:")
    for e in rep.get("by_model_version") or []:
        lines.append(f"  {e.get('model_version')}: scores={e.get('score_count')} "
                     f"servers={e.get('server_count')} "
                     f"first={e.get('first_scored_at')} last={e.get('last_scored_at')}")
    lines.append("")
    lines.append("by axis:")
    for e in rep.get("by_axis") or []:
        flag = "" if e.get("known_axis") else "  [UNKNOWN AXIS]"
        lines.append(f"  {e.get('axis_name')}: model_versions={e.get('model_versions')} "
                     f"latest={e.get('latest_model_version')} "
                     f"stale_model_servers={e.get('stale_model_servers')}{flag}")
    return "\n".join(lines)


# ------------------------------------------------------------------ self-test

def _self_test() -> int:
    from datetime import timedelta
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    try:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        old = now - timedelta(days=30)
        # 6 rows, 2 decision_rule_versions, 2 model_versions, 3 axis names.
        seeds = [
            (1, "srv1", "overall_risk", "HIGH", "v3.0_40974559", "rules-v1", old),
            (2, "srv2", "overall_risk", "LOW", "v3.0_40974559", "rules-v2", old),
            (3, "srv3", "auth_strength", "STRONG", "v3.0_40974559", "rules-v1", old),
            (4, "srv4", "auth_strength", "WEAK", "v4.0_12345678", "rules-v2", now),
            (5, "srv5", "capability_breadth", "BROAD", "v4.0_12345678", "rules-v2", now),
            (6, "srv6", "capability_breadth", "NARROW", "v3.0_40974559", "rules-v1", old),
        ]
        for rid, sid, axis, label, model, rule, ts in seeds:
            s.add(McpLlmAxisScore(id=rid, server_id=sid, axis_name=axis, label=label,
                                  model_version=model, decision_rule_version=rule,
                                  scored_at=ts))
        s.commit()

        report = build_axis_decision_rule_version_drift_report(s)

        for key in ("generated_at", "total_scores", "by_decision_rule_version",
                    "by_model_version", "by_axis", "stale_model_servers"):
            assert key in report, f"missing top-level key {key}"
        assert report["total_scores"] == 6, report
        assert len(report["by_decision_rule_version"]) == 2, report
        assert len(report["by_model_version"]) == 2, report
        assert len(report["by_axis"]) == 3, report
        for entry in report["by_axis"]:
            assert entry["axis_name"], report
            assert entry["latest_model_version"], report
            assert isinstance(entry["model_versions"], int), report
            assert isinstance(entry["stale_model_servers"], int), report
        for entry in report["by_decision_rule_version"]:
            assert entry["decision_rule_version"] in ("rules-v1", "rules-v2"), report
            assert entry["score_count"] == 3, report
            assert entry["server_count"] == 3, report
            assert entry["first_scored_at"] and entry["last_scored_at"], report
        # both model versions present; newest-scored model is v4.0_12345678
        assert {e["model_version"] for e in report["by_model_version"]} == \
            {"v3.0_40974559", "v4.0_12345678"}, report
        newest_model = max(report["by_model_version"],
                           key=lambda e: (e["last_scored_at"] or "", e["model_version"]))
        assert newest_model["model_version"] == "v4.0_12345678", report
        assert report["stale_model_servers"] == 4, report

        # unknown axis names are reported, not dropped
        s.add(McpLlmAxisScore(id=7, server_id="srv7", axis_name="mystery_axis",
                              label="WAT", model_version="v4.0_12345678",
                              decision_rule_version="rules-v2", scored_at=now))
        s.commit()
        rep2 = build_axis_decision_rule_version_drift_report(s)
        assert rep2["total_scores"] == 7, rep2
        axes = {e["axis_name"]: e for e in rep2["by_axis"]}
        assert "mystery_axis" in axes, rep2
        assert axes["mystery_axis"]["known_axis"] is False, rep2
        assert "Axis model/decision-rule" in format_text_report(report)
    finally:
        s.close()

    print(format_text_report(report))
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(_self_test())
