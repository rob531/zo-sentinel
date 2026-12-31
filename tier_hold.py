"""tier_hold.py -- a change to a server's own listing never lowers its published tier by itself.

Rule (approved 2026-12-24, docs/prereg/TIER_HOLD_20261224.md): a rating is read from a server's
public listing (name, source, link, description), and the publisher writes that listing. So when a
listing changes and the tier read from the new text is LOWER than the tier already published, the
published tier stays until something the publisher did not write supports the drop: a scan of the
package, a handshake with the running server, or a review. A HIGHER tier applies at once.

How the rule holds today, with nothing switched on: the importer inserts a listing once and never
updates it (harvest/sprint_import.py, ON CONFLICT DO NOTHING), so the registry row stays the listing
that was rated (one exception: when GitHub's id shows the name is now another repository, the row becomes
that repository's, with no rating); a changed listing is recorded in mcp_listing_history and the page says so. The
canonical listing of a merged identity is not chosen by tier (tools/canonical/identity_rules.py).
tests/test_tier_hold.py pins both.

decide() is for the day a path adopts a changed listing and rescores it: that path must call it
before a tier is published or cached. Nothing calls it yet. Off unless TIER_HOLD=1; off, decide()
returns the new tier unchanged. Pure functions, no DB, no app import.

What the rule does not cover: a listing written mildly from its first day. Only evidence from
outside the listing answers that.
"""
from __future__ import annotations

import os
from typing import NamedTuple, Optional

ENV_SWITCH = "TIER_HOLD"
RANK = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
# What may release a held tier. Each is something the publisher does not write.
BACKING = ("package_scan", "handshake", "review")


def enabled() -> bool:
    return os.environ.get(ENV_SWITCH, "").strip().lower() in ("1", "true", "yes", "on")


class Decision(NamedTuple):
    tier: Optional[str]          # the tier to publish
    held: bool                   # True when `tier` is the earlier tier, kept
    read_tier: Optional[str]     # what the new listing reads as (shown beside a held tier)


def decide(published_tier: Optional[str], published_sha: Optional[str],
           new_tier: Optional[str], new_sha: Optional[str],
           backed_by: Optional[str] = None, on: Optional[bool] = None) -> Decision:
    """The tier to publish after a listing was read again.

    published_tier / published_sha: the tier now published and the fingerprint of the listing it
    was read from (app/rating_explain.listing_fingerprint). new_tier / new_sha: the same for the
    listing as it is now. backed_by: one of BACKING when independent evidence supports the new tier.

    Held only when ALL hold: switched on; both tiers are real tiers; the new one is lower; the listing
    text differs (the same text read by a new model is a model change, not the publisher's words);
    and nothing in BACKING supports it. An unknown earlier fingerprint counts as "differs": if we
    cannot show the text is the same, the drop waits.
    """
    on = enabled() if on is None else on
    a, b = (published_tier or "").upper(), (new_tier or "").upper()
    if not on or a not in RANK or b not in RANK or RANK[b] >= RANK[a]:
        return Decision(new_tier, False, new_tier)
    if published_sha and new_sha and published_sha == new_sha:
        return Decision(new_tier, False, new_tier)
    if backed_by in BACKING:
        return Decision(new_tier, False, new_tier)
    return Decision(a, True, new_tier)


def held_line(d: Decision) -> str:
    """Plain text for a page; the caller escapes it."""
    return (f"This server's listing changed, and the new text reads as {d.read_tier}. A change to a "
            f"server's own listing does not lower its rating by itself, so {d.tier} stays until a "
            f"scan, a handshake or a review supports the change.")
