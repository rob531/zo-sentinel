"""Links to an official publisher's own trust, security and vulnerability-reporting pages.

Why: a page already links the listing (usually the repository). A reader checking a server from a
large vendor also wants that vendor's own statements: its trust center, its security page, where to
report a flaw.

Rules:

* One record per PUBLISHER, not per server (app/publisher_links.json). A few dozen rows of a few
  addresses each, in a file, so the database holds nothing new.
* Shown only when the trust gate recognised the listing as that publisher by its exact GitHub
  organisation or its own host (trust_basis "verified_publisher:*"). A look-alike, a listing on a
  shared host, or a listing a security report names gets no vendor links: they would lend it the
  vendor's standing.
* The pages are the publisher's statements. They are not checked by us and never feed a tier, axis,
  badge, index decision or training set. NOTE says so wherever the links appear.
* Off switch: PUBLISHER_LINKS=0.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Mapping, Optional

from trust_gating_override import github_org, host_of

DATA = Path(__file__).with_name("publisher_links.json")
KINDS = {"trust_center": "Trust center", "security": "Security", "report": "Report a vulnerability",
         "privacy": "Privacy", "status": "Service status"}
NOTE = ("These are the publisher's own pages. We have not checked what they state, "
        "and they do not change the rating.")
_BASES = ("verified_publisher:github_org", "verified_publisher:host")


@lru_cache(maxsize=1)
def _publishers() -> dict:
    try:
        return json.loads(DATA.read_text(encoding="utf-8"))["publishers"]
    except (OSError, ValueError, KeyError):
        return {}


def enabled() -> bool:
    return os.environ.get("PUBLISHER_LINKS", "1") != "0"


def _match(url: Optional[str], gate: Mapping) -> Optional[dict]:
    # The organisation whose standing the gate gave, which for a registry entry is the publishing account.
    org, host = gate.get("standing_org") or github_org(url), host_of(url)
    for pub in _publishers().values():
        if org and org in pub.get("github_orgs", ()):
            return pub
        if host and not org and any(host == s.lstrip(".") or host.endswith(s)
                                    for s in pub.get("host_suffixes", ())):
            return pub
    return None


def for_listing(url: Optional[str], gate: Optional[Mapping]) -> Optional[dict]:
    """{"publisher", "links": [{"kind", "label", "url"}], "note"} for a recognised publisher, else None."""
    if not enabled() or not isinstance(gate, Mapping):
        return None
    if gate.get("trust_basis") not in _BASES or gate.get("report"):
        return None
    pub = _match(url, gate)
    if not pub:
        return None
    links = [{"kind": l["kind"], "label": KINDS[l["kind"]], "url": l["url"]}
             for l in pub.get("links", ())
             if l.get("kind") in KINDS and str(l.get("url", "")).startswith("https://")]
    return {"publisher": pub["name"], "links": links, "note": NOTE} if links else None
