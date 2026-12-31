"""verdict_axis_detail_api.py -- per-server 7-axis detail endpoint (Tier-2 MVP).

GET /verdict/{server_id}/detail
Reads all 7 risk axes from mcp_llm_axis_scores via the SQLAlchemy session
(real data layer -- no write_service for reads).  Applies trust_gating_override
so official publishers are not shown as false HIGH/CRITICAL.  Computes risk_tier
from the published tier, with a rule-override (a CRITICAL axis forces the tier).

Mounted by app.main via _OPTIONAL_ROUTERS (exposes `router`).
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional, Union

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry
from app import rating_view as _rating
from rating_evidence import UNRATED
import served_tier as _served
from serving_model_allowlist import serving_model_allowlist

router = APIRouter(tags=["verdict"])

AXES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)


# ---- Pydantic models ---------------------------------------------------------

class AxisDetail(BaseModel):
    label: Optional[str] = None
    p_top: Optional[float] = None
    p_critical: Optional[float] = None
    p_danger: Optional[float] = None
    # The scorer writes probs as a JSON ARRAY (one probability per label index); a
    # dict-only type failed validation on every scored server -> 500 (r11-139). Accept
    # both stored shapes; any other shape is served as None via _probs(), never a 500.
    probs: Optional[Union[List[Optional[float]], Dict]] = None


def _probs(v):
    """probs as stored when it is a list or dict; None for any other/unreadable shape."""
    if isinstance(v, dict):
        return v
    if isinstance(v, list) and all(x is None or _num(x) for x in v):
        return v
    return None


def _num(x) -> bool:
    """A JSON number the float field can hold (an int past float range would 500)."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return False
    try:
        float(x)
    except OverflowError:
        return False
    return True


class DerivedFields(BaseModel):
    published_overall_risk: Optional[str] = None
    trusted: bool = False
    model_overall_risk: Optional[str] = None  # the model's own label, before any record or cap


class VerdictAxisDetailResponse(BaseModel):
    server_id: str
    name: Optional[str] = None
    verdict: Optional[str] = None
    axes: Dict[str, AxisDetail]
    derived: DerivedFields
    risk_tier: Optional[str] = None  # None = no tier shown (held-back pool)
    scored_at: Optional[datetime] = None
    # Additive (r11-306), the GET /api/verdict/{id} rule (r11-259): an alias listing is answered
    # by its canonical; requested_server_id is the id asked for when it differs.
    requested_server_id: Optional[str] = None


# ---- Risk-tier computation ---------------------------------------------------

def _compute_risk_tier(labels: Dict[str, str]) -> str:
    """Rule-override: any CRITICAL axis forces the tier to CRITICAL.
    Otherwise fall back to published overall_risk. The caller passes the PUBLISHED tier as
    labels["overall_risk"], never the model's own label."""
    if "CRITICAL" in {v.upper() for v in labels.values()}:
        return "CRITICAL"
    ov = (labels.get("overall_risk") or "").upper()
    if ov == "CRITICAL":
        return "CRITICAL"
    if ov == "HIGH":
        return "HIGH"
    if ov == "MEDIUM":
        return "MEDIUM"
    if ov == "LOW":
        return "LOW"
    return "UNKNOWN"


# ---- Endpoint -----------------------------------------------------------------

def _latest_model_version(db: Session, server_id: str) -> Optional[str]:
    # SERVING-READ HAZARD (POSTMORTEM_20261030): picking the latest model_version by
    # scored_at alone lets any off-allowlist current-timestamp write hijack the served
    # axis detail for this server. When the operator has armed the serving allowlist,
    # restrict to rows whose model_version is on it BEFORE picking latest. DEFAULT OFF
    # (allowlist is None) -> byte-for-byte the prior newest-scored_at behavior. Mirrors
    # axis_scores_query_api.get_server_axis_summary; see serving_model_allowlist.py.
    allowlist = serving_model_allowlist()
    q = (
        select(McpLlmAxisScore.model_version)
        .where(McpLlmAxisScore.server_id == server_id)
    )
    if allowlist is not None:
        q = q.where(McpLlmAxisScore.model_version.in_(allowlist))
    row = (
        db.execute(
            q.order_by(McpLlmAxisScore.scored_at.desc()).limit(1)
        )
        .scalars()
        .first()
    )
    return row


@router.get("/verdict/{server_id}/detail", response_model=VerdictAxisDetailResponse)
def get_verdict_axis_detail(
    server_id: str,
    db: Session = Depends(get_session),
) -> VerdictAxisDetailResponse:
    """Return the full 7-axis breakdown for a server, with trust-gating applied
    and a rule-override risk tier.

    An alias listing answers with its canonical's detail, as GET /api/verdict/{id} does
    (r11-306: on prod 2026-12-27, 172 of 200 sampled alias listings got their own stale rows or
    a 404 here while /api/verdict answered with the canonical). verdict_breakdown_api._answering_id
    is pool-safe: a held-back pool alias with a non-pool canonical still answers as itself, and the
    held-back check below runs on the listing that answers. If the canonical has no scores the
    route 404s (its rule for a listed-but-unscored listing; /api/verdict calls it unassessed) and
    never falls back to the alias's own stale rows (2 of 87,651 aliases on prod, 2026-12-27).
    IDENTITY_RESOLVE=0 restores per-listing answers."""
    from verdict_breakdown_api import _answering_id   # late, as server_compare_api's helpers are
    requested = server_id
    if db.get(McpServerRegistry, server_id) is not None:
        server_id = _answering_id(db, server_id)
    req_out = requested if requested != server_id else None
    reg = db.get(McpServerRegistry, server_id)
    name = reg.name if reg else None
    url = reg.url if reg else None
    # `verdict` is the published tier (below), or the live registry `risk_tier` when there is none,
    # never the legacy `verdict` column (~99.4% the worthless string 'unknown'): this endpoint is
    # public/unauthenticated. The response KEY stays because an external consumer may read it.
    verdict = reg.risk_tier if reg else None

    mv = _latest_model_version(db, server_id)
    if mv is None:
        raise HTTPException(status_code=404, detail=f"No scores for server_id {server_id!r}")
    if reg is not None and _served.is_hidden(reg.name, reg.description, reg.url, mv):
        # Agent-payments pool under recalibration: its page shows no labels, so neither does this.
        return VerdictAxisDetailResponse(server_id=server_id, name=name, verdict=None, axes={},
                                         derived=DerivedFields(), risk_tier=None, scored_at=None,
                                         requested_server_id=req_out)

    rows = (
        db.execute(
            select(McpLlmAxisScore).where(
                McpLlmAxisScore.server_id == server_id,
                McpLlmAxisScore.model_version == mv,
            )
        )
        .scalars()
        .all()
    )

    labels: Dict[str, str] = {r.axis_name: r.label for r in rows if r.label}
    scored_at: Optional[datetime] = next((r.scored_at for r in rows if r.scored_at), None)

    # One tier: the one the page publishes (a report, floor, decision, cap or the model's label).
    model_overall, unrated = labels.get("overall_risk"), False
    if reg is None:
        gate = _served.gate(None, None, labels)
    else:
        overall = _rating.published_overall(db, reg)
        gate, unrated = overall["gate"], overall["unrated"]
        verdict = overall["tier"] or verdict
        rows = [_rating.published_row(r, overall) if r.axis_name == "overall_risk" else r for r in rows]
    published = gate.get("published_overall_risk")
    tier = _compute_risk_tier({**labels, "overall_risk": published or ""})
    if unrated:
        verdict = published = tier = UNRATED
        model_overall = None
        rows = [r for r in rows if r.axis_name != "overall_risk"]

    axes: Dict[str, AxisDetail] = {
        r.axis_name: AxisDetail(label=r.label, p_top=r.p_top, p_critical=r.p_critical,
                                p_danger=r.p_danger, probs=_probs(r.probs))
        for r in rows
    }

    return VerdictAxisDetailResponse(
        server_id=server_id,
        name=name,
        verdict=verdict,
        axes=axes,
        derived=DerivedFields(
            published_overall_risk=published,
            trusted=bool(gate.get("trusted")),
            model_overall_risk=model_overall,
        ),
        risk_tier=tier,
        scored_at=scored_at,
        requested_server_id=req_out,
    )


# ---- Self-test ---------------------------------------------------------------

if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    eng = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    # Seed: one server with all 7 axes (mirrors verdict_breakdown_api.py seed pattern)
    sess = TS()
    sess.add(
        McpServerRegistry(
            server_id="srv1",
            name="Stripe MCP",
            url="https://github.com/stripe/agent-toolkit",
            verdict="PASS",
        )
    )
    for _i, (ax, lbl) in enumerate(
        (
            ("overall_risk", "HIGH"),
            ("auth_strength", "STRONG"),
            ("capability_breadth", "BROAD"),
            ("data_sensitivity", "CRITICAL"),
            ("network_egress", "EXTERNAL"),
            ("maintainer_trust", "ESTABLISHED"),
            ("exploit_surface", "MODERATE"),
        ),
        start=1,
    ):
        sess.add(
            McpLlmAxisScore(
                id=_i,
                server_id="srv1",
                axis_name=ax,
                label=lbl,
                model_version="v3.0_40974559",
            )
        )
    sess.commit()
    sess.close()

    app = FastAPI()
    app.include_router(router)

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session
    client = TestClient(app)

    # Happy path: all 7 axes present, CRITICAL data_sensitivity -> tier=CRITICAL
    r = client.get("/verdict/srv1/detail")
    assert r.status_code == 200, r.text
    j = r.json()
    assert set(j["axes"].keys()) == set(AXES), f"Expected 7 axes, got {list(j['axes'].keys())}"
    assert isinstance(j["risk_tier"], str) and j["risk_tier"] != "", j
    assert j["derived"]["trusted"] is True, j   # Stripe = verified publisher
    assert j["derived"]["published_overall_risk"] == "MEDIUM", j   # trust-gate cap
    assert j["scored_at"] is not None, j

    # Unknown server -> 404
    r2 = client.get("/verdict/unknown-server/detail")
    assert r2.status_code == 404, r2.text

    print("PASS")
