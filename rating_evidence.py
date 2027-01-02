"""rating_evidence.py -- which axes of a rating were actually checked, and when that is too few to rate.

The public pages have shown the overall label's top class probability as "evidence". That is how sure
the model is of its own answer; it says nothing about how much it had to go on. This module counts
the second thing, from what is already stored, so it can be re-derived for any server.

What the scoring reads: four fields of the public listing (name, source, url, description), plus two
checks of our own: a sign-in handshake (mcp_auth_observations) and control of the publisher's domain
(official MCP Registry). SIGNALS lists, per axis, only those inputs. Nothing the scoring does not read
is ever reported as missing.

Servers are not all checkable in the same way, so each is first sorted into a KIND from observed
facts, and measured only on the axes that apply to that kind:

  open         answered our handshake with no sign-in
  gated        answered, and refused strangers (sign-in, key, firewall or gateway)
  package      published as code or a package only: there is no running endpoint to check. How clients
               sign in depends on whoever deploys it, so access control DOES NOT APPLY
  unconfirmed  lists a running endpoint that we have not reached

The kind is a description, never a mark: a gate shows that strangers are refused, not what is behind
it. Ratings compare fairly only within one kind.

Rule (docs/prereg/RATING_EVIDENCE_20261222.md):
  * An axis is CHECKED when one of our own checks answered it, or when the scorer found an answer for
    it in a listing that has a description. The scorer's own "cannot tell" labels (UNKNOWN,
    UNKNOWN_AUTHOR) are not answers, and an answer given with no description to read is a guess.
  * confidence = checked axes / axes that apply. The overall label combines them; it is not a check.
  * confidence below MIN_CONFIDENCE (0.60: fewer than 4 of 6, or 3 of 5 for a package) means UNRATED.
  * A confirmed serious fault is never hidden: such a server keeps its tier.

Off unless UNRATED_DISPLAY=1. Pure functions, no DB, no app import.
"""
from __future__ import annotations

import os
import re
from typing import Any, Iterable, Mapping, Optional

ENV_SWITCH = "UNRATED_DISPLAY"
UNRATED = "UNRATED"
MIN_CONFIDENCE = 0.60
# Only a Low or Medium rating can be shown as Unrated. A High or Critical rating is the one warning
# a visitor sees; "we could not check enough" is not a reason to take a warning away.
WITHHOLDABLE = ("LOW", "MEDIUM")

# Labels that mean "cannot tell", per axis. Same markers as score_validity.OFF_LADDER_INDEX.
NO_ANSWER = {
    "auth_strength": "UNKNOWN",
    "capability_breadth": "UNKNOWN",
    "data_sensitivity": "UNKNOWN",
    "network_egress": "UNKNOWN",
    "maintainer_trust": "UNKNOWN_AUTHOR",
    "exploit_surface": "UNKNOWN",
}
RATED_AXES = tuple(NO_ANSWER)

# What each axis is looked for in. Shown to people, so plain words.
SIGNALS = {
    "auth_strength": "how clients sign in, from the listing or from our own sign-in check",
    "capability_breadth": "what the tools can do, from the listing",
    "data_sensitivity": "what data the tools can reach, from the listing",
    "network_egress": "where the server sends traffic, from the listing",
    "maintainer_trust": "who publishes it, from the listing or a verified publisher domain",
    "exploit_surface": "what the server exposes to untrusted input, from the listing",
}

# --------------------------------------------------------------------------- kinds
OPEN, GATED, PACKAGE, UNCONFIRMED = "open", "gated", "package", "unconfirmed"
KIND_PHRASES = {
    OPEN: "Running server, open to anyone",
    GATED: "Running server, refuses strangers",
    PACKAGE: "Code or package only",
    UNCONFIRMED: "Running server, not reached yet",
}
KIND_HELP = {
    OPEN: "It answered our check with no sign-in.",
    GATED: ("It answered our check and asked for a sign-in or key, or blocked us. That shows strangers "
            "are refused; it does not show what is behind the gate."),
    PACKAGE: ("There is no running endpoint to check. How clients sign in depends on how you deploy it, "
              "so access control is left out."),
    UNCONFIRMED: "Its listing names an endpoint, but we have no clear answer from it yet.",
}
NOT_APPLICABLE = {PACKAGE: ("auth_strength",)}

# Hosts that hold code, packages or directory pages, never a running agent-protocol endpoint.
_CODE_HOSTS = ("github.com", "gitlab.com", "bitbucket.org", "codeberg.org", "npmjs.com", "npmjs.org",
               "pypi.org", "crates.io", "hub.docker.com", "ghcr.io", "pkg.go.dev", "nuget.org",
               "rubygems.org", "packagist.org", "glama.ai", "pulsemcp.com", "mcp.so",
               "registry.modelcontextprotocol.io")
# Directory pages on these exact hosts; their subdomains (server.smithery.ai) run real endpoints.
_DIRECTORY_HOSTS = ("smithery.ai", "www.smithery.ai")
_OUTCOME_KIND = {"open": OPEN, "oauth": GATED, "static": GATED}


def _is_code_url(url: Any) -> bool:
    from urllib.parse import urlsplit
    raw = str(url or "").strip()
    try:
        # "mcp.example.com/sse" has no scheme: read it as an address, not as a path
        host = (urlsplit(raw if "://" in raw else "//" + raw).hostname or "").lower()
    except ValueError:
        return True
    return not host or host in _DIRECTORY_HOSTS or any(host == h or host.endswith("." + h) for h in _CODE_HOSTS)


def kind_of(endpoints: Iterable[str], outcome: Optional[str] = None,
            exposure: Optional[str] = None) -> str:
    """endpoints: the listing's own URLs. outcome: our handshake result (open | oauth | static |
    unclear). exposure: the older probe's result (OPEN* | GATED | UNREACHABLE). Handshake wins: when
    the newest handshake gave no clear answer, an older probe does not speak for the server today."""
    if outcome in _OUTCOME_KIND:
        return _OUTCOME_KIND[outcome]
    if outcome == "unclear":
        return UNCONFIRMED
    e = (exposure or "").upper()
    if e.startswith("OPEN"):
        return OPEN
    if e == "GATED":
        return GATED
    return PACKAGE if all(_is_code_url(u) for u in endpoints) else UNCONFIRMED


# Why an axis was not checked.
NOT_STATED = "not_stated"          # we read the listing and it does not say
NO_DESCRIPTION = "no_description"  # we hold no description to read
NO_REPLY = "no_reply"              # we asked the endpoint and got no clear answer
REASONS = {
    NOT_STATED: "The public listing doesn't say",
    NO_DESCRIPTION: "We hold no description of this server to read",
    NO_REPLY: "Its endpoint gave no clear answer when we checked, and the listing doesn't say",
}


def enabled() -> bool:
    return os.getenv(ENV_SWITCH, "0").strip() == "1"


def is_warning(label: Any) -> bool:
    """The model's own overall label is High or Critical. A publisher cap may show it as Medium, but
    the estimate behind it is still a warning, so the rating is never withheld."""
    return str(label or "").strip().upper() in ("HIGH", "CRITICAL")


# A listing that says of itself that it is built to be vulnerable or to attack. Its rating may be
# the only caution a visitor gets, so it is never replaced by "Unrated". Deliberately narrow: the
# listing must say so in so many words.
_SELF_DECLARED = re.compile(
    r"\b(?:damn[\s_-]*vulnerable|(?:deliberately|intentionally|purposely|purposefully)[\s_-]+"
    r"(?:vulnerable|insecure|malicious|exploitable)|vulnerable[\s_-]+by[\s_-]+design|"
    r"(?:attack|exploit|tool[\s_-]*poisoning|prompt[\s_-]*injection|rug[\s_-]*pull)[\s_-]+(?:demo|poc|lab|playground)|"
    r"proof[\s_-]+of[\s_-]+concept[\s_-]+(?:attack|exploit|malware))\b", re.I)
# Looser phrases ("malicious MCP", "MCP attack"). A scanner or guard uses the same words about what
# it protects against, so these count only when nothing in the text reads as defence.
_SELF_DECLARED_LOOSE = re.compile(
    r"\b(?:(?:vulnerable|malicious|insecure|poisoned|rogue|evil)[\s_-]+mcp|mcp[\s_-]+(?:malware|exploit|attack))", re.I)
_DEFENCE = re.compile(
    r"\b(?:detect|scan|protect|defen[cs]|prevent|block|guard|mitigat|harden|firewall|against)", re.I)


# Listings the rating judge holds at their rating: its readers confirmed that "Unrated" would be
# wrong for them and no wording rule catches them. server_id -> why. Checked on every listing of
# the server. Remove an entry only on the judge's say.
HELD_AT_RATING = {
    "4b35cc1c10b0b48d": "judge hold 2026-12-30: ships a deliberately malicious demo server",
}


def held_at_rating(server_ids: Iterable[str]) -> bool:
    return any(s in HELD_AT_RATING for s in server_ids)


def self_declared_risk(name: Optional[str], description: Optional[str] = None) -> bool:
    text = f"{name or ''}\n{description or ''}"
    if _SELF_DECLARED.search(text):
        return True
    return bool(_SELF_DECLARED_LOOSE.search(text)) and not _DEFENCE.search(text)


def has_description(description: Optional[str], name: Optional[str] = None) -> bool:
    """A description that says anything beyond repeating the name."""
    d = _bare(description)
    n = str(name or "")
    return bool(d) and d not in {_bare(n), _bare(n.rsplit("/", 1)[-1])}


def _bare(text: Any) -> str:
    """Letters and digits only, in any script, case folded: "Acme Notes." and "acme-notes" say the
    same thing, and a description written in Chinese or Russian is still a description."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKC", str(text or "")).casefold() if c.isalnum())


def assess(labels: Mapping[str, Any], description: Optional[str], name: Optional[str] = None,
           kind: str = UNCONFIRMED, own_checks: Iterable[str] = (), no_reply: Iterable[str] = (),
           applies: Iterable[str] = ()) -> dict:
    """The evidence behind one rating.

    own_checks: axes answered by our own check (sign-in handshake, verified publisher).
    no_reply:   axes we tried to check ourselves without a clear answer.
    applies:    axes that do apply to this listing although its kind leaves them out (a package
                whose own code opens a network listener has an access-control answer).
    """
    own, silent = set(own_checks), set(no_reply)
    readable = has_description(description, name)
    skip = tuple(a for a in NOT_APPLICABLE.get(kind, ()) if a not in set(applies))
    checked, missing = [], {}
    for axis in RATED_AXES:
        if axis in skip:
            continue
        answered = (str(labels.get(axis) or "").strip().upper() or NO_ANSWER[axis]) != NO_ANSWER[axis]
        if axis in own or (answered and readable):
            checked.append(axis)
        elif axis in silent:
            missing[axis] = NO_REPLY
        else:
            missing[axis] = NOT_STATED if readable else NO_DESCRIPTION
    of = len(checked) + len(missing)
    conf = len(checked) / of
    return {"kind": kind, "checked": checked, "missing": missing, "not_applicable": list(skip),
            "count": len(checked), "of": of, "confidence": round(conf, 2),
            "own_checks": [a for a in checked if a in own],
            "too_thin": conf < MIN_CONFIDENCE}


def basis(ev: Mapping) -> str:
    """What a rating rests on, in words that never suggest we tested more than we did."""
    return ("Rated from its public listing and our own checks" if ev["own_checks"]
            else "Rated from its public listing")


def summary(ev: Mapping) -> str:
    """'3 of 6 axes could be checked'."""
    return f"{ev['count']} of {ev['of']} axes could be checked"
