"""Evidence overlay for two axes the model cannot see: access control and maintainer record.

Why (legal-MCP review, 2026-12-16): the axis model reads only name, source, url and description.
It labelled access control "Not stated publicly" on every hosted legal server, although each
listing records how clients sign in, and it gave "No public track record found" to publishers
whose domain the official MCP Registry has verified. The labels were not wrong for what the model
saw; it just never saw the evidence.

Rules (deterministic, no network, no DB):

* Fill in only. The overlay replaces a label ONLY when the model said it did not know
  (auth_strength UNKNOWN / missing, maintainer_trust UNKNOWN_AUTHOR / missing). It never
  overrides a label the model committed to, and never touches SUSPICIOUS.
* Display only. load_public_view applies it AFTER served_tier.gate/published_tier, so the
  published tier (and the registry cache of it) cannot change. Same labels in, same tier out.
* Every replaced label carries its evidence string, shown beside it.
* Off unless AXIS_EVIDENCE_OVERLAY=1.

Access control, from the listing's remotes[].authentication_method (pulsemcp, curated hosted):
the WEAKEST advertised path wins, because a client may use any of them. Mapping follows the
labelling rubric (tools/rescore/prompt_signals_block.txt): OAuth with PKCE / OAuth 2.1 -> STRONG,
other OAuth -> MODERATE, API key / bearer / token / basic / open / none -> WEAK.

Maintainer record: a server listed in the official MCP Registry under a reverse-DNS namespace
(e.g. ch.opencaselaw/...) has proven control of that domain to publish (DNS TXT or
/.well-known/mcp-registry-auth). io.github.* names prove only a GitHub login, so they do not count.
-> VERIFIED ("Verified publisher").
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Mapping, Optional

ENV_SWITCH = "AXIS_EVIDENCE_OVERLAY"

_RANK = {"WEAK": 0, "MODERATE": 1, "STRONG": 2}
# Always weak: a static secret or nothing at all.
_WEAK_RE = re.compile(r"api[\s_-]?key|\bbasic\b|\bopen\b|\bnone\b|no[\s_-]?auth", re.I)
# Weak only when no OAuth is named ("OAuth bearer token" is OAuth, "bearer token" alone is a secret).
_WEAK_LOOSE_RE = re.compile(r"bearer|token", re.I)
_OAUTH_RE = re.compile(r"oauth", re.I)
_STRONG_RE = re.compile(r"pkce|oauth\s*2\.1", re.I)

# Reverse-DNS namespace: at least two dot-separated labels before the slash, e.g. ch.opencaselaw/x.
_DNS_NS_RE = re.compile(r"^([a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+)/[^/\s]+$")
_GITHUB_NS = ("io.github.", "com.github.")


def enabled() -> bool:
    return os.getenv(ENV_SWITCH, "0").strip() == "1"


def _meta(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        v = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


def _one_auth(text: str) -> Optional[str]:
    """Weakest label named in one authentication_method string, or None when it names nothing."""
    found = []
    oauth = bool(_OAUTH_RE.search(text))
    if _WEAK_RE.search(text) or (not oauth and _WEAK_LOOSE_RE.search(text)):
        found.append("WEAK")
    if oauth:
        found.append("STRONG" if _STRONG_RE.search(text) else "MODERATE")
    return min(found, key=_RANK.get) if found else None


def auth_from_metadata(meta: Any) -> Optional[tuple]:
    """(label, evidence) from the listing's advertised sign-in methods, or None."""
    remotes = _meta(meta).get("remotes")
    if not isinstance(remotes, list):
        return None
    labels, methods = [], []
    for r in remotes:
        if not isinstance(r, dict):
            continue
        m = r.get("authentication_method")
        if not isinstance(m, str) or not m.strip():
            continue
        lab = _one_auth(m)
        if lab:
            labels.append(lab)
            methods.append(m.strip()[:60])
    if not labels:
        return None
    worst = min(labels, key=_RANK.get)
    return worst, "From the listing's stated sign-in method: " + "; ".join(dict.fromkeys(methods))


def maintainer_from_registry(source: Optional[str], name: Optional[str]) -> Optional[tuple]:
    """(VERIFIED, evidence) for a domain-verified official MCP Registry namespace, else None."""
    if (source or "") != "mcp_registry" or not name:
        return None
    n = name.strip().lower()
    if n.startswith(_GITHUB_NS):
        return None
    m = _DNS_NS_RE.match(n)
    if not m:
        return None
    domain = ".".join(reversed(m.group(1).split(".")))
    return "VERIFIED", f"Publisher proved control of {domain} to list in the official MCP Registry"


def overlay(axes: Mapping[str, str], source: Optional[str], name: Optional[str],
            meta: Any) -> tuple:
    """Return (new_axes, evidence_by_axis). Fill-in only; input mapping is not modified."""
    out, ev = dict(axes), {}
    if (out.get("auth_strength") or "UNKNOWN").upper() == "UNKNOWN":
        got = auth_from_metadata(meta)
        if got:
            out["auth_strength"], ev["auth_strength"] = got
    if (out.get("maintainer_trust") or "UNKNOWN_AUTHOR").upper() == "UNKNOWN_AUTHOR":
        got = maintainer_from_registry(source, name)
        if got:
            out["maintainer_trust"], ev["maintainer_trust"] = got
    return out, ev


# Shown instead of the generic "Verified publisher" when the label came from this overlay: the
# registry proves domain control, not a track record, and the wording must not claim more.
PHRASES = {"maintainer_trust": "Publisher's domain verified"}


def phrase(axis: str, evidence: Optional[Mapping]) -> Optional[str]:
    return PHRASES.get(axis) if evidence and axis in evidence else None
