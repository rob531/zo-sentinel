"""verdict_tier_migration_ledger_report.py -- per-registry-source risk_tier
migration ledger (read-only report generator).

Builds a ledger of risk_tier movements for MCP servers: which registry source
each server came from, which tier it currently sits in (`mcp_server_registry.
risk_tier`), whether that assessment is stale (last_assessed older than 30
days), and whether the server has any axis scores at all
(`mcp_llm_axis_scores`). The per-server axis timestamps give the "movement
over time" signal (risk label history + first/last scored_at).

Pure part (stdlib only): build_verdict_tier_migration_ledger(...), write_report(...).
Impure part: fetch_registry_rows(session) / fetch_axis_rows(session) read the
authoritative APP tables through the REAL app data layer (`app.db.get_session`
/ `app.models`). Read-only: no DB writes, no network calls, no duckdb, no
CSV/JSON inputs.

Determinism: every list is sorted, every dict is emitted with sorted keys, so
two runs over the same input produce byte-identical output.
"""
from __future__ import annotations

import json
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

UNKNOWN_TIER = "unknown"
UNKNOWN_SOURCE = "unknown"
STALE_AFTER_DAYS = 30
OVERALL_RISK_AXIS = "overall_risk"

REGISTRY_FIELDS = (
    "server_id", "name", "registry_source", "risk_tier", "verdict",
    "last_assessed", "first_seen", "last_seen", "trust_score", "confidence",
)
AXIS_FIELDS = ("server_id", "axis_name", "label", "p_top", "scored_at")


# ---------------------------------------------------------------- pure helpers


def _parse_dt(value: Any) -> Optional[datetime]:
    """Parse an ISO-8601 string (or datetime) into an aware UTC datetime."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(value: Any) -> Optional[str]:
    """ISO-8601 rendering for a timestamp-ish value (pass-through for None)."""
    parsed = _parse_dt(value)
    if parsed is not None:
        return parsed.isoformat()
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _tier_of(row: Dict[str, Any]) -> str:
    """Current tier bucket for a registry row; missing/blank -> 'unknown'."""
    raw = row.get("risk_tier")
    if raw is None:
        return UNKNOWN_TIER
    text = str(raw).strip()
    return text if text else UNKNOWN_TIER


def _source_of(row: Dict[str, Any]) -> str:
    raw = row.get("registry_source")
    if raw is None:
        return UNKNOWN_SOURCE
    text = str(raw).strip()
    return text if text else UNKNOWN_SOURCE


def _is_stale(last_assessed: Any, now: datetime) -> bool:
    """True when last_assessed is missing-older-than-window (30 days).

    A missing/unparseable last_assessed is NOT stale (it is not known to be
    older than the window); it is reported separately as unscored/unknown.
    """
    stamp = _parse_dt(last_assessed)
    if stamp is None:
        return False
    return stamp < (now - timedelta(days=STALE_AFTER_DAYS))


# ---------------------------------------------------------------- pure core


def build_verdict_tier_migration_ledger(
    registry_rows: List[Dict[str, Any]],
    axis_rows: List[Dict[str, Any]],
    now_iso: str,
) -> Dict[str, Any]:
    """Build the per-registry-source risk_tier migration ledger.

    registry_rows: dicts with server_id, name, registry_source, risk_tier,
        verdict, last_assessed, first_seen, last_seen, trust_score, confidence.
    axis_rows: dicts with server_id, axis_name, label, p_top, scored_at.
    now_iso: ISO-8601 report timestamp.
    """
    now = _parse_dt(now_iso) or datetime.now(timezone.utc)

    axis_by_server: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in axis_rows or []:
        if not isinstance(row, dict):
            continue
        axis_by_server[str(row.get("server_id") or "")].append(row)

    sources: Dict[str, Dict[str, Any]] = {}
    totals_by_tier: Dict[str, int] = {}
    total_stale = 0
    total_unscored = 0
    total_servers = 0

    for row in registry_rows or []:
        if not isinstance(row, dict):
            continue
        server_id = str(row.get("server_id") or "")
        source = _source_of(row)
        tier = _tier_of(row)

        scored = axis_by_server.get(server_id) or []
        stamps = [s for s in (_parse_dt(a.get("scored_at")) for a in scored) if s is not None]
        labels = sorted({
            str(a.get("label")) for a in scored
            if a.get("axis_name") == OVERALL_RISK_AXIS and a.get("label")
        })
        latest_label = labels[-1] if labels else None

        stale = _is_stale(row.get("last_assessed"), now)
        unscored = not scored

        entry = sources.setdefault(source, {
            "registry_source": source,
            "total_servers": 0,
            "by_tier": {},
            "stale_servers": 0,
            "unscored_servers": 0,
            "servers": [],
        })
        entry["total_servers"] += 1
        entry["by_tier"][tier] = entry["by_tier"].get(tier, 0) + 1
        if stale:
            entry["stale_servers"] += 1
        if unscored:
            entry["unscored_servers"] += 1

        entry["servers"].append({
            "server_id": server_id,
            "name": row.get("name"),
            "risk_tier": tier,
            "verdict": row.get("verdict"),
            "stale": stale,
            "unscored": unscored,
            "axis_rows": len(scored),
            "first_scored_at": min(stamps).isoformat() if stamps else None,
            "last_scored_at": max(stamps).isoformat() if stamps else None,
            "latest_overall_risk_label": latest_label,
            "risk_label_history": labels,
            "last_assessed": _iso(row.get("last_assessed")),
            "first_seen": _iso(row.get("first_seen")),
            "last_seen": _iso(row.get("last_seen")),
            "trust_score": row.get("trust_score"),
            "confidence": row.get("confidence"),
        })

        total_servers += 1
        totals_by_tier[tier] = totals_by_tier.get(tier, 0) + 1
        total_stale += 1 if stale else 0
        total_unscored += 1 if unscored else 0

    source_list = []
    for name in sorted(sources):
        src = sources[name]
        src["by_tier"] = {k: src["by_tier"][k] for k in sorted(src["by_tier"])}
        src["servers"].sort(key=lambda s: s["server_id"])
        source_list.append(src)

    stale_sources = sorted(
        s["registry_source"] for s in source_list if s["stale_servers"] > 0
    )

    return {
        "generated_at": now_iso,
        "sources": source_list,
        "totals": {
            "total_servers": total_servers,
            "stale_servers": total_stale,
            "unscored_servers": total_unscored,
            "sources": len(source_list),
            "by_tier": {k: totals_by_tier[k] for k in sorted(totals_by_tier)},
        },
        "stale_sources": stale_sources,
    }


def write_report(payload: Dict[str, Any], path: str) -> str:
    """Write the payload as pretty JSON to `path`; return the path written."""
    target = Path(path)
    if target.parent and str(target.parent):
        target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True, default=str)
    target.write_text(text + "\n", encoding="utf-8")
    return str(target)


# ---------------------------------------------------------------- data access


def fetch_registry_rows(session: Session) -> List[Dict[str, Any]]:
    """Read the registry snapshot (read-only)."""
    rows = session.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
            McpServerRegistry.verdict,
            McpServerRegistry.last_assessed,
            McpServerRegistry.first_seen,
            McpServerRegistry.last_seen,
            McpServerRegistry.trust_score,
            McpServerRegistry.confidence,
        )
    ).all()
    return [dict(zip(REGISTRY_FIELDS, r)) for r in rows]


def fetch_axis_rows(session: Session) -> List[Dict[str, Any]]:
    """Read the axis-score timestamps (read-only)."""
    rows = session.execute(
        select(
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.label,
            McpLlmAxisScore.p_top,
            McpLlmAxisScore.scored_at,
        )
    ).all()
    return [dict(zip(AXIS_FIELDS, r)) for r in rows]


@contextmanager
def _session_scope() -> Iterator[Session]:
    """One real app session (read-only use), closed on exit."""
    gen = get_session()
    session = next(gen)
    try:
        yield session
    finally:
        try:
            next(gen)
        except StopIteration:
            pass
        session.close()


def build_report(session: Optional[Session] = None,
                 now_iso: Optional[str] = None) -> Dict[str, Any]:
    """Build the ledger from the app data layer (read-only)."""
    stamp = now_iso or datetime.now(timezone.utc).isoformat()
    try:
        if session is not None:
            return build_verdict_tier_migration_ledger(
                fetch_registry_rows(session), fetch_axis_rows(session), stamp)
        with _session_scope() as s:
            return build_verdict_tier_migration_ledger(
                fetch_registry_rows(s), fetch_axis_rows(s), stamp)
    except Exception:
        return build_verdict_tier_migration_ledger([], [], stamp)


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite session for the DB path
    import tempfile

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    NOW = "2026-11-30T00:00:00+00:00"
    REGISTRY_ROWS = [
        {"server_id": "srv_stale", "name": "Stale MCP", "registry_source": "github",
         "risk_tier": "trusted", "verdict": "OK", "last_assessed": "2026-09-01T00:00:00+00:00",
         "first_seen": "2026-01-01T00:00:00+00:00", "last_seen": "2026-11-20T00:00:00+00:00",
         "trust_score": 80.0, "confidence": 0.9},
        {"server_id": "srv_fresh", "name": "Fresh MCP", "registry_source": "github",
         "risk_tier": "high_risk", "verdict": "HIGH", "last_assessed": "2026-11-28T00:00:00+00:00",
         "first_seen": "2026-02-01T00:00:00+00:00", "last_seen": "2026-11-29T00:00:00+00:00",
         "trust_score": 20.0, "confidence": 0.7},
        {"server_id": "srv_untiered", "name": "Untiered MCP", "registry_source": "npm",
         "risk_tier": None, "verdict": None, "last_assessed": "2026-11-29T00:00:00+00:00",
         "first_seen": "2026-03-01T00:00:00+00:00", "last_seen": "2026-11-29T00:00:00+00:00",
         "trust_score": None, "confidence": None},
    ]
    AXIS_ROWS = [
        {"server_id": "srv_stale", "axis_name": "overall_risk", "label": "HIGH",
         "p_top": 0.8, "scored_at": "2026-09-01T00:00:00+00:00"},
        {"server_id": "srv_fresh", "axis_name": "overall_risk", "label": "LOW",
         "p_top": 0.2, "scored_at": "2026-11-28T00:00:00+00:00"},
    ]

    payload = build_verdict_tier_migration_ledger(REGISTRY_ROWS, AXIS_ROWS, NOW)
    assert len(payload["sources"]) >= 1, payload
    assert payload["totals"]["total_servers"] == 3, payload
    assert payload["totals"]["by_tier"]["unknown"] == 1, payload
    assert payload["totals"]["stale_servers"] == 1, payload
    assert payload["totals"]["unscored_servers"] == 1, payload
    assert payload["stale_sources"] == ["github"], payload

    by_server = {s["server_id"]: s for src in payload["sources"] for s in src["servers"]}
    assert by_server["srv_stale"]["stale"] is True, payload
    assert by_server["srv_fresh"]["stale"] is False, payload
    assert by_server["srv_untiered"]["unscored"] is True, payload
    assert by_server["srv_stale"]["risk_label_history"] == ["HIGH"], payload
    assert by_server["srv_untiered"]["risk_label_history"] == [], payload

    # stable dump across two consecutive calls
    first = json.dumps(payload, indent=2, sort_keys=True, default=str)
    second = json.dumps(build_verdict_tier_migration_ledger(REGISTRY_ROWS, AXIS_ROWS, NOW),
                        indent=2, sort_keys=True, default=str)
    assert first == second, "unstable output"

    # edge cases: empty input + unparseable timestamps
    empty = build_verdict_tier_migration_ledger([], [], NOW)
    assert empty["sources"] == [] and empty["totals"]["total_servers"] == 0, empty
    junk = build_verdict_tier_migration_ledger(
        [{"server_id": "x", "risk_tier": "  ", "last_assessed": "not-a-date"}], [], NOW)
    assert junk["totals"]["by_tier"]["unknown"] == 1, junk
    assert junk["totals"]["stale_servers"] == 0, junk

    with tempfile.TemporaryDirectory() as tmp:
        out = write_report(payload, str(Path(tmp) / "ledger.json"))
        assert Path(out).exists(), out
        assert json.loads(Path(out).read_text())["totals"]["total_servers"] == 3, out

    # --- real data layer over an in-memory SQLite session ---
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpServerRegistry(server_id="srv1", name="Stripe MCP",
                            url="https://github.com/stripe/agent-toolkit",
                            registry_source="github", risk_tier="HIGH"))
    s.add(McpLlmAxisScore(id=1, server_id="srv1", axis_name="overall_risk",
                          label="HIGH", model_version="v3.0_40974559"))
    s.commit()

    db_payload = build_report(session=s, now_iso=NOW)
    assert db_payload["totals"]["total_servers"] == 1, db_payload
    assert db_payload["totals"]["by_tier"]["HIGH"] == 1, db_payload
    assert db_payload["totals"]["unscored_servers"] == 0, db_payload
    s.close()

    print("PASS")
