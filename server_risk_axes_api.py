from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, Optional
from app.db import get_session
from app.rating_view import pool_safe_canonical
from app.models import McpServerRegistry, McpLlmAxisScore
from app.rating_view import published_scores
from unauth_access import resolve_unauth_access
from serving_model_allowlist import serving_model_allowlist
from datetime import datetime

router = APIRouter()


def _recency(r):
    """Sort key for 'newest': a row with no scored_at is older than any dated row; id breaks ties."""
    return (r.scored_at is not None, r.scored_at or datetime.min, r.id or 0)

class AxisScore(BaseModel):
    # nullable: p_critical/p_danger/label are routinely NULL in the data
    label: Optional[str] = None
    p_top: Optional[float] = None
    p_critical: Optional[float] = None
    p_danger: Optional[float] = None
    escalated: Optional[bool] = None

class RiskAxesResponse(BaseModel):
    axes: Dict[str, AxisScore]
    model_overall_risk: Optional[str] = None  # the model's own label; axes carry the published tier
    server_id: Optional[str] = None             # the listing that answers
    requested_server_id: Optional[str] = None   # set when the requested id is an alias listing
    unauth_access: Optional[str] = None  # OPEN_EXEC/OPEN_BENIGN/OPEN/GATED/UNREACHABLE from the isolated live-probe table

def get_server_risk_axes(db, server_id: str, version: Optional[str] = None) -> dict:
    # DB-direct (was an HTTP hop to the :8772 write-service that isn't running in the
    # prod container -> 500 Connection refused, zo-sentinel #12368). Same query, local session.
    q = db.query(
        McpLlmAxisScore.server_id, McpLlmAxisScore.axis_name, McpLlmAxisScore.label, McpLlmAxisScore.p_top,
        McpLlmAxisScore.p_critical, McpLlmAxisScore.p_danger, McpLlmAxisScore.escalated,
        McpLlmAxisScore.model_version,  # read by published_scores (held-back pool), not returned
        McpLlmAxisScore.scored_at, McpLlmAxisScore.id,  # newest-per-axis pick, not returned
    ).filter(McpLlmAxisScore.server_id == server_id)
    if version:
        q = q.filter(McpLlmAxisScore.decision_rule_version == version)

    # The SERVED row per axis, the same pick as GET /axis-scores/summary/{id},
    # /verdict_summary/{id} (#18688) and /export/{id} (#18687): the operator serving
    # allowlist first, then the newest scored_at per axis (an undated row is oldest; id
    # breaks ties). This used to loop over EVERY stored row into a dict, so the last
    # history row in table order won: on prod 2026-12-25, 23 of 75 sampled scored servers
    # served other axes here than /axis-scores/summary, 5 a different overall_risk label.
    rows = q.all()
    allowlist = serving_model_allowlist()
    if allowlist is not None:
        allowed = set(allowlist)
        rows = [r for r in rows if r.model_version in allowed]
    newest = {}
    for r in rows:
        cur = newest.get(r.axis_name)
        if cur is None or _recency(r) > _recency(cur):
            newest[r.axis_name] = r

    axes = {}
    rows, model_overall = published_scores(db, server_id, [newest[k] for k in sorted(newest)])
    for row in rows:
        axes[row.axis_name] = {
            'label': row.label,
            'p_top': row.p_top,
            'p_critical': row.p_critical,
            'p_danger': row.p_danger,
            'escalated': bool(row.escalated) if row.escalated is not None else None,
        }

    return {"axes": axes, "model_overall_risk": model_overall}

@router.get("/servers/{server_id}/risk_axes", response_model=RiskAxesResponse)
def read_server_risk_axes(
    server_id: str,
    version: Optional[str] = Query(None),
    db_session=Depends(get_session)
):
    # Verify server exists in registry
    if not db_session.query(McpServerRegistry).filter(McpServerRegistry.server_id == server_id).first():
        raise HTTPException(status_code=404, detail="Server not found")
    # An alias listing (server_identity: the same server listed by another directory) answers
    # with its canonical's one assessment, as /s/{alias} (301), the badge and the MCP
    # get_assessment tool already do (app/identity.py). On prod 2026-12-26 these per-server JSON
    # routes served the alias row's own never-scored or stale registry tier instead: 10 of 13
    # sampled aliases contradicted the canonical's served tier (e.g. CRITICAL served as
    # unassessed). Fails open to the id itself (identity off, table missing, canonical gone).
    # requested_server_id is the id asked for when it differs, as on /verdict_summary.
    requested_id = server_id
    canon = pool_safe_canonical(db_session, server_id)
    if canon != server_id and db_session.query(McpServerRegistry).filter(
            McpServerRegistry.server_id == canon).first() is not None:
        server_id = canon

    result = get_server_risk_axes(db_session, server_id, version)
    result["server_id"] = server_id
    result["requested_server_id"] = requested_id if requested_id != server_id else None
    # additive, fail-open: resolve_unauth_access returns None if the feature is off,
    # the table is absent, or any error -- never degrades the axes response.
    result["unauth_access"] = resolve_unauth_access(db_session, server_id)
    return result

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.db import get_session
    from app.models import McpServerRegistry, McpLlmAxisScore
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Setup test database
    from sqlalchemy.pool import StaticPool
    test_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    TestSession = sessionmaker(bind=test_engine)
    test_session = TestSession()

    # Create tables
    McpServerRegistry.__table__.create(test_engine)
    McpLlmAxisScore.__table__.create(test_engine)

    # Add test data
    test_server = McpServerRegistry(server_id="abc123", name="Test Server")
    test_session.add(test_server)

    test_axes = [
        McpLlmAxisScore(
            server_id="abc123",
            axis_name="overall_risk",
            label="Overall Risk",
            p_top=0.9,
            p_critical=0.8,
            p_danger=0.7,
            escalated=True,
            decision_rule_version="1.0"
        ),
        McpLlmAxisScore(
            server_id="abc123",
            axis_name="auth_strength",
            label="Authentication Strength",
            p_top=0.8,
            p_critical=0.7,
            p_danger=0.6,
            escalated=False,
            decision_rule_version="1.0"
        ),
        McpLlmAxisScore(
            server_id="abc123",
            axis_name="capability_breadth",
            label="Capability Breadth",
            p_top=0.7,
            p_critical=0.6,
            p_danger=0.5,
            escalated=False,
            decision_rule_version="1.0"
        ),
        McpLlmAxisScore(
            server_id="abc123",
            axis_name="data_sensitivity",
            label="Data Sensitivity",
            p_top=0.6,
            p_critical=0.5,
            p_danger=0.4,
            escalated=False,
            decision_rule_version="1.0"
        ),
        McpLlmAxisScore(
            server_id="abc123",
            axis_name="network_egress",
            label="Network Egress",
            p_top=0.5,
            p_critical=0.4,
            p_danger=0.3,
            escalated=False,
            decision_rule_version="1.0"
        ),
        McpLlmAxisScore(
            server_id="abc123",
            axis_name="maintainer_trust",
            label="Maintainer Trust",
            p_top=0.4,
            p_critical=0.3,
            p_danger=0.2,
            escalated=False,
            decision_rule_version="1.0"
        ),
        McpLlmAxisScore(
            server_id="abc123",
            axis_name="exploit_surface",
            label="Exploit Surface",
            p_top=0.3,
            p_critical=0.2,
            p_danger=0.1,
            escalated=False,
            decision_rule_version="1.0"
        )
    ]
    for i, a in enumerate(test_axes, 1):  # SQLite: BigInteger PK does not autoincrement; model_version NOT NULL
        a.id = i
        a.model_version = "v1"
    test_session.add_all(test_axes)
    test_session.commit()

    # Create the app, then override its session dependency
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = lambda: test_session

    client = TestClient(app)

    # Test the endpoint
    response = client.get("/servers/abc123/risk_axes")
    assert response.status_code == 200
    data = response.json()
    assert len(data["axes"]) == 7
    assert all(isinstance(axis, dict) for axis in data["axes"].values())
    assert all("label" in axis for axis in data["axes"].values())
    assert all("p_top" in axis for axis in data["axes"].values())
    assert all("p_critical" in axis for axis in data["axes"].values())
    assert all("p_danger" in axis for axis in data["axes"].values())
    assert all("escalated" in axis for axis in data["axes"].values())
    assert data["axes"]["overall_risk"]["escalated"] is True
    assert data["axes"]["auth_strength"]["escalated"] is False

    print("PASS")