"""One dated line beside a rating: some versions of this package were reported as compromised.

Why: a rating is for a listing as a whole. When a genuine project had a few releases hijacked, the
rating says nothing about it, so someone who pinned one of those releases gets no warning, and the
project should not be rated as if it were the attacker.

Rules:

* The line is taken from public advisories (OpenSSF malicious-packages, which carries the GitHub
  advisories) and the package registry. app/compromised_versions.json is written by
  tools/advisories/refresh_compromised_versions.py; nothing is looked up at request time.
* Match is exact: the listing's link must be the registry page of that same package. A lookalike
  name, a repository link or a fork never matches.
* Only packages that have a later, unaffected release are in the file. A package with no clean
  release is a different case and is not handled here.
* It never feeds a tier, axis, badge, index decision, threat table or training set.
* Off unless COMPROMISED_VERSIONS_NOTE=1.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlsplit

DATA = Path(__file__).with_name("compromised_versions.json")
# Not "past" and not a bare "were": some maintainers rolled back, so the reported versions can be
# higher than the current one, and the claim is the advisory's, not ours.
LABEL = "Some versions were reported as compromised"
LABEL_ONE = "One version was reported as compromised"
NOTE = "This is taken from public advisories and is not part of the rating."
_NPM = re.compile(r"^/package/((?:@[a-z0-9._~-]+/)?[a-z0-9._~-]+)/?$")
_PYPI = re.compile(r"^/project/([a-z0-9._-]+)/?$")
_SAFE_ID = re.compile(r"^[A-Za-z0-9-]{4,40}$")
_SAFE_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+_-]{0,40}$")


def enabled() -> bool:
    return os.getenv("COMPROMISED_VERSIONS_NOTE", "0").strip() == "1"


@lru_cache(maxsize=1)
def _packages() -> dict:
    try:
        d = json.loads(DATA.read_text(encoding="utf-8"))
        return {"checked": str(d["checked"]), "packages": dict(d["packages"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"checked": "", "packages": {}}


def package_key(url: Optional[str]) -> Optional[str]:
    """'npm:<name>' or 'pypi:<name>' when the link is exactly that package's registry page."""
    try:
        u = urlsplit((url or "").strip())
    except ValueError:
        return None
    if u.scheme != "https" or u.query or u.fragment:
        return None
    host, path = (u.hostname or "").lower(), unquote(u.path).lower()
    if host in ("www.npmjs.com", "npmjs.com"):
        m = _NPM.match(path)
        return f"npm:{m.group(1)}" if m else None
    if host == "pypi.org":
        m = _PYPI.match(path)
        return f"pypi:{re.sub(r'[-_.]+', '-', m.group(1))}" if m else None
    return None


def _sound(e: dict) -> bool:
    try:
        return (bool(e["versions"]) and all(_SAFE_VERSION.match(v) for v in e["versions"])
                and bool(_SAFE_ID.match(e["advisory"])) and bool(re.match(r"^\d{4}-\d{2}-\d{2}$", e["published"]))
                and bool(_SAFE_VERSION.match(e["current_version"]))
                and e["current_version"] not in e["versions"] and not e["current_version"].endswith("-security")
                and isinstance(e["removed"], bool))
    except (KeyError, TypeError):
        return False


def compromised_versions(url: Optional[str]) -> Optional[dict]:
    """The entry for a listing that links to exactly that package, else None. Unsound entry: None."""
    if not enabled():
        return None
    key = package_key(url)
    data = _packages()
    e = data["packages"].get(key) if key else None
    if not e or not _sound(e):
        return None
    registry, name = key.split(":", 1)
    return {**e, "registry": {"npm": "npm", "pypi": "PyPI"}[registry], "package": name,
            "checked": data["checked"], "advisory_url": f"https://osv.dev/vulnerability/{e['advisory']}"}


def label(e: dict) -> str:
    return LABEL if len(e["versions"]) > 1 else LABEL_ONE


def sentence(e: dict) -> str:
    """Plain words for the line, without the label, the link or the closing note."""
    vs = e["versions"]
    listed = vs[0] if len(vs) == 1 else ", ".join(vs[:-1]) + " and " + vs[-1]
    gone = (f"{'It has' if len(vs) == 1 else 'They have'} been removed from {e['registry']}."
            if e["removed"] else
            f"{'It was' if len(vs) == 1 else 'Some were'} still on {e['registry']} when we last checked.")
    return (f"Version{'' if len(vs) == 1 else 's'} {listed} of the {e['registry']} package {e['package']} "
            f"{'was' if len(vs) == 1 else 'were'} reported as compromised in a public advisory published "
            f"{e['published']}. {gone} The current version is {e['current_version']}, which the advisory "
            f"does not name (checked {e['checked']}).")
