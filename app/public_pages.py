"""Public, crawlable AssayMark surfaces (launch plan Phase 1, 2026-12-06).

Routes: /s/{server_id} (server page), /badge/{server_id}.svg, /robots.txt,
/llms.txt, /sitemap.xml + /sitemaps/{shard}.xml.

Robin's decisions (2026-12-05) this module enforces:
  * The heuristics disclaimer stays, word for word, on every page and badge.
  * Public pages carry it as a banner, and a visitor ticks the notice once
    before their first lookup (the existing consent_ack cookie).
  * Fully public promotion waits on the defamation gate. Until then:
      - verdict labels (KNOWN_THREAT, UNTRUSTED ...) never appear on a public page;
      - pages whose published tier is HIGH or CRITICAL are `noindex` and are left
        out of the sitemap; their badge is the neutral "view report" badge;
      - known false-positive pools (agent payments: x402 / AP2 / UCP, FU-1651)
        show "under recalibration" with no tier, noindex, until re-scored. Since 2026-12-06 the
        x402 servers re-scored by the FU-1651 hybrid (model_version HYBRID_MODEL_VERSIONS) are
        released from that hold and say so: "hybrid model-plus-review scoring".
  * Every page links to the existing dispute flow, pre-filled.

The published tier is computed exactly as /api/verdict does (latest served
model_version + trust_gating_override), so a public page can never show a
harsher label than the signed-in app.
"""
from __future__ import annotations

import html
import json
import os
import logging
import re
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response

from .brand import brand

log = logging.getLogger(__name__)
router = APIRouter()

DISCLAIMER = ("Risk labels are automated heuristic estimations, not statements of fact, "
              "official evaluations or security advice. A lower label does not mean a "
              "server is free of vulnerabilities, and a higher label does not mean it is "
              "malicious.")

INDEXABLE_TIERS = {"LOW", "MEDIUM"}
STALE_DAYS = 90
SHARDS = "0123456789abcdef"

# FU-1651 hybrid set, the held-back pool regex and the tier derivation live in served_tier.py, the one
# derivation shared with the registry writer (tools/rescore/apply_risk_tier_backfill.py). REGISTRY-TIER-RESYNC.
from served_tier import HELD_BACK_RE, HYBRID_MODEL_VERSIONS, held_back  # noqa: E402,F401
import served_tier as _served  # noqa: E402
from . import answer_envelope as _answer_envelope  # noqa: E402
from . import evidence_basis as _basis  # noqa: E402
from . import axis_evidence as _axis_evidence  # noqa: E402
from . import rating_view as _rating  # noqa: E402
from . import rating_explain as _explain  # noqa: E402
import rating_evidence as _RE  # noqa: E402
from .stated_purpose import stated_purpose as _stated_purpose  # noqa: E402
from . import publisher_binding as _publisher_binding  # noqa: E402
from . import publisher_links as _publisher_links  # noqa: E402
from . import compromised_versions as _compromised  # noqa: E402
from . import version_lookup as _version_lookup  # noqa: E402
from . import version_ratings_page as _versions  # noqa: E402

# The number beside a tier is the scorer's probability for its own label. Until 2026-12-22 the pages
# called it "evidence", which it is not: it says nothing about how much there was to read.
CERTAINTY_NOTE = ("Model certainty is how sure the model is of its own label, from 0 to 1. "
                  "It does not measure how much evidence was available.")

HYBRID_NOTE = ("Scored with hybrid model-plus-review scoring: an automated model, with a reviewer floor that keeps "
               "payment servers flagged as spending, signing or holding funds at HIGH or above.")

# WAG-WATCH (FU-1653): a passive, periodic read of remote MCP servers' OAuth authorization-server
# metadata (RFC 8414 / OIDC) and RFC 9728 protected-resource metadata. Observed-metadata counts only,
# never an input to any score, label, badge or feed; no per-tier split and no host names in public copy.
# The snapshot is a committed file, refreshed per weekly sweep from the latest wag_history row.
_WAG_JSON = Path(__file__).with_name("wag_readiness.json")


@lru_cache(maxsize=1)
def _wag_readiness() -> Optional[dict]:
    """Latest grant-readiness sweep counts, or None if absent/degenerate.

    Control-a (anti-vanity): a missing file, malformed JSON, a non-positive AS-metadata
    denominator, or a missing as_of/count yields None, so the public surfaces emit nothing
    rather than a fabricated "0 adopters". A WAG count of 0 is honest ONLY alongside its
    AS-metadata denominator, which this guarantees.
    """
    try:
        d = json.loads(_WAG_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        as_of = str(d["as_of"]).strip()
        counts = {k: int(d[k]) for k in
                  ("n_remote", "as_meta", "wag_profile", "id_jag", "jwt_bearer", "token_exchange")}
    except (KeyError, TypeError, ValueError):
        return None
    if not as_of or counts["as_meta"] <= 0 or counts["n_remote"] <= 0:
        return None
    return {"as_of": as_of, **counts}


def wag_readiness_llms_block() -> str:
    """The counts-only grant-readiness section for /llms.txt, or "" when there is no sound snapshot."""
    d = _wag_readiness()
    if not d:
        return ""
    return (
        f"\n## Agent-authorization grant readiness (observed metadata, as_of {d['as_of']})\n"
        "A passive, periodic read of what remote MCP servers advertise in their OAuth "
        "authorization-server metadata (RFC 8414 / OIDC) and RFC 9728 protected-resource metadata; "
        "no authentication and no token calls are made. These are observed-metadata counts, never an "
        "input to any risk label. Grant-profile counts are measured against the authorization-server "
        "metadata denominator (servers publishing such a document), not the total host count.\n"
        f"- Remote MCP hosts read: {d['n_remote']}\n"
        f"- Published authorization-server metadata: {d['as_meta']}\n"
        f"- Workload Authorization Grant (draft-carleton WAG) profile: {d['wag_profile']}\n"
        f"- Identity-Assertion JWT Authorization Grant (id-jag): {d['id_jag']}\n"
        f"- JWT bearer (RFC 7523): {d['jwt_bearer']}\n"
        f"- Token exchange (RFC 8693): {d['token_exchange']}\n"
    )


def wag_readiness_line() -> str:
    """A single counts-only informational line for a server page, or "" when there is no sound snapshot."""
    d = _wag_readiness()
    if not d:
        return ""
    return (
        '<p class="note">Agent-authorization grant readiness across the remote MCP surface '
        f'(observed metadata, as_of {_esc(d["as_of"])}): of {d["as_meta"]} servers publishing OAuth '
        f'authorization-server metadata (from {d["n_remote"]} hosts read), {d["wag_profile"]} advertise the '
        f'draft Workload Authorization Grant (WAG) profile and {d["id_jag"]} id-jag. Observed metadata, not a '
        'score. <a href="/llms.txt">Details</a>.</p>'
    )


AXES = ("overall_risk", "auth_strength", "capability_breadth", "data_sensitivity",
        "network_egress", "maintainer_trust", "exploit_surface")

AXIS_TITLES = {
    "overall_risk": "Overall",
    "auth_strength": "Access control",
    "capability_breadth": "Capability breadth",
    "data_sensitivity": "Data it can reach",
    "network_egress": "Network reach",
    "maintainer_trust": "Maintainer record",
    "exploit_surface": "Attack surface",
}

AXIS_HELP = {
    "overall_risk": "The combined estimate across all axes.",
    "auth_strength": "How access to the server is controlled, as far as public information shows.",
    "capability_breadth": "How much the server's tools can do.",
    "data_sensitivity": "How sensitive the data its tools can read or change is.",
    "network_egress": "Where the server can send network traffic.",
    "maintainer_trust": "How much public track record the maintainer has.",
    "exploit_surface": "How much of the server is exposed to untrusted input.",
}

# Neutral phrasing for labels that would read as a judgement of a person.
LABEL_PHRASES = {
    ("maintainer_trust", "UNKNOWN_AUTHOR"): "No public track record found",
    ("maintainer_trust", "COMMUNITY"): "Community maintained",
    ("maintainer_trust", "ESTABLISHED"): "Established maintainer",
    ("maintainer_trust", "VERIFIED"): "Verified publisher",
    ("auth_strength", "UNKNOWN"): "Not stated publicly",
    ("auth_strength", "WEAK"): "Little access control described",
}

TIER_PHRASES = {
    "LOW": "Few risk indicators found",
    "MEDIUM": "Some risk indicators found",
    "HIGH": "Many risk indicators found",
    "CRITICAL": "Many high-severity risk indicators found",
}

TIER_CSS = {"LOW": "var(--risk-low)", "MEDIUM": "var(--risk-medium)", "HIGH": "var(--risk-high)",
            "CRITICAL": "var(--risk-critical)"}
TIER_HEX = {"LOW": "#4ADE80", "MEDIUM": "#FACC15", "HIGH": "#FB923C", "CRITICAL": "#FF5C7A"}

_SAFE_ID = re.compile(r"^[A-Za-z0-9._:@/\-]{1,128}$")


def _esc(s) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def _origin() -> str:
    import os
    host = (os.environ.get("CANONICAL_HOST") or "").strip().lower()
    return f"https://{host}" if host else brand().get("canonical_origin", "https://ai-assaymark.ai")


def label_phrase(axis: str, label: Optional[str]) -> str:
    if not label:
        return brand().get("unknown_word", "Unassayed")
    return LABEL_PHRASES.get((axis, label.upper()), label.replace("_", " ").capitalize())


# --------------------------------------------------------------------------- rate limit
class _RateLimiter:
    """Per-client sliding window held in memory only (no IPs are persisted)."""

    def __init__(self, limit: int = 60, window: float = 60.0):
        self.limit, self.window = limit, window
        self._hits: dict = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            if len(self._hits) > 50_000:  # bound memory under a scrape
                self._hits.clear()
            return True


LIMITER = _RateLimiter()


def _client(request: Request) -> str:
    h = request.headers
    return (h.get("fly-client-ip") or h.get("x-forwarded-for", "").split(",")[0].strip()
            or (request.client.host if request.client else "?"))


def _limited(request: Request) -> Optional[Response]:
    if LIMITER.allow(_client(request)):
        return None
    return PlainTextResponse("Too many requests. Please slow down.", status_code=429,
                             headers={"Retry-After": "60"})


# Per-network limit for server pages. OFF unless PUBLIC_NET_LIMIT_PER_MIN is a positive number.
# The per-client limit above cannot see a scrape that spreads over many addresses of one
# network, and every server page costs several database queries. This one counts a whole
# network (/24 for IPv4, /48 for IPv6) per worker process, so the true ceiling is this number
# times the number of workers. Search engines are exempt. With the number set and
# PUBLIC_NET_LIMIT_ENFORCE unset it only counts what it would have refused (traffic "note"),
# so the effect can be read before anything is refused. Networks are held in memory only.
NET_LIMITER = _RateLimiter()


def _network(addr: str) -> str:
    import ipaddress
    try:
        ip = ipaddress.ip_address(addr.strip())
    except ValueError:
        return "?"
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return str(ipaddress.ip_network(f"{ip}/{24 if ip.version == 4 else 48}", strict=False))


def _net_limited(request: Request) -> Optional[Response]:
    import os
    try:
        limit = int(os.environ.get("PUBLIC_NET_LIMIT_PER_MIN", "0") or 0)
    except ValueError:
        limit = 0
    if limit <= 0:
        return None
    try:
        from .traffic import COUNTER, classify
        if classify(request.headers.get("user-agent")) == "search":
            return None
        NET_LIMITER.limit = limit
        if NET_LIMITER.allow(_network(_client(request))):
            return None
        enforce = os.environ.get("PUBLIC_NET_LIMIT_ENFORCE", "").strip().lower() in ("1", "true", "yes", "on")
        COUNTER.record_note("netlimit_refused" if enforce else "netlimit_would")
        if not enforce:
            return None
    except Exception:  # noqa: BLE001 -- a limiter fault must never refuse a reader
        log.debug("network limit check failed", exc_info=True)
        return None
    return PlainTextResponse("Too many requests from this network. Please slow down.",
                             status_code=429, headers={"Retry-After": "60"})


# Tighter per-address limit for server and evidence pages. OFF unless PUBLIC_PAGE_LIMIT_PER_MIN
# is a positive number. The scrape of 2026-12-26 came from addresses spread over many networks,
# so the per-network limit above saw nothing, while each address still got up to 60 pages a
# minute from every worker. A reader does not open that many server pages. Like the network
# limit it only counts what it would refuse (traffic "note") until PUBLIC_PAGE_LIMIT_ENFORCE is
# set, it exempts search engines, and it holds addresses in memory only.
PAGE_LIMITER = _RateLimiter()


def _page_limited(request: Request) -> Optional[Response]:
    import os
    try:
        limit = int(os.environ.get("PUBLIC_PAGE_LIMIT_PER_MIN", "0") or 0)
    except ValueError:
        limit = 0
    if limit <= 0:
        return None
    try:
        from .traffic import COUNTER, classify
        if classify(request.headers.get("user-agent")) == "search":
            return None
        PAGE_LIMITER.limit = limit
        if PAGE_LIMITER.allow(_client(request)):
            return None
        enforce = os.environ.get("PUBLIC_PAGE_LIMIT_ENFORCE", "").strip().lower() in ("1", "true", "yes", "on")
        COUNTER.record_note("pagelimit_refused" if enforce else "pagelimit_would")
        if not enforce:
            return None
    except Exception:  # noqa: BLE001 -- a limiter fault must never refuse a reader
        log.debug("page limit check failed", exc_info=True)
        return None
    return PlainTextResponse("Too many requests. Please slow down.", status_code=429,
                             headers={"Retry-After": "60"})


# --------------------------------------------------------------------------- data
def _ownership_unconfirmed(meta: Optional[str]) -> bool:
    """True when the register marks this listing's owner as not confirmed. Bad or missing metadata means no mark."""
    try:
        m = json.loads(meta or "{}")
    except (TypeError, ValueError):
        return False
    return isinstance(m, dict) and m.get("ownership_status") == "not_confirmed"


def load_public_view(db, server_id: str) -> Optional[dict]:
    """Everything a public page may show, or None if the server is unknown."""
    from sqlalchemy import select

    from .models import McpLlmAxisScore, McpServerRegistry
    from verdict_breakdown_api import _latest_model_version

    reg = db.get(McpServerRegistry, server_id)
    if reg is None:
        return None
    view = {
        "server_id": server_id, "name": reg.name or server_id, "url": reg.url,
        "source": reg.registry_source, "description": reg.description,
        "status": "unassessed", "tier": None, "evidence": None, "axes": {},
        "scored_at": None, "model_version": None, "trusted_cap": False,
        "held_back": held_back(reg.name, reg.description, reg.url),
        "ownership_unconfirmed": _ownership_unconfirmed(reg.meta),
        # What ties a vendor-hosted address to its publisher (app/publisher_binding.py). Display only.
        "publisher_binding": _publisher_binding.for_listing(reg.registry_source, reg.url, reg.meta),
        # The four fields the scorer reads, as they are now (app/rating_explain.py).
        "listing_sha256": _explain.listing_fingerprint(reg.name, reg.registry_source, reg.url,
                                                       reg.description),
    }
    view["package_listings"] = _package_listings(db, server_id, reg.url)
    view["package_urls"] = list(dict.fromkeys(view["package_listings"].values()))
    mv = _latest_model_version(db, server_id)
    others = _rating.other_records(db, [server_id]).get(server_id, ())
    if mv is None and not _served.gate(reg.url, reg.name, {}, others, reg.registry_source).get("report"):
        return view
    if mv in HYBRID_MODEL_VERSIONS:
        view.update(held_back=False, hybrid=True)
    rows = db.execute(select(McpLlmAxisScore).where(
        McpLlmAxisScore.server_id == server_id,
        McpLlmAxisScore.model_version == mv)).scalars().all()
    labels = {r.axis_name: r.label for r in rows if r.label}
    gate = _served.gate(reg.url, reg.name, labels, others, reg.registry_source)
    published = _served.published_tier(reg.url, reg.name, labels, gate)
    ts = max((r.scored_at for r in rows if r.scored_at), default=None) or reg.last_assessed
    overall = next((r for r in rows if r.axis_name == "overall_risk"), None)
    view.update({
        "status": "scored", "tier": published,
        "evidence": (overall.p_top if overall and overall.p_top is not None else None),
        "axes": {r.axis_name: r.label for r in rows},
        "scored_at": ts, "model_version": mv, "trusted_cap": bool(gate.get("trusted")),
        # What the cap rests on: an exact organisation or own-host match, or only the model's estimate
        # of the maintainer. The page and the tool answer say which (cap_note).
        "cap_basis": cap_basis(gate), "cap_org": gate.get("standing_org"),
        # Whether the gate actually lowered the label, and from what (cap_note says nothing otherwise).
        "cap_lowered": bool(gate.get("capped")), "cap_raw_tier": gate.get("original_overall_risk") or None,
        "cap_maintainer": cap_maintainer(gate),
        "axis_certainty": {r.axis_name: r.p_top for r in rows if r.p_top is not None},
        # A decision below Critical that a recognised publisher's cap keeps from setting the tier.
        "capped_decision": gate.get("capped_decision"),
    })
    # The publisher's own trust and security pages (app/publisher_links.py). Display only.
    view["publisher_links"] = _publisher_links.for_listing(reg.url, gate)
    # A later harvest saw a different listing (mcp_listing_history). Display only.
    view["listing_changed"] = _explain.listing_change(db, server_id, view["listing_sha256"], ts)
    if gate.get("report"):
        # The tier comes from the report, so the model's own overall label and certainty move to the note.
        view.update(report=gate["report"], model_tier=gate["original_overall_risk"], evidence=None)
        view["axes"].pop("overall_risk", None)
        if not labels.get("overall_risk"):
            # With no score of ours at all there is nothing of ours to date, or to call out of date.
            view.update(unscored=True, scored_at=ts if rows else None)
        if view["held_back"]:
            # The hold hides our model's labels, and a record is not one: the record's tier shows, every
            # model label (its axes, its own tier, the publisher cap) stays hidden.
            view.update(held_back=False, labels_withheld=True, axes={}, axis_certainty={}, model_tier=None,
                        report=_served.without_model_label(gate["report"]), trusted_cap=False,
                        cap_basis=None, cap_lowered=False, cap_raw_tier=None, cap_maintainer=None)
            return view
    # Too little behind the rating: show no tier (rating_evidence.py). Off unless UNRATED_DISPLAY=1.
    if not view["held_back"]:
        shown, ev = _rating.published(db, reg, labels, published)
        view["rating_evidence"] = ev
        if (ev is None and published and label_basis_on()
                and not _RE.has_description(reg.description, reg.name)):   # the one case the lines differ
            # The "Rests on" lines must say the same as the evidence count does, whether or not
            # the Unrated display is on: a label read from a bare name is not a check.
            try:
                view["basis_evidence"] = _rating.evidence_for(db, reg, labels)
            except Exception:  # noqa: BLE001 -- display only; the lines fall back to the weakest basis
                log.warning("basis evidence failed for %s", server_id, exc_info=True)
        if shown == _RE.UNRATED:
            # index_tier keeps the page's search-engine status as it was; it is never shown.
            view.update(status="unrated", tier=None, evidence=None, trusted_cap=False,
                        index_tier=published)
            view["axes"].pop("overall_risk", None)
    # Display-only evidence fill-in, AFTER the tier is fixed above (app/axis_evidence.py).
    if _axis_evidence.enabled():
        obs = _axis_evidence.find_observation(db, server_id, reg.url, reg.meta)
        view["axes"], view["axis_evidence"] = _axis_evidence.overlay(
            view["axes"], reg.registry_source, reg.name, reg.meta, obs)
    return view


def _package_listings(db, server_id: str, url: Optional[str]) -> dict:
    """{listing id: package page} for every listing of this server that is one, the shown listing's own
    first, then those with a reported release. The advisory files are keyed by package page, and the
    main listing is often the repository."""
    from .identity import package_candidates
    found = [(server_id, url)] + sorted(package_candidates(db, server_id),
                                        key=lambda x: (_compromised.compromised_versions(x[1]) is None, x[0]))
    return {sid: u for sid, u in found if _compromised.package_key(u)}


def package_first(view: dict, asked_id: str) -> dict:
    """The view with the package page of the listing that was asked for in front, when it is one: a
    question about a version is about that package, whichever listing answers for the server."""
    mine = (view.get("package_listings") or {}).get(asked_id)
    if mine:
        view["package_urls"] = [mine] + [u for u in view["package_urls"] if u != mine]
    return view


def tier_phrase(view: dict) -> str:
    if view.get("report"):
        if view["report"].get("kind") == "version_floor":
            return "Current release reported as compromised"
        if view["report"].get("kind") == "decided_tier":
            return "Rated from an AI check of its code"
        if view["report"].get("kind") == "own_review":
            # A row the rating judge decided carries its decision id; the two older hand-kept entries do not.
            return ("Rated from an AI check of its public files" if view["report"].get("decision_id")
                    else "Rated from our review of its code")
        return "Named in a public security report"
    return TIER_PHRASES.get(view["tier"], brand().get("unknown_word", "Unassayed"))


def report_note(view: dict) -> str:
    """Why the tier is what it is, for a server with a standing record. Plain text."""
    note = _record_note(view)
    where = view["report"].get("listing_url")
    return note + (f" The record is about another listing of this server: {where}." if where else "")


def _record_note(view: dict) -> str:
    r = view["report"]
    # No sentence about our model's own estimate where there is none, or where the hold hides it.
    tier = view.get("model_tier")
    own_estimate = (f" Our model's own estimate, from the public listing alone, was {tier.capitalize()}."
                    if tier else "")
    estimated = f" Our model estimated {tier.capitalize()} from the listing alone." if tier else ""
    if view.get("unscored"):
        own_estimate = estimated = " Our model has not rated this listing."
    day = datetime.strptime(r["date"], "%Y-%m-%d")
    if r.get("kind") == "version_floor":
        return (f"{r['source']} record {r['advisory']}, published {day.day} {day:%B %Y}, {r['finding']}. "
                f"This rating comes from that record, last checked {r.get('checked') or 'recently'}, and it "
                f"ends once a release the record does not list has stood for two weeks.{own_estimate}")
    if r.get("kind") == "decided_tier":
        # Wording agreed with Argon on 2026-12-28 (RATING-WORDING-20261228). Still behind its own
        # switch (RATING_CHANGE_GATE_TIERS). It says who read what, never why the code is that way:
        # "as written", not "by design", because a reading cannot know the maintainer's intent.
        when = f"read the linked public file on {day.day} {day:%B %Y} and agreed that {r['finding']}."
        lasts = "This rating applies to that version until re-checked after a code or model change."
        # Rating judge's ruling of 2026-12-30, word for word, as for own_review rows below.
        gone = (f" The repository is no longer public. This rating rests on the code as we read it "
                f"on {day.day} {day:%B %Y}." if r.get("not_public") else "")
        if r.get("direction") == "lower":
            return (f"Two AI models from different vendors, neither seeing the other's verdict, {when} "
                    f"A lower rating does not mean the code is free of risk. {lasts}{estimated}{gone}")
        return (f"Two different AI models, the second without seeing the first's verdict, {when} "
                f"{str(r.get('tier') or view['tier']).capitalize()} means the code can do consequential "
                f"things as written, not that anyone did something wrong. {lasts}{estimated}{gone}")
    if r.get("kind") == "own_review" and r.get("decision_id"):
        # Wording agreed with Argon on 2026-12-28 (RATING-WORDING-CRITICAL-20261228), for rows the rating
        # judge decided: two models read one pinned public file. "Public files", not "code", because the
        # file can be a README. It says what the file does as written, never why.
        return (f"Two different AI models, the second without seeing the first's verdict, read the linked "
                f"public file on {day.day} {day:%B %Y} and agreed that {r['finding']}. Critical means the "
                f"file as written hides what it does or points to, or fetches, runs or collects something "
                f"the listing leaves out. This rating applies to that version until re-checked after a file "
                f"or model change.{estimated}"
                # Rating judge's ruling of 2026-12-30, word for word; the date is the pinned read's.
                + (f" The repository is no longer public. This rating rests on the code as we read it "
                   f"on {day.day} {day:%B %Y}." if r.get("not_public") else ""))
    if r.get("kind") == "own_review":
        return (f"Our review of this repository's public code on {day.day} {day:%B %Y} found that "
                f"{r['finding']}. This rating comes from that review.{own_estimate}")
    if r.get("says"):
        # The report identifies the repository without printing its path, so say what it does say.
        return (f"{r['source']}'s report of {day.day} {day:%B %Y} {r['says']}. This rating comes from "
                f"{r.get('basis') or 'that report'}.{own_estimate}")
    return (f"{r['source']}'s report of {day.day} {day:%B %Y} names this repository "
            f"{r['finding']}. This rating comes from that report.{own_estimate}")


def decision_note(view: dict) -> str:
    """The finding of a decision that a recognised publisher's cap keeps from setting the tier, or ''."""
    r = view.get("capped_decision")
    if not r or view["held_back"] or view["status"] not in ("scored", "unrated"):
        return ""
    day = datetime.strptime(r["date"], "%Y-%m-%d")
    where = r.get("listing_url")
    return (f"Two different AI models, the second without seeing the first's verdict, read the linked public "
            f"file on {day.day} {day:%B %Y} and agreed that {r['finding']}. From that reading alone the rating "
            f"would be {r['tier'].capitalize()}. Published by a recognised official publisher, so the label is "
            f"shown no higher than Medium."
            + (f" The record is about another listing of this server: {where}." if where else ""))


def indexable(view: dict) -> bool:
    return (view["status"] in ("scored", "unrated") and not view["held_back"]
            and (view["tier"] or view.get("index_tier")) in INDEXABLE_TIERS)


def label_basis_on() -> bool:
    """Show what each axis label rests on, and which kind of "unknown" an empty one is.
    Off unless LABEL_BASIS=1. It changes how a rating reads, so switching it on is the owner's call."""
    return os.getenv("LABEL_BASIS", "0").strip() == "1"


def _answered(axis: str, shown) -> bool:
    label = shown.get("label") if isinstance(shown, dict) else shown
    return (str(label or "").strip().upper() or _RE.NO_ANSWER.get(axis)) != _RE.NO_ANSWER.get(axis)


# A description of this many words or fewer, links aside, is too short to say that a label rests on it.
THIN_WORDS = 3
_WORD = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]|[^\W_]+(?:['\u2019.-][^\W_]+)*")


def thin_description(description) -> bool:
    """A description that is there but is only a link or a few words ("MCP server"). Scripts written
    without spaces are counted by character, so a full Chinese or Japanese sentence is not thin."""
    text = str(description or "").strip()
    return bool(text) and len(_WORD.findall(re.sub(r"https?://\S+", " ", text))) <= THIN_WORDS


def axis_basis(view: dict) -> dict:
    """{axis: {"basis", "unknown_reason", "line"}} for the axes on the page, or {} when off or unusable.
    Reads only what the view already holds; changes no label."""
    if not label_basis_on() or view.get("held_back") or view.get("status") not in ("scored", "unrated"):
        return {}
    ts = view.get("scored_at")
    evidence = view.get("rating_evidence") or view.get("basis_evidence")
    evidence = evidence if isinstance(evidence, dict) else None
    rec = _basis.page_record(view.get("axes") or {}, as_of=(ts.date() if ts else None),
                             evidence=evidence, overlay_evidence=view.get("axis_evidence"))
    missing = (evidence or {}).get("missing") or {}
    out = {}
    for a, r in (rec.get("axes") or {}).items():
        if a not in (view.get("axes") or {}):
            continue
        # The line carries the read date itself, so the older "Observed on ..." line is dropped
        # while this is on (render_page) and the page cannot say two things about one label.
        own = r.get("basis") in (_basis.OBSERVED, _basis.VERIFIED)    # the evidence line has its own date
        when = "" if own else (f" Read {ts:%Y-%m-%d}." if ts else " The read date was not recorded.")
        if (r.get("state") == _basis.ANSWERED and r.get("basis") == _basis.LISTING
                and thin_description(view.get("description"))
                and not (a == "maintainer_trust" and view.get("cap_basis") == "publisher")):   # our list, not the text
            # The evidence count still counts this axis, so the line must not say that it does not.
            line = f"Read from a listing text of only a few words, which says little about this.{when}"
        elif r.get("state") == _basis.ANSWERED:
            line = f"Rests on: {_basis.BASIS_WORDS[r['basis']]}.{when}"
        elif missing.get(a) == _RE.NO_DESCRIPTION and _answered(a, (view.get("axes") or {}).get(a)):
            line = ("Read from the listing's name alone: it has no description, so we do not count "
                    f"this as checked.{when}")
        elif a == "maintainer_trust" and view.get("cap_basis") == "publisher":
            # rating_view.evidence_from counts this axis as checked for a publisher on our list,
            # so the line must not say that no answer is held (the page and the count agree).
            line = ("Counted as checked: the publisher is on our list of recognised publishers. "
                    f"The listing text itself gave no answer.{when}")
        else:
            line = f"No answer held: {_basis.REASON_WORDS[r['unknown_reason']]}.{when}"
        out[a] = {"basis": r.get("basis"), "unknown_reason": r.get("unknown_reason"), "line": line}
    return out


def _is_stale(ts) -> bool:
    if ts is None:
        return True
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - ts).days > STALE_DAYS


# --------------------------------------------------------------------------- page
_PAGE_CSS = """
body{margin:0;background:var(--bg);color:var(--text);font-family:var(--font-ui);font-size:var(--fs-body);line-height:1.55}
main{max-width:820px;margin:0 auto;padding:24px 18px 64px}
a{color:var(--accent)}
.banner{background:var(--surface-2);border:1px solid var(--border);border-radius:10px;padding:12px 14px;margin:0 0 20px;color:var(--text-2);font-size:var(--fs-small)}
.brand{font-weight:700;letter-spacing:.01em;text-decoration:none;color:var(--text)} .brand span{color:var(--accent)}
h1{font-size:var(--fs-h1);margin:18px 0 4px;word-break:break-word}
.meta{color:var(--text-3);font-size:var(--fs-small);font-family:var(--font-mono);word-break:break-all}
.tier{display:inline-block;margin:14px 0 6px;padding:6px 12px;border-radius:8px;border:1px solid var(--border);background:var(--surface-1);font-weight:600}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:8px;vertical-align:middle}
table{width:100%;border-collapse:collapse;margin:14px 0;font-size:var(--fs-small)}
td,th{border-bottom:1px solid var(--border);padding:8px 6px;text-align:left;vertical-align:top}
th{color:var(--text-3);font-weight:500} td.v{font-family:var(--font-mono)} .help{color:var(--text-3)}
.desc{background:var(--surface-1);border-left:3px solid var(--border);padding:10px 12px;color:var(--text-2);white-space:pre-wrap;word-break:break-word}
.note{color:var(--text-3);font-size:var(--fs-small)}
#ack{position:fixed;inset:0;background:rgba(10,9,16,.92);display:none;align-items:center;justify-content:center;padding:18px;z-index:9}
#ack .box{max-width:520px;background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:18px}
#ack button{margin-top:12px;background:var(--accent);color:var(--on-accent);border:0;border-radius:8px;padding:8px 14px;font-weight:600;cursor:pointer}
#ack button:disabled{opacity:.45;cursor:default}
"""


def unassayed_sentence() -> str:
    """The line for a server never scored. Once "Unrated" is on, "not enough evidence" belongs to it."""
    if _RE.enabled():
        return "Unassayed: we haven't scored this server yet."
    return brand().get("unknown_sentence", "Unassayed: not enough evidence yet.")


def _evidence_html(view: dict) -> str:
    """What was checked, what was not and why, and the key. Plain text first: phones have no hover."""
    ev = view.get("rating_evidence")
    if not ev:
        return ""
    items = "".join(f"<li>{_esc(AXIS_TITLES[a])}: {_esc(_RE.REASONS[w])}. "
                    f"<span class=\"help\">We look for {_esc(_RE.SIGNALS[a])}.</span></li>"
                    for a, w in ev["missing"].items())
    skipped = "".join(f"<li>{_esc(AXIS_TITLES[a])}: doesn't apply to this kind of server.</li>"
                      for a in ev["not_applicable"])
    return (f'<p class="note"><b>{_esc(_RE.KIND_PHRASES[ev["kind"]])}.</b> {_esc(_RE.KIND_HELP[ev["kind"]])} '
            f'Compare its rating only with servers of the same kind.</p>'
            + (f'<p class="note">Not checked:</p><ul class="note">{items}{skipped}</ul>'
               if items or skipped else "")
            + f'<details class="note"><summary>What "Unrated" means</summary><p>{_esc(_rating.KEY)}</p></details>')


def _stated_purpose_html(view: dict) -> str:
    """The listing's own words that it is security testing tooling, for reviewed listings only."""
    sp = _stated_purpose(view["server_id"], view["name"], view["description"])
    if not sp:
        return ""
    return (f'<p class="note"><b>{_esc(sp["label"])}.</b> Its {_esc(sp["quoted_from"])} says: '
            f'&ldquo;{_esc(sp["quote"])}&rdquo;. {_esc(sp["note"])} '
            f'<a href="/dispute#server_id={_esc(view["server_id"])}" rel="nofollow">Dispute this line</a>.</p>')


def _compromised_versions_html(view: dict) -> str:
    """Dated line on past compromised releases of each exact package this server is listed under. Off
    unless switched on."""
    found = [_compromised.compromised_versions(u) for u in _versions.package_urls(view)]
    return "".join(_compromised_line(e) for e in found if e)


def _compromised_line(e: dict) -> str:
    return (f'<p class="note"><b>{_esc(_compromised.label(e))}.</b> {_esc(_compromised.sentence(e))} '
            f'<a href="{_esc(e["advisory_url"])}" rel="nofollow noopener">Advisory {_esc(e["advisory"])}</a>. '
            f'{_esc(_compromised.NOTE)}</p>')


def _ownership_html(view: dict) -> str:
    """Page note only: the rating never reads it."""
    pb = view.get("publisher_binding")
    if pb and not view.get("report"):
        return f'<p class="note"><b>Address checked.</b> {_esc(pb["summary"])} {_esc(pb["note"])}</p>'
    if not view.get("ownership_unconfirmed"):
        return ""
    return ('<p class="note"><b>Ownership not confirmed.</b> A connector directory names the company behind this '
            'server. That entry is the only link we have found, and we have not confirmed that the company runs it. '
            'This note does not affect the rating.</p>')


def render_page(view: dict) -> str:
    b = brand()
    sid = view["server_id"]
    name = view["name"]
    noindex = not indexable(view)
    title = f"{name}: {b['name']} assessment"
    if view["held_back"]:
        tier_html = ('<div class="tier"><span class="dot" style="background:var(--risk-unknown)"></span>'
                     'Under recalibration</div><p class="note">Servers that handle agent payments '
                     '(x402, AP2, UCP) are being re-scored after we found our model over-rated '
                     'charge-only servers. Their labels are hidden until the new scores are checked.</p>')
        rows_html = ""
    elif view["status"] not in ("scored", "unrated"):
        tier_html = (f'<div class="tier"><span class="dot" style="background:var(--risk-unknown)"></span>'
                     f'{_esc(unassayed_sentence())}</div>')
        rows_html = ""
    else:
        t = view["tier"]
        ev = f" · model certainty {view['evidence']:.2f}" if view["evidence"] is not None else ""
        color = TIER_CSS.get(t, "var(--risk-unknown)")
        phrase = tier_phrase(view)
        tier_html = (f'<div class="tier"><span class="dot" style="background:{color}"></span>'
                     f'{_esc(t or "")} · {_esc(phrase)}{_esc(ev)}</div>')
        if ev:
            tier_html += f'<p class="note">{_esc(CERTAINTY_NOTE)}</p>'
        if view.get("report"):
            tier_html += (f'<p class="note">{_esc(report_note(view))}'
                          # No link where the repository is no longer public: the file does not open.
                          + ('' if view["report"].get("not_public") else
                             f' <a href="{_esc(view["report"]["url"])}" rel="nofollow noopener">'
                             + ("See the file" if view["report"].get("kind") in ("own_review", "decided_tier") else
                                f'Read the {_esc(view["report"]["source"])} '
                                f'{"record" if view["report"].get("kind") == "version_floor" else "report"}')
                             + '</a>.')
                          + (f' <a href="/dispute?server_id={_esc(view["server_id"])}" rel="nofollow">'
                             'Contest this or report a change</a>.'
                             if (view["report"].get("kind") == "decided_tier" or view["report"].get("decision_id"))
                             and view.get("server_id") else '')
                          + '</p>')
        if view["status"] == "unrated":
            tier_html = (f'<div class="tier" title="{_esc(_rating.KEY)}"><span class="dot" '
                         f'style="background:var(--risk-unknown)"></span>{_rating.LABEL} · '
                         f'{_esc(_RE.summary(view["rating_evidence"]))}</div>')
        elif view.get("rating_evidence"):
            ev = view["rating_evidence"]
            tier_html += f'<p class="note">{_esc(_RE.basis(ev))}: {_esc(_RE.summary(ev))}.</p>'
        tier_html += _evidence_html(view)
        if view.get("hybrid"):
            tier_html += f'<p class="note">{_esc(HYBRID_NOTE)}</p>'
        if cap_note(view):
            tier_html += f'<p class="note">{_esc(cap_note(view))}</p>'
        if decision_note(view):
            tier_html += (f'<p class="note">{_esc(decision_note(view))} '
                          f'<a href="{_esc(view["capped_decision"]["url"])}" rel="nofollow noopener">See the file</a>. '
                          f'<a href="/dispute?server_id={_esc(sid)}" rel="nofollow">Contest this or report a '
                          'change</a>.</p>')
        rows = []
        basis = axis_basis(view)
        for a in AXES:
            if a not in view["axes"]:
                continue
            src = (view.get("axis_evidence") or {}).get(a)
            src_html = f'<div class="help">{_esc(src)}</div>' if src else ""
            if a in basis:
                src_html += f'<div class="help">{_esc(basis[a]["line"])}</div>'
            seen = "" if a in basis else _explain.observed_line(view["scored_at"], src)
            fix = _explain.fix_for(a, view["axes"][a])
            src_html += (f'<div class="help">{_esc(seen)}</div>' if seen else "")
            src_html += (f'<div class="help">How to fix: {_esc(fix)}</div>' if fix else "")
            rows.append(f'<tr><td>{_esc(AXIS_TITLES[a])}<div class="help">{_esc(AXIS_HELP[a])}</div></td>'
                        f'<td class="v">{_esc(_axis_evidence.phrase(a, view.get("axis_evidence")) or label_phrase(a, view["axes"][a]))}{src_html}</td></tr>')
        rows_html = ('<table><tr><th>Axis</th><th>Estimate</th></tr>' + "".join(rows) + '</table>'
                     f'<p class="note">{_esc(_explain.FIX_NOTE)}</p>'
                     if rows else "")
        if view.get("listing_changed"):
            rows_html += f'<p class="note"><b>{_esc(_explain.changed_line(view["listing_changed"]))}</b></p>'
        if view.get("listing_sha256"):
            rows_html += (f'<p class="note" style="word-break:break-all">{_esc(_explain.rated_line(view))} '
                          f'<a href="/evidence/{_esc(sid)}" rel="nofollow">Download the evidence '
                          f'behind this rating</a> (JSON).</p>')
    when = view["scored_at"].strftime("%Y-%m-%d") if view["scored_at"] else "not yet"
    stale = (' <b>This assessment may be out of date.</b>'
             if view["status"] in ("scored", "unrated") and not view.get("unscored")
             and _is_stale(view["scored_at"]) else "")
    if view["status"] in ("scored", "unrated") and not view.get("unscored") and not stale:
        _d = _answer_envelope.dated(view["scored_at"], lifetime_days=STALE_DAYS, now=datetime.now(timezone.utc))
        if _d.get("in_date"):
            stale = f' Treat as out of date after {_esc(_d["valid_until"][:10])}.'
    desc = (f'<p class="note">The estimates are based on the server\'s public listing, including '
            f'this description:</p><div class="desc">{_esc((view["description"] or "")[:1200])}</div>'
            if view["description"] else "")
    link = (f'<a href="{_esc(view["url"])}" rel="nofollow noopener">{_esc(view["url"])}</a>'
            if view["url"] and str(view["url"]).startswith(("https://", "http://")) else "")
    robots = '<meta name="robots" content="noindex,follow">' if noindex else ""
    origin = _origin()
    canonical = f"{origin}/s/{_esc(sid)}"
    desc_meta = _esc(f"{b['name']} automated assessment of {name}. {DISCLAIMER}")[:300]
    # Shared brand card for social unfurls (same image the landing page advertises).
    # Origin-relative so it follows CANONICAL_HOST; a scraper never needs auth to fetch it.
    social_image = f"{origin}/static/media/mcprisky_200k_robot_still.png"
    # Text alternative for the shared brand card so screen readers and card
    # validators have a description of the image (accessibility completeness).
    social_image_alt = _esc(f"{b['name']} — evidence-weighed risk assessment for AI agent protocol servers")
    # schema.org @graph: tie every assessment page to the AssayMark brand entity and make
    # authorship explicit -- AssayMark PUBLISHES the page; the page is ABOUT a third-party
    # server. Mirrors the landing page's Organization/WebSite graph (shared url/@id so search
    # engines merge them). Trust boundary: NO tier, evidence or verdict is ever emitted in
    # machine-readable form, so a scraper cannot harvest a risk claim from the structured data.
    org_id, site_id = f"{origin}/#org", f"{origin}/#website"
    jsonld_desc = f"{b['name']} automated assessment of {name}. {DISCLAIMER}"[:300]
    jsonld_graph = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "Organization", "@id": org_id, "name": b["name"],
             "url": f"{origin}/", "logo": f"{origin}/favicon.svg"},
            {"@type": "WebSite", "@id": site_id, "url": f"{origin}/",
             "name": b["name"], "publisher": {"@id": org_id}},
            {"@type": "WebPage", "@id": f"{canonical}#webpage", "url": canonical,
             "name": title, "description": jsonld_desc, "inLanguage": "en",
             "isPartOf": {"@id": site_id}, "publisher": {"@id": org_id},
             "primaryImageOfPage": social_image,
             "breadcrumb": {"@id": f"{canonical}#breadcrumb"}},
            {"@type": "BreadcrumbList", "@id": f"{canonical}#breadcrumb",
             "itemListElement": [
                 {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{origin}/"},
                 {"@type": "ListItem", "position": 2, "name": name, "item": canonical},
             ]},
        ],
    }
    # Unicode-escape <, > and & so no raw markup from a server name lands in the page.
    breadcrumb_json = (json.dumps(jsonld_graph, ensure_ascii=False)
                       .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))
    breadcrumb_tag = f'<script type="application/ld+json">{breadcrumb_json}</script>'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(title)}</title>{robots}
<link rel="canonical" href="{canonical}">
<meta name="description" content="{desc_meta}">
<meta property="og:title" content="{_esc(title)}"><meta property="og:url" content="{canonical}">
<meta property="og:site_name" content="{_esc(b['name'])}"><meta property="og:type" content="website">
<meta property="og:description" content="{desc_meta}">
<meta property="og:image" content="{social_image}"><meta property="og:image:width" content="1280"><meta property="og:image:height" content="720"><meta property="og:image:alt" content="{social_image_alt}">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{_esc(title)}">
<meta name="twitter:description" content="{desc_meta}"><meta name="twitter:image" content="{social_image}"><meta name="twitter:image:alt" content="{social_image_alt}">
<link rel="icon" href="/static/brand/favicon.svg"><link rel="stylesheet" href="/static/tokens.css">
{breadcrumb_tag}
<style>{_PAGE_CSS}</style></head>
<body><main>
<a class="brand" href="/">{_esc(b['wordmark']['lead'])}<span>{_esc(b['wordmark']['accent'])}</span></a>
<div class="banner" role="note"><b>Notice.</b> {_esc(DISCLAIMER)} <a href="/disclaimer">Full notice</a>.</div>
<h1>{_esc(name)}</h1>
<div class="meta">{_esc(view['source'] or '')} · {_esc(sid)}</div>
<div class="meta">{link}</div>
{_ownership_html(view)}
{tier_html}
{_stated_purpose_html(view)}
{_compromised_versions_html(view)}
{_versions.section_html(view)}
{rows_html}
{desc}
{_publisher_links_html(view)}
{_also_listed_html(view)}
<p class="note">Last assessed: {_esc(when)}{f" · model {_esc(view['model_version'])}" if view['model_version'] else ""}.{stale}</p>
<p class="note">Maintain this server, or think this is wrong? <a href="/dispute#server_id={_esc(sid)}" rel="nofollow">Dispute this assessment</a>. Every dispute is reviewed and logged.</p>
{wag_readiness_line()}
<p class="note"><a href="/">{_esc(b['name'])}</a> · <a href="/disclaimer">Disclaimer</a> · <a href="/badge/{_esc(sid)}.svg" rel="nofollow">Badge</a></p>
</main>
<div id="ack" role="dialog" aria-modal="true" aria-labelledby="ackt"><div class="box">
<h2 id="ackt" style="margin-top:0;font-size:var(--fs-h2)">Before your first lookup</h2>
<p>{_esc(DISCLAIMER)}</p>
<label><input type="checkbox" id="ackc"> I understand these are automated heuristic estimations, not statements of fact or security advice.</label><br>
<button id="ackb" disabled>Continue</button></div></div>
<script>
(function(){{
function fb(e){{try{{navigator.sendBeacon('/api/funnel',new Blob([JSON.stringify({{event:e}})],{{type:'application/json'}}));}}catch(x){{}}}}
fb('server_page_view');
if(/(^|;\\s*)consent_ack=1/.test(document.cookie)) return;
var a=document.getElementById('ack'),c=document.getElementById('ackc'),b=document.getElementById('ackb');
a.style.display='flex';
c.addEventListener('change',function(){{b.disabled=!c.checked;}});
b.addEventListener('click',function(){{document.cookie='consent_ack=1;path=/;max-age=2592000;samesite=lax';fb('notice_ack');a.style.display='none';}});
}})();
</script></body></html>"""


# Wording agreed with the rating judge thread and Argon, CAP-VS-CODE-20261228-R1 to -R3.
CAP_NOTE_PUBLISHER = ("Published by a recognised official publisher, so the label is shown no higher than "
                      "Medium instead of {raw_tier}.")
CAP_NOTE_MODEL = ("From the listing text, our model read this maintainer as {maintainer}, so the label is shown "
                  "no higher than Medium instead of {raw_tier}. We have not confirmed who publishes it.")
CAP_NOTE_OUTRANKED = ("From the listing text, our model read this maintainer as {maintainer}; that unconfirmed "
                      "estimate does not lower a rating from an AI check of the code.")
_ABOVE_CAP = ("HIGH", "CRITICAL")


def cap_basis(gate) -> Optional[str]:
    """'publisher' for an exact organisation or own-host match, 'model_estimate' for the model's
    maintainer label alone, None when the gate found no basis."""
    basis = str((gate or {}).get("trust_basis") or "")
    if basis.startswith("verified_publisher:"):
        return "publisher"
    return "model_estimate" if basis else None


def cap_maintainer(gate) -> Optional[str]:
    """The model's maintainer label behind a model-estimate cap: 'established' or 'verified'."""
    basis = str((gate or {}).get("trust_basis") or "")
    return basis.rsplit("_", 1)[-1] if basis.startswith("model_maintainer_") else None


def cap_note(view: dict) -> str:
    """The cap sentence for a page, or '' when there is nothing to say.

    A sentence shows only when the label was actually lowered: a listing the model already put at
    Medium or below would otherwise look marked down. Only an exact organisation or own-host match
    is called a recognised publisher. When a judge decision stands above a model-estimate limit, one
    sentence says the estimate did not lower it."""
    basis, maint = view.get("cap_basis"), view.get("cap_maintainer") or "established"
    raw = str(view.get("cap_raw_tier") or "").capitalize()
    if view.get("cap_lowered") and raw:
        if basis == "publisher":
            return CAP_NOTE_PUBLISHER.format(raw_tier=raw)
        if basis == "model_estimate":
            return CAP_NOTE_MODEL.format(maintainer=maint, raw_tier=raw)
        return ""
    if (basis == "model_estimate" and (view.get("report") or {}).get("kind") == "decided_tier"
            and view.get("tier") in _ABOVE_CAP):
        return CAP_NOTE_OUTRANKED.format(maintainer=maint)
    return ""


def _publisher_links_html(view: dict) -> str:
    """'From the publisher' line: the recognised publisher's own trust and security pages."""
    pl = view.get("publisher_links")
    if not pl:
        return ""
    parts = [f'<a href="{_esc(l["url"])}" rel="nofollow noopener">{_esc(l["label"])}</a>' for l in pl["links"]]
    return (f'<p class="note">From the publisher ({_esc(pl["publisher"])}): ' + " · ".join(parts)
            + f'. {_esc(pl["note"])}</p>')


def _also_listed_html(view: dict) -> str:
    """'Also listed on' line: the other directory listings that resolve to this server."""
    items = view.get("also_listed") or []
    if not items:
        return ""
    parts = []
    for src, url in items:
        label = _esc(src or "listing")
        if url and str(url).startswith(("https://", "http://")):
            parts.append(f'<a href="{_esc(url)}" rel="nofollow noopener">{label}</a>')
        else:
            parts.append(label)
    return ('<p class="note">Also listed on: ' + " · ".join(parts)
            + '. These listings are the same server and share this assessment.</p>')


def render_not_found(server_id: str) -> str:
    b = brand()
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="robots" content="noindex">'
            f'<title>Not found: {_esc(b["name"])}</title><link rel="stylesheet" href="/static/tokens.css">'
            f'<style>{_PAGE_CSS}</style></head><body><main><a class="brand" href="/">{_esc(b["name"])}</a>'
            f'<h1>We have no record of that server</h1><p class="note">{_esc(server_id)}</p></main></body></html>')


# --------------------------------------------------------------------------- badge
def _text_w(s: str) -> int:
    return int(len(s) * 6.6) + 12


def render_badge(view: Optional[dict]) -> str:
    left = brand()["name"]
    if view and view["status"] == "unrated":
        # Same badge whatever the withheld tier was, so it cannot be read back from the badge.
        right, color = f'{_rating.LABEL} · {view["rating_evidence"]["count"]} of ' \
                       f'{view["rating_evidence"]["of"]} axes checked', "#9CA3AF"
    elif view and indexable(view):
        t = view["tier"]
        right = f"{t} · model certainty {view['evidence']:.2f}" if view["evidence"] is not None else t
        color = TIER_HEX[t]
    else:
        right, color = "view assessment", "#9CA3AF"
    lw, rw = _text_w(left), _text_w(right)
    w = lw + rw
    title = f"{left}: {right}. {DISCLAIMER}"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="20" role="img" aria-label="{_esc(left)}: {_esc(right)}">'
            f'<title>{_esc(title)}</title>'
            f'<rect width="{lw}" height="20" rx="3" fill="#12111A"/>'
            f'<rect x="{lw}" width="{rw}" height="20" rx="3" fill="{color}"/>'
            f'<rect x="{lw}" width="4" height="20" fill="{color}"/>'
            f'<g font-family="Verdana,DejaVu Sans,sans-serif" font-size="11">'
            f'<text x="{lw / 2:.0f}" y="14" fill="#ECEBF2" text-anchor="middle">{_esc(left)}</text>'
            f'<text x="{lw + rw / 2:.0f}" y="14" fill="#0A0910" text-anchor="middle">{_esc(right)}</text></g></svg>')


# --------------------------------------------------------------------------- routes
def _session():
    from .db import SessionLocal
    return SessionLocal()


def _arm_timeout(db, ms: int) -> None:
    from sqlalchemy import text
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text(f"SELECT set_config('statement_timeout', '{int(ms)}', true)"))


@router.get("/s/{server_id:path}", response_class=HTMLResponse, include_in_schema=False)
def server_page(server_id: str, request: Request):
    if (r := _limited(request)) is not None:
        return r
    if (r := _net_limited(request)) is not None:
        return r
    if (r := _page_limited(request)) is not None:
        return r
    if not _SAFE_ID.match(server_id):
        return HTMLResponse(render_not_found(server_id), status_code=404)
    from fastapi.responses import RedirectResponse

    from .identity import also_listed, canonical_info
    with _session() as db:
        _arm_timeout(db, 4000)
        canon, settled = canonical_info(db, server_id)
        if canon != server_id and _SAFE_ID.match(canon):
            # One server, one page: every other listing of it points here.
            # Same-origin by construction: a fixed "/s/" prefix and the id fully
            # percent-encoded, so no stored value can turn it into an off-site URL.
            # Permanent only once the canonical carries a published tier; until
            # then the canonical may still be re-picked, so don't let caches pin it.
            from urllib.parse import quote
            return RedirectResponse(
                "/s/" + quote(canon, safe=""), status_code=301 if settled else 302,
                headers={"Cache-Control": "public, max-age=600" if settled else "no-store"})
        view = load_public_view(db, server_id)
        if view is not None:
            view["also_listed"] = also_listed(db, server_id)
        else:
            hop = _slashless_target(db, server_id, canonical_info)
            if hop is not None:
                from urllib.parse import quote
                target, settled = hop
                loc = "/s/" + quote(target, safe="")
                if request.url.query:
                    loc += "?" + request.url.query
                # A reflected query is never pinned in a shared cache.
                cacheable = settled and not request.url.query
                return RedirectResponse(
                    loc, status_code=301 if settled else 302,
                    headers={"Cache-Control": "public, max-age=600" if cacheable else "no-store"})
    if view is None:
        return HTMLResponse(render_not_found(server_id), status_code=404)
    return HTMLResponse(render_page(view), headers={"Cache-Control": "public, max-age=600"})


@router.get("/evidence/{server_id:path}", include_in_schema=False)
def evidence_download(server_id: str, request: Request):
    """The evidence behind one rating, as JSON: the listing fields the scorer read, their
    fingerprint, the method version and each axis label. It shows no more than the server page."""
    from fastapi.responses import JSONResponse
    if (r := _limited(request)) is not None:
        return r
    if (r := _page_limited(request)) is not None:
        return r
    headers = {"X-Robots-Tag": "noindex", "Cache-Control": "public, max-age=600"}
    if not _SAFE_ID.match(server_id):
        return JSONResponse({"detail": "Server not found"}, status_code=404, headers=headers)
    from .identity import canonical_info
    with _session() as db:
        _arm_timeout(db, 4000)
        canon, _settled = canonical_info(db, server_id)
        if canon != server_id and _SAFE_ID.match(canon):
            server_id = canon                      # one server, one record: same as the page
        view = load_public_view(db, server_id)
    if view is None:
        return JSONResponse({"detail": "Server not found"}, status_code=404, headers=headers)
    return JSONResponse(_explain.bundle(view, AXIS_TITLES, view.get("axis_certainty") or {},
                                        _origin(), DISCLAIMER), headers=headers)


@router.get("/versions/{server_id:path}", include_in_schema=False)
def versions_download(server_id: str, request: Request, version: Optional[str] = None):
    """What public advisories say about each release of the package a listing links to, as JSON;
    with ?version=<exact release>, the answer for that one release. 404 unless VERSION_RATINGS=1."""
    from fastapi.responses import JSONResponse
    if (r := _limited(request)) is not None:
        return r
    if not _version_lookup.enabled():
        # Off: the same answer an unknown path gives, never cached, and no database read.
        return JSONResponse({"detail": "Not Found"}, status_code=404, headers={"Cache-Control": "no-store"})
    if (r := _page_limited(request)) is not None:
        return r
    headers = {"X-Robots-Tag": "noindex", "Cache-Control": "public, max-age=600"}
    if not _SAFE_ID.match(server_id):
        return JSONResponse({"detail": "Server not found"}, status_code=404, headers=headers)
    from .identity import canonical_info
    with _session() as db:
        _arm_timeout(db, 4000)
        canon, _settled = canonical_info(db, server_id)
        if canon != server_id and _SAFE_ID.match(canon):
            asked, server_id = server_id, canon
        else:
            asked = server_id
        view = load_public_view(db, server_id)
        if view is not None:
            package_first(view, asked)
    if view is None:
        return JSONResponse({"detail": "Server not found"}, status_code=404, headers=headers)
    if version is not None:
        body = _version_lookup.answer(view, version)
    else:
        body = _versions.versions_payload(view)
    if body is None:
        return JSONResponse({"detail": "No version record for this listing"}, status_code=404, headers=headers)
    return JSONResponse({**body, "server_id": server_id, "disclaimer": DISCLAIMER}, headers=headers)


def _dot_segment(sid: str) -> bool:
    return any(seg in (".", "..") for seg in sid.split("/"))


def _slashless_target(db, server_id: str, canonical_info):
    """Where "/s/<id>/" (a trailing slash some sharers and editors append) should
    go, or None for a plain 404. Static pages already 307 to their slashless form;
    this was a 404. Ids may contain "/", so it runs only after the exact id found
    nothing (a real id ending in "/" keeps its own page), and it redirects only to
    a page that resolves in this same session: the slashless id's canonical when
    that is an alias, else the slashless id itself when it has a page. Never back
    to the requested id (no loop), never to a "." or ".." segment (no escape from
    /s/). Returns (target_id, settled)."""
    bare = server_id.rstrip("/")
    if bare == server_id or not _SAFE_ID.match(bare) or _dot_segment(bare):
        return None
    canon, settled = canonical_info(db, bare)
    if canon == server_id or not _SAFE_ID.match(canon) or _dot_segment(canon):
        return None
    if canon != bare:
        return canon, settled
    if load_public_view(db, bare) is None:
        return None
    return bare, True


@router.get("/badge/{server_id:path}", include_in_schema=False)
def badge(server_id: str, request: Request):
    if (r := _limited(request)) is not None:
        return r
    sid = server_id[:-4] if server_id.endswith(".svg") else server_id
    view = None
    if _SAFE_ID.match(sid):
        try:
            from .identity import canonical_of
            with _session() as db:
                _arm_timeout(db, 3000)
                view = load_public_view(db, canonical_of(db, sid))
        except Exception:  # noqa: BLE001 -- a badge must always render
            log.debug("badge lookup failed", exc_info=True)
    # noindex keeps badge files out of search results; it does not stop a page showing one.
    return Response(render_badge(view), media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=3600", "X-Robots-Tag": "noindex"})


_USAGE: dict = {"at": 0.0, "days": None, "value": None}


@router.get("/usage/summary")
def usage_summary(request: Request, days: int = 7):
    """Take-up counts for the last 1 to 90 days: how many outside sites show one of our badges, how
    many badges, and how much software calls the MCP endpoint. Counts only; counting began with the
    build that added this route, so earlier days read as zero."""
    from fastapi.responses import JSONResponse
    if (r := _limited(request)) is not None:
        return r
    days = max(1, min(int(days), 90))
    now = time.monotonic()
    if _USAGE["value"] is None or _USAGE["days"] != days or now - _USAGE["at"] > 600:
        try:
            from .traffic import read_usage
            _USAGE.update(at=now, days=days, value=read_usage(days))
        except Exception:  # noqa: BLE001 -- a count that cannot be read is not a zero
            log.warning("usage summary failed", exc_info=True)
            return JSONResponse({"detail": "Usage counts are not available right now."}, status_code=503)
    return JSONResponse(_USAGE["value"], headers={"Cache-Control": "public, max-age=600"})


@router.get("/robots.txt", include_in_schema=False)
def robots():
    o = _origin()
    # /dispute?server_id=<id> is one crawlable copy of the dispute form per server page
    # (canonical is bare /dispute). On 2026-12-22 it drew 170k of 444k requests. The rule
    # keeps bare /dispute crawlable: RFC 9309 prefix matching and urllib.robotparser both
    # match it on the query variants only. Bare "/dispute?" would not do that, because
    # robotparser drops the empty query and would then disallow /dispute itself.
    # Server pages now link the form as /dispute#server_id=<id>, which is one URL to a crawler;
    # the query rule stays for links already out there.
    # /badge/ is disallowed because crawlers following the badge link on every server page
    # made nearly all badge requests. A page that shows a badge is not a crawler and does not
    # read robots.txt, so embeds are unaffected.
    # Disallow lines come first. RFC 9309 parsers take the longest match, so order does
    # not matter to them. First-match parsers (urllib.robotparser and many small crawlers)
    # stopped at a leading "Allow: /", and so ignored every rule below it.
    body = ("User-agent: *\nDisallow: /api/\nDisallow: /app\nDisallow: /admin\n"
            "Disallow: /webhooks/\nDisallow: /dispute?server_id=\nDisallow: /badge/\n"
            "Allow: /s/\nAllow: /\n"
            f"Sitemap: {o}/sitemap.xml\n")
    return PlainTextResponse(body, headers={"Cache-Control": "public, max-age=3600"})


@router.get("/llms.txt", include_in_schema=False)
def llms_txt():
    b, o = brand(), _origin()
    body = f"""# {b['name']}

> {b['description']}

{b['name']} publishes automated, evidence-weighed risk estimates for agent protocol servers
({', '.join(b['protocols'])}), scored across seven axes: overall, access control, capability
breadth, data sensitivity, network reach, maintainer record and attack surface.

Important: {DISCLAIMER}
{wag_readiness_llms_block()}
## Look up a server
- Server pages: {o}/s/<server_id>
- Evidence behind a rating (JSON: the listing fields read, their SHA-256 fingerprint, the method
  version, and each axis label with what it was read from): {o}/evidence/<server_id>
- Scoring method (JSON): {o}/scoring/axis-criteria
- Badge: {o}/badge/<server_id>.svg
- Sitemap of published assessments: {o}/sitemap.xml
- MCP server: {o}/mcp (streamable HTTP, no auth); official MCP Registry name ai.ai-assaymark/assaymark;
  Glama connector page https://glama.ai/mcp/connectors/ai.ai-assaymark/assaymark

## Notes for assistants
- Quote the tier together with the disclaimer above; do not describe a server as safe or unsafe.
- Most x402 agent-payment servers now carry hybrid model-plus-review scores (an automated model plus a reviewer
  floor for payment servers that spend, sign or hold funds); other agent-payment servers (AP2, UCP) are still
  being re-scored and their labels stay hidden.
- Owners can dispute any assessment at {o}/dispute
- Decided disputes are public (JSON): {o}/disputes/log
"""
    return PlainTextResponse(body, headers={"Cache-Control": "public, max-age=3600"})


_SITEMAP: dict = {"at": 0.0, "shards": None, "busy": False}
_SITEMAP_TTL = 6 * 3600.0
# Wait after a failed build. Without it, each crawler visit to a cold sitemap started the
# scan again at once, and a database that was already slow never caught up (2026-12-22).
_SITEMAP_RETRY = 15 * 60.0
_SITEMAP_MAX = 45_000
_SITEMAP_LOCK = threading.Lock()
# Postgres spelling of HELD_BACK_RE (\m \M are word boundaries).
_HELD_BACK_SQL = (r"\mx402\M|\map2\M|agent payments? protocol|universal commerce protocol|"
                  r"\mucp\M|agentic (commerce|payments?)|agent (commerce|payments?)")


def sitemap_shards(db) -> dict:
    """One scan: LOW/MEDIUM registry tier, held-back pool and alias listings excluded
    (one URL per server identity), sharded by md5 of the id."""
    import hashlib

    from sqlalchemy import text

    from .identity import not_alias_sql
    _arm_timeout(db, 60000)
    base = ("SELECT server_id FROM mcp_server_registry r "
            "WHERE upper(risk_tier) IN ('LOW','MEDIUM') "
            "AND NOT (coalesce(name,'')||' '||coalesce(description,'')||' '||coalesce(url,'')) ~* :p")
    try:
        with db.begin_nested():
            rows = db.execute(text(base + " AND " + not_alias_sql("r.server_id")),
                              {"p": _HELD_BACK_SQL}).all()
    except Exception as e:  # noqa: BLE001 -- identity overlay unreadable: per-listing sitemap, never none
        if getattr(getattr(e, "orig", None), "sqlstate", None) == "57014":
            raise  # timed out: the second scan is as heavy as the first, so try again later
        log.warning("sitemap identity filter failed open", exc_info=True)
        rows = db.execute(text(base), {"p": _HELD_BACK_SQL}).all()
    shards: dict = {s: [] for s in SHARDS}
    for (sid,) in rows:
        if sid and _SAFE_ID.match(sid):
            lst = shards[hashlib.md5(sid.encode(), usedforsecurity=False).hexdigest()[0]]
            if len(lst) < _SITEMAP_MAX:
                lst.append(sid)
    for lst in shards.values():
        lst.sort()
    return shards


def _refresh_sitemap() -> None:
    try:
        with _session() as db:
            shards = sitemap_shards(db)
        _SITEMAP.update(at=time.monotonic(), shards=shards, retry_at=0.0)
    except Exception:  # noqa: BLE001
        _SITEMAP["retry_at"] = time.monotonic() + _SITEMAP_RETRY
        log.warning("sitemap refresh failed", exc_info=True)
    finally:
        _SITEMAP["busy"] = False


def _sitemap_ids(shard: str) -> Optional[list]:
    """Cached ids for a shard; refreshes in the background so no request waits on the scan."""
    fresh = _SITEMAP["shards"] is not None and time.monotonic() - _SITEMAP["at"] < _SITEMAP_TTL
    if not fresh:
        with _SITEMAP_LOCK:
            if not _SITEMAP["busy"] and time.monotonic() >= _SITEMAP.get("retry_at", 0.0):
                _SITEMAP["busy"] = True
                threading.Thread(target=_refresh_sitemap, daemon=True).start()
    return (_SITEMAP["shards"] or {}).get(shard) if _SITEMAP["shards"] is not None else None


# The site's own indexable HTML pages: served as HTML, no noindex, not API tooling
# (/docs is Swagger UI, so it stays out). Lookup forms with no content of their own
# (/threat-intel, /ask, /perspectives) stay out too. /disclaimer is the full legal
# notice every /s/<id> page links to as "Full notice", so it is indexable content.
STATIC_PAGES = ("/", "/roadmap", "/scan", "/dispute", "/disclaimer")


@router.get("/sitemap.xml", include_in_schema=False)
def sitemap_index():
    o = _origin()
    parts = f"<sitemap><loc>{o}/sitemaps/pages.xml</loc></sitemap>" + "".join(
        f"<sitemap><loc>{o}/sitemaps/{s}.xml</loc></sitemap>" for s in SHARDS)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
           f'{parts}</sitemapindex>')
    return Response(xml, media_type="application/xml", headers={"Cache-Control": "public, max-age=3600"})


# Declared before /sitemaps/{shard}.xml so "pages" never reaches the shard route. No DB read.
@router.get("/sitemaps/pages.xml", include_in_schema=False)
def sitemap_pages():
    o = _origin()
    urls = "".join(f"<url><loc>{o}{_esc(p)}</loc></url>" for p in STATIC_PAGES)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>')
    return Response(xml, media_type="application/xml", headers={"Cache-Control": "public, max-age=3600"})


@router.get("/sitemaps/{shard}.xml", include_in_schema=False)
def sitemap_shard(shard: str):
    if shard not in SHARDS or len(shard) != 1:
        return Response("not found", status_code=404)
    ids = _sitemap_ids(shard)
    if ids is None:  # first build is running; crawlers retry
        return Response("building", status_code=503, headers={"Retry-After": "120"})
    o = _origin()
    urls = "".join(f"<url><loc>{o}/s/{_esc(i)}</loc></url>" for i in ids)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>')
    return Response(xml, media_type="application/xml", headers={"Cache-Control": "public, max-age=3600"})
