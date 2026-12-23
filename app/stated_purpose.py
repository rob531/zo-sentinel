"""One factual line beside a rating: this server describes itself as security testing tooling.

Why: the axes say how much a server can do. They do not say that testing or attacking systems is what
it is for, so a HexStrike page read like any other high-risk server.

Rules (Robin, 2026-12-23: "Yes, after I read every row"):

* Only listings read one at a time are here: app/stated_purpose.json maps server_id to the words, in
  the listing's own name or description, that say so. Nothing is inferred at request time.
* The line shows only while the listing still contains those words. An edited listing drops it.
* It is dual use and says so. It never feeds a tier, axis, badge, index decision or training set.
* Off switch: STATED_PURPOSE=0.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

DATA = Path(__file__).with_name("stated_purpose.json")
LABEL = "Describes itself as offensive security tooling"
NOTE = ("Tools like this are used for authorised security testing and can also be misused. "
        "This is taken from the listing and does not change the rating.")


@lru_cache(maxsize=1)
def _reviewed() -> dict:
    try:
        return json.loads(DATA.read_text(encoding="utf-8"))["servers"]
    except (OSError, ValueError, KeyError):
        return {}


def _flat(text: Optional[str]) -> str:
    return " ".join((text or "").split()).casefold()


def stated_purpose(server_id: str, name: Optional[str], description: Optional[str]) -> Optional[dict]:
    """{'label', 'quote', 'quoted_from', 'note'} for a reviewed listing that still says so, else None."""
    if os.getenv("STATED_PURPOSE", "1").strip() == "0":
        return None
    quote = _reviewed().get(server_id)
    if not quote or not _flat(quote):
        return None
    for where, text in (("description", description), ("name", name)):
        if _flat(quote) in _flat(text):
            return {"label": LABEL, "quote": quote, "quoted_from": where, "note": NOTE}
    return None
