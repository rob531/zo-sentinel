from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

import served_tier
from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry
from app.rating_view import pool_safe_canonical
from app.rating_view import record_tier, shown_scores, stored_unrated
from verdict_breakdown_api import _latest_model_version

router = APIRouter(prefix="/entity", tags=["entity"])


class AxisScore(BaseModel):
    axis_name: str
    label: Optional[str] = None
    label_index: Optional[int] = None
    p_top: Optional[float] = None
    p_critical: Optional[float] = None
    escalated: Optional[bool] = None
    scored_at: Optional[datetime] = None


class EntityDetail(BaseModel):
    server_id: str
    requested_server_id: Optional[str] = None   # set when the requested id is an alias listing
    name: Optional[str] = None
    registry_source: Optional[str] = None
    status: str                      # assessed | unassessed | under_recalibration
    trust_score: Optional[float] = None
    verdict: Optional[str] = None
    risk_tier: Optional[str] = None
    last_assessed: Optional[datetime] = None
    scan_count: Optional[int] = None
    axes: List[AxisScore]
    meta: Dict[str, Optional[str]]


@router.get("/{server_id}", response_model=EntityDetail)
def get_entity_detail(server_id: str, db: Session = Depends(get_session)) -> EntityDetail:
    """One server with the axis scores of its newest served model version.

    Most registry rows have no trust score, verdict or assessment time, so those are null
    rather than an error. Labels the public page hides are hidden here too.
    """
    server = db.get(McpServerRegistry, server_id)
    if server is None:
        raise HTTPException(status_code=404, detail="Server not found")
    # An alias listing (server_identity: the same server listed by another directory) answers
    # with its canonical's one assessment, as /s/{alias} (301), the badge and the MCP
    # get_assessment tool already do (app/identity.py). On prod 2026-12-26 these per-server JSON
    # routes served the alias row's own never-scored or stale registry tier instead: 10 of 13
    # sampled aliases contradicted the canonical's served tier (e.g. CRITICAL served as
    # unassessed). Fails open to the id itself (identity off, table missing, canonical gone).
    requested_id = server_id
    canon = pool_safe_canonical(db, server_id)
    if canon != server_id:
        canon_row = db.get(McpServerRegistry, canon)
        if canon_row is not None:
            server_id, server = canon, canon_row

    model_version = _latest_model_version(db, server_id)
    hidden = served_tier.is_hidden(server.name, server.description, server.url, model_version)
    # The hold hides the model's labels; the tier a standing record states still shows.
    stated = record_tier(db, server_id) if hidden or model_version is None else None
    scores = []
    if model_version is not None and not hidden:
        scores = (db.query(McpLlmAxisScore)
                  .filter(McpLlmAxisScore.server_id == server_id,
                          McpLlmAxisScore.model_version == model_version)
                  .order_by(McpLlmAxisScore.axis_name).all())

    return EntityDetail(
        server_id=server.server_id,
        requested_server_id=requested_id if requested_id != server_id else None,
        name=server.name,
        registry_source=server.registry_source,
        status="assessed" if stated else "under_recalibration" if hidden else "unrated" if stored_unrated(server) else "assessed" if scores else "unassessed",
        trust_score=None if hidden else server.trust_score,
        verdict=None if hidden else server.verdict,
        risk_tier=stated if hidden or stated else server.risk_tier,
        last_assessed=server.last_assessed,
        scan_count=server.scan_count,
        axes=[AxisScore.model_validate(s, from_attributes=True) for s in shown_scores(db, scores)],
        meta={
            "source": "mcp_server_registry",
            "scores_source": "mcp_llm_axis_scores",
            "model_version": None if hidden else model_version,
            "timestamp": datetime.utcnow().isoformat(),
        },
    )


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.main import app
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.models import Base

    # Setup test database
    test_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    # Override dependency for testing
    app.dependency_overrides[get_session] = lambda: TestSession()

    # Seed test data
    test_session = TestSession()
    test_server = McpServerRegistry(
        server_id="test-server-123",
        name="Test Server",
        registry_source="test_source",
        trust_score=0.9,
        verdict="safe",
        risk_tier="low",
        last_assessed=datetime.utcnow(),
        scan_count=5
    )
    test_session.add(test_server)

    test_axes = [
        McpLlmAxisScore(
            server_id="test-server-123",
            axis_name="axis1",
            label="label1",
            label_index=1,
            p_top=0.8,
            p_critical=0.2,
            escalated=False,
            scored_at=datetime.utcnow()
        ),
        McpLlmAxisScore(
            server_id="test-server-123",
            axis_name="axis2",
            label="label2",
            label_index=2,
            p_top=0.7,
            p_critical=0.3,
            escalated=True,
            scored_at=datetime.utcnow()
        )
    ]
    test_session.add_all(test_axes)
    test_session.commit()

    # Test the endpoint
    client = TestClient(app)
    response = client.get("/entity/test-server-123")
    assert response.status_code == 200
    data = response.json()

    # Verify all required fields are present
    assert "server_id" in data
    assert "name" in data
    assert "registry_source" in data
    assert "trust_score" in data
    assert "verdict" in data
    assert "risk_tier" in data
    assert "last_assessed" in data
    assert "scan_count" in data
    assert "axes" in data
    assert len(data["axes"]) == 2  # Should have 2 test axes
    assert "meta" in data

    print("PASS")
