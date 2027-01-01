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

Access control, from what the endpoint DID on an unauthenticated handshake (passive sweep, table
mcp_auth_observations, rule in docs/prereg/AUTH_OBSERVED_LABELS_20261217.md): answered with no
login -> WEAK; OAuth discovery with PKCE S256 only (no 'plain') -> STRONG; OAuth without S256 -> MODERATE; 401/403
with no OAuth discovery -> WEAK; no clear answer -> no fill. Listing-declared methods are NOT used:
against the sweep they were wrong more often than right (auth_from_metadata is kept for reports).

Maintainer record: a server listed in the official MCP Registry under a reverse-DNS namespace
(e.g. ch.opencaselaw/...) has proven control of that domain to publish (DNS TXT or
/.well-known/mcp-registry-auth). io.github.* names prove only a GitHub login, and hosting/aggregator platform namespaces
(_PLATFORM_NS) prove only the platform, so neither counts.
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
# Namespaces that prove only an account on a shared platform, or that a hosting/aggregator platform
# published the listing under ITS domain: neither says who wrote the server (Argon review 12-17).
_PLATFORM_NS = ("io.github", "com.github", "com.gitlab", "org.gitlab", "app.vercel", "app.netlify",
                "dev.workers", "dev.pages", "co.huggingface", "ai.smithery", "live.alpic",
                "com.pulsemcp", "com.mcpbundles")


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
    m = _DNS_NS_RE.match(n)
    if not m:
        return None
    ns = m.group(1)
    if any(ns == p or ns.startswith(p + ".") for p in _PLATFORM_NS):
        return None
    domain = ".".join(reversed(m.group(1).split(".")))
    return "VERIFIED", f"Publisher proved control of {domain} to list in the official MCP Registry"


# --------------------------------------------------------------------------- observed sign-in
OBS_MAX_AGE_DAYS = 60
_OBS_LABEL = {"open": "WEAK", "static": "WEAK"}
_OBS_TEXT = {
    "open": "answered with no sign-in",
    "static": "required a credential without OAuth (static key or similar)",
    "oauth": "required OAuth sign-in",
}


def norm_endpoint(url: Any) -> Optional[str]:
    """scheme://host[:port]/path, lowercase scheme+host, no query/fragment/trailing slash."""
    from urllib.parse import urlsplit
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        u = urlsplit(url.strip())
    except ValueError:
        return None
    if u.scheme.lower() not in ("http", "https") or not u.hostname:
        return None
    host = u.hostname.lower() + (f":{u.port}" if u.port else "")
    return f"{u.scheme.lower()}://{host}{u.path.rstrip('/')}"[:700]


def classify_probe(r: Mapping) -> tuple:
    """(outcome, pkce_s256) for one sweep record. Pre-registered rule; see module docstring.

    Two corrections of 2026-12-30 (docs/prereg/AUTH_OBSERVED_LABELS_20261230.md). Both read fields
    only a newer sweep writes; a record without them is classified exactly as before.
      * blocked / www_authenticate: a firewall or CDN block page is not the server asking for a
        credential. A refusal counts as "static" only when the server itself challenged.
      * tools_ok / tools_status: answering initialize without sign-in is not the same as being
        open. When the sweep also asked for the tool list, that answer decides."""
    prm, asm = r.get("prm"), r.get("asm")
    has_meta = isinstance(prm, dict) or isinstance(asm, dict)

    def oauth():
        methods = (asm or {}).get("code_challenge_methods_supported") or []
        # STRONG needs S256 as the ONLY advertised method: with "plain" also offered a client
        # may fall back to it (Argon review 12-17; 178 hosts list both).
        return "oauth", isinstance(methods, list) and "S256" in methods and "plain" not in methods

    def refused(status) -> tuple:
        if has_meta:
            return oauth()
        if r.get("blocked") is True:
            return "unclear", False
        if "www_authenticate" in r and status == 403 and not r.get("www_authenticate"):
            return "unclear", False              # 403 with no challenge: cannot tell a block from a key
        return "static", False

    if r.get("blocked") is True and not has_meta:
        return "unclear", False
    if r.get("init_ok") is True:
        if "tools_ok" not in r and "tools_status" not in r:
            return "open", False                 # older sweep: initialize was all it asked
        if r.get("tools_ok") is True:
            return "open", False
        if r.get("tools_status") in (401, 403):
            return refused(r.get("tools_status"))
        return "unclear", False
    if r.get("init_status") in (401, 403):
        return refused(r.get("init_status"))
    return "unclear", False


def auth_from_observation(outcome: Optional[str], pkce_s256: bool, observed_at=None) -> Optional[tuple]:
    """(label, evidence) for one observation, or None (unclear / stale / unknown outcome)."""
    from datetime import datetime, timezone
    if outcome not in _OBS_TEXT:
        return None
    when = ""
    if observed_at is not None:
        ts = observed_at if observed_at.tzinfo else observed_at.replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - ts).days > OBS_MAX_AGE_DAYS:
            return None
        when = f" on {ts:%Y-%m-%d}"
    label = _OBS_LABEL.get(outcome) or ("STRONG" if pkce_s256 else "MODERATE")
    extra = " with PKCE" if outcome == "oauth" and pkce_s256 else ""
    return label, f"Observed{when}: the endpoint {_OBS_TEXT[outcome]}{extra} (passive check, no login attempted)"


def listing_endpoints(source_url: Optional[str], meta: Any) -> list:
    eps = []
    remotes = _meta(meta).get("remotes")
    for r in remotes if isinstance(remotes, list) else []:
        if isinstance(r, dict):
            eps.append(norm_endpoint(r.get("url")))
    eps.append(norm_endpoint(source_url))
    return [e for e in dict.fromkeys(eps) if e]


def listing_urls(source_url: Optional[str], meta: Any) -> list:
    """The listing's own addresses as written, whatever the scheme (wss://, or none). For deciding
    what kind of server it is; listing_endpoints() keeps only the http ones we can probe."""
    urls = []
    remotes = _meta(meta).get("remotes")
    for r in remotes if isinstance(remotes, list) else []:
        if isinstance(r, dict):
            urls.append(r.get("url"))
    urls.append(source_url)
    return [u.strip() for u in dict.fromkeys(u for u in urls if isinstance(u, str)) if u.strip()]


def find_observation(db, server_id: str, source_url: Optional[str], meta: Any):
    """Newest observation for this server: by server_id, else by an exact listed endpoint.
    Fails open (None) if the table is missing or the query errors."""
    from sqlalchemy import bindparam, text
    eps = listing_endpoints(source_url, meta)
    try:
        with db.begin_nested():
            row = db.execute(text(
                "SELECT outcome, pkce_s256, observed_at FROM mcp_auth_observations "
                "WHERE server_id = :sid OR endpoint IN :eps ORDER BY COALESCE(server_id = :sid, false) DESC, "
                "observed_at DESC LIMIT 1").bindparams(bindparam("eps", expanding=True)),
                {"sid": server_id, "eps": eps or ["-"]}).first()
    except Exception:  # noqa: BLE001
        return None
    return tuple(row) if row else None


def overlay(axes: Mapping[str, str], source: Optional[str], name: Optional[str],
            meta: Any = None, observation: Optional[tuple] = None) -> tuple:
    """Return (new_axes, evidence_by_axis). Fill-in only; input mapping is not modified.
    `observation` = (outcome, pkce_s256, observed_at) from find_observation, or None."""
    out, ev = dict(axes), {}
    if (out.get("auth_strength") or "UNKNOWN").upper() == "UNKNOWN" and observation:
        got = auth_from_observation(*observation)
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


_AUTH_HEADLINES = (("answered with no sign-in", "No sign-in required (observed)"),
                   ("static key", "Static credential required (observed)"))


def phrase(axis: str, evidence: Optional[Mapping]) -> Optional[str]:
    if not evidence or axis not in evidence:
        return None
    if axis == "auth_strength":
        return next((h for k, h in _AUTH_HEADLINES if k in evidence[axis]), None)
    return PHRASES.get(axis)
