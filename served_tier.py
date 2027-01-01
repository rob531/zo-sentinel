"""served_tier.py -- the ONE derivation of a server's published risk tier.

Why this exists (REGISTRY-TIER-RESYNC, 2026-12-13): the public page (/s/{id}, badge, MCP
get_assessment) derived its tier live from the server's NEWEST model_version + trust_gate, while
mcp_server_registry.risk_tier was stamped by tools/rescore/apply_risk_tier_backfill.py from ONE
pinned model_version (RESCORE_MODEL_VERSION default v3.0_40974559) with no trust_gate. The weekly
wave of 2026-12-08 re-stamped 403,451 rows from v3.0 over newer v5/v3.4/v6c scores, leaving 63,155
rows whose registry tier disagreed with their page. Registry readers (sitemap membership, search
candidate ranking, exports, the dataset) therefore disagreed with the page.

Rule: the served tier is the truth; the registry column is a cache of it. Both the serving path
(app/public_pages.load_public_view) and the registry writer (apply_risk_tier_backfill) call the
functions below, so the two cannot drift apart by construction. Pure functions, no DB, no app import.
"""
from __future__ import annotations

import re
from typing import Mapping, Optional

from trust_gating_override import trust_gate

TIERS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
UNASSESSED = "unassessed"          # the registry's discovery-time default; every consumer handles it

# FU-1651 hybrid (Robin approved 2026-12-06 20:17Z): v6c model + Argon-4 reviewer floor. Servers whose
# latest served version is one of these are no longer held back; every other agent-payments match is.
HYBRID_MODEL_VERSIONS = frozenset({"v6c_x402_hybrid"})

# Agent-payments pool: over-scored while FU-1651 (charge-only servers) is open. Labels hidden publicly.
HELD_BACK_RE = re.compile(
    r"\bx402\b|\bap2\b|agent payments? protocol|universal commerce protocol|\bucp\b|"
    r"agentic (commerce|payments?)|agent (commerce|payments?)", re.I)


def held_back(name: Optional[str], description: Optional[str], url: Optional[str]) -> bool:
    """Regex membership of the agent-payments pool (before the hybrid release)."""
    return bool(HELD_BACK_RE.search(" ".join(x or "" for x in (name, description, url))))


def is_hidden(name, description, url, model_version: Optional[str]) -> bool:
    """True when the public surfaces hide this server's labels (held back, not hybrid-released)."""
    return held_back(name, description, url) and model_version not in HYBRID_MODEL_VERSIONS


def gate(url: Optional[str], name: Optional[str], labels: Mapping, source: Optional[str] = None) -> dict:
    """trust_gate over the newest model_version's axis labels (trust_gate reads overall_risk and
    maintainer_trust only). source: the listing's registry_source."""
    return trust_gate(url, name, labels, source)


def published_tier(url: Optional[str], name: Optional[str], labels: Mapping,
                   gate_result: Optional[dict] = None, source: Optional[str] = None) -> Optional[str]:
    """The tier the public page shows for these labels, or None (no publishable tier)."""
    g = gate_result if gate_result is not None else gate(url, name, labels, source)
    p = (g.get("published_overall_risk") or labels.get("overall_risk") or "")
    p = p.upper() if isinstance(p, str) else ""
    return p if p in TIERS else None


def registry_target(model_version: Optional[str], labels: Mapping, url: Optional[str],
                    name: Optional[str], description: Optional[str],
                    source: Optional[str] = None) -> Optional[str]:
    """What mcp_server_registry.risk_tier must hold for this server.

    * held-back payments pool (not hybrid) -> None: LEAVE THE CURRENT VALUE UNTOUCHED. The pool is
      under recalibration and its labels are hidden publicly; a cache sync must neither release
      nor change them. Checked FIRST, as the page does: a pool server with no servable score is
      still shown as under recalibration, not as unassessed.
    * no score at all                      -> 'unassessed'
    * otherwise                            -> the published tier, or 'unassessed' when the newest
      model_version has no publishable overall label.
    """
    if is_hidden(name, description, url, model_version):
        return None
    if model_version is None:
        return UNASSESSED
    return published_tier(url, name, labels, source=source) or UNASSESSED


def norm_registry_tier(value: Optional[str]) -> str:
    """Display form for reports only (transition labels). NEVER use it to decide whether a row
    is in sync: registry readers compare literally (sitemap `IN ('LOW','MEDIUM')`), so 'high' and
    'HIGH' are NOT the same stored value (Argon QA-20261213T181233Z-20520, condition 1)."""
    v = (value or "").strip()
    return v.upper() if v.upper() in TIERS else (v.lower() or UNASSESSED)
