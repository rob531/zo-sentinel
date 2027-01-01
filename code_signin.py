"""code_signin.py -- sign-in as read in a package's own code (fault packet FE002).

"Access control doesn't apply" is the rule for code-or-package listings, because how clients sign
in normally depends on whoever deploys it (docs/prereg/RATING_EVIDENCE_20261222.md). That reason is
false when the shipped code itself opens a network listener: then access control applies and has
been observed. code_signin_observed.json is the reviewed list of such repositories. Pure: no
database, no network.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

DATA = Path(__file__).with_name("code_signin_observed.json")
SCHEMA = "code_signin_observed/1"
SIGNIN = ("none", "token", "oauth")


@lru_cache(maxsize=1)
def load() -> dict:
    try:
        d = json.loads(DATA.read_text(encoding="utf-8"))
        if d.get("schema") != SCHEMA or not isinstance(d.get("repositories"), dict):
            return {}
        return {str(k).lower(): v for k, v in d["repositories"].items()
                if isinstance(v, dict) and v.get("signin") in SIGNIN and v.get("reviewed")}
    except (OSError, ValueError):
        return {}


def reset() -> None:
    load.cache_clear()


def observed(repo: Optional[str]) -> Optional[dict]:
    """The reviewed entry for owner/repo, else None."""
    return load().get(str(repo or "").lower()) or None
