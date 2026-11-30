# deps: fastapi, pydantic, sqlalchemy
"""app_scoring_consumer_registry_evidence_depth.py

Scoring-consumer module: how DEEP is the evidence behind a server's tier?

Reads the LLM axis score rows (mcp_llm_axis_scores) plus registry metadata
(mcp_server_registry) for one server and reports whether the verdict is backed
by a full 7-axis picture or only a thin sliver of it.

Pure core:
    summarize_evidence_depth(server_id, axis_scores, registry_row=None) -> dict
No side effects, no DB writes, no network.

Data layer: the real app SQLAlchemy session (app.db.get_session) and the real
models (app.models.McpLlmAxisScore / McpServerRegistry).
"""
from __future__ import annotations

from typing import Any, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

router = APIRouter(prefix="/api", tags=["evidence_depth"])

CANONICAL_AXES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)
AXES_EXPECTED = len(CANONICAL_AXES)

REGISTRY_FIELDS = (
    "name",
    "verdict",
    "risk_tier",
    "trust_score",
    "confidence",
    "registry_source",
    "last_assessed",
    "first_seen",
    "description",
    "url",
    "meta",
)

# evidence_depth weights (sum to 1.0)
_W_AXIS = 0.55
_W_LABEL = 0.15
_W_VERSION = 0.15
_W_REGISTRY = 0.15

_TIER_HIGH = 0.80
_TIER_MEDIUM = 0.65


def _clean(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


def summarize_evidence_depth(
    server_id: str,
    axis_scores: list,
    registry_row: Optional[dict] = None,
) -> dict:
    """Summarise how much evidence backs a server's published risk picture.

    Args:
        server_id: the server the evidence belongs to.
        axis_scores: list of dicts with keys server_id, axis_name, label, p_top,
            scored_at, model_version, decision_rule_version.
        registry_row: optional dict with registry metadata keys (name, verdict,
            risk_tier, trust_score, confidence, registry_source, last_assessed,
            first_seen, description, url, meta).

    Returns:
        {
            'server_id': str,
            'axes_scored': int,
            'axes_expected': 7,
            'axes_missing': [str],
            'label_coverage': float,
            'models': [str],
            'decision_rule_versions': [str],
            'registry_fields_present': [str],
            'evidence_depth': float,      # 0..1
            'tier_hint': 'LOW' | 'MEDIUM' | 'HIGH',
        }
    """
    rows = [r for r in (axis_scores or []) if isinstance(r, dict)]

    scored_axes = set()
    labelled_axes = set()
    models = set()
    rules = set()
    for row in rows:
        axis = _clean(row.get("axis_name"))
        if axis in CANONICAL_AXES:
            scored_axes.add(axis)
            if _has_value(row.get("label")):
                labelled_axes.add(axis)
        model = _clean(row.get("model_version"))
        if model:
            models.add(model)
        rule = _clean(row.get("decision_rule_version"))
        if rule:
            rules.add(rule)

    axes_scored = len(scored_axes)
    axes_missing = [a for a in CANONICAL_AXES if a not in scored_axes]
    label_coverage = (len(labelled_axes) / axes_scored) if axes_scored else 0.0

    registry_fields_present: List[str] = []
    if isinstance(registry_row, dict):
        registry_fields_present = [f for f in REGISTRY_FIELDS if _has_value(registry_row.get(f))]

    axis_component = axes_scored / AXES_EXPECTED
    version_component = (0.5 if models else 0.0) + (0.5 if rules else 0.0)
    registry_component = min(1.0, len(registry_fields_present) / len(REGISTRY_FIELDS))

    depth = (
        _W_AXIS * axis_component
        + _W_LABEL * label_coverage
        + _W_VERSION * version_component
        + _W_REGISTRY * registry_component
    )
    depth = max(0.0, min(1.0, round(depth, 4)))

    if depth >= _TIER_HIGH:
        tier_hint = "HIGH"
    elif depth >= _TIER_MEDIUM:
        tier_hint = "MEDIUM"
    else:
        tier_hint = "LOW"

    return {
        "server_id": server_id,
        "axes_scored": axes_scored,
        "axes_expected": AXES_EXPECTED,
        "axes_missing": axes_missing,
        "label_coverage": round(label_coverage, 4),
        "models": sorted(models),
        "decision_rule_versions": sorted(rules),
        "registry_fields_present": registry_fields_present,
        "evidence_depth": depth,
        "tier_hint": tier_hint,
    }


class EvidenceDepth(BaseModel):
    server_id: str
    axes_scored: int
    axes_expected: int
    axes_missing: List[str] = []
    label_coverage: float
    models: List[str] = []
    decision_rule_versions: List[str] = []
    registry_fields_present: List[str] = []
    evidence_depth: float
    tier_hint: str


def _latest_model_version(db: Session, server_id: str) -> Optional[str]:
    row = db.execute(
        select(McpLlmAxisScore.model_version)
        .where(McpLlmAxisScore.server_id == server_id)
        .order_by(McpLlmAxisScore.scored_at.desc())
        .limit(1)
    ).first()
    return row[0] if row else None


@router.get("/servers/{server_id}/evidence-depth", response_model=EvidenceDepth)
def get_evidence_depth(server_id: str, db: Session = Depends(get_session)) -> EvidenceDepth:
    """Evidence depth for one server: axes covered, label coverage, version
    diversity and registry completeness for the current model_version."""
    mv = _latest_model_version(db, server_id)
    rows = []
    if mv is not None:
        rows = db.execute(
            select(McpLlmAxisScore).where(
                McpLlmAxisScore.server_id == server_id,
                McpLlmAxisScore.model_version == mv,
            )
        ).scalars().all()

    axis_scores = [
        {
            "server_id": r.server_id,
            "axis_name": r.axis_name,
            "label": r.label,
            "p_top": r.p_top,
            "scored_at": r.scored_at.isoformat() if r.scored_at else None,
            "model_version": r.model_version,
            "decision_rule_version": r.decision_rule_version,
        }
        for r in rows
    ]

    reg = db.get(McpServerRegistry, server_id)
    registry_row = None
    if reg is not None:
        registry_row = {
            "name": reg.name,
            "verdict": reg.verdict,
            "risk_tier": reg.risk_tier,
            "trust_score": reg.trust_score,
            "confidence": reg.confidence,
            "registry_source": reg.registry_source,
            "last_assessed": reg.last_assessed.isoformat() if reg.last_assessed else None,
            "first_seen": reg.first_seen.isoformat() if reg.first_seen else None,
            "description": reg.description,
            "url": reg.url,
            "meta": reg.meta,
        }

    summary = summarize_evidence_depth(server_id, axis_scores, registry_row)
    return EvidenceDepth(**summary)


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite via dependency override
    from datetime import datetime, timezone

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

    now = datetime.now(timezone.utc)
    s = TS()
    s.add(McpServerRegistry(server_id="srv1", name="Stripe MCP",
                            url="https://github.com/stripe/agent-toolkit",
                            registry_source="github", verdict="HIGH",
                            risk_tier="high", trust_score=0.9, confidence=0.85,
                            description="fully described registry entry",
                            last_assessed=now))
    s.add(McpServerRegistry(server_id="srv2", name="Thin MCP",
                            url="https://github.com/example/thin-mcp",
                            registry_source="github"))
    for i, (ax, lbl) in enumerate((("overall_risk", "HIGH"), ("auth_strength", "STRONG"),
                                   ("capability_breadth", "BROAD"),
                                   ("data_sensitivity", "CRITICAL"),
                                   ("network_egress", "EXTERNAL"),
                                   ("maintainer_trust", "ESTABLISHED"),
                                   ("exploit_surface", "MODERATE")), start=1):
        s.add(McpLlmAxisScore(id=i, server_id="srv1", axis_name=ax, label=lbl,
                              model_version="v3.0_40974559"))
    for i, (ax, lbl) in enumerate((("overall_risk", "MEDIUM"),
                                   ("auth_strength", "STRONG")), start=100):
        s.add(McpLlmAxisScore(id=i, server_id="srv2", axis_name=ax, label=lbl,
                              model_version="v3.0_40974559"))
    s.commit()
    s.close()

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

    # (a) all 7 axes present -> axes_scored == 7, no missing, depth >= 0.8
    full_rows = [
        {"server_id": "srv1", "axis_name": ax, "label": "X", "p_top": 0.9,
         "scored_at": "2026-11-01T00:00:00Z", "model_version": "v3.0_40974559",
         "decision_rule_version": "rule_9"}
        for ax in CANONICAL_AXES
    ]
    full = summarize_evidence_depth("srv1", full_rows,
                                    {"name": "Stripe MCP", "url": "https://example.com",
                                     "registry_source": "github"})
    assert full["axes_scored"] == 7, full
    assert full["axes_missing"] == [], full
    assert full["evidence_depth"] >= 0.8, full
    assert full["tier_hint"] == "HIGH", full

    # (b) only 2 axes present -> axes_scored == 2 and tier_hint == 'LOW'
    thin = summarize_evidence_depth("srv2", full_rows[:2])
    assert thin["axes_scored"] == 2, thin
    assert thin["tier_hint"] == "LOW", thin
    assert len(thin["axes_missing"]) == 5, thin

    # (c) empty axis list -> axes_scored == 0, depth < 0.2, tier_hint == 'LOW'
    empty = summarize_evidence_depth("srv3", [])
    assert empty["axes_scored"] == 0, empty
    assert empty["evidence_depth"] < 0.2, empty
    assert empty["tier_hint"] == "LOW", empty
    assert empty["axes_missing"] == list(CANONICAL_AXES), empty

    # live endpoint over the REAL models via the SQLite override
    r = c.get("/api/servers/srv1/evidence-depth")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["axes_scored"] == 7, j
    assert j["axes_expected"] == 7, j
    assert j["evidence_depth"] >= 0.8, j
    assert j["models"] == ["v3.0_40974559"], j
    assert j["tier_hint"] == "HIGH", j

    r2 = c.get("/api/servers/srv2/evidence-depth")
    assert r2.status_code == 200, r2.text
    j2 = r2.json()
    assert j2["axes_scored"] == 2, j2
    assert j2["tier_hint"] == "LOW", j2

    print("PASS")
