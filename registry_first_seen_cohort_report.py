#!/usr/bin/env python3
"""registry_first_seen_cohort_report -- standalone first_seen month cohort report.

Summarises the APP table ``mcp_server_registry`` by acquisition cohort (the
``first_seen`` month): how many agent protocol servers were onboarded per
month, how many have since been assessed, and what their verdict / risk_tier
mix looks like.

Read-only: the module NEVER writes to the database, makes no network calls and
uses no DB-specific date functions (Postgres/sqlite portable -- the month
grouping happens in Python after the rows are fetched).

Data access: the authoritative APP table is read through the real SQLAlchemy
session (``app.db``) and the real model (``app.models``) -- never a local
engine, never an in-memory stand-in.

CLI:
    python3 registry_first_seen_cohort_report.py            # live registry
    python3 registry_first_seen_cohort_report.py --demo     # synthetic corpus, no DB
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from sqlalchemy import select

from app.db import SessionLocal, get_session  # noqa: F401  (real data layer)
from app.models import McpServerRegistry

UNKNOWN_COHORT = "unknown"
UNASSESSED_VERDICTS = ("", "unreviewed", "unassessed", "pending", "none", "unknown")
MAX_TOP_VERDICTS = 10


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_ts(value):
    """datetime | ISO-8601 string | None -> datetime (UTC) | None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _cohort_key(first_seen) -> str:
    """first_seen -> 'YYYY-MM' cohort label (or 'unknown' when absent)."""
    ts = _parse_ts(first_seen)
    if ts is None:
        return UNKNOWN_COHORT
    return f"{ts.year:04d}-{ts.month:02d}"


def _is_assessed(verdict, last_assessed) -> bool:
    """A server counts as assessed once it carries a real verdict (or an
    assessment timestamp). 'unreviewed'/'unassessed' are not assessments."""
    if last_assessed is not None:
        return True
    if verdict is None:
        return False
    return str(verdict).strip().lower() not in UNASSESSED_VERDICTS


def _fetch_rows(conn) -> list:
    """Registry rows (the columns this report needs) via the passed-in session."""
    stmt = select(
        McpServerRegistry.server_id,
        McpServerRegistry.first_seen,
        McpServerRegistry.last_seen,
        McpServerRegistry.last_scanned,
        McpServerRegistry.verdict,
        McpServerRegistry.risk_tier,
        McpServerRegistry.registry_source,
        McpServerRegistry.name,
        McpServerRegistry.last_assessed,
    )
    result = conn.execute(stmt)
    return list(result.all())


def build_registry_first_seen_cohort_report(conn) -> dict:
    """Registry rows -> first_seen month cohort report.

    Returns:
        {"generated_at": iso8601,
         "cohorts": [{"cohort": "YYYY-MM", "total": int, "assessed": int,
                      "unassessed": int, "tier_counts": {tier: int},
                      "top_verdicts": {verdict: int}}, ...],
         "totals": {"servers": int, "assessed": int, "coverage_pct": float}}
    """
    rows = _fetch_rows(conn)

    cohorts: dict = {}
    for row in rows:
        server_id = row[0]
        first_seen = row[1]
        verdict = row[4]
        risk_tier = row[5]
        assessed = _is_assessed(verdict, row[8])

        key = _cohort_key(first_seen)
        entry = cohorts.setdefault(key, {
            "cohort": key,
            "total": 0,
            "assessed": 0,
            "unassessed": 0,
            "tier_counts": {},
            "top_verdicts": {},
            "_server_ids": [],
        })
        entry["total"] += 1
        if assessed:
            entry["assessed"] += 1
        else:
            entry["unassessed"] += 1

        tier = (risk_tier or "").strip() or "unknown"
        entry["tier_counts"][tier] = entry["tier_counts"].get(tier, 0) + 1

        vd = (verdict or "").strip() or "unknown"
        entry["top_verdicts"][vd] = entry["top_verdicts"].get(vd, 0) + 1
        entry["_server_ids"].append(server_id)

    out_cohorts = []
    for key in sorted(cohorts.keys()):
        entry = cohorts[key]
        top = sorted(entry["top_verdicts"].items(), key=lambda kv: (-kv[1], kv[0]))
        out_cohorts.append({
            "cohort": entry["cohort"],
            "total": entry["total"],
            "assessed": entry["assessed"],
            "unassessed": entry["unassessed"],
            "tier_counts": dict(sorted(entry["tier_counts"].items(),
                                       key=lambda kv: (-kv[1], kv[0]))),
            "top_verdicts": dict(top[:MAX_TOP_VERDICTS]),
        })

    servers = sum(c["total"] for c in out_cohorts)
    assessed_total = sum(c["assessed"] for c in out_cohorts)
    coverage_pct = float(assessed_total) * 100.0 / float(servers) if servers else 0.0

    return {
        "generated_at": _now_iso(),
        "cohorts": out_cohorts,
        "totals": {
            "servers": servers,
            "assessed": assessed_total,
            "coverage_pct": coverage_pct,
        },
    }


def run(argv=None) -> int:
    """Build the report against the live registry and print it. Exit code 0 on success."""
    parser = argparse.ArgumentParser(description="Registry first_seen month cohort report")
    parser.add_argument("--demo", action="store_true",
                        help="print the report shape without touching the database")
    args = parser.parse_args(argv)

    if args.demo:
        demo = {
            "generated_at": _now_iso(),
            "cohorts": [
                {"cohort": "2026-10", "total": 3, "assessed": 2, "unassessed": 1,
                 "tier_counts": {"HIGH": 1, "MEDIUM": 1, "unknown": 1},
                 "top_verdicts": {"HIGH": 1, "MEDIUM": 1, "unreviewed": 1}},
                {"cohort": "2026-11", "total": 2, "assessed": 0, "unassessed": 2,
                 "tier_counts": {"unknown": 2},
                 "top_verdicts": {"unreviewed": 2}},
            ],
            "totals": {"servers": 5, "assessed": 2, "coverage_pct": 40.0},
        }
        print(json.dumps(demo, indent=2))
        return 0

    db = SessionLocal()
    try:
        report = build_registry_first_seen_cohort_report(db)
    except Exception as exc:
        print(f"[registry_first_seen_cohort_report] registry read failed: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()

    print(json.dumps(report, indent=2))
    t = report["totals"]
    print(f"[registry_first_seen_cohort_report] cohorts={len(report['cohorts'])} "
          f"servers={t['servers']} assessed={t['assessed']} coverage_pct={t['coverage_pct']:.1f}")
    return 0


if __name__ == "__main__":  # self-test: in-memory store + real model, no live DB needed
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    # 5 registry rows across 2 first_seen months: 2 assessed, 3 unassessed,
    # mixed verdict / risk_tier values.
    s.add(McpServerRegistry(server_id="s1", name="Alpha MCP", url="https://example.invalid/a",
                            registry_source="github", first_seen=datetime(2026, 10, 3, 9, 0, tzinfo=timezone.utc),
                            last_seen=datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc),
                            verdict="HIGH", risk_tier="HIGH",
                            last_assessed=datetime(2026, 10, 20, 9, 0, tzinfo=timezone.utc)))
    s.add(McpServerRegistry(server_id="s2", name="Beta MCP", url="https://example.invalid/b",
                            registry_source="npm", first_seen=datetime(2026, 10, 17, 9, 0, tzinfo=timezone.utc),
                            verdict="MEDIUM", risk_tier="MEDIUM"))
    s.add(McpServerRegistry(server_id="s3", name="Gamma MCP", url="https://example.invalid/c",
                            registry_source="github", first_seen=datetime(2026, 10, 28, 9, 0, tzinfo=timezone.utc),
                            verdict="unreviewed", risk_tier=None))
    s.add(McpServerRegistry(server_id="s4", name="Delta MCP", url="https://example.invalid/d",
                            registry_source="official", first_seen=datetime(2026, 11, 4, 9, 0, tzinfo=timezone.utc),
                            verdict="unreviewed", risk_tier=None))
    s.add(McpServerRegistry(server_id="s5", name="Epsilon MCP", url="https://example.invalid/e",
                            registry_source="npm", first_seen=datetime(2026, 11, 19, 9, 0, tzinfo=timezone.utc),
                            verdict="unreviewed"))
    s.commit()

    report = build_registry_first_seen_cohort_report(s)

    assert len(report["cohorts"]) == 2, report
    assert sum(c["total"] for c in report["cohorts"]) == 5, report
    assert report["totals"]["servers"] == 5, report
    assert report["totals"]["assessed"] == 2, report
    cov = report["totals"]["coverage_pct"]
    assert isinstance(cov, float) and 0.0 <= cov <= 100.0, report
    assert abs(cov - 40.0) < 1e-6, report
    assert report["generated_at"], report

    by_cohort = {c["cohort"]: c for c in report["cohorts"]}
    assert set(by_cohort) == {"2026-10", "2026-11"}, by_cohort
    assert by_cohort["2026-10"]["total"] == 3, by_cohort
    assert by_cohort["2026-11"]["total"] == 2, by_cohort
    assert by_cohort["2026-10"]["assessed"] == 2, by_cohort
    assert by_cohort["2026-10"]["unassessed"] == 1, by_cohort
    assert by_cohort["2026-11"]["assessed"] == 0, by_cohort
    assert by_cohort["2026-11"]["unassessed"] == 2, by_cohort
    assert by_cohort["2026-10"]["tier_counts"]["HIGH"] == 1, by_cohort
    assert by_cohort["2026-10"]["tier_counts"]["MEDIUM"] == 1, by_cohort
    assert by_cohort["2026-10"]["tier_counts"]["unknown"] == 1, by_cohort
    assert by_cohort["2026-10"]["top_verdicts"]["HIGH"] == 1, by_cohort
    assert by_cohort["2026-11"]["top_verdicts"]["unreviewed"] == 2, by_cohort

    # edge case: an empty registry -> no cohorts, 0.0 coverage (never a crash)
    empty_eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(empty_eng)
    empty_s = sessionmaker(bind=empty_eng, autoflush=False, autocommit=False)()
    empty_report = build_registry_first_seen_cohort_report(empty_s)
    assert empty_report["cohorts"] == [], empty_report
    assert empty_report["totals"]["servers"] == 0, empty_report
    assert empty_report["totals"]["coverage_pct"] == 0.0, empty_report

    # CLI demo path prints JSON and exits 0
    assert run(["--demo"]) == 0

    s.close()
    empty_s.close()
    print("PASS")
