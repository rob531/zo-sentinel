from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
from app.db import get_session
from app.rating_view import pool_safe_canonical
from app.models import McpServerRegistry, McpLlmAxisScore
from app.rating_view import published_scores
from sqlalchemy.orm import Session
from serving_model_allowlist import serving_model_allowlist

router = APIRouter()


def _recency(r):
    """Sort key for 'newest': a row with no scored_at is older than any dated row; id breaks ties."""
    return (r.scored_at is not None, r.scored_at or datetime.min, r.id or 0)

class AxisScoreSummary(BaseModel):
    axis_name: str
    # nullable columns in mcp_llm_axis_scores
    label: Optional[str] = None
    label_index: Optional[int] = None
    p_top: Optional[float] = None
    p_critical: Optional[float] = None
    p_danger: Optional[float] = None
    escalated: Optional[bool] = None
    scored_at: Optional[str] = None
    model_version: Optional[str] = None
    decision_rule_version: Optional[str] = None

class ServerAxisScoresSummary(BaseModel):
    server_id: str
    axes: List[AxisScoreSummary]
    count: int
    fetched_at: str
    # The model's own overall label. axes/rows carry the published tier (rating_view.published_scores).
    model_overall_risk: Optional[str] = None
    requested_server_id: Optional[str] = None   # set when the requested id is an alias listing

@router.get("/servers/{server_id}/axis-scores-summary", response_model=ServerAxisScoresSummary)
def get_server_axis_scores_summary(server_id: str, db: Session = Depends(get_session)):
    # An alias listing (server_identity: the same server listed by another directory) reads
    # its canonical's rows, as /s/{alias} (301), the badge, MCP get_assessment and (#19491)
    # /verdict_summary, /entity, scoring-consistency and risk_axes do (app/identity.py). On
    # prod 2026-12-26 this route answered all 13 sampled aliases with the alias row's own
    # (mostly empty) scores while the canonical was scored (r11-218). Fails open to the id.
    requested_id, server_id = server_id, pool_safe_canonical(db, server_id)
    # DB-direct (was an HTTP hop + f-string SQL to the :8772 write-service that isn't
    # running in prod -> 500, zo-sentinel #12368). Parameterized ORM, no injection.
    # A SUMMARY: the newest row per axis, the same pick as GET /axis-scores/summary/{id}
    # (axis_scores_query_api). This used to return EVERY stored row, unordered: retired
    # v3.0 / v3.4 scores beside the served one, so one server showed overall_risk HIGH,
    # HIGH and CRITICAL in one response and a first-match reader got a retired verdict.
    # The operator serving allowlist (SERVING_FULL_MODEL_ALLOWLIST, default OFF) is
    # honoured before the pick, as in the sibling route (POSTMORTEM_20261030). History
    # stays at /axis-scores/servers/{id} and /servers/{id}/scoring-timeline.
    q = db.query(McpLlmAxisScore).filter(McpLlmAxisScore.server_id == server_id)
    allowlist = serving_model_allowlist()
    if allowlist is not None:
        q = q.filter(McpLlmAxisScore.model_version.in_(allowlist))
    newest = {}
    for r in q.all():
        cur = newest.get(r.axis_name)
        if cur is None or _recency(r) > _recency(cur):
            newest[r.axis_name] = r
    rows, model_overall = published_scores(db, server_id, [newest[k] for k in sorted(newest)])
    axes = [
        AxisScoreSummary(
            axis_name=r.axis_name,
            label=r.label,
            label_index=r.label_index,
            p_top=r.p_top,
            p_critical=r.p_critical,
            p_danger=r.p_danger,
            escalated=bool(r.escalated) if r.escalated is not None else None,
            scored_at=r.scored_at.isoformat() if r.scored_at else None,
            model_version=r.model_version,
            decision_rule_version=r.decision_rule_version,
        )
        for r in rows
    ]
    return ServerAxisScoresSummary(
        server_id=server_id,
        axes=axes,
        count=len(axes),
        fetched_at=datetime.utcnow().isoformat(),
        model_overall_risk=model_overall,
        requested_server_id=requested_id if requested_id != server_id else None,
    )

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.main import app
    import sqlite3
    from contextlib import contextmanager
    from app.models import Base

    @contextmanager
    def mock_db_session():
        conn = sqlite3.connect(":memory:")
        Base.metadata.create_all(conn)
        session = get_session(override=True)
        try:
            yield session
        finally:
            session.close()
            conn.close()

    def mock_requests_post(*args, **kwargs):
        if "mcp_llm_axis_scores" in kwargs["json"]["query"]:
            return type('MockResponse', (), {
                'json': lambda: [
                    {
                        "server_id": "test_server_1",
                        "axis_name": f"axis_{i}",
                        "label": f"label_{i}",
                        "label_index": i,
                        "p_top": 0.1 * i,
                        "p_critical": 0.2 * i,
                        "p_danger": 0.3 * i,
                        "escalated": i % 2 == 0,
                        "scored_at": "2023-01-01T00:00:00",
                        "model_version": "1.0",
                        "decision_rule_version": "1.0"
                    } for i in range(14)
                ],
                'status_code': 200
            })()
        raise Exception("Unexpected query")

    app.dependency_overrides[get_session] = mock_db_session
    requests.post = mock_requests_post

    client = TestClient(app)
    response = client.get("/servers/test_server_1/axis-scores-summary")

    assert response.status_code == 200
    assert response.json()["server_id"] == "test_server_1"
    assert response.json()["count"] == 14
    assert len(response.json()["axes"]) > 0
    assert "p_top" in response.json()["axes"][0]

    print("PASS")