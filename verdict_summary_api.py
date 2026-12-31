from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import Dict, Any
from app.db import get_session
from app.models import McpServerRegistry, McpLlmAxisScore
from app.rating_view import pool_safe_canonical
from app.rating_view import record_tier, shown_scores, tier_hidden
from serving_model_allowlist import serving_model_allowlist
from datetime import datetime

router = APIRouter()


def _recency(r):
    """Sort key for 'newest': a row with no scored_at is older than any dated row; id breaks ties."""
    return (r.scored_at is not None, r.scored_at or datetime.min, r.id or 0)


def _served_confidence(reg):
    """The registry confidence this route publishes as overall_risk, or None when there is none.

    A registry row with no verdict of its own (verdict 'unknown' or empty) carries confidence 0.0
    as a placeholder, not a measurement. On prod 2026-12-27 (r11-281), 66,524 of the 66,647 tiered
    rows with a non-null confidence held exactly 0.0, all with verdict 'unknown'. That included
    5,023 CRITICAL and 18,785 HIGH, so this route published "overall_risk": 0.0 next to
    "risk_tier": "CRITICAL", and a client reading the scalar saw zero risk. A placeholder is
    published as null (no assessment), the same value a row with no confidence at all already
    serves. A real confidence, or a 0.0 with a verdict of its own, is served unchanged.
    """
    conf = reg.confidence
    if conf is not None and conf == 0 and (reg.verdict or "").strip().lower() in ("", "unknown"):
        return None
    return conf


def get_verdict_summary(server_id: str, session: Session = Depends(get_session)) -> Dict[str, Any]:
    # Fetch server registry data
    server_registry = session.query(McpServerRegistry).filter(McpServerRegistry.server_id == server_id).first()
    if not server_registry:
        raise HTTPException(status_code=404, detail="Server not found")
    # An alias listing (server_identity: the same server listed by another directory) answers
    # with its canonical's one assessment, as /s/{alias} (301), the badge and the MCP
    # get_assessment tool already do (app/identity.py). On prod 2026-12-26 these per-server JSON
    # routes served the alias row's own never-scored or stale registry tier instead: 10 of 13
    # sampled aliases contradicted the canonical's served tier (e.g. CRITICAL served as
    # unassessed). Fails open to the id itself (identity off, table missing, canonical gone).
    requested_id = server_id
    canon = pool_safe_canonical(session, server_id)
    if canon != server_id:
        canon_row = session.query(McpServerRegistry).filter(McpServerRegistry.server_id == canon).first()
        if canon_row is not None:
            server_id, server_registry = canon, canon_row

    # Fetch axis scores
    axis_scores = session.query(McpLlmAxisScore).filter(McpLlmAxisScore.server_id == server_id).all()

    # The SERVED row per axis, the same pick as GET /axis-scores/summary/{id} and
    # /export/{id} (#18687): the operator serving allowlist first (POSTMORTEM_20261030),
    # then the newest scored_at per axis (an undated row is oldest; id breaks ties). This
    # used to loop over EVERY stored row into a dict, so whichever history row came last
    # in table order won: on prod 2026-12-25, 69 of 225 sampled servers served an older
    # model version's axes here, 15 with a different overall_risk label than the newest.
    allowlist = serving_model_allowlist()
    if allowlist is not None:
        allowed = set(allowlist)
        axis_scores = [s for s in axis_scores if s.model_version in allowed]
    newest = {}
    for s in axis_scores:
        cur = newest.get(s.axis_name)
        if cur is None or _recency(s) > _recency(cur):
            newest[s.axis_name] = s
    axis_scores = [newest[k] for k in sorted(newest)]

    # Prepare axes data
    axes = {}
    for score in shown_scores(session, axis_scores):
        axes[score.axis_name] = {
            "label": score.label,
            "p_top": score.p_top,
            "p_critical": score.p_critical,
            "p_danger": score.p_danger
        }

    # Additive live-probe EXPOSURE signal (OPEN_EXEC/OPEN_BENIGN/OPEN/GATED/UNREACHABLE).
    # Flag-gated + fail-open in resolve_unauth_access; the import is lazy + wrapped so a
    # resolver/import problem can NEVER orphan or 500 this live public endpoint (it just
    # yields null). Reads the ISOLATED mcp_unauth_access table, never mcp_llm_axis_scores.
    unauth_access = None
    try:
        from unauth_access import resolve_unauth_access
        unauth_access = resolve_unauth_access(session, server_id)
    except Exception:
        unauth_access = None

    # The tier, as the public page shows it. A held-back (agent-payments) server that is not
    # hybrid-released has its labels hidden on /s/{id}, the MCP tool and every raw-score route
    # (shown_scores above already drops its axes), but mcp_server_registry.risk_tier still holds
    # its pre-recalibration tier: the registry sync leaves that column untouched for the pool. On
    # prod 2026-12-25 this route served it raw: 1,230 hidden scored servers, 540 of them as HIGH
    # or CRITICAL (6 of 6 sampled), while all 15 other per-server routes hid them. Withheld -> null
    # (no tier), never the stale cache. Same for the registry confidence served as overall_risk
    # (75 of the 1,230 carry one).
    withheld = tier_hidden(session, server_id)
    # What a public report, version floor or decided rating states is not a model label: it shows.
    stated = record_tier(session, server_id) if withheld else None

    # Prepare response
    response = {
        "server_id": server_id,
        "overall_risk": None if withheld else _served_confidence(server_registry),
        "risk_tier": stated if withheld else server_registry.risk_tier,
        "tier_withheld": withheld and stated is None,
        "axes": axes,
        "unauth_access": unauth_access,
        "meta": {
            "timestamp": datetime.utcnow().isoformat(),
            "source_version": "1.0"
        }
    }
    if server_id != requested_id:
        response["requested_server_id"] = requested_id

    return response

router.get("/verdict_summary/{server_id}")(get_verdict_summary)

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.db import get_session
    from app.models import McpServerRegistry, McpLlmAxisScore
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Setup in-memory test database (StaticPool + check_same_thread so TestClient's request
    # thread shares the one in-memory connection)
    test_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                                poolclass=StaticPool)
    TestSession = sessionmaker(bind=test_engine)
    test_session = TestSession()

    # Create tables
    McpServerRegistry.__table__.create(test_engine)
    McpLlmAxisScore.__table__.create(test_engine)

    # Create test app + override dependency for testing (test_app must exist first)
    from fastapi import FastAPI
    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: test_session

    # Insert test data
    test_server_id = "test_server_123"
    test_server = McpServerRegistry(
        server_id=test_server_id,
        verdict="malicious",
        risk_tier="high",
        confidence=0.95
    )
    test_session.add(test_server)

    test_axes = [
        McpLlmAxisScore(
            id=1,
            server_id=test_server_id,
            axis_name="axis1",
            label="Label 1",
            p_top=0.8,
            p_critical=0.2,
            p_danger=0.1,
            escalated=False,
            decision_rule_version="1.0",
            model_version="1.0",
            scored_at=datetime.utcnow()
        ),
        McpLlmAxisScore(
            id=2,
            server_id=test_server_id,
            axis_name="axis2",
            label="Label 2",
            p_top=0.7,
            p_critical=0.3,
            p_danger=0.2,
            escalated=False,
            decision_rule_version="1.0",
            model_version="1.0",
            scored_at=datetime.utcnow()
        ),
        # Add more axes as needed for testing
    ]
    test_session.add_all(test_axes)
    test_session.commit()

    # Test the endpoint
    client = TestClient(test_app)
    response = client.get(f"/verdict_summary/{test_server_id}")
    assert response.status_code == 200
    data = response.json()

    # Verify response contains all axes and correct risk_tier
    assert len(data["axes"]) >= 2  # At least 2 axes in test data
    assert data["risk_tier"] == "high"
    # Additive exposure field is always present; None here (flag off + no isolated table in test)
    assert "unauth_access" in data, "unauth_access field must be present"
    assert data["unauth_access"] is None, "flag-off/no-table must fail open to null, never 500"

    print("PASS verdict_summary_api")