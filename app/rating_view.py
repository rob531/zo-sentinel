"""Apply rating_evidence to one served rating: the single place the app decides "unrated".

published(db, reg, labels, tier) returns (tier or "UNRATED", evidence). With UNRATED_DISPLAY off it
returns the tier unchanged and None, and runs no query.
"""
from __future__ import annotations

import logging
from typing import Optional

import code_signin
import rating_advisories as RA
import rating_evidence as R
from trust_gating_override import _decided_key, is_masquerade, judge_decision, reported, trust_gate

from . import axis_evidence as AE

log = logging.getLogger(__name__)
# An advisory about another package kept in the same repository is shown on the page, and is
# not this listing's own record: it neither keeps a rating showing nor counts as its fault.
SIBLING = "repo_other_package"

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

    from .identity import identity_ids
    from .models import VulnAdvisory, VulnLink
    ids = identity_ids(db, server_id)   # links are per listing; the fault is the server's
    try:
        with db.begin_nested():
            return db.execute(select(VulnLink.id).join(
                VulnAdvisory, VulnAdvisory.id == VulnLink.advisory_id).where(
                VulnLink.server_id.in_(ids), VulnLink.match_confidence >= 1.0,
                VulnLink.match_basis != SIBLING,
                VulnAdvisory.severity == "CRITICAL").limit(1)).first() is not None
    except Exception:  # noqa: BLE001
        log.warning("fault lookup failed for %s", server_id, exc_info=True)
        return False


def threat_host(url) -> Optional[str]:
    """The listing's host as threat_intel_refs keys it (otx_threat_refs.hosting_domains)."""
    import re
    h = re.sub(r"^https?://(www\.)?", "", (url or "").lower()).split("/")[0].split(":")[0]
    return h if re.match(r"^[a-z0-9.-]+\.[a-z]{2,}$", h) else None


def known_record(db, server_id: str, url=None, name=None, description=None) -> bool:
    """Something on file for this server that keeps its rating showing (switch rule S1), looked for on
    EVERY listing of the server, because they all show one rating: a linked advisory of any severity,
    a threat reference to a listing's host, or a listing that never_withheld() names.
    Reads False on any error."""
    from sqlalchemy import select

    from .identity import identity_ids
    from .models import McpServerRegistry as Reg, ThreatIntelRef, VulnLink
    ids = identity_ids(db, server_id)
    if R.held_at_rating([server_id, *ids]) or RA.keeps_rating([server_id, *ids]):
        return True
    try:
        with db.begin_nested():
            if db.execute(select(VulnLink.id).where(VulnLink.server_id.in_(ids),
                                                    VulnLink.match_basis != SIBLING).limit(1)).first() is not None:
                return True
            listings = [(url, name, description)] + [tuple(r) for r in db.execute(
                select(Reg.url, Reg.name, Reg.description).where(Reg.server_id.in_(ids))).all()]
            if any(never_withheld(u, n, d) for u, n, d in listings):
                return True
            hosts = sorted({h for h in (threat_host(u) for u, _, _ in listings) if h})
            return bool(hosts) and db.execute(select(ThreatIntelRef.id).where(
                ThreatIntelRef.indicator_type == "domain",
                ThreatIntelRef.indicator_value.in_(hosts)).limit(1)).first() is not None
    except Exception:  # noqa: BLE001
        log.warning("record lookup failed for %s", server_id, exc_info=True)
        return False


def never_withheld(url, name, description=None) -> bool:
    """Decided without the database: a report, version floor or judge decision sets this listing's
    tier, its address imitates a known brand, or the listing says of itself that it is built to be
    vulnerable or to attack. Its rating is never withheld (switch rule S1)."""
    return (reported(url) is not None or judge_decision(url) is not None or is_masquerade(url, name)
            or R.self_declared_risk(name, description) or package_advisory(url))


def package_advisory(url) -> bool:
    """The listing links to a package page whose version record (app/version_ratings.json, the file
    the page's Versions section reads) names an advisory or compromise report on any release. That
    is "an advisory about the listing's own package": it keeps the rating, fixed or not. Read
    straight from the shipped file, so it holds whether or not the Versions section is switched on."""
    from . import version_ratings_store as VS
    try:
        key = VS.package_key(url)
        record = VS.load()["packages"].get(key) if key else None
        return bool(record) and any(v.get("advisories") for v in record.get("versions") or [])
    except Exception:  # noqa: BLE001
        log.warning("version record lookup failed for %s", url, exc_info=True)
        return False


def evidence_from(source, name, url, description, meta, labels, obs, exposure) -> dict:
    """rating_evidence.assess from values already read. The page and the registry sync
    (tools/rescore/apply_risk_tier_backfill.py) both call this, so they cannot disagree.
    obs = (outcome, pkce_s256, observed_at) or None; exposure = mcp_unauth_access.unauth_access."""
    signin = AE.auth_from_observation(*obs) if obs else None
    current = bool(signin) or bool(obs and obs[0] == "unclear")
    outcome = obs[0] if current else None
    own = ["auth_strength"] if signin else []
    basis = trust_gate(url, name, {}, source)     # no labels: only the curated publisher list can match
    if AE.maintainer_from_registry(source, name) or basis.get("trusted"):
        own.append("maintainer_trust")
    kind = R.kind_of(AE.listing_urls(url, meta), outcome, exposure)
    in_code = ["auth_strength"] if code_signin.observed(_decided_key(url)) else []
    return R.assess(labels, description, name, kind, own + [a for a in in_code if a not in own],
                    ["auth_strength"] if outcome == "unclear" else [], in_code)


def evidence_for(db, reg, labels) -> dict:
    """evidence_from for one registry row, from what the database already holds."""
    return evidence_from(reg.registry_source, reg.name, reg.url, reg.description, reg.meta, labels,
                         AE.find_observation(db, reg.server_id, reg.url, reg.meta),
                         _exposure(db, reg.server_id))


def stored_unrated(reg) -> bool:
    """The registry sync marked this row unrated. For lists: no query per row."""
    return R.enabled() and (reg.risk_tier or "").strip().upper() == R.UNRATED


def _served_labels(db, server_id: str) -> dict:
    """{axis: label} of the model version the page serves for this listing."""
    from sqlalchemy import select

    from verdict_breakdown_api import _latest_model_version

    from .models import McpLlmAxisScore as Score
    mv = _latest_model_version(db, server_id)
    if mv is None:
        return {}
    return {a: lab for a, lab in db.execute(select(Score.axis_name, Score.label).where(
        Score.server_id == server_id, Score.model_version == mv)).all() if lab}


# One statement for a whole batch: first each asked listing with its server's main listing, then every
# other listing of those servers. A main listing counts only while its registry row exists (app/identity.py).
_LISTINGS_SQL = """
SELECT a.server_id AS asked, m.server_id AS main, m.server_id AS listing, m.url, m.name, m.registry_source
  FROM server_identity a JOIN mcp_server_registry m ON m.server_id = a.canonical_server_id
 WHERE a.server_id IN :ids
UNION ALL
SELECT NULL, s.canonical_server_id, r.server_id, r.url, r.name, r.registry_source
  FROM server_identity s JOIN mcp_server_registry r ON r.server_id = s.server_id
 WHERE s.canonical_server_id IN :ids AND s.server_id <> s.canonical_server_id
UNION ALL
SELECT NULL, s.canonical_server_id, r.server_id, r.url, r.name, r.registry_source
  FROM server_identity s JOIN mcp_server_registry r ON r.server_id = s.server_id
 WHERE s.canonical_server_id IN (SELECT a.canonical_server_id FROM server_identity a WHERE a.server_id IN :ids)
   AND s.server_id <> s.canonical_server_id"""


def other_records(db, ids) -> dict:
    """{server_id: [(url, name, labels, source)]}: the OTHER listings of each server that a public report, a
    version floor or a decided rating names, for served_tier.gate. A server without one is left out.
    Fails open to {} (each listing then answers from its own records), like app/identity.py."""
    from sqlalchemy import bindparam, text

    from .identity import enabled as identity_on
    ids = sorted({i for i in ids if i})
    if not ids or not identity_on():
        return {}
    out, labels = {}, {}
    try:
        with db.begin_nested():
            sql = text(_LISTINGS_SQL).bindparams(bindparam("ids", expanding=True))
            main, named = {}, {}
            for i in range(0, len(ids), 1000):
                for asked, canon, sid, url, name, source in db.execute(sql, {"ids": ids[i:i + 1000]}).all():
                    if asked:
                        main[asked] = canon
                    if reported(url) or judge_decision(url):
                        named.setdefault(canon, {})[sid] = (url, name, source)
            for sid in ids:
                canon = main.get(sid, sid)
                found = named.get(canon, {})
                for other in sorted(found, key=lambda o: (o != canon, o)):
                    if other != sid:
                        if other not in labels:
                            labels[other] = _served_labels(db, other)
                        out.setdefault(sid, []).append((*found[other][:2], labels[other], found[other][2]))
    except Exception:  # noqa: BLE001 -- an overlay, never a reason to fail a read
        log.warning("records on other listings could not be read", exc_info=True)
        return {}
    return out


def gate_for(db, reg, labels) -> dict:
    """served_tier.gate for one registry row, with the records on the server's other listings."""
    import served_tier as S
    return S.gate(reg.url, reg.name, labels, other_records(db, [reg.server_id]).get(reg.server_id, ()),
                  reg.registry_source)


def record_gates(db, ids) -> dict:
    """{server_id: gate result} for the listings among `ids` whose tier a standing record sets. For the
    held-back (agent-payments) pool: the hold hides the model's labels, and a public report, version
    floor or decided rating is not one, so its tier shows and nothing else does. Read live, never from
    mcp_server_registry.risk_tier, which holds a hidden label until the next registry sync.
    Fails to {} (the hold then withholds everything, as before)."""
    from sqlalchemy import select

    import served_tier as S

    from .models import McpServerRegistry as Reg
    ids, out = sorted({i for i in ids if i}), {}
    try:
        with db.begin_nested():
            others = other_records(db, ids)
            for i in range(0, len(ids), 1000):
                for sid, url, name, source in db.execute(select(Reg.server_id, Reg.url, Reg.name, Reg.registry_source)
                                                 .where(Reg.server_id.in_(ids[i:i + 1000]))).all():
                    if sid in others or reported(url) or judge_decision(url):
                        g = S.gate(url, name, _served_labels(db, sid), others.get(sid, ()), source)
                        if g.get("report"):
                            out[sid] = {**g, "report": S.without_model_label(g["report"]),
                                        "original_overall_risk": None}
    except Exception:  # noqa: BLE001
        log.warning("record lookup for held-back listings failed", exc_info=True)
        return {}
    return out


def record_tier(db, server_id: str) -> Optional[str]:
    """The tier a standing record sets for one listing, or None."""
    return (record_gates(db, [server_id]).get(server_id) or {}).get("published_overall_risk")


def _held_back_ids(db, ids) -> set:
    """Server ids in the agent-payments pool (served_tier.held_back on the registry row). Always on:
    the public page and the MCP tool hide these labels whatever UNRATED_DISPLAY says."""
    import served_tier as S
    from sqlalchemy import select

    from .models import McpServerRegistry as Reg
    out = set()
    for i in range(0, len(ids), 1000):
        for sid, name, desc, url in db.execute(select(Reg.server_id, Reg.name, Reg.description, Reg.url)
                                               .where(Reg.server_id.in_(ids[i:i + 1000]))).all():
            if S.held_back(name, desc, url):
                out.add(sid)
    return out


def _released_ids(db, ids) -> set:
    """Held-back servers the public page shows: served_tier.is_hidden is False for the version
    the page serves (verdict_breakdown_api._latest_model_version, which honours the
    SERVING_FULL_MODEL_ALLOWLIST kill switch)."""
    import served_tier as S
    from verdict_breakdown_api import _latest_model_version

    return {sid for sid in ids if _latest_model_version(db, sid) in S.HYBRID_MODEL_VERSIONS}


def tier_hidden(db, server_id) -> bool:
    """True when the public page hides this server's tier: it is in the held-back (agent-payments)
    pool and the version the page serves is not hybrid-released. The same rule shown_scores applies
    to raw score rows, for routes that serve a TIER rather than rows. mcp_server_registry.risk_tier
    must not be served for these servers: served_tier.registry_target leaves it UNTOUCHED for the
    pool on purpose (a cache sync must neither release nor change hidden labels), so it holds a
    stale pre-recalibration tier."""
    held = _held_back_ids(db, [server_id])
    return bool(held) and not _released_ids(db, sorted(held))


def pool_safe_canonical(db, server_id: str) -> str:
    """The id a per-server route answers for: the listing's canonical (app.identity.canonical_of),
    EXCEPT when the requested listing's tier is hidden by the held-back (agent-payments) pool
    (tier_hidden: in the pool and not hybrid-released) while its canonical is not in the pool.
    The pool is keyed by listing text (served_tier.held_back on name/description/url), so one
    server's npm listing can be held back while its github canonical is not. Answering such an
    alias with the canonical's assessment served a tier and axes for a listing the pool hides: on
    prod 2026-12-26 (main 6f0b5498), 61 hidden pool alias listings with a non-pool canonical
    (e.g. monospay-mcp) went from tier_withheld on /verdict_summary to the canonical's tier once the
    alias redirect landed (#19491, #19493). Such a listing answers as itself again, so the pool
    rule (tier_hidden / shown_scores) withholds it as before. A hybrid-released pool alias keeps the
    canonical answer (#19491). If the pool read fails, the listing answers as itself (the
    pre-#19491 behaviour), never with a tier the pool might hide."""
    from .identity import canonical_of

    canon = canonical_of(db, server_id)
    if canon == server_id:
        return canon
    try:
        with db.begin_nested():
            held = _held_back_ids(db, [server_id, canon])
            if server_id in held and canon not in held and not _released_ids(db, [server_id]):
                return server_id
    except Exception:  # noqa: BLE001
        log.info("pool_safe_canonical held-back read failed; answering as the listing", exc_info=True)
        return server_id
    return canon


def reading_listing(db, server_id: str, *sources, read_date: Optional[str] = None) -> str:
    """The listing whose recorded readings answer for `server_id`, the same one for every listing of
    a server. Readings are stored per listing, so they may sit on any of them.

    `sources` are the per-listing models the route reads, most important first; a tuple means "rows
    in any of these". For each source in turn: the canonical if it has rows there, else the first
    other listing (sorted) that does. With `read_date`, a listing read on that date comes before
    one read only on other dates. No rows anywhere: the canonical.

    A listing pool_safe_canonical keeps apart from its canonical answers as itself, and so does a
    server with one listing (no reading is queried for it)."""
    from sqlalchemy import select

    from .identity import identity_ids

    ids = identity_ids(db, server_id)
    if len(ids) == 1 or pool_safe_canonical(db, server_id) != ids[0]:
        return server_id
    ids = ids[:1] + sorted(ids[1:])
    for day in ((read_date, None) if read_date is not None else (None,)):
        for source in sources:
            have = set()
            for model in (source if isinstance(source, tuple) else (source,)):
                q = select(model.server_id).where(model.server_id.in_(ids)).distinct()
                if day is not None:
                    if not hasattr(model, "read_date"):
                        continue
                    q = q.where(model.read_date == day)
                have.update(db.execute(q).scalars())
            for sid in ids:
                if sid in have:
                    return sid
    return ids[0]


def shown_scores(db, rows) -> list:
    """Axis-score rows as a route that returns raw scores may show them.

    1. A held-back (agent-payments) server shows labels only where its public page does: when the
       version the page serves is hybrid-released (allowlist-aware). Even then only rows of a
       hybrid model version show. A row that carries no model_version never shows for this pool.
    2. With UNRATED_DISPLAY on, a server whose rating is withheld loses its overall label; the six
       checked axes stay. No query for this step while the switch is off."""
    import served_tier as S

    rows = list(rows)
    ids = sorted({r.server_id for r in rows})
    if ids:
        held_back = _held_back_ids(db, ids)
        if held_back:
            released = _released_ids(db, sorted(held_back))

            def _shown(r) -> bool:
                if r.server_id not in held_back:
                    return True
                return (r.server_id in released
                        and getattr(r, "model_version", None) in S.HYBRID_MODEL_VERSIONS)
            rows = [r for r in rows if _shown(r)]
    ids = sorted({r.server_id for r in rows if r.axis_name == "overall_risk"}) if R.enabled() else []
    if not ids:
        return rows
    from sqlalchemy import select

    from .models import McpServerRegistry as Reg
    held = set()
    for i in range(0, len(ids), 1000):
        held |= set(db.execute(select(Reg.server_id).where(
            Reg.server_id.in_(ids[i:i + 1000]), Reg.risk_tier == R.UNRATED)).scalars())
    return [r for r in rows if r.axis_name != "overall_risk" or r.server_id not in held]


# The columns a score route may read from a row, so a row can be answered from a copy.
_ROW_FIELDS = ("server_id", "axis_name", "label", "label_index", "p_top", "p_critical", "p_danger",
               "probs", "escalated", "scored_at", "model_version", "decision_rule_version")


def published_overall(db, reg) -> dict:
    """The overall tier the public page shows for this registry row, from the same model version, the
    same trust gate call (gate_for: records on the server's other listings count) and the same Unrated
    rule as app.public_pages.load_public_view.

    tier: LOW/MEDIUM/HIGH/CRITICAL, or None when the page shows none. unrated: the page shows Unrated.
    gate: the trust gate's record. rule: what the tier rests on, one of public_report, version_floor,
    own_review, decided_tier, publisher_cap, unrated, no_published_tier, page_tier. It does not look at
    the held-back pool: callers do (tier_hidden / shown_scores). The hold hides the model's labels, so a
    caller still shows `tier` for a held-back listing when gate["report"] is set, and nothing else."""
    import served_tier as S

    labels = _served_labels(db, reg.server_id)
    gate = gate_for(db, reg, labels)
    tier = S.published_tier(reg.url, reg.name, labels, gate)
    unrated = published(db, reg, labels, tier)[0] == R.UNRATED
    if unrated:
        rule = "unrated"
    elif tier is None:
        rule = "no_published_tier"
    elif gate["report"]:
        rule = gate["report"].get("kind") or "public_report"
    else:
        rule = "publisher_cap" if gate["capped"] else "page_tier"
    return {"tier": None if unrated else tier, "unrated": unrated, "gate": gate, "rule": rule}


def published_row(raw, overall: dict):
    """A copy of one overall_risk row that carries the published tier (published_overall's answer).

    The model's certainty figures stay only beside the label the page read them with, and, as on the
    page, never beside a tier a record sets. label_index stays only while the label is the model's."""
    from types import SimpleNamespace
    row = SimpleNamespace(**{f: getattr(raw, f, None) for f in _ROW_FIELDS})
    model, row.label = (raw.label or "").upper(), overall["tier"]
    if model != (row.label or ""):
        row.label_index = None
    if overall["gate"]["report"] or model != (overall["gate"]["original_overall_risk"] or ""):
        row.label_index = row.p_top = row.p_critical = row.p_danger = row.probs = row.escalated = None
    return row


def record_row(server_id: str, overall: dict):
    """The overall_risk row of a listing that has no label of ours to show (never scored, or held back)
    while a standing record sets its tier: the tier, and no figure, date or version of our model."""
    from types import SimpleNamespace
    return SimpleNamespace(**{**dict.fromkeys(_ROW_FIELDS), "server_id": server_id,
                              "axis_name": "overall_risk", "label": overall["tier"]})


def published_scores(db, server_id: str, rows) -> tuple:
    """(rows, model_overall_risk) for a route that answers ONE server's axis rows, one row per axis.

    The overall_risk row carries the PUBLISHED tier (published_overall), so a score route and the page
    never state two tiers. The model's own label is returned beside the rows, for a separately named
    field. Everything shown_scores withholds stays withheld, and then the model's label is None too;
    so it is when the page itself shows Unrated. A standing record is not a model label: where it sets
    the tier, the overall row shows for a server the registry still marks UNRATED, and as a bare
    record_row for a held-back one and for one with no overall label of its own.
    Input rows are never changed (published_row copies)."""
    from .models import McpServerRegistry as Reg
    rows = list(rows)
    shown = shown_scores(db, rows)
    raw = next((r for r in rows if r.axis_name == "overall_risk"), None)
    visible = raw is not None and any(r is raw for r in shown)
    reg = db.get(Reg, server_id)
    if reg is None:                       # not listed: there is no page and so no published tier
        return shown, raw.label if visible else None
    o = published_overall(db, reg)
    record, others = o["gate"]["report"], [r for r in shown if r is not raw]
    if record and (raw is None or (not visible and _held_back_ids(db, [server_id]))):
        return sorted([*others, record_row(server_id, o)], key=lambda r: r.axis_name), None
    if raw is None or o["unrated"] or not (visible or record):
        return others, None
    answer, kept = published_row(raw, o), {id(r) for r in shown}
    return [answer if r is raw else r for r in rows if r is raw or id(r) in kept], raw.label


def published(db, reg, labels, tier: Optional[str]) -> tuple:
    if not R.enabled() or reg is None or not tier:
        return tier, None
    ev = evidence_for(db, reg, labels)
    ev["unrated"] = (ev["too_thin"] and str(tier).upper() in R.WITHHOLDABLE
                     and not R.is_warning((labels or {}).get("overall_risk"))
                     and not never_withheld(reg.url, reg.name, reg.description)
                     and not confirmed_fault(db, reg.server_id)
                     and not known_record(db, reg.server_id, reg.url, reg.name, reg.description))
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
