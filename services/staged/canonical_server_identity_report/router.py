"""canonical_server_identity_report.py -- canonical identity report for the registry.

Resolves the canonical server identity of every row in mcp_server_registry via the
server_identity table (migration 0018), so family/rollup reporting groups the right
servers together instead of double-counting aliases.

Reads the REAL app data layer (app.db / app.models): mcp_server_registry joined to
server_identity. No writes, no network, no protected-module imports.
"""
from __future__ import annotations

import json
import sys
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, ServerIdentity

router = APIRouter(prefix="/api", tags=["identity"])

UNCLASSIFIED = "UNCLASSIFIED"

IDENTITY_FIELDS = ("base_key", "identity_key", "identity_class",
                   "canonical_server_id", "rule", "set_at", "updated_at")


def _iso(value) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def fetch_identity_rows(db: Session) -> List[dict]:
    """Registry rows (server_id, name) left-joined to their identity row."""
    stmt = (
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            ServerIdentity.base_key,
            ServerIdentity.identity_key,
            ServerIdentity.identity_class,
            ServerIdentity.canonical_server_id,
            ServerIdentity.rule,
            ServerIdentity.set_at,
            ServerIdentity.updated_at,
        )
        .select_from(McpServerRegistry)
        .outerjoin(ServerIdentity, ServerIdentity.server_id == McpServerRegistry.server_id)
        .order_by(McpServerRegistry.server_id)
    )
    rows: List[dict] = []
    for r in db.execute(stmt).all():
        rows.append({
            "server_id": r[0],
            "name": r[1],
            "base_key": r[2],
            "identity_key": r[3],
            "identity_class": r[4],
            "canonical_server_id": r[5],
            "rule": r[6],
            "set_at": r[7],
            "updated_at": r[8],
        })
    return rows


def build_identity_map(rows: List[dict]) -> Dict[str, dict]:
    """rows -> {server_id: identity record}. Pure: no DB access.

    A registry row without a server_identity row is reported as identity_class
    'UNCLASSIFIED' (and is its own canonical) rather than dropped.
    """
    identity_map: Dict[str, dict] = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        sid = row.get("server_id")
        if not sid:
            continue
        canonical = row.get("canonical_server_id")
        if canonical is None or canonical == "":
            identity_map[sid] = {
                "server_id": sid,
                "base_key": None,
                "identity_key": None,
                "identity_class": UNCLASSIFIED,
                "canonical_server_id": sid,
                "rule": None,
                "set_at": None,
                "updated_at": None,
            }
            continue
        identity_map[sid] = {
            "server_id": sid,
            "base_key": row.get("base_key"),
            "identity_key": row.get("identity_key"),
            "identity_class": row.get("identity_class") or UNCLASSIFIED,
            "canonical_server_id": canonical,
            "rule": row.get("rule"),
            "set_at": _iso(row.get("set_at")),
            "updated_at": _iso(row.get("updated_at")),
        }
    return identity_map


def summarize_identity_map(identity_map: Dict[str, dict]) -> dict:
    """Rollup of an identity map. Pure: no DB access."""
    entries = list((identity_map or {}).values())
    with_identity = [e for e in entries if e.get("identity_class") != UNCLASSIFIED]
    without_identity = len(entries) - len(with_identity)
    unclassified_count = sum(1 for e in entries if e.get("identity_class") == UNCLASSIFIED)

    groups: Dict[str, List[str]] = {}
    for e in with_identity:
        groups.setdefault(e.get("canonical_server_id") or e.get("server_id"), []).append(e.get("server_id"))
    canonical_groups = [
        {"canonical_server_id": canon, "member_count": len(members), "members": sorted(members)}
        for canon, members in sorted(groups.items(), key=lambda kv: (-len(kv[1]), str(kv[0])))
    ]
    largest = max((g["member_count"] for g in canonical_groups), default=0)
    return {
        "total_servers": len(entries),
        "with_identity": len(with_identity),
        "without_identity": without_identity,
        "canonical_groups": canonical_groups,
        "largest_group_size": largest,
        "unclassified_count": unclassified_count,
    }


def build_identity_report(db: Session) -> dict:
    """DB read + rollup: {'identity_map': ..., 'summary': ...}."""
    identity_map = build_identity_map(fetch_identity_rows(db))
    return {"identity_map": identity_map, "summary": summarize_identity_map(identity_map)}


@router.get("/identity/report")
def identity_report(db: Session = Depends(get_session)) -> dict:
    """Canonical-identity rollup over the whole registry."""
    return build_identity_report(db)["summary"]


def self_test() -> int:
    """CI-safe self-test: real app imports, SQLite via dependency override."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpServerRegistry(server_id="srv1", name="Alpha MCP",
                            url="https://github.com/example/alpha",
                            registry_source="github"))
    s.add(McpServerRegistry(server_id="srv2", name="Beta MCP",
                            url="https://github.com/example/beta",
                            registry_source="github"))
    s.add(McpServerRegistry(server_id="srv3", name="Gamma MCP",
                            url="https://github.com/example/gamma",
                            registry_source="github"))
    s.add(ServerIdentity(server_id="srv1", base_key="k-alpha", identity_key="k-alpha",
                         identity_class="canonical", canonical_server_id="canon-1",
                         rule="base_key"))
    s.add(ServerIdentity(server_id="srv2", base_key="k-beta", identity_key="k-alpha",
                         identity_class="alias", canonical_server_id="canon-1",
                         rule="identity_key"))
    s.commit()

    # --- real data path (app.db models over SQLite) ---
    rows = fetch_identity_rows(s)
    identity_map = build_identity_map(rows)
    summary = summarize_identity_map(identity_map)
    assert summary["total_servers"] == 3, summary
    assert summary["with_identity"] == 2, summary
    assert summary["without_identity"] == 1, summary
    assert summary["unclassified_count"] == 1, summary
    assert len(summary["canonical_groups"]) == 1, summary
    assert summary["canonical_groups"][0]["member_count"] == 2, summary
    assert summary["canonical_groups"][0]["canonical_server_id"] == "canon-1", summary
    assert summary["largest_group_size"] == 2, summary
    assert identity_map["srv3"]["identity_class"] == UNCLASSIFIED, identity_map["srv3"]
    assert set(identity_map["srv1"]) == {"server_id", *IDENTITY_FIELDS}, identity_map["srv1"]

    # --- pure-function path with 3 synthetic servers ---
    synthetic = [
        {"server_id": "syn1", "name": "One", "base_key": "b1", "identity_key": "i1",
         "identity_class": "canonical", "canonical_server_id": "canon-1", "rule": "base_key",
         "set_at": None, "updated_at": None},
        {"server_id": "syn2", "name": "Two", "base_key": "b2", "identity_key": "i1",
         "identity_class": "alias", "canonical_server_id": "canon-1", "rule": "identity_key",
         "set_at": None, "updated_at": None},
        {"server_id": "syn3", "name": "Three"},
    ]
    syn_map = build_identity_map(synthetic)
    syn_summary = summarize_identity_map(syn_map)
    assert syn_summary["total_servers"] == 3, syn_summary
    assert syn_summary["without_identity"] == 1, syn_summary
    assert syn_summary["unclassified_count"] == 1, syn_summary
    assert len(syn_summary["canonical_groups"]) == 1, syn_summary
    assert syn_summary["canonical_groups"][0]["member_count"] == 2, syn_summary
    assert syn_summary["canonical_groups"][0]["canonical_server_id"] == "canon-1", syn_summary
    assert syn_map["syn3"]["identity_class"] == UNCLASSIFIED, syn_map["syn3"]

    # --- router over the real dependency override ---
    app = FastAPI()
    app.include_router(router)

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session
    c = TestClient(app)
    r = c.get("/api/identity/report")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["total_servers"] == 3, j
    assert j["canonical_groups"][0]["member_count"] == 2, j

    s.close()
    print("PASS")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--live" in argv:
        from app.db import SessionLocal
        session = SessionLocal()
        try:
            report = build_identity_report(session)
        finally:
            session.close()
        print(json.dumps(report["summary"], indent=2, default=str))
        return 0
    return self_test()


if __name__ == "__main__":
    raise SystemExit(main())
