"""What a rating rests on, in words a visitor can use. Display only: nothing here reads or sets a tier.

Three things the server page and the evidence download share:

  * observed_line(...)       when and from what each axis estimate was read;
  * fix_for(axis, label)     what a maintainer could change for that label;
  * listing_fingerprint(...) a SHA-256 over the four listing fields the scorer reads, so a reader can
                             tell whether the listing in front of them is the one we show.

The scorer reads only a listing's name, source, link and description (scoring_axis_criteria_api.BASIS),
so those four fields are the whole input. The fingerprint is computed when the page is built. It is
stored at scoring time only for servers scored since migration 0024 (the rescore import writes the
fingerprint of the text it exported, mcp_llm_axis_scores.listing_sha256). Where it is stored the page
shows it as the one rated; where it is not, the page says "today" and never claims the fingerprint is
the one that was scored.
"""
from __future__ import annotations

import hashlib
import json
from datetime import timezone
from typing import Mapping, Optional

FINGERPRINT_FIELDS = ("name", "source", "url", "description")

NOTHING_NEEDED = "nothing needed for this label."

# Suggestions for the maintainer, by axis and label. General practice only; the page says so.
_FIXES = {
    "overall_risk": {
        "LOW": NOTHING_NEEDED,
        "*": ("the overall label is the scorer's summary. Work through the lines below, update the "
              "listing, then ask for a re-check through the dispute link."),
    },
    "auth_strength": {
        "STRONG": NOTHING_NEEDED,
        "MODERATE": ("say whether tokens are scoped and short-lived. Prefer OAuth with PKCE to "
                     "long-lived static keys."),
        "*": ("state in the listing how callers sign in, for example OAuth 2.1 with PKCE or scoped "
              "keys. If the server needs no sign-in, say what limits it."),
    },
    "capability_breadth": {
        "NARROW": NOTHING_NEEDED,
        "UNKNOWN": "list the server's tools in the listing and say what each one does.",
        "*": ("list each tool and what it can change. Offer a read-only mode, or let users switch "
              "off the tools they don't need."),
    },
    "data_sensitivity": {
        "PUBLIC": NOTHING_NEEDED,
        "UNKNOWN": "describe in the listing what data the tools read or change.",
        "INTERNAL": "say which data the tools can reach and how access is scoped.",
        "*": ("say which data the tools read or change, and how access can be kept to the least "
              "needed, for example scopes, allow-lists or redaction."),
    },
    "network_egress": {
        "NONE": NOTHING_NEEDED,
        "INTERNAL": NOTHING_NEEDED,
        "UNKNOWN": "say in the listing where the server sends network traffic.",
        "*": "name the hosts the server contacts. Where it can fetch any address, offer an allow-list.",
    },
    "maintainer_trust": {
        "ESTABLISHED": NOTHING_NEEDED,
        "VERIFIED": NOTHING_NEEDED,
        "SUSPICIOUS": ("if this listing is yours, link the source repository and the organisation "
                       "behind it, and dispute this line with that evidence."),
        "*": ("link a source repository and a named maintainer or organisation. Publishing under a "
              "verified namespace in the official MCP Registry shows who controls the name."),
    },
    "exploit_surface": {
        "MINIMAL": NOTHING_NEEDED,
        "LIMITED": "document how tool inputs are validated.",
        "UNKNOWN": "describe what input the tools accept and how it is validated.",
        "*": ("reduce what outside input can reach: validate tool arguments, keep them out of "
              "shells, interpreters and file paths, and document the limits."),
    },
}

FIX_NOTE = ("The \"How to fix\" lines are general suggestions for the server's maintainer, drawn from "
            "the label alone. They are not security advice.")


def fix_for(axis: str, label: Optional[str]) -> Optional[str]:
    """The suggestion for one axis label, or None for an axis we do not know."""
    by_label = _FIXES.get(axis)
    if by_label is None:
        return None
    return by_label.get((label or "UNKNOWN").upper(), by_label["*"])


def observed_line(scored_at, own_evidence: Optional[str] = None) -> str:
    """When and from what an axis estimate was read. An axis filled from our own check already
    carries its own "Observed on" sentence (app/axis_evidence.py), so it gets no second date."""
    if own_evidence and own_evidence.startswith(("Observed", "Publisher proved control of")):
        # Filled by our own check (dated or not) or by a registry proof: saying "read from the
        # public listing" beside it would contradict the evidence line (found 2026-12-23).
        return ""
    if scored_at is None:
        return "Read from the public listing. The date was not recorded."
    return f"Observed on {scored_at.strftime('%Y-%m-%d')}: read from the public listing."


def listing_fingerprint(name, source, url, description) -> str:
    """SHA-256 over the four fields the scorer reads, as compact JSON with sorted keys (UTF-8).
    To reproduce: json.dumps({"description":..,"name":..,"source":..,"url":..}, sort_keys=True,
    separators=(",", ":"), ensure_ascii=False), with a missing field as ""."""
    doc = dict(zip(FINGERPRINT_FIELDS, ((v or "") for v in (name, source, url, description))))
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def listing_change(db, server_id: str, current_sha: str, scored_at) -> Optional[dict]:
    """The newest listing state a harvest saw that differs from the registry row and was seen after
    the server was scored, or None. None on any error: the table may not exist yet."""
    from sqlalchemy import select

    from .models import McpListingHistory as H
    try:
        with db.begin_nested():
            row = db.execute(select(H.listing_sha256, H.changed_fields, H.observed_at)
                             .where(H.server_id == server_id)
                             .order_by(H.observed_at.desc(), H.id.desc()).limit(1)).first()
    except Exception:  # noqa: BLE001
        return None
    if row is None or row[0] == current_sha or row[2] is None:
        return None
    seen = row[2] if row[2].tzinfo else row[2].replace(tzinfo=timezone.utc)
    if scored_at is not None:
        scored = scored_at if scored_at.tzinfo else scored_at.replace(tzinfo=timezone.utc)
        if seen <= scored:
            return None
    fields = [f for f in (row[1] or "").split(",") if f in ("name", "url", "description")]
    return {"seen_on": seen.strftime("%Y-%m-%d"), "fields": fields, "listing_sha256": row[0]}


_FIELD_WORDS = {"name": "name", "url": "link", "description": "description"}


def changed_line(change: Mapping) -> str:
    """Plain text; the caller escapes it."""
    what = " and ".join(_FIELD_WORDS[f] for f in change["fields"]) or "listing"
    return (f"The listing has changed since this was rated: on {change['seen_on']} we saw a different "
            f"{what}. This rating was read from the earlier listing and may be out of date.")


def rated_line(view: Mapping) -> str:
    """One sentence naming what was rated. Plain text; the caller escapes it."""
    when = view["scored_at"].strftime("%Y-%m-%d") if view.get("scored_at") else "an unrecorded date"
    rated = view.get("listing_sha256_scored")
    if rated:
        same = rated == view["listing_sha256"]
        return (f"What was rated: this server's public listing (name, source, link and description) as "
                f"read on {when}. Listing fingerprint when rated: sha256 {rated}. Listing fingerprint "
                f"today: sha256 {view['listing_sha256']}"
                + (", the same listing." if same else ". They differ: the listing has changed since "
                   "this rating, so the rating may not reflect it."))
    return (f"What was rated: this server's public listing (name, source, link and description) as "
            f"read on {when}. Listing fingerprint today: sha256 {view['listing_sha256']}. We do not "
            f"yet store the fingerprint at scoring time, so if the listing has changed since {when} "
            f"this rating may not reflect it.")


def bundle(view: Mapping, titles: Mapping, certainty: Mapping, origin: str, disclaimer: str) -> dict:
    """The evidence download for one server: everything the rating was read from, and the method
    version, so a reader can check the page against it. Shows no more than the page does."""
    shown = view["status"] in ("scored", "unrated") and not view["held_back"]
    own = view.get("axis_evidence") or {}
    axes = []
    if shown:
        for a in titles:
            if a not in view["axes"]:
                continue
            axes.append({
                "axis": a, "title": titles[a], "label": view["axes"][a],
                "model_certainty": None if a in own else certainty.get(a),
                "observed": own.get(a) or observed_line(view["scored_at"]),
                "how_to_fix": fix_for(a, view["axes"][a]),
            })
    status = "under_recalibration" if view["held_back"] else view["status"]
    return {
        "server_id": view["server_id"],
        "page": f"{origin}/s/{view['server_id']}",
        "status": status,
        "tier": view["tier"] if shown else None,
        "listing": {"name": view["name"], "source": view["source"], "url": view["url"],
                    "description": view["description"]},
        "listing_sha256": view["listing_sha256"],
        "listing_sha256_computed": "when this download was built, not when the server was scored",
        "listing_sha256_when_rated": view.get("listing_sha256_scored") if shown else None,
        "listing_changed_since_rated": view.get("listing_changed") if shown else None,
        "method": {"model_version": view["model_version"] if shown else None,
                   "criteria": f"{origin}/scoring/axis-criteria",
                   "inputs": list(FINGERPRINT_FIELDS)},
        "scored_at": view["scored_at"].isoformat() if (shown and view["scored_at"]) else None,
        "axes": axes,
        "notes": [FIX_NOTE, "model_certainty is how sure the model is of its own label, from 0 to 1. "
                            "It does not measure how much evidence was available."],
        "dispute": f"{origin}/dispute?server_id={view['server_id']}",
        "notice": disclaimer,
    }
