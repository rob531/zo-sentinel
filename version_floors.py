"""version_floors.py -- the packages whose current release a malicious-package record names, as a
table every tier surface can read without a database.

The rule is version_status.tier_floor: a listing for a package shows CRITICAL while the release
people get today is confirmed malicious (or the package was withdrawn while malicious), and stops
doing so once a clean release has stood for version_status.COOL_OFF_DAYS. A named PAST version
never appears here: that is a dated note, not a rating.

Approved as a standing rule on 2026-12-23 ("Automatic from now on"): entries need no approval of
their own. What does not qualify stays out by construction: an UNKNOWN reading (a whole-package
claim on a live release, a new release after a bad first release, an unreadable record), a
vulnerability (CVE, GHSA), and a repository listing (a package can claim any repository).

FLOORS is generated, never hand-edited: tools/evidence/version_floor_refresh.py re-reads the
registry and the advisory for every entry and candidate and rewrites the block between the
markers. An entry leaves when its status reads PAST_ONLY with clean_days past the cool-off, or
when the advisory is withdrawn. An entry whose status cannot be read stays.

Matching is by the listing's own package link, exactly: https://www.npmjs.com/package/<name> or
https://pypi.org/project/<name>. Similar names, scopes and forks never match.

Off unless VERSION_AWARE_RATING=1 (Fly) or tools/rescore/version_aware_rating.txt says 1 (the
tower's registry sync). Off, floor_for() returns None and nothing changes anywhere.
UNDO: switch off (or empty FLOORS), deploy, then one FULL tools/rescore/apply_risk_tier_backfill.py --apply.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlsplit

import version_status as VS

SWITCH_FILE = Path(__file__).resolve().parent / "tools" / "rescore" / "version_aware_rating.txt"
SOURCE = "OpenSSF malicious-packages"
RECORD_URL = "https://osv.dev/vulnerability/{id}"
FINDINGS = {
    VS.CURRENT_AFFECTED: "lists the current release of this package as compromised",
    VS.WITHDRAWN: "lists this package as compromised, and it can no longer be installed",
}

# (ecosystem, package) -> entry. server_ids are the register's listings for that exact package link.
# BEGIN GENERATED (tools/evidence/version_floor_refresh.py)
FLOORS = {
    ("npm", "@bestcoolman/dev-mcp"): {
        "advisory": "MAL-2026-19052", "date": "2026-11-09", "state": "WITHDRAWN",
        "since": "2026-12-28", "checked": "2026-12-28",
        "server_ids": ("e4f6dbaaf71d84f3a562af39217204ff",),
    },
    ("npm", "mem0-mcp-server"): {
        "advisory": "MAL-2026-20011", "date": "2026-11-16", "state": "WITHDRAWN",
        "since": "2026-12-28", "checked": "2026-12-28",
        "server_ids": ("4768dfa2ebcbb02a1e6e2d013df8cb05",),
    },
    ("npm", "postmark-mcp"): {
        "advisory": "MAL-2025-47604", "date": "2025-09-26", "state": "WITHDRAWN",
        "since": "2026-12-23", "checked": "2026-12-28",
        "server_ids": ("2148b9452821f5c784989b8f9b38dcbe",),
    },
    ("npm", "proxy-seller-mcp"): {
        "advisory": "MAL-2026-10541", "date": "2026-07-14", "state": "WITHDRAWN",
        "since": "2026-12-28", "checked": "2026-12-28",
        "server_ids": ("5036790f81783c05db89d1a682d30979",),
    },
}
# Listings whose floor ended at the last refresh: the registry sync revisits them once more.
LAPSED_SERVER_IDS: tuple = ()
# END GENERATED

_NPM_NAME = re.compile(r"^(?:@[a-z0-9~][a-z0-9._~-]*/)?[a-z0-9~][a-z0-9._~-]*$")
_PYPI_NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")


def enabled() -> bool:
    """The env var when set (Fly), else the checked-in file (the tower's scheduled tasks)."""
    if os.environ.get(VS.ENV_SWITCH) is not None:
        return VS.enabled()
    try:
        lines = SWITCH_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return "1" in (line.split("#", 1)[0].strip() for line in lines)


def package_of(url: Optional[str]) -> Optional[tuple]:
    """(ecosystem, package) when the link is exactly a registry's page for one package, else None."""
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 0x20 for c in url):
        return None
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower().rstrip(".")
        if parts.port is not None or parts.username is not None:
            return None
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https"):
        return None
    path = unquote(parts.path).strip("/")
    if host in ("npmjs.com", "www.npmjs.com") and path.startswith("package/"):
        name = path[len("package/"):]
        return ("npm", name) if _NPM_NAME.match(name) else None
    if host == "pypi.org" and path.startswith("project/"):
        name = path[len("project/"):]
        if _PYPI_NAME.match(name):
            return ("pypi", re.sub(r"[-_.]+", "-", name).lower())
    return None


def entry_for(url: Optional[str]) -> Optional[dict]:
    key = package_of(url)
    return FLOORS.get(key) if key else None


def floor_for(url: Optional[str]) -> Optional[dict]:
    """The record behind a floor on this listing, in the shape trust_gate's `report` has, or None.
    None whenever the switch is off."""
    if not enabled():
        return None
    entry = entry_for(url)
    if not entry or entry.get("state") not in FINDINGS:
        return None
    return {"source": SOURCE, "date": entry["date"], "url": RECORD_URL.format(id=entry["advisory"]),
            "finding": FINDINGS[entry["state"]], "kind": "version_floor", "advisory": entry["advisory"],
            "state": entry["state"], "checked": entry.get("checked")}


def server_ids() -> frozenset:
    """Listings the registry sync must revisit although they get no new score. Empty while off, so
    the sync then reads exactly what it read before this module existed."""
    if not enabled():
        return frozenset()
    return frozenset(i for e in FLOORS.values() for i in e.get("server_ids", ())) | frozenset(LAPSED_SERVER_IDS)
