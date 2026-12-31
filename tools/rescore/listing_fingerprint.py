"""The fingerprint of the listing text the scorer reads, taken at export and stored at import.

WHY (track rated_listing_fingerprint, 2026-12-31)
-------------------------------------------------
A server page used to show a fingerprint computed when the page was built (app/rating_explain.py:
"NOT stored at scoring time yet"). A reader could not tell which version of the listing a rating
belongs to. The export phase already holds the four fields the scorer reads (name, source, url,
description); it fingerprints them there, writes the map next to the inputs, and the import phase
stores each server's value on its score rows (mcp_llm_axis_scores.listing_sha256, migration 0024).

This module is dependency-free on purpose: the rescore tools run from the tower and must not import
the app. test_rated_listing_fingerprint.py pins it equal to app.rating_explain.listing_fingerprint,
so the stored value and the page's "today" value are comparable.
"""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from typing import Dict, Mapping, Optional

FIELDS = ("name", "source", "url", "description")
MAP_NAME = "listing_sha.json.gz"


def listing_sha(name, source, url, description) -> str:
    """SHA-256 over the four fields, compact sorted-key JSON, UTF-8, a missing field as ""."""
    doc = dict(zip(FIELDS, ((v or "") for v in (name, source, url, description))))
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def write_map(run_dir, detail: Mapping) -> int:
    """detail: server_id -> (name, source, url, description), exactly what the inputs were built from."""
    out = {sid: listing_sha(*d) for sid, d in detail.items()}
    with gzip.open(Path(run_dir) / MAP_NAME, "wt", encoding="utf-8") as f:
        json.dump(out, f)
    return len(out)


def read_map(run_dir) -> Dict[str, str]:
    """The map written at export, or {} when there is none (a run exported before this existed):
    the import then stores NULL, which the page reads as 'not recorded', never a guess."""
    p = Path(run_dir) / MAP_NAME
    if not p.exists():
        return {}
    try:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in m.items() if isinstance(v, str) and len(v) == 64}


def sha_for(m: Mapping, sid: str) -> Optional[str]:
    return m.get(sid)
