"""scoring_axis_criteria_api.py -- GET /scoring/axis-criteria, the public scoring method.

Axis names, titles, descriptions, tier wording and the notice come from app/public_pages.py, which
renders the server pages. The tier cap comes from trust_gating_override.py, which applies it. Only
the label lists are written here, because their source (tools/rescore/score_validity.py) is batch
code; tests/test_scoring_axis_criteria.py requires them to match it.
"""
from typing import Dict, List, Tuple

from fastapi import APIRouter
from pydantic import BaseModel

from app.public_pages import AXES, AXIS_HELP, AXIS_TITLES, DISCLAIMER, TIER_PHRASES
from trust_gating_override import CAP_TIER

router = APIRouter()

CRITERIA_VERSION = "2.1"

# In the order the scoring model emits them. maintainer_trust is not a low-to-high scale.
AXIS_LABELS: Dict[str, Tuple[str, ...]] = {
    "overall_risk": ("LOW", "MEDIUM", "HIGH", "CRITICAL"),
    "auth_strength": ("STRONG", "MODERATE", "WEAK", "UNKNOWN"),
    "capability_breadth": ("NARROW", "MODERATE", "BROAD", "UNKNOWN"),
    "data_sensitivity": ("PUBLIC", "INTERNAL", "SENSITIVE", "CRITICAL", "UNKNOWN"),
    "network_egress": ("NONE", "INTERNAL", "EXTERNAL", "ARBITRARY", "UNKNOWN"),
    "maintainer_trust": ("ESTABLISHED", "VERIFIED", "COMMUNITY", "UNKNOWN_AUTHOR", "SUSPICIOUS"),
    "exploit_surface": ("MINIMAL", "LIMITED", "MODERATE", "BROAD", "UNKNOWN"),
}

TIER_RULE = (
    "The published tier is the overall_risk label, not a cut-off on a numeric score. "
    "When the publisher is on our list of recognised official publishers, or the maintainer_trust "
    f"label is ESTABLISHED or VERIFIED, the published tier is capped at {CAP_TIER}. The cap is not "
    "applied when the listing looks like an impersonation of a well-known brand."
)

BASIS = (
    "Today's ratings are based on each server's public listing: its name, source, link and "
    "description. We have not read its code or used its tools. For some servers we also check how "
    "sign-in works or confirm who publishes them. Those checks can fill in an axis, but they do not "
    "change the tier."
)

AXES_NOTE = (
    "Six of the seven axes describe one thing each. The seventh, Overall, is the scorer's summary "
    "label, and it sets the tier."
)


class AxisCriteria(BaseModel):
    name: str
    label: str
    description: str
    possible_labels: List[str]


class RiskTier(BaseModel):
    tier: str
    meaning: str


class ScoringAxisCriteriaResponse(BaseModel):
    axes: List[AxisCriteria]
    risk_tiers: List[RiskTier]
    tier_rule: str
    basis: str
    axes_note: str
    disclaimer: str
    criteria_version: str


@router.get("/scoring/axis-criteria", response_model=ScoringAxisCriteriaResponse)
def get_scoring_axis_criteria() -> ScoringAxisCriteriaResponse:
    """The axes every server is scored on, the labels each can take, and how the tier is set."""
    return ScoringAxisCriteriaResponse(
        axes=[AxisCriteria(name=a, label=AXIS_TITLES[a], description=AXIS_HELP[a],
                           possible_labels=list(AXIS_LABELS[a])) for a in AXES],
        risk_tiers=[RiskTier(tier=t, meaning=TIER_PHRASES[t]) for t in AXIS_LABELS["overall_risk"]],
        tier_rule=TIER_RULE,
        basis=BASIS,
        axes_note=AXES_NOTE,
        disclaimer=DISCLAIMER,
        criteria_version=CRITERIA_VERSION,
    )


if __name__ == "__main__":
    body = get_scoring_axis_criteria()
    assert [a.name for a in body.axes] == list(AXES)
    assert [t.tier for t in body.risk_tiers] == ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    print("PASS")
