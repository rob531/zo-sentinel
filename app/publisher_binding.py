"""Why a vendor-hosted listing's publisher is treated as verified: evidence from its own address.

A vendor-hosted server has no repository to check, so the listing's metadata carries what its address
publishes to anyone ("publisher_binding"): the TLS certificate, and the OAuth sign-in documents
on the same host. This module turns that into one plain sentence.

Rules:

* A certificate proves control of a host name, not a company's identity. The sentence appears only when the
  host is on the publisher's own site, or one certificate covers both, and it says where we got that site from.
* Sign-in details that point at another host are the server's own claim, so they are never given as evidence.
* Read only from rows we curate, and only while the evidence is about the listing's present address.
  A listing a security report names gets none: it would lend it the vendor's standing.
* Display only. It never feeds a tier, axis, badge or training set.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Optional
from urllib.parse import urlparse

NOTE = ("This shows who controls the address. It does not show what the server does, "
        "and it does not affect the rating.")


def for_listing(source: Optional[str], url: Optional[str], meta: Optional[str]) -> Optional[dict]:
    """The evidence to show for one listing, or None. Bad or missing metadata means None."""
    if source != "curated_hosted":
        return None
    try:
        b = json.loads(meta or "{}")["publisher_binding"]
        host, cert = b["host"], b["certificate"]
        if host != (urlparse(url or "").hostname or "").lower() or not b["certificate_covers_publisher"]:
            return None
        on_domain = b["on_publisher_domain"] is True
        site = b["publisher_domain"] if on_domain else urlparse(b["publisher_site"]).hostname
        if not site:
            return None
        checked = datetime.fromisoformat(b["checked_at"]).date()
        out = {
            "host": host, "publisher_domain": site,
            "basis": "on_publisher_domain" if on_domain else "certificate_covers_both",
            "publisher_domain_source": b.get("domain_source") or None,
            "certificate": {k: cert[k] for k in ("names", "issuer", "valid_until")},
            "sign_in_on_same_host": b.get("oauth_on_same_host") is True,
            "checked_on": checked.isoformat(), "note": NOTE,
        }
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    source_text = (f"the publisher's site in {out['publisher_domain_source']}"
                   if out["publisher_domain_source"] == "Claude's connector directory" else "the publisher's own domain")
    when = f"{checked.day} {checked:%B %Y}"
    s = (f"{host} is on {site}, {source_text}, and had a valid certificate when checked on {when}." if on_domain else
         f"When checked on {when}, one valid certificate covered both {host} and {site}, {source_text}.")
    if out["sign_in_on_same_host"]:
        s += " Its sign-in details name the same address."
    out["summary"] = s
    return out
