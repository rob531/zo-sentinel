"""verdict_axis_detail_api.py -- per-server 7-axis detail endpoint (Tier-2 MVP).

GET /verdict/{server_id}/detail
Reads all 7 risk axes from mcp_llm_axis_scores via the SQLAlchemy session
(real data layer -- no write_service for reads).  Applies trust_gating_override
so official publishers are not shown as false HIGH/CRITICAL.  Every tier field
is the published tier; a CRITICAL axis is named in fields of its own, never as the tier.

Mounted by app.main via _OPTIONAL_ROUTERS (exposes `router`).
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional, Union

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry
from app import rating_view as _rating
from rating_evidence import UNRATED
import served_tier as _served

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


_TIER_DOC = ("The published overall rating, the one the server's public page shows: LOW, MEDIUM, HIGH, CRITICAL "
             "or UNRATED. Null when the page shows no rating.")


class DerivedFields(BaseModel):
    published_overall_risk: Optional[str] = Field(None, description=_TIER_DOC + " Same value as risk_tier.")
    trusted: bool = False
    model_overall_risk: Optional[str] = Field(None, description=(
        "The scoring model's own overall label, before any public record, review or publisher cap. It is "
        "not the published rating. Null when the rating is withheld."))
    any_axis_critical: Optional[bool] = Field(None, description=(
        "Whether any single axis other than overall_risk reads CRITICAL. This describes an axis, it is "
        "not a rating, and it does not change risk_tier. Null when the axes are withheld."))
    critical_axes: Optional[List[str]] = Field(None, description=(
        "The axes, other than overall_risk, that read CRITICAL. They are not a rating. Null when the axes "
        "are withheld."))


class VerdictAxisDetailResponse(BaseModel):
    server_id: str
    name: Optional[str] = None
    verdict: Optional[str] = Field(None, description=_TIER_DOC + " Same value as risk_tier.")
    axes: Dict[str, AxisDetail]
    derived: DerivedFields
    risk_tier: Optional[str] = Field(None, description=_TIER_DOC)
    scored_at: Optional[datetime] = None
    # Additive (r11-306), the GET /api/verdict/{id} rule (r11-259): an alias listing is answered
    # by its canonical; requested_server_id is the id asked for when it differs.
    requested_server_id: Optional[str] = None


# ---- Endpoint -----------------------------------------------------------------

def _latest_model_version(db: Session, server_id: str) -> Optional[str]:
    """The model version the page serves (serving allowlist and version order included), so the axes
    here and the published tier are read from the same rows."""
    from verdict_breakdown_api import _latest_model_version as served   # late, as _answering_id is
    return served(db, server_id)


@router.get("/verdict/{server_id}/detail", response_model=VerdictAxisDetailResponse,
            description=("One server's rating and the label of each axis. `risk_tier` is the published overall "
                         "rating, the one the server's public page shows; `verdict` and "
                         "`derived.published_overall_risk` are the same value. An axis that reads CRITICAL is "
                         "named in `derived.critical_axes` and does not change `risk_tier`. A second listing of "
                         "a server answers with its main listing, and `requested_server_id` is then the id "
                         "asked for. Changed 2027-01-01: before that date `risk_tier` read CRITICAL whenever "
                         "the data sensitivity axis (or another axis) read CRITICAL."))
def get_verdict_axis_detail(
    server_id: str,
    db: Session = Depends(get_session),
) -> VerdictAxisDetailResponse:
    """Return the full 7-axis breakdown for a server, with trust-gating applied
    and one tier, the published one, in every tier field.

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
    # `verdict` is the published tier, never the legacy `verdict` column (~99.4% the worthless string
    # 'unknown'): this endpoint is public/unauthenticated. The response KEY stays because an external
    # consumer may read it.
    mv = _latest_model_version(db, server_id)
    hidden = reg is not None and _served.is_hidden(reg.name, reg.description, reg.url, mv)
    # The tier a public report, version floor or decided rating states is not a model label: it shows for a
    # held-back listing, and a public report shows for one with no score.
    overall = _rating.published_overall(db, reg) if reg is not None else None
    recorded = bool(overall and overall["gate"]["report"])
    if mv is None and not recorded:
        raise HTTPException(status_code=404, detail=f"No scores for server_id {server_id!r}")
    if hidden or mv is None:
        # Agent-payments pool under recalibration: its page shows no labels, so neither does this.
        stated = overall["tier"] if recorded else None
        return VerdictAxisDetailResponse(server_id=server_id, name=name, verdict=stated,
                                         axes={"overall_risk": AxisDetail(label=stated)} if recorded else {},
                                         derived=DerivedFields(published_overall_risk=stated),
                                         risk_tier=stated, scored_at=None,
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
    if overall is None:
        gate = _served.gate(None, None, labels)
    else:
        gate, unrated = overall["gate"], overall["unrated"]
        rows = [_rating.published_row(r, overall) if r.axis_name == "overall_risk" else r for r in rows]
    # verdict, risk_tier and derived.published_overall_risk are this one value; None = the page shows none.
    tier = UNRATED if unrated else _served.published_tier(url, name, labels, gate)
    if unrated:
        model_overall = None
        rows = [r for r in rows if r.axis_name != "overall_risk"]
    critical = sorted(a for a, label in labels.items() if a != "overall_risk" and label.upper() == "CRITICAL")

    axes: Dict[str, AxisDetail] = {
        r.axis_name: AxisDetail(label=r.label, p_top=r.p_top, p_critical=r.p_critical,
                                p_danger=r.p_danger, probs=_probs(r.probs))
        for r in rows
    }
    if recorded:                # a record sets the tier whether or not the model gave an overall label
        axes.setdefault("overall_risk", AxisDetail(label=tier))

    return VerdictAxisDetailResponse(
        server_id=server_id,
        name=name,
        verdict=tier,
        axes=axes,
        derived=DerivedFields(
            published_overall_risk=tier,
            trusted=bool(gate.get("trusted")),
            model_overall_risk=model_overall,
            any_axis_critical=bool(critical),
            critical_axes=critical,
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

    # Happy path: all 7 axes present; CRITICAL data_sensitivity is named, the tier stays the published one
    r = client.get("/verdict/srv1/detail")
    assert r.status_code == 200, r.text
    j = r.json()
    assert set(j["axes"].keys()) == set(AXES), f"Expected 7 axes, got {list(j['axes'].keys())}"
    assert j["risk_tier"] == j["verdict"] == "MEDIUM", j
    assert j["derived"]["critical_axes"] == ["data_sensitivity"], j
    assert j["derived"]["trusted"] is True, j   # Stripe = verified publisher
    assert j["derived"]["published_overall_risk"] == "MEDIUM", j   # trust-gate cap
    assert j["scored_at"] is not None, j

    # Unknown server -> 404
    r2 = client.get("/verdict/unknown-server/detail")
    assert r2.status_code == 404, r2.text

    print("PASS")
