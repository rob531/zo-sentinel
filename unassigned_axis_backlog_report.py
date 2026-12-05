"""unassigned_axis_backlog_report.py -- axis-score completeness / scoring backlog.

For every server in mcp_server_registry, measures which of the 7 legal
axis_name values are present in mcp_llm_axis_scores, and reports the coverage
gap: fully scored vs partial vs never scored (the scoring backlog).

Read-only. Reads the REAL app data layer (app.db / app.models) -- no stubs.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.db import SessionLocal
from app.models import McpLlmAxisScore, McpServerRegistry

REQUIRED_AXES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)

MAX_WORST_SERVERS = 50


def _registry_server_ids(db: Session) -> List[str]:
    rows = db.execute(
        select(McpServerRegistry.server_id).order_by(McpServerRegistry.server_id)
    ).scalars().all()
    return [str(r) for r in rows if r is not None]


def _axis_presence(db: Session) -> Dict[str, set]:
    """server_id -> set of the required axis names it has at least one score for."""
    rows = db.execute(
        select(McpLlmAxisScore.server_id, McpLlmAxisScore.axis_name)
        .where(McpLlmAxisScore.axis_name.in_(REQUIRED_AXES))
        .distinct()
    ).all()
    presence: Dict[str, set] = {}
    for server_id, axis_name in rows:
        if server_id is None or axis_name is None:
            continue
        presence.setdefault(str(server_id), set()).add(str(axis_name))
    return presence


def build_axis_coverage_report(db_session: Session) -> dict:
    """Axis-score completeness report over the registry (read-only)."""
    server_ids = _registry_server_ids(db_session)
    presence = _axis_presence(db_session)

    total = len(server_ids)
    fully_scored = 0
    partial = 0
    unscored = 0
    missing_axis_counts = {axis: 0 for axis in REQUIRED_AXES}
    gaps: List[dict] = []

    for server_id in server_ids:
        present = presence.get(server_id, set())
        present = {a for a in present if a in REQUIRED_AXES}
        missing = [axis for axis in REQUIRED_AXES if axis not in present]
        n_present = len(present)
        if n_present == len(REQUIRED_AXES):
            fully_scored += 1
            continue
        if n_present == 0:
            unscored += 1
        else:
            partial += 1
        for axis in missing:
            missing_axis_counts[axis] += 1
        gaps.append({
            "server_id": server_id,
            "present_axes": n_present,
            "missing_axes": missing,
        })

    gaps.sort(key=lambda g: (g["present_axes"], g["server_id"]))
    coverage_rate = (float(fully_scored) / total) if total else 0.0

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "required_axes": list(REQUIRED_AXES),
        "servers_total": total,
        "fully_scored": fully_scored,
        "partial": partial,
        "unscored": unscored,
        "coverage_rate": round(coverage_rate, 4),
        "missing_axis_counts": missing_axis_counts,
        "worst_servers": gaps[:MAX_WORST_SERVERS],
    }


def run_report() -> dict:
    """Open the app DB session and return the axis coverage report."""
    session = SessionLocal()
    try:
        return build_axis_coverage_report(session)
    finally:
        session.close()


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite store
    from fastapi import FastAPI, Depends
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpServerRegistry(server_id="srv_full", name="Full MCP",
                            url="https://github.com/example/full",
                            registry_source="github"))
    s.add(McpServerRegistry(server_id="srv_three", name="Three MCP",
                            url="https://github.com/example/three",
                            registry_source="github"))
    s.add(McpServerRegistry(server_id="srv_one", name="One MCP",
                            url="https://github.com/example/one",
                            registry_source="github"))
    s.add(McpServerRegistry(server_id="srv_none", name="None MCP",
                            url="https://github.com/example/none",
                            registry_source="github"))
    for _i, (ax, lbl) in enumerate((("overall_risk", "HIGH"), ("auth_strength", "STRONG"),
                    ("capability_breadth", "BROAD"), ("data_sensitivity", "CRITICAL"),
                    ("network_egress", "EXTERNAL"), ("maintainer_trust", "ESTABLISHED"),
                    ("exploit_surface", "MODERATE")), start=1):
        s.add(McpLlmAxisScore(id=_i, server_id="srv_full", axis_name=ax, label=lbl,
                              model_version="v3.0_40974559"))
    for _i, (ax, lbl) in enumerate((("overall_risk", "LOW"), ("auth_strength", "WEAK"),
                    ("data_sensitivity", "LOW")), start=101):
        s.add(McpLlmAxisScore(id=_i, server_id="srv_three", axis_name=ax, label=lbl,
                              model_version="v3.0_40974559"))
    s.add(McpLlmAxisScore(id=201, server_id="srv_one", axis_name="overall_risk",
                          label="LOW", model_version="v3.0_40974559"))
    s.commit()

    that_app = FastAPI()

    @that_app.get("/api/axis-coverage")
    def _axis_coverage(session: Session = Depends(get_session)):
        return build_axis_coverage_report(session)

    def override_get_session():
        yield s

    that_app.dependency_overrides[get_session] = override_get_session
    from fastapi.testclient import TestClient
    client = TestClient(that_app)
    resp = client.get("/api/axis-coverage")
    assert resp.status_code == 200, resp.text
    assert resp.json()["servers_total"] == 4, resp.text

    report = build_axis_coverage_report(s)
    assert report["servers_total"] == 4, report
    assert report["fully_scored"] == 1, report
    assert report["unscored"] == 1, report
    assert report["partial"] == 2, report
    assert set(report["missing_axis_counts"]) == set(REQUIRED_AXES), report
    assert report["missing_axis_counts"]["overall_risk"] == 1, report
    assert report["missing_axis_counts"]["exploit_surface"] == 3, report
    assert report["required_axes"] == list(REQUIRED_AXES), report
    assert report["coverage_rate"] == 0.25, report
    worst = report["worst_servers"]
    assert worst[0]["server_id"] == "srv_none", worst
    assert worst[0]["present_axes"] == 0 and len(worst[0]["missing_axes"]) == 7, worst
    assert worst[-1]["server_id"] == "srv_three", worst
    assert worst[-1]["present_axes"] == 3, worst

    # edge case: empty registry -> zero-safe report
    s.query(McpLlmAxisScore).delete()
    s.query(McpServerRegistry).delete()
    s.commit()
    empty = build_axis_coverage_report(s)
    assert empty["servers_total"] == 0, empty
    assert empty["coverage_rate"] == 0.0, empty
    assert empty["worst_servers"] == [], empty
    s.close()
    print("PASS")
