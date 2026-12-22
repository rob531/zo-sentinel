"""Apply rating_evidence to one served rating: the single place the app decides "unrated".

published(db, reg, labels, tier) returns (tier or "UNRATED", evidence). With UNRATED_DISPLAY off it
returns the tier unchanged and None, and runs no query.
"""
from __future__ import annotations

import logging
from typing import Optional

import rating_evidence as R
from trust_gating_override import trust_gate

from . import axis_evidence as AE

log = logging.getLogger(__name__)

# brand().unknown_word ("Unassayed") means never scored. "Unrated" means scored, but on too little.
LABEL = "Unrated"
SHORT = "too few axes could be checked"
KEY = ("Unrated: we looked at this server, but too few of the axes that apply to its kind could be "
       "checked, so we don't show a rating. It isn't a good or a bad mark. Each page lists what we "
       "couldn't check and why.")


def _exposure(db, server_id: str) -> Optional[str]:
    from .models import McpUnauthAccess
    try:
        with db.begin_nested():
            row = db.get(McpUnauthAccess, server_id)
            return row.unauth_access if row else None
    except Exception:  # noqa: BLE001 -- table missing or unreadable: the kind falls back to the URL
        return None


def confirmed_fault(db, server_id: str) -> bool:
    """An exact package or repository match to a CRITICAL advisory. Reads False on any error."""
    from sqlalchemy import select

    from .models import VulnAdvisory, VulnLink
    try:
        with db.begin_nested():
            return db.execute(select(VulnLink.id).join(
                VulnAdvisory, VulnAdvisory.id == VulnLink.advisory_id).where(
                VulnLink.server_id == server_id, VulnLink.match_confidence >= 1.0,
                VulnAdvisory.severity == "CRITICAL").limit(1)).first() is not None
    except Exception:  # noqa: BLE001
        log.warning("fault lookup failed for %s", server_id, exc_info=True)
        return False


def evidence_for(db, reg, labels) -> dict:
    """rating_evidence.assess for one registry row, from what the database already holds."""
    obs = AE.find_observation(db, reg.server_id, reg.url, reg.meta)
    signin = AE.auth_from_observation(*obs) if obs else None
    current = bool(signin) or bool(obs and obs[0] == "unclear")
    outcome = obs[0] if current else None
    own = ["auth_strength"] if signin else []
    basis = trust_gate(reg.url, reg.name, {})     # no labels: only the curated publisher list can match
    if AE.maintainer_from_registry(reg.registry_source, reg.name) or basis.get("trusted"):
        own.append("maintainer_trust")
    kind = R.kind_of(AE.listing_endpoints(reg.url, reg.meta), outcome, _exposure(db, reg.server_id))
    return R.assess(labels, reg.description, reg.name, kind, own,
                    ["auth_strength"] if outcome == "unclear" else [])


def published(db, reg, labels, tier: Optional[str]) -> tuple:
    if not R.enabled() or reg is None or not tier:
        return tier, None
    ev = evidence_for(db, reg, labels)
    ev["unrated"] = ev["too_thin"] and not confirmed_fault(db, reg.server_id)
    return (R.UNRATED if ev["unrated"] else tier), ev


def public_evidence(ev: Optional[dict], titles: dict) -> Optional[dict]:
    """The machine-readable record for API and MCP output."""
    if ev is None:
        return None
    return {"kind": ev["kind"], "kind_label": R.KIND_PHRASES[ev["kind"]],
            "summary": R.summary(ev), "basis": R.basis(ev), "axes_checked": ev["count"], "axes_that_apply": ev["of"],
            "checked": [titles[a] for a in ev["checked"]],
            "not_checked": {titles[a]: R.REASONS[w] for a, w in ev["missing"].items()},
            "does_not_apply": [titles[a] for a in ev["not_applicable"]]}
