# deps: sqlalchemy
"""registry_event_ecosystem_mix_report.py -- which package ecosystems the
registry feed actually carries.

Pure layer  : summarize(rows) / build_report(rows) -> ecosystem mix report.
Data seam   : load_event_rows(db) reads the REAL app table
               (mcp_registry_events) through app.db.get_session and
               app.models.McpRegistryEvent.

Read-only: no DB writes, no network calls. The pure layer is standard library
only and never mutates the rows it is given.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List, Optional

from app.db import get_session
from app.models import McpRegistryEvent

UNKNOWN = "(unknown)"


# ---------------------------------------------------------------- pure layer

def _text(value: Any) -> str:
    """Normalise a possibly-missing label to a stripped string."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def summarize(rows: List[dict]) -> Dict[str, Any]:
    """Mix mcp_registry_events rows by ecosystem and registry_type.

    rows: dicts with keys 'ecosystem', 'registry_type', 'registry_name'
    (any may be missing/empty) and optionally 'published_at'.

    Returns {"total": int,
             "by_ecosystem": {ecosystem: {"count": int,
                                          "registries": {registry_name: int},
                                          "types": {registry_type: int}}},
             "unknown_ecosystem_count": int,
             "unknown_ecosystem_rate": float,
             "coverage": {"ecosystem_known": {"count": int, "rate": float},
                          "type_known": {"count": int, "rate": float}}}

    Empty ecosystem / registry_type / registry_name values are bucketed under
    the literal key '(unknown)'. The input rows are never mutated.
    """
    rows = list(rows or [])
    total = len(rows)

    by_ecosystem: Dict[str, Dict[str, Any]] = {}
    unknown_ecosystem_count = 0
    ecosystem_known = 0
    type_known = 0

    for row in rows:
        if not isinstance(row, dict):
            continue

        ecosystem = _text(row.get("ecosystem")) or UNKNOWN
        registry_name = _text(row.get("registry_name")) or UNKNOWN
        registry_type = _text(row.get("registry_type")) or UNKNOWN

        if ecosystem == UNKNOWN:
            unknown_ecosystem_count += 1
        else:
            ecosystem_known += 1
        if registry_type != UNKNOWN:
            type_known += 1

        bucket = by_ecosystem.get(ecosystem)
        if bucket is None:
            bucket = {"count": 0, "registries": {}, "types": {}}
            by_ecosystem[ecosystem] = bucket
        bucket["count"] += 1
        bucket["registries"][registry_name] = bucket["registries"].get(registry_name, 0) + 1
        bucket["types"][registry_type] = bucket["types"].get(registry_type, 0) + 1

    ordered_ecosystems = {
        eco: {
            "count": by_ecosystem[eco]["count"],
            "registries": {k: by_ecosystem[eco]["registries"][k]
                           for k in sorted(by_ecosystem[eco]["registries"])},
            "types": {k: by_ecosystem[eco]["types"][k]
                      for k in sorted(by_ecosystem[eco]["types"])},
        }
        for eco in sorted(by_ecosystem)
    }

    if total:
        unknown_rate = round(unknown_ecosystem_count / total, 4)
        eco_rate = round(ecosystem_known / total, 4)
        type_rate = round(type_known / total, 4)
    else:
        unknown_rate = 0.0
        eco_rate = 0.0
        type_rate = 0.0

    return {
        "total": total,
        "by_ecosystem": ordered_ecosystems,
        "unknown_ecosystem_count": unknown_ecosystem_count,
        "unknown_ecosystem_rate": unknown_rate,
        "coverage": {
            "ecosystem_known": {"count": ecosystem_known, "rate": eco_rate},
            "type_known": {"count": type_known, "rate": type_rate},
        },
    }


def build_report(rows: List[dict]) -> Dict[str, Any]:
    """Same shape as summarize(); kept as the report-builder entry point."""
    return summarize(rows)


# ------------------------------------------------------------- real data layer

def load_event_rows(db, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Read mcp_registry_events via the app session -> report rows."""
    q = db.query(
        McpRegistryEvent.ecosystem,
        McpRegistryEvent.registry_type,
        McpRegistryEvent.registry_name,
        McpRegistryEvent.published_at,
    )
    if limit:
        q = q.limit(int(limit))
    out: List[Dict[str, Any]] = []
    for ecosystem, registry_type, registry_name, published_at in q.all():
        out.append({
            "ecosystem": ecosystem or "",
            "registry_type": registry_type or "",
            "registry_name": registry_name or "",
            "published_at": published_at.isoformat() if published_at else None,
        })
    return out


# ----------------------------------------------------------------------- CLI

def main(argv: Optional[List[str]] = None) -> Dict[str, Any]:
    """Read the real registry events and print the mix report as JSON."""
    ap = argparse.ArgumentParser(description="Registry event ecosystem mix report")
    ap.add_argument("--db", action="store_true", help="read the real mcp_registry_events rows")
    ap.add_argument("--limit", type=int, default=0, help="cap the number of event rows")
    args = ap.parse_args(argv)

    if not args.db:
        return {}

    gen = get_session()
    db = next(gen)
    try:
        rows = load_event_rows(db, args.limit or None)
    finally:
        try:
            gen.close()
        except Exception:
            pass

    report = build_report(rows)
    print(json.dumps(report, indent=2, sort_keys=False))
    return report


def _self_test() -> int:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    rows = [
        {"ecosystem": "npm", "registry_name": "npmjs", "registry_type": "npm",
         "published_at": "2026-01-01T00:00:00+00:00"},
        {"ecosystem": "npm", "registry_name": "npmjs", "registry_type": "npm",
         "published_at": "2026-01-02T00:00:00+00:00"},
        {"ecosystem": "npm", "registry_name": "npmjs", "registry_type": "npm",
         "published_at": None},
        {"ecosystem": "pypi", "registry_name": "pypi", "registry_type": "pypi",
         "published_at": "2026-01-03T00:00:00+00:00"},
        {"ecosystem": "", "registry_name": "", "registry_type": "",
         "published_at": None},
    ]
    frozen = json.dumps(rows, sort_keys=True)

    rep = summarize(rows)
    assert set(rep) == {"total", "by_ecosystem", "unknown_ecosystem_count",
                         "unknown_ecosystem_rate", "coverage"}, rep
    assert rep["total"] == 5, rep
    assert rep["by_ecosystem"]["npm"]["count"] == 3, rep
    assert rep["by_ecosystem"]["npm"]["registries"]["npmjs"] == 3, rep
    assert rep["by_ecosystem"]["npm"]["types"]["npm"] == 3, rep
    assert rep["by_ecosystem"]["pypi"]["count"] == 1, rep
    assert rep["by_ecosystem"][UNKNOWN]["count"] == 1, rep
    assert rep["unknown_ecosystem_count"] == 1, rep
    assert rep["unknown_ecosystem_rate"] == 0.2, rep
    assert rep["coverage"]["ecosystem_known"]["count"] == 4, rep
    assert rep["coverage"]["ecosystem_known"]["rate"] == 0.8, rep
    assert rep["coverage"]["type_known"]["count"] == 4, rep
    assert json.dumps(rows, sort_keys=True) == frozen, "input rows were mutated"

    empty = summarize([])
    assert empty["total"] == 0, empty
    assert empty["by_ecosystem"] == {}, empty
    assert empty["unknown_ecosystem_count"] == 0, empty
    assert empty["unknown_ecosystem_rate"] == 0.0, empty
    assert empty["coverage"]["ecosystem_known"] == {"count": 0, "rate": 0.0}, empty
    assert empty["coverage"]["type_known"] == {"count": 0, "rate": 0.0}, empty

    assert build_report(rows) == rep, "build_report must return the summarize shape"

    # real data layer: mcp_registry_events over SQLite
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    try:
        s.add(McpRegistryEvent(id=1, registry_name="npmjs", version="1.0.0",
                                registry_type="npm", ecosystem="npm"))
        s.add(McpRegistryEvent(id=2, registry_name="pypi", version="2.0.0",
                                registry_type="pypi", ecosystem="pypi"))
        s.add(McpRegistryEvent(id=3, registry_name="ghcr", version="3.0.0",
                                registry_type="", ecosystem=""))
        s.commit()
        loaded = load_event_rows(s)
        assert len(loaded) == 3, loaded
        db_rep = build_report(loaded)
        assert db_rep["total"] == 3, db_rep
        assert db_rep["by_ecosystem"]["npm"]["count"] == 1, db_rep
        assert db_rep["unknown_ecosystem_count"] == 1, db_rep
    finally:
        s.close()

    print("PASS")
    return 0


if __name__ == "__main__":
    if "--db" in sys.argv[1:]:
        main([a for a in sys.argv[1:] if a != "--db"])
    else:
        raise SystemExit(_self_test())
