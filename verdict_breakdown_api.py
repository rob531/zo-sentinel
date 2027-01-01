"""verdict_breakdown_api.py -- REAL per-server verdict endpoint (Tier-2 MVP).

Reads the SFT risk scores from Postgres (McpLlmAxisScore, ~65k rows) + registry
metadata (McpServerRegistry), and applies the trust-gating override so official
publishers (Stripe / Microsoft / Google ...) are NOT shown as false HIGH/CRITICAL.

Mounted automatically by app.main via _OPTIONAL_ROUTERS (exposes `router`).
This is the data-wired reference the fixed webapp_backend_fastapi recipe should now
produce: it imports the REAL app data layer (app.db / app.models) -- no inline stubs.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import time
import urllib.request
from datetime import date
from itertools import zip_longest
from typing import Dict, Optional

import jwt
import requests
from jwt import PyJWKClient
from fastapi import APIRouter, Depends, HTTPException
from app.paging import MAX_OFFSET
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from sqlalchemy import select, or_, and_, func, text, exists
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db import get_session
from app.read_surface_guard import arm_statement_timeout, is_statement_timeout
from app.models import McpLlmAxisScore, McpServerRegistry
from app import rating_view as _rating
import served_tier as _served
from rating_evidence import UNRATED
from trust_gating_override import trust_gate
from serving_model_allowlist import serving_model_allowlist

import logging

_audit_log = logging.getLogger("zo.audit.trust_gating")

router = APIRouter(prefix="/api", tags=["verdict"])

AXES = ("overall_risk", "auth_strength", "capability_breadth", "data_sensitivity",
        "network_egress", "maintainer_trust", "exploit_surface")

# ===================== Clerk auth + role-based rate limiting =====================
# All /api/* data endpoints require a valid Clerk session token (no token -> 401),
# which prevents anonymous bot scraping. Roles (Clerk publicMetadata.role):
#   admin   -> everything, unlimited, admin UI
#   insider -> unlimited lookups, full reveal
#   public  -> capped daily lookups (verdict opens + searches); risk tiers hidden in lists
LOOKUP_CAP = int(os.getenv("PUBLIC_LOOKUP_CAP", "20"))
_CLERK_PK = os.getenv("CLERK_PUBLISHABLE_KEY", "")
_CLERK_SK = os.getenv("CLERK_SECRET_KEY", "")


def _clerk_host() -> str:
    try:
        return base64.b64decode(_CLERK_PK.split("_")[2] + "===").decode().rstrip("$")
    except Exception:
        return ""


_CLERK_ISS = f"https://{_clerk_host()}" if _CLERK_PK and _clerk_host() else ""
_jwks: Optional[PyJWKClient] = None


def _jwks_client() -> Optional[PyJWKClient]:
    global _jwks
    if _jwks is None and _CLERK_ISS:
        # bounded timeout + long-lived cache so a cold/slow JWKS fetch can't hang a worker
        _jwks = PyJWKClient(_CLERK_ISS + "/.well-known/jwks.json", timeout=8, lifespan=3600)
    return _jwks


try:  # pre-warm the JWKS cache at import so the first request doesn't pay the fetch
    if _CLERK_ISS:
        _jwks_client().get_signing_keys()
except Exception:
    pass


_role_cache: Dict[str, tuple] = {}   # sub -> (role, expiry_epoch)


def _resolve_role(sub: str) -> str:
    now = time.time()
    hit = _role_cache.get(sub)
    if hit and hit[1] > now:
        return hit[0]
    role = "public"
    try:
        req = urllib.request.Request(
            f"https://api.clerk.com/v1/users/{sub}",
            headers={"Authorization": f"Bearer {_CLERK_SK}",
                     # Cloudflare fronts api.clerk.com and 403s (err 1010) the default
                     # Python-urllib UA, so set an explicit one or every role lookup fails.
                     "User-Agent": "mcplookup/1.0"})
        with urllib.request.urlopen(req, timeout=3) as r:  # nosec B310 - fixed https Clerk API host
            data = json.loads(r.read().decode())
        cand = ((data.get("public_metadata") or {}).get("role") or "").strip().lower()
        if cand in ("admin", "insider", "public"):
            role = cand
    except Exception as exc:  # fail-closed to public, but surface the reason in logs
        import sys
        print(f"[role-resolve] Clerk API lookup failed for {sub}: {exc}", file=sys.stderr)
    _role_cache[sub] = (role, now + 300)
    return role


class Principal(BaseModel):
    user_id: str
    role: str = "public"


_bearer = HTTPBearer(auto_error=False)


def get_principal(creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer)) -> Principal:
    if creds is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    if not _CLERK_ISS:
        raise HTTPException(status_code=503, detail="Auth not configured")
    try:
        signing = _jwks_client().get_signing_key_from_jwt(creds.credentials)
        claims = jwt.decode(creds.credentials, signing.key, algorithms=["RS256"],
                            issuer=_CLERK_ISS, leeway=10, options={"verify_aud": False})
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired session token")
    sub = claims.get("sub")
    if not sub:
        raise HTTPException(status_code=401, detail="Invalid token")
    # Prefer a role claim embedded in the session token (zero network). Falls back to the
    # Clerk API only if the instance session token doesn't carry one yet.
    rc = claims.get("role")
    if not rc and isinstance(claims.get("public_metadata"), dict):
        rc = claims["public_metadata"].get("role")
    rc = (rc or "").strip().lower()
    role = rc if rc in ("admin", "insider", "public") else _resolve_role(sub)
    return Principal(user_id=sub, role=role)


def require_admin(principal: Principal = Depends(get_principal)) -> Principal:
    if principal.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return principal


def _reveal(principal: Principal) -> bool:
    """admins + insiders see risk tiers in lists; public must spend a lookup to reveal."""
    return principal.role in ("admin", "insider")


def charge_lookup(db: Session, principal: Principal, n: int = 1) -> None:
    """Count a lookup (verdict open / search) for public users; enforce the daily cap."""
    if principal.role in ("admin", "insider"):
        return
    today = date.today()
    used = db.execute(text("SELECT lookups FROM api_usage WHERE user_id=:u AND day=:d"),
                      {"u": principal.user_id, "d": today}).scalar() or 0
    if used + n > LOOKUP_CAP:
        raise HTTPException(status_code=429,
            detail=f"Daily lookup limit reached ({LOOKUP_CAP}/day). Ask the chairman for insider access.")
    db.execute(text(
        "INSERT INTO api_usage(user_id, day, lookups) VALUES (:u,:d,:n) "
        "ON CONFLICT (user_id, day) DO UPDATE SET lookups = api_usage.lookups + :n"),
        {"u": principal.user_id, "d": today, "n": n})
    db.commit()


@router.get("/me")
def me(principal: Principal = Depends(get_principal),
       db: Session = Depends(get_session)) -> dict:
    """Current principal + remaining daily lookups (drives the header counter)."""
    unlimited = principal.role in ("admin", "insider")
    used = db.execute(text("SELECT lookups FROM api_usage WHERE user_id=:u AND day=:d"),
                      {"u": principal.user_id, "d": date.today()}).scalar() or 0
    return {"role": principal.role, "unlimited": unlimited, "cap": LOOKUP_CAP,
            "used": used, "remaining": (None if unlimited else max(0, LOOKUP_CAP - used))}


class AxisScore(BaseModel):
    axis_name: str
    label: Optional[str] = None
    label_index: Optional[int] = None
    p_top: Optional[float] = None


class Verdict(BaseModel):
    server_id: str
    name: Optional[str] = None
    url: Optional[str] = None
    registry_source: Optional[str] = None
    description: Optional[str] = None
    status: str = "scored"                         # "scored" | "unassessed"
    scored_at: Optional[str] = None
    model_version: Optional[str] = None
    axes: Dict[str, AxisScore]
    model_overall_risk: Optional[str] = None       # raw model overall_risk label
    published_overall_risk: Optional[str] = None    # after trust_gating_override (capped)
    report: Optional[dict] = None                    # published malware report naming this exact repository
    trusted_override: bool = False                   # trust_gate applied an override
    override_reason: Optional[str] = None           # basis string when override applied
    trusted: bool = False
    trust_basis: Optional[str] = None
    masquerade_flag: bool = False
    display_label: str = "Automated heuristic assessment"
    rating_evidence: Optional[dict] = None          # what was checked; None unless UNRATED_DISPLAY=1
    # Additive (r11-259): the listing id asked for when an alias listing is answered by its
    # canonical, and whether the labels are withheld (held-back pool, as on the public page).
    requested_server_id: Optional[str] = None
    tier_withheld: bool = False


def _withheld_ids(db: Session, ids) -> set:
    """Listings whose tier the public page hides: the held-back (agent-payments) pool, not
    hybrid-released. One rule with /servers/{id}/verdict (server_verdict_router._hidden_ids):
    a failed pool read withholds every listing asked about."""
    from server_verdict_router import _hidden_ids   # late: that module imports this one
    return _hidden_ids(db, ids)


def _answering_id(db: Session, server_id: str) -> str:
    """The listing a per-server answer is read from: the alias's canonical
    (app.rating_view.pool_safe_canonical, the /verdict_summary and /servers/{id}/verdict rule),
    or the listing itself when it has no registry-backed canonical."""
    canon = _rating.pool_safe_canonical(db, server_id)
    if canon != server_id and db.get(McpServerRegistry, canon) is None:
        return server_id
    return canon


def _latest_model_version(db: Session, server_id: str) -> Optional[str]:
    # SERVING-READ HAZARD (POSTMORTEM_20261030): picking the latest model_version by
    # scored_at alone lets any off-allowlist current-timestamp write (a partial-axis
    # probe, an experimental model_version, a v6 rescore) hijack the served verdict for
    # this server. When the operator has armed the serving allowlist, restrict to rows
    # whose model_version is on it BEFORE picking latest, so an off-allowlist write can
    # never be served on timestamp alone. DEFAULT OFF (allowlist is None) -> the filter
    # is NOT applied and this read is byte-for-byte the prior newest-scored_at behavior.
    # Mirrors axis_scores_query_api.get_server_axis_summary; see serving_model_allowlist.py.
    allowlist = serving_model_allowlist()
    q = (
        select(McpLlmAxisScore.model_version)
        .where(McpLlmAxisScore.server_id == server_id)
    )
    if allowlist is not None:
        q = q.where(McpLlmAxisScore.model_version.in_(allowlist))
    # FIXED VERSION ORDER (serving_version_order.py, default OFF): when the operator has set an
    # order, the best-ranked version this listing holds is served, so a fresh timestamp on an
    # older model's rows can no longer move the shown rating (2026-12-29, 7,050 listings).
    # OFF -> no extra ordering term and this read is unchanged.
    from serving_version_order import rank_expr, serving_version_order
    rank = rank_expr(McpLlmAxisScore.model_version, serving_version_order())
    order_by = ([rank.asc()] if rank is not None else []) + [
        # Tie-break on model_version so the served pick is deterministic and identical to the
        # registry planner's (tools/rescore/apply_risk_tier_backfill._SELECT). Argon cond. 2.
        McpLlmAxisScore.scored_at.desc().nulls_last(), McpLlmAxisScore.model_version.desc()]
    row = db.execute(q.order_by(*order_by).limit(1)).first()
    return row[0] if row else None


def _record_verdict(reg, requested: Optional[str], stated: dict) -> Verdict:
    """The answer a standing record gives where no label of ours may show, or none is held."""
    return Verdict(
        server_id=reg.server_id, requested_server_id=requested, name=reg.name, url=reg.url,
        registry_source=reg.registry_source, description=reg.description, status="scored", axes={},
        published_overall_risk=stated["published_overall_risk"], display_label=stated["display_label"],
        report=stated["report"])


@router.get("/verdict/{server_id}", response_model=Verdict)
def get_verdict(server_id: str, db: Session = Depends(get_session),
                principal: Principal = Depends(get_principal)) -> Verdict:
    """Per-server verdict = its 7 axis rows for the latest model_version, with the
    trust-gating override applied to the published overall_risk. If a server exists
    in mcp_server_registry without scores yet, return an explicit unassessed payload
    instead of HTTP 404.

    An alias listing answers with its canonical's verdict (r11-259: on prod 2026-12-26 alias
    listings served their own stale rows here, the class /verdict_summary fixed in #19491). A
    held-back pool listing whose tier the public page hides serves no labels (status "withheld"),
    as /servers/{id}/verdict (#19579) and the public page do."""
    requested = server_id
    if db.get(McpServerRegistry, server_id) is not None:
        server_id = _answering_id(db, server_id)
    mv = _latest_model_version(db, server_id)
    reg = db.get(McpServerRegistry, server_id)
    req_out = requested if requested != server_id else None
    if mv is None:
        if reg is None:
            raise HTTPException(status_code=404, detail=f"No scores for server_id {server_id!r}")
        stated = _rating.record_gates(db, [server_id]).get(server_id)
        if stated:                       # a public report needs no model score beneath it
            return _record_verdict(reg, req_out, stated)
        return Verdict(
            server_id=server_id,
            requested_server_id=req_out,
            name=reg.name,
            url=reg.url,
            registry_source=reg.registry_source,
            description=reg.description,
            status="unassessed",
            scored_at=(reg.last_assessed.isoformat() if reg.last_assessed else None),
            model_version=None,
            axes={},
            model_overall_risk=None,
            published_overall_risk="UNASSESSED",
            trusted_override=False,
            override_reason=None,
            trusted=False,
            trust_basis=None,
            masquerade_flag=False,
            display_label="Queued for automated 7-axis assessment",
        )
    charge_lookup(db, principal)   # opening a server's breakdown counts as a lookup
    if server_id in _withheld_ids(db, [server_id]):
        # The pool's registry tier and score rows hold a pre-recalibration verdict on purpose
        # (app.rating_view.tier_hidden): serve the listing, never a label. What a public report,
        # version floor or decided rating states is not a model label, so it shows.
        stated = _rating.record_gates(db, [server_id]).get(server_id)
        if stated:
            return _record_verdict(reg, req_out, stated)
        return Verdict(
            server_id=server_id, requested_server_id=req_out,
            name=reg.name if reg else None, url=reg.url if reg else None,
            registry_source=(reg.registry_source if reg else None),
            description=(reg.description if reg else None),
            status="withheld", scored_at=None, model_version=None, axes={},
            model_overall_risk=None, published_overall_risk=None,
            tier_withheld=True, display_label="Rating withheld",
        )

    rows = db.execute(
        select(McpLlmAxisScore).where(
            McpLlmAxisScore.server_id == server_id,
            McpLlmAxisScore.model_version == mv,
        )
    ).scalars().all()

    name = reg.name if reg else None
    url = reg.url if reg else None
    scored_ts = max((r.scored_at for r in rows if r.scored_at), default=None)
    scored_at = scored_ts.isoformat() if scored_ts else (
        reg.last_assessed.isoformat() if reg and reg.last_assessed else None
    )

    axes: Dict[str, AxisScore] = {}
    labels: Dict[str, str] = {}
    for r in rows:
        axes[r.axis_name] = AxisScore(axis_name=r.axis_name, label=r.label,
                                      label_index=r.label_index, p_top=r.p_top)
        if r.label:
            labels[r.axis_name] = r.label

    gate = _rating.gate_for(db, reg, labels) if reg else trust_gate(url, name, labels, None)

    trusted = bool(gate.get("trusted"))
    trust_basis = gate.get("trust_basis")
    masquerade_flag = bool(gate.get("masquerade_flag"))
    # An override was applied when trust_gate changed the published tier (trusted cap)
    # or flagged a possible masquerade. When trusted=False with no masquerade, no override.
    trusted_override = bool(gate.get("trusted")) or bool(gate.get("masquerade_flag"))
    override_reason = trust_basis if trusted_override else None

    if trusted_override:
        # GR-29 (2026-11-27): this was a fire-and-forget POST of an audit_log INSERT to
        # the factory write_service on 127.0.0.1:8772 -- not in the Fly image, so every
        # trust-gating override went unrecorded behind a bare `except: pass`. Postgres
        # has no audit_log table; the override is now a structured log line, which Fly
        # keeps, instead of a write to a plane this process cannot reach.
        try:
            _audit_log.info("trust_gating %s", json.dumps({
                "event_type": "trust_gating",
                "actor": "verdict_breakdown_api",
                "action": "masquerade_flagged" if masquerade_flag else "trusted_cap_applied",
                "target_server_id": server_id,
                "outcome": "applied",
                "url": url,
                "name": name,
                "verified_basis": bool(trust_basis),  # == gate["trusted"]
                "trust_basis": trust_basis,
                "masquerade_flag": masquerade_flag,
                "model_overall_risk": (gate.get("original_overall_risk")
                                       or labels.get("overall_risk")),
                "published_overall_risk": (gate.get("published_overall_risk")
                                           or labels.get("overall_risk")),
            }, default=str))
        except Exception:
            pass  # never fail the request on an audit-log failure

    model_overall = gate.get("original_overall_risk") or labels.get("overall_risk")
    shown, ev = _rating.published(db, reg, labels,
                                  gate.get("published_overall_risk") or labels.get("overall_risk"))
    if shown == UNRATED:
        # Withhold every route back to the tier: raw label, its axis row and the publisher cap.
        model_overall, trusted_override, override_reason = None, False, None
        axes.pop("overall_risk", None)

    return Verdict(
        server_id=server_id,
        requested_server_id=req_out,
        name=name,
        url=url,
        registry_source=(reg.registry_source if reg else None),
        description=(reg.description if reg else None),
        status="unrated" if shown == UNRATED else "scored",
        scored_at=scored_at,
        model_version=mv,
        axes=axes,
        model_overall_risk=model_overall,
        published_overall_risk=shown,
        rating_evidence=_rating.public_evidence(ev, _axis_titles()),
        trusted_override=trusted_override,
        override_reason=override_reason,
        trusted=trusted,
        trust_basis=trust_basis,
        masquerade_flag=masquerade_flag,
        display_label=gate.get("display_label", "Automated heuristic assessment"),
        report=gate.get("report"),
    )


def _axis_titles() -> dict:
    from app.public_pages import AXIS_TITLES   # imported late: public_pages imports this module
    return AXIS_TITLES


class SubmitMCP(BaseModel):
    url: str
    name: Optional[str] = None


def _hits_batch(db: Session, rows, reveal: bool = True) -> list[dict]:
    """Batch registry rows -> search-result dicts in O(1) queries (eliminates N+1)."""
    if not rows:
        return []
    if not reveal:
        return [{"server_id": r.server_id, "name": r.name, "url": r.url,
                 "registry_source": r.registry_source,
                 "published_overall_risk": None, "trusted": None, "hidden": True,
                 "tier_withheld": False}
                for r in rows]
    # Each listing answers from its canonical (pool-safe, as on the server page), and a listing
    # whose answering id is in the held-back pool shows no tier (r11-259).
    # Batched pool_safe_canonical: a hidden pool alias of a non-pool canonical answers as itself.
    from app.identity import canonical_map
    cmap = canonical_map(db, [r.server_id for r in rows])
    every = sorted({r.server_id for r in rows} | set(cmap.values()))
    try:
        with db.begin_nested():
            held = _rating._held_back_ids(db, every)
            hidden = held - _rating._released_ids(db, sorted(held)) if held else set()
    except Exception:  # noqa: BLE001 -- a failed pool read withholds every row (as _withheld_ids)
        held = hidden = set(every)
    ans = {}
    for r in rows:
        c = cmap.get(r.server_id, r.server_id)
        own = c == r.server_id or (r.server_id in hidden and c not in held)
        ans[r.server_id] = r.server_id if own else c
    withheld = {a for a in ans.values() if a in hidden}
    stated = _rating.record_gates(db, withheld) if withheld else {}   # a record shows through the hold
    others = _rating.other_records(db, ans.values())
    regs = {r.server_id: r for r in rows}
    extra = sorted({a for a in ans.values() if a not in regs})
    if extra:
        regs.update({x.server_id: x for x in db.execute(
            select(McpServerRegistry).where(McpServerRegistry.server_id.in_(extra))).scalars()})
    sids = sorted(set(ans.values()))
    score_rows = db.execute(
        select(
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.label,
        )
        .where(
            McpLlmAxisScore.server_id.in_(sids),
            McpLlmAxisScore.axis_name.in_(("overall_risk", "maintainer_trust")),
        )
        .order_by(McpLlmAxisScore.scored_at.asc().nulls_first(), McpLlmAxisScore.id.asc())
    ).all()
    by_sid: Dict[str, Dict[str, Optional[str]]] = {}
    for sid, axis_name, label in score_rows:
        by_sid.setdefault(sid, {})[axis_name] = label
    out = []
    for r in rows:
        a = ans[r.server_id]
        src = regs.get(a, r)
        if a in stated:
            out.append({"server_id": r.server_id, "name": r.name, "url": r.url,
                        "registry_source": r.registry_source,
                        "published_overall_risk": stated[a]["published_overall_risk"],
                        "trusted": False, "hidden": False, "tier_withheld": False})
            continue
        if a in withheld:
            out.append({"server_id": r.server_id, "name": r.name, "url": r.url,
                        "registry_source": r.registry_source, "published_overall_risk": None,
                        "trusted": None, "hidden": False, "tier_withheld": True})
            continue
        lab = by_sid.get(a, {})
        gate = _served.gate(src.url, src.name, {k: lab.get(k) for k in lab}, others.get(a, ()),
                            src.registry_source)
        out.append({
            "server_id": r.server_id, "name": r.name, "url": r.url,
            "registry_source": r.registry_source,
            "published_overall_risk": (UNRATED if _rating.stored_unrated(src) else
                                       gate.get("published_overall_risk") or lab.get("overall_risk")),
            "trusted": bool(gate.get("trusted")), "hidden": False, "tier_withheld": False,
        })
    return out


def _published_tier_labels(want: str) -> list[str]:
    """overall_risk labels a listing can hold and still be PUBLISHED at `want` (r11-272).
    trust_gate caps a trusted publisher's higher tier down to CAP_TIER, so a CAP_TIER listing
    may hold only HIGH/CRITICAL rows."""
    from trust_gating_override import CAP_TIER, RISK_ORDER
    labels = [want]
    if want == CAP_TIER:
        labels += [t for t, r in RISK_ORDER.items() if r > RISK_ORDER[CAP_TIER]]
    return labels


def _published_tier_prefilter(want: str):
    """SQL superset of the listings whose PUBLISHED tier is `want` (r11-272). The post-filter on
    the published tier (_hits_batch) stays the precise test; this only must never miss one. It
    tests the listing's OWN rows and id (an alias found by `q` is read by _alias_listing_stmt on
    keyset pages, r11-285/r11-293). A garbage label published as UNKNOWN is still missed
    (pre-r11-272). The reported id table matched reported(url) 441/441 on prod (2026-12-27).
    Before r11-272 it matched `label == want` alone, so on prod 878 trust-capped listings could
    never be fetched by risk=MEDIUM, and 396 listings named in a security report (published at
    REPORTED_TIER with no row of that label) never by risk=CRITICAL."""
    from trust_gating_override import REPORTED_TIER, reported_server_ids
    labels = _published_tier_labels(want)
    sub = select(McpLlmAxisScore.id).where(
        and_(
            McpLlmAxisScore.server_id == McpServerRegistry.server_id,
            McpLlmAxisScore.axis_name == "overall_risk",
            McpLlmAxisScore.label == want if len(labels) == 1 else
            McpLlmAxisScore.label.in_(labels),
        )
    )
    cond = exists(sub)
    if want == REPORTED_TIER:
        ids = sorted(reported_server_ids())
        if ids:
            # r11-340: under this OR the planner turns the EXISTS into a HASHED subplan that reads
            # every overall_risk=CRITICAL row (prod 2026-12-28: 57,349 rows, 52,583 pages) before
            # the PK-ordered LIMIT can stop; on a cold cache the q-less risk=CRITICAL browse ran
            # 7.5-8.3s and 503'd against the 8s read budget. OFFSET 0 fences the sub-select
            # (Postgres leaves an EXISTS with an OFFSET un-flattened), so it stays a per-row
            # probe on (server_id, ...) that stops with the LIMIT: same rows, 3,045 pages.
            # The single-label path keeps its unfenced EXISTS (a semi-join, already cheap).
            # The registry tier brings in the listings a record reaches from elsewhere: another listing
            # of the same server, or a link into a sub-folder (the registry sync stores their tier).
            cond = or_(exists(sub.offset(0)), McpServerRegistry.server_id.in_(ids),
                       McpServerRegistry.risk_tier == want)
    return cond


def _alias_listing_stmt(q_conds: list, want: str):
    """The alias half of a `q` + risk search (r11-285, r11-289): the q-matched alias listings
    whose canonical's registry tier is `want`. A `q` search is the only read that returns alias
    listings, and each answers with its canonical's tier (_hits_batch), but the tier prefilter
    tests the listing's own rows and id, so on prod (2026-12-27) 53,304 alias listings (LOW
    2,327, MEDIUM 29,592, HIGH 17,119, CRITICAL 4,266) could never be fetched under the tier they
    answer. It is its own statement, merged by server_id in search_servers; the published-tier
    post-filter stays the precise test.
    The bound is the canonical's registry risk_tier (the published tier the backfill writes): on
    prod (2026-12-27, 600 random aliases) it equalled the alias's published tier on 596/596
    aliases that publish one (the other 4 publish none, so no risk filter reaches them). Without
    it (r11-285) every q-matched alias of any tier filled the merged chunks and the post-filter
    dropped them: stripe|MEDIUM 2.8s -> 8.7s, server|LOW 25 -> 17 rows. Shapes that do not work:
    an EXISTS over the canonical's score rows here hash-joins every overall_risk row of the
    label (rare q, HIGH: 25.1s), and any alias branch inside the main statement's OR flips that
    plan (q=github&risk=HIGH 0.58s -> 8s 503, r11-277). None when identity resolution is off (an
    alias then answers as itself)."""
    from app.identity import enabled as _identity_on
    if not _identity_on():
        return None
    from sqlalchemy.orm import aliased
    from app.models import ServerIdentity
    canon = aliased(McpServerRegistry)
    return (select(McpServerRegistry)
            .join(ServerIdentity, ServerIdentity.server_id == McpServerRegistry.server_id)
            .join(canon, canon.server_id == ServerIdentity.canonical_server_id)
            .where(and_(*q_conds,
                        ServerIdentity.canonical_server_id != ServerIdentity.server_id,
                        func.upper(canon.risk_tier) == want)))


# r11-285: the alias stream is one more scan of the q match (a rare q reads the whole registry:
# prod 1.0s with the r11-289 tier bound, 3.2-4.1s without), so it runs under its own tighter
# budget. When it is cancelled the page ends before that chunk, or 503s if it has no row yet
# (r11-293: serving the chunk without it would move the cursor past aliases never read).
ALIAS_STATEMENT_TIMEOUT_MS = 5000


def _read_alias_stream(db: Session, q_):
    """Rows of the alias statement, or None when it ran past ALIAS_STATEMENT_TIMEOUT_MS."""
    try:
        with db.begin_nested():
            arm_statement_timeout(db, ALIAS_STATEMENT_TIMEOUT_MS)
            return db.execute(q_).scalars().all()
    except OperationalError as e:
        if not is_statement_timeout(e):
            raise
        logging.getLogger(__name__).warning("r11-285 alias stream cancelled at %sms; page ends before this chunk",
                    ALIAS_STATEMENT_TIMEOUT_MS)
        return None
    finally:
        arm_statement_timeout(db)   # the rest of the request keeps the read-surface budget


def _hit(db: Session, r, reveal: bool = True) -> dict:
    """Registry row -> search-result dict. For public users (reveal=False) the risk
    tier is withheld -> they must open the detail (spend a lookup) to see it."""
    return _hits_batch(db, [r], reveal=reveal)[0]


# r11-267: most LIMIT=limit chunks one risk-filtered page reads to fill itself (each chunk is its
# own statement under the read budget; the first is the unchanged pre-r11-267 query).
FILTERED_MAX_CHUNKS = 4
# ... and stops reading further chunks once this much wall time is spent (the 2-worker pool must
# not be pinned for several statement budgets by one request; the cursor resumes the rest).
FILTERED_BUDGET_S = 6.0
class _AliasReadTimeout(Exception):
    """The alias statement timed out before this page read a row (r11-293): 503, retry."""


@router.get("/servers")
def search_servers(q: str = "", risk: str = "", source: str = "",
                   limit: int = 30, offset: int = 0, after: Optional[str] = None,
                   db: Session = Depends(get_session),
                   principal: Principal = Depends(get_principal)) -> dict:
    """Wildcard search (name/url/id) with optional risk-tier + source filters + pagination.
    Passing `after` (even empty, as /app Explore does on page 1) selects keyset paging; only a
    keyset page of a q + risk search also reads alias listings (r11-293)."""
    charge_lookup(db, principal)   # a search counts as a lookup
    reveal = _reveal(principal)
    limit = max(1, min(limit, 100)); offset = max(0, min(offset, MAX_OFFSET))
    conds = []
    if q.strip():
        # q is caller text: match it literally (r11-29). Imported here because
        # server_registry_search_api imports this module.
        from server_registry_search_api import _like_literal
        like = f"%{_like_literal(q.strip())}%"
        conds.append(or_(McpServerRegistry.name.ilike(like, escape="\\"),
                         McpServerRegistry.url.ilike(like, escape="\\"),
                         McpServerRegistry.server_id.ilike(like, escape="\\")))
    if source.strip():
        conds.append(McpServerRegistry.registry_source == source.strip())
    q_conds = list(conds)   # q + source: the alias statement's own match (r11-285)
    if risk.strip() and reveal:   # public can't enumerate by risk tier (preserves mystery)
        want = risk.strip().upper()
        # UNRATED is a registry value, never an axis label.
        conds.append(McpServerRegistry.risk_tier == UNRATED if want == UNRATED else
                     _published_tier_prefilter(want))
    if not q.strip():   # default browse: hide blank/1-char junk-named rows from the first impression
        # One row per server, not per directory listing (the /servers rule, #19490): an alias
        # listing is found by a query and then answers with its canonical's tier (_hits_batch).
        from app.identity import not_alias_sql
        conds.append(text(not_alias_sql("mcp_server_registry.server_id")))
        conds.append(McpServerRegistry.name.isnot(None))
        conds.append(func.length(func.trim(McpServerRegistry.name)) >= 2)
    filtered = bool(risk.strip()) and reveal
    want = risk.strip().upper()
    stmt = select(McpServerRegistry)
    # r11-285: a q + risk search also reads the alias listings that answer `want` from their
    # canonical, as a second statement merged by server_id (see _alias_listing_stmt).
    alias_stmt = (_alias_listing_stmt(q_conds, want)
                  if filtered and q.strip() and want != UNRATED else None)
    if conds:
        stmt = stmt.where(and_(*conds))
    # Bound the heavy filtered read. A leading-wildcard ILIKE (%q%) across name/url/id
    # plus the EXISTS risk predicate cannot use a btree index, so a filtered Explore
    # search (e.g. q=stripe&risk=CRITICAL) can seq-scan the full 600k+ registry on the
    # small Fly PG and run past every client timeout (WEBUI-NIGHTLY-08c2083e: 15s client
    # abort, worker then pinned up to the 120s gunicorn timeout -- a 2-worker pool DoS
    # surface). SET LOCAL statement_timeout makes the DB cancel a runaway query, so the
    # failure mode is a fast honest 503 instead of a worker-blocking hang. No-op on
    # sqlite (dev/CI). The root cure -- a trigram / lower(name) index -- is a prod-schema
    # change (HELD); this guard is the behaviour-preserving availability floor under it.
    arm_statement_timeout(db)
    # r11-267: the risk prefilter is a superset (any overall_risk row of that label, from any
    # model), and the published-tier post-filter drops the rest, so a page of `limit` rows came
    # back short on prod (risk=CRITICAL: 21-28 of 30 on 10/10 pages) and the /app Explore view
    # disabled "next" on page 1 (servers.length < 25), hiding the rest of the tier. A short
    # filtered page now reads further chunks by keyset (server_id > last row read), each the
    # same LIMIT=limit statement as the first. A wider LIMIT flips the prod plan to a full
    # label scan and 503s risk=HIGH, and so does a deep OFFSET (prod, risk=HIGH: offset<=25
    # 0.04s, offset>=50 7-14s against the 8s budget; the same rows by keyset 0.09s). So it
    # returns next_after, a keyset cursor (the last listing read; pass it back as `after`, which
    # replaces offset), plus next_offset for offset callers; both None once nothing is left.
    keyset = after is not None
    after = (after or "").strip()[:512]
    # r11-293: the alias stream is merged on KEYSET pages only: the caller passed `after` (even
    # empty, which /app Explore sends on page 1) and no offset. An offset page reads the main
    # stream exactly as before r11-285: merging two streams under one OFFSET has no consistent
    # unit (red-team r11-289 F2/N1: skip + repeat), and each stream would have to read its first
    # offset+limit rows (N3: unbounded deep reads). On a merged page next_offset counts MAIN rows
    # only, so an offset follow-up continues the main stream with no gap or repeat.
    if not keyset or (offset and not after):
        alias_stmt = None
    try:
        hits, consumed_main, last, more = [], 0, (after or None), False
        first = True
        # r11-289: once the alias statement returns fewer than `limit` rows it has no row past
        # what it returned, so later chunks serve the rest from this buffer instead of re-reading
        # it (prod: stripe|MEDIUM reads 4 chunks; the alias read was repeated in each).
        alias_buf = None
        main_ids = set()   # rows the MAIN stream returned (an alias can also match it)
        t0 = time.monotonic()
        for _ in range(FILTERED_MAX_CHUNKS if filtered else 1):
            q_ = stmt if last is None else stmt.where(McpServerRegistry.server_id > last)
            # PK-ordered early termination: avoids sorting 80k+ matching rows in memory.
            q_ = q_.order_by(McpServerRegistry.server_id).limit(limit)
            if first and not after:
                q_ = q_.offset(offset)
            first = False
            rows = db.execute(q_).scalars().all()
            more = len(rows) == limit          # a full chunk: the prefilter may hold more rows
            main_ids.update(r.server_id for r in rows)
            if alias_stmt is not None:
                if alias_buf is None:
                    a_ = alias_stmt if last is None else alias_stmt.where(McpServerRegistry.server_id > last)
                    got = _read_alias_stream(db, a_.order_by(McpServerRegistry.server_id).limit(limit))
                    if got is None:
                        # red-team r11-289 N2: serving this chunk without the alias stream would
                        # move the cursor past aliases never read. End the page before it (the
                        # cursor resumes exactly here; a page of 0 hits with next_after is the
                        # r11-267 "keeps looking" page) or, with no row read yet, 503.
                        if last == (after or None):
                            raise _AliasReadTimeout()
                        more = True
                        break
                    if len(got) < limit:
                        alias_buf = got
                else:
                    got = [r for r in alias_buf if last is None or r.server_id > last]
                more = more or len(got) == limit
                # keyset merge of two server_id-ordered streams: the union's first `limit` rows
                # all lie within each stream's first `limit`
                uniq = sorted({r.server_id: r for r in rows + got}.values(), key=lambda r: r.server_id)
                more = more or len(uniq) > limit
                rows = uniq[:limit]
            # more: a full chunk, the prefilter may hold more rows
            for i, h in enumerate(_hits_batch(db, rows, reveal)):
                if rows[i].server_id in main_ids:
                    consumed_main += 1
                last = rows[i].server_id
                if not filtered or (h.get("published_overall_risk") or "").upper() == want:
                    hits.append(h)
                    if len(hits) == limit:
                        more = more or i + 1 < len(rows)
                        break
            if len(hits) == limit or not more:
                break
            if time.monotonic() - t0 > FILTERED_BUDGET_S:
                break      # short page, but next_after still resumes after the last row read
    except _AliasReadTimeout:
        raise HTTPException(status_code=503, detail=(
            "search exceeded the read budget -- this filter combination is too slow to serve "
            "right now; narrow it (add a longer query term or a source filter) and retry"))
    except OperationalError as e:
        if is_statement_timeout(e):
            raise HTTPException(
                status_code=503,
                detail=("search exceeded the read budget -- this filter combination is "
                        "too slow to serve right now; narrow it (add a longer query term "
                        "or a source filter) and retry"),
            ) from e
        raise
    next_after = last if more else None
    next_offset = offset + consumed_main if more and not after else None
    if alias_stmt is not None and not consumed_main:
        next_offset = None   # all-alias page: offset 0 again would re-serve it (r11-293)
    if next_offset is not None and next_offset > MAX_OFFSET:
        next_offset = None   # the offset clamp would re-serve an earlier page
    return {"servers": hits, "count": len(hits),
            "offset": offset, "limit": limit, "reveal": reveal,
            "next_offset": next_offset, "next_after": next_after}


def _compute_summary(db: Session) -> dict:
    """Live aggregate (SLOW on the tiny Fly PG -- only used to (re)build the cache)."""
    scored = db.execute(select(func.count()).where(McpLlmAxisScore.axis_name == "overall_risk")).scalar() or 0
    registry_total = db.execute(select(func.count()).select_from(McpServerRegistry)).scalar() or 0
    dist = {(l or "?"): c for l, c in db.execute(
        select(McpLlmAxisScore.label, func.count()).where(
            McpLlmAxisScore.axis_name == "overall_risk").group_by(McpLlmAxisScore.label)).all()}
    by_source = [{"source": s or "unknown", "count": c} for s, c in db.execute(
        select(McpServerRegistry.registry_source, func.count()).group_by(
            McpServerRegistry.registry_source).order_by(func.count().desc()).limit(8)).all()]
    return {"scored": scored, "registry_total": registry_total,
            "risk_distribution": dist, "by_source": by_source}


import threading as _threading
_SUMMARY_LOCK = _threading.Lock()

def _bg_refresh_summary() -> None:
    if not _SUMMARY_LOCK.acquire(blocking=False):
        return
    try:
        from app.db import SessionLocal
        s = SessionLocal()
        try:
            summary = _compute_summary(s)
            s.execute(text(
                "INSERT INTO app_stats(key, value, updated_at) VALUES ('dashboard_summary', CAST(:v AS jsonb), now()) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"),
                {"v": json.dumps(summary)})
            s.commit()
        finally:
            s.close()
    finally:
        _SUMMARY_LOCK.release()


@router.get("/dashboard/summary")
def dashboard_summary(db: Session = Depends(get_session),
                      principal: Principal = Depends(get_principal)) -> dict:
    """Overview stats (aggregate only - no per-server reveal, so not charged).
    Served from the precomputed app_stats row (full-table aggregates take ~40s on
    the Fly PG tier, so they are cached and refreshed after each scoring run)."""
    try:
        row = db.execute(text("SELECT value FROM app_stats WHERE key = 'dashboard_summary'")).first()
        if row and row[0]:
            return row[0] if isinstance(row[0], dict) else json.loads(row[0])
    except Exception:
        pass
    # cold cache: never block on the ~40s aggregate -- warm in background, return cheap counts now
    import threading as _th
    _th.Thread(target=_bg_refresh_summary, daemon=True).start()
    try:
        scored = db.execute(select(func.count()).where(McpLlmAxisScore.axis_name == "overall_risk")).scalar() or 0
        registry_total = db.execute(select(func.count()).select_from(McpServerRegistry)).scalar() or 0
    except Exception:
        scored = registry_total = 0
    return {"scored": scored, "registry_total": registry_total, "risk_distribution": {}, "by_source": [], "warming": True}


@router.post("/dashboard/refresh")
def refresh_summary(db: Session = Depends(get_session),
                    principal: Principal = Depends(require_admin)) -> dict:
    """Recompute + cache the dashboard summary (admin only; call after a scoring pass)."""
    summary = _compute_summary(db)
    db.execute(text(
        "INSERT INTO app_stats(key, value, updated_at) VALUES ('dashboard_summary', CAST(:v AS jsonb), now()) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"),
        {"v": json.dumps(summary)})
    db.commit()
    return {"status": "refreshed", **summary}


@router.get("/top")
def top_servers(risk: str = "CRITICAL", limit: int = 24,
                db: Session = Depends(get_session),
                principal: Principal = Depends(get_principal)) -> dict:
    """Curated list at a risk tier for the dashboard. Locked for public users -- the
    list itself would reveal which servers are flagged -- so only insiders/admins see it."""
    if not _reveal(principal):
        return {"servers": [], "risk": risk.strip().upper(), "locked": True}
    want = risk.strip().upper()
    limit = max(1, min(limit, 100))
    # Filter on PUBLISHED (post-trust-gate) tier so the list agrees with the badges.
    # One row per server (r11-259): alias listings are dropped before the candidate LIMIT, so
    # they cannot crowd out servers.
    from app.identity import not_alias_sql
    # r11-272: listings named in a security report publish at REPORTED_TIER with no row of that
    # label, so the label sample alone never offers them; they are added (and lead) here. The
    # trust-capped MEDIUM superset is NOT widened in: an 8x sample of HIGH/CRITICAL rows would
    # mostly post-filter away and thin the curated MEDIUM list.
    from trust_gating_override import REPORTED_TIER, reported_server_ids
    sub = select(McpLlmAxisScore.server_id).where(
        McpLlmAxisScore.axis_name == "overall_risk",
        McpLlmAxisScore.label == want,
        text(not_alias_sql("mcp_llm_axis_scores.server_id"))).limit(limit * 8)
    pick = McpServerRegistry.server_id.in_(sub)
    if want == REPORTED_TIER:
        rep = sorted(reported_server_ids())
        if rep:
            rep_rows = db.execute(select(McpServerRegistry).where(
                McpServerRegistry.server_id.in_(rep),
                text(not_alias_sql("mcp_server_registry.server_id")))
                .order_by(McpServerRegistry.server_id).limit(limit * 8)).scalars().all()
        else:
            rep_rows = []
    else:
        rep_rows = []
    # Interleave the two sources so neither fills the curated list alone (441 report-named ids
    # would otherwise take every slot of a 24-row list in server_id order).
    seen = {r.server_id for r in rep_rows}
    lab_rows = [r for r in db.execute(select(McpServerRegistry).where(pick)).scalars().all()
                if r.server_id not in seen]
    cands = [r for pair in zip_longest(rep_rows, lab_rows) for r in pair if r is not None]
    out = []
    for h in _hits_batch(db, cands, True):
        if (h.get("published_overall_risk") or "").upper() == want:
            out.append(h)
            if len(out) >= limit:
                break
    return {"servers": out, "risk": want, "locked": False}


@router.get("/admin/submissions")
def admin_submissions(limit: int = 100, db: Session = Depends(get_session),
                      principal: Principal = Depends(require_admin)) -> dict:
    """User-submitted MCPs awaiting review (registry_source='user_submission')."""
    limit = max(1, min(limit, 500))
    rows = db.execute(select(McpServerRegistry).where(
        McpServerRegistry.registry_source == "user_submission").limit(limit)).scalars().all()
    pending = sum(1 for r in rows if (r.verdict or "") == "unreviewed")
    return {"count": len(rows), "pending": pending,
            "submissions": [{"server_id": r.server_id, "name": r.name, "url": r.url,
                             "verdict": r.verdict or "unreviewed"} for r in rows]}


def _listing_at(db: Session, url: str) -> Optional[str]:
    """The id that answers for the listing already registered at `url`, or None. Scheme, a leading
    www., host case, a trailing slash and a trailing .git do not make a different address. A listing
    from a registry is preferred to an earlier submission, then an assessed one, then the exact url."""
    from app.mcp_endpoint import url_query   # late: its import chain reaches this module
    same = {url, url.rstrip("/"), url.rstrip("/") + "/"}
    parts = url_query(url)
    if parts is not None:
        host, path = parts
        same |= {f"{scheme}://{www}{host}{path}{end}" for scheme in ("https", "http")
                 for www in ("", "www.") for end in ("", "/", ".git") if path or end != ".git"}
    rows = db.execute(select(McpServerRegistry.server_id, McpServerRegistry.registry_source,
                             McpServerRegistry.risk_tier, McpServerRegistry.url)
                      .where(McpServerRegistry.url.in_(sorted(same)))).all()
    if not rows:
        return None
    best = min(rows, key=lambda r: (r.registry_source == "user_submission",
                                    (r.risk_tier or "").upper() not in ("LOW", "MEDIUM", "HIGH", "CRITICAL"),
                                    r.url != url, r.server_id))
    return _answering_id(db, best.server_id)


@router.post("/submit")
def submit_mcp(payload: SubmitMCP, db: Session = Depends(get_session),
               principal: Principal = Depends(get_principal)) -> dict:
    """Add a new MCP to the registry (auth required; verdict=unreviewed -> scorer picks it up).
    An address that is already registered answers "exists" with that listing's id."""
    url = (payload.url or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="A valid http(s) URL is required")
    known = _listing_at(db, url)
    if known is not None:
        return {"status": "exists", "server_id": known}
    sid = hashlib.md5(url.encode(), usedforsecurity=False).hexdigest()  # nosec B324 - non-security id hash
    if db.get(McpServerRegistry, sid):
        return {"status": "exists", "server_id": sid}
    db.add(McpServerRegistry(server_id=sid, name=(payload.name or url)[:512], url=url,
                             registry_source="user_submission", verdict="unreviewed"))
    db.commit()
    return {"status": "submitted", "server_id": sid}


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite via dependency override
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
    s = TS()
    s.add(McpServerRegistry(server_id="srv1", name="Stripe MCP",
                            url="https://github.com/stripe/agent-toolkit",
                            registry_source="github"))
    s.add(McpServerRegistry(server_id="srv_unassessed", name="Pending MCP",
                            url="https://github.com/example/pending-mcp",
                            registry_source="github", risk_tier="unassessed"))
    for _i, (ax, lbl) in enumerate((("overall_risk", "HIGH"), ("auth_strength", "STRONG"),
                    ("capability_breadth", "BROAD"), ("data_sensitivity", "CRITICAL"),
                    ("network_egress", "EXTERNAL"), ("maintainer_trust", "ESTABLISHED"),
                    ("exploit_surface", "MODERATE")), start=1):
        s.add(McpLlmAxisScore(id=_i, server_id="srv1", axis_name=ax, label=lbl,
                              model_version="v3.0_40974559"))
    s.commit(); s.close()

    app = FastAPI(); app.include_router(router)

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="t", role="admin")
    c = TestClient(app)
    r = c.get("/api/verdict/srv1"); assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "scored", j
    assert j["model_overall_risk"] == "HIGH", j
    assert j["published_overall_risk"] == "MEDIUM", j   # Stripe = verified -> capped
    assert j["trusted"] is True, j
    assert len(j["axes"]) == 7, j

    ru = c.get("/api/verdict/srv_unassessed"); assert ru.status_code == 200, ru.text
    ju = ru.json()
    assert ju["status"] == "unassessed" and ju["published_overall_risk"] == "UNASSESSED", ju
    assert c.get("/api/verdict/nope").status_code == 404
    print("PASS")
