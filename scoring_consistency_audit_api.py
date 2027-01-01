from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select

import served_tier
from app.db import get_session
from app.rating_view import other_records, pool_safe_canonical, record_gates, record_tier, tier_hidden
from app.models import McpLlmAxisScore, McpServerRegistry
from app.rating_view import stored_unrated
from app.read_surface_guard import require_small_corpus
from serving_model_allowlist import serving_model_allowlist

router = APIRouter(tags=["scoring"])


class AxisData(BaseModel):
    axis_name: str
    label: Optional[str] = None


class TrustOverrideResult(BaseModel):
    triggered: bool
    tier: Optional[str] = None
    reason: Optional[str] = None


class ScoringConsistencyResponse(BaseModel):
    """Does the stored registry tier match the tier the live rule gives the newest labels?

    derived_risk_tier is that published tier as 1 (LOW) to 4 (CRITICAL), 0 when there is
    none. consistency_score is 1.0 on a match and null when there is nothing to compare.
    """
    server_id: str
    requested_server_id: Optional[str] = None   # set when the requested id is an alias listing
    name: Optional[str] = None
    status: str                      # assessed | unassessed | unrated | under_recalibration
    sft_risk_tier: Optional[str] = None
    derived_risk_tier: int
    overall_risk_axis: AxisData
    derived_axes: List[AxisData]
    trust_override: TrustOverrideResult
    consistency_score: Optional[float] = None


class ConsistencyAnomalyItem(ScoringConsistencyResponse):
    derived_severity: str


class AnomalyListResponse(BaseModel):
    results: List[ConsistencyAnomalyItem]
    total: int


tier_values = {'critical': 4, 'high': 3, 'medium': 2, 'low': 1}


def convert_to_tier(label: Optional[str]) -> int:
    return tier_values.get((label or "").lower(), 0)


def compute_consistency(sft_tier: Optional[str], derived_tier: int, override_tier: Optional[str]) -> float:
    sft_tier_val = convert_to_tier(sft_tier)
    penalty = min(abs(sft_tier_val - derived_tier) / 3.0, 1.0)
    override_penalty = 0.2 if override_tier is not None and convert_to_tier(override_tier) != sft_tier_val else 0.0
    return max(0.0, 1.0 - penalty - override_penalty)


def _newest_served(scores: list) -> list:
    """The rows of the model version the public page serves (same pick as _latest_model_version)."""
    allowlist = serving_model_allowlist()
    if allowlist is not None:
        scores = [s for s in scores if s.model_version in allowlist]
    if not scores:
        return []
    newest = max(scores, key=lambda s: (s.scored_at or datetime.min, s.model_version)).model_version
    return [s for s in scores if s.model_version == newest]


def _assess(server: McpServerRegistry, all_scores: list, others=(), stated=None) -> ScoringConsistencyResponse:
    """others: records on the server's other listings (app.rating_view.other_records). stated: the tier a
    standing record sets for a held-back listing, which shows while the model's labels stay hidden."""
    scores = _newest_served(all_scores)
    model_version = scores[0].model_version if scores else None
    hidden = served_tier.is_hidden(server.name, server.description, server.url, model_version)
    # The rating is withheld for too little evidence: nothing to compare, and the label is not shown.
    unrated = not hidden and stored_unrated(server)
    if hidden:
        scores = []

    labels = {s.axis_name: s.label for s in scores if s.label}
    gate = served_tier.gate(server.url, server.name, labels, others, server.registry_source)
    published = None if unrated else served_tier.published_tier(server.url, server.name, labels, gate)
    if hidden:
        published = stated
    override_tier = published if gate["capped"] and not unrated else None
    derived_tier = convert_to_tier(published)
    consistency = (round(compute_consistency(stated or server.risk_tier, derived_tier, override_tier), 2)
                   if published else None)

    return ScoringConsistencyResponse(
        server_id=server.server_id,
        name=server.name,
        status="assessed" if stated else "under_recalibration" if hidden else "unrated" if unrated else "assessed" if published else "unassessed",
        sft_risk_tier=stated if hidden else server.risk_tier,
        derived_risk_tier=derived_tier,
        overall_risk_axis=AxisData(axis_name="overall_risk", label="unknown" if unrated else labels.get("overall_risk", "unknown")),
        derived_axes=[AxisData(axis_name=s.axis_name, label=s.label)
                      for s in scores if s.axis_name != "overall_risk"],
        trust_override=TrustOverrideResult(
            triggered=gate["capped"] and not unrated,
            tier=override_tier,
            reason=gate["trust_basis"] if gate["capped"] and not unrated else None,
        ),
        consistency_score=consistency,
    )


@router.get("/servers/{server_id}/scoring-consistency", response_model=ScoringConsistencyResponse)
def get_scoring_consistency(server_id: str, session=Depends(get_session)):
    server = session.get(McpServerRegistry, server_id)
    if server is None:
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
        canon_row = session.get(McpServerRegistry, canon)
        if canon_row is not None:
            server_id, server = canon, canon_row
    scores = session.execute(
        select(McpLlmAxisScore).where(McpLlmAxisScore.server_id == server_id)).scalars().all()
    found = _assess(server, scores, other_records(session, [server_id]).get(server_id, ()),
                    record_tier(session, server_id) if tier_hidden(session, server_id) else None)
    if requested_id != server_id:
        found.requested_server_id = requested_id
    return found


@router.get("/scoring/consistency-anomalies", response_model=AnomalyListResponse)
def get_consistency_anomalies(
    min_severity: str = Query("low", description="Minimum severity: low, medium, high, critical"),
    limit: int = Query(50, ge=1, le=500),
    session=Depends(get_session)
):
    require_small_corpus(session)
    min_severity_tier = convert_to_tier(min_severity)
    scores_by_server: dict[str, list] = {}
    for score in session.execute(select(McpLlmAxisScore)).scalars():
        scores_by_server.setdefault(score.server_id, []).append(score)

    anomalies = []
    servers = session.execute(select(McpServerRegistry)).scalars().all()
    others = other_records(session, [s.server_id for s in servers])
    stated = record_gates(session, [s.server_id for s in servers
                                    if served_tier.held_back(s.name, s.description, s.url)])
    for server in servers:
        sid = server.server_id
        found = _assess(server, scores_by_server.get(sid, []), others.get(sid, ()),
                        (stated.get(sid) or {}).get("published_overall_risk"))
        if (found.consistency_score is not None and found.consistency_score < 1.0
                and found.derived_risk_tier >= min_severity_tier):
            anomalies.append(ConsistencyAnomalyItem(
                **found.model_dump(), derived_severity=found.overall_risk_axis.label))

    anomalies.sort(key=lambda x: x.consistency_score)
    return AnomalyListResponse(results=anomalies[:limit], total=len(anomalies))
