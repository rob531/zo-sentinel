"""Report-only reader for an assistant app directory's domain proof.

A publisher proves it controls a domain by serving one token, as plain text, at
one fixed address under ``/.well-known/``. This module reads a SAVED answer from
that address (and a saved answer from a random address on the same host) and says
whether the answer looks like a genuine proof.

What a positive answer means: a domain was proven at some time. It does NOT mean
an app was submitted, approved or listed. Callers must not word it otherwise.

Pure function: no network, no database, no rating. The token is never returned
or logged; only that one was present.
"""

from __future__ import annotations

import re
from typing import Optional

PROOF_PATH = "/.well-known/openai-apps-challenge"

# One token: URL-safe characters, 20..128 long, nothing else in the body.
_TOKEN_RE = re.compile(r"[A-Za-z0-9_\-.~]{20,128}")
_NON_TEXT_TYPES = ("html", "json", "xml", "javascript")

TOKEN_PRESENT = "token_present"
NOT_PRESENT = "not_present"


def read_domain_proof(
    status: Optional[int],
    content_type: Optional[str],
    body: Optional[str],
    control_body: Optional[str] = None,
) -> dict:
    """Classify a saved answer from PROOF_PATH.

    ``control_body`` is the saved answer to a random address on the same host;
    a host that answers everything with the same text has a catch-all, not a proof.
    """
    if status != 200:
        return _result(False, "status_not_200")
    if any(t in (content_type or "").lower() for t in _NON_TEXT_TYPES):
        return _result(False, "not_plain_text")
    text = (body or "").strip()
    if not text:
        return _result(False, "empty_body")
    if not _TOKEN_RE.fullmatch(text):
        return _result(False, "not_single_token")
    if control_body is not None and text == control_body.strip():
        return _result(False, "same_as_catch_all")
    return _result(True, "single_token_distinct_from_catch_all")


def _result(present: bool, reason: str) -> dict:
    return {
        "verdict": TOKEN_PRESENT if present else NOT_PRESENT,
        "token_present": present,
        "reason": reason,
        "meaning": "a domain was proven at some time; not that an app is listed",
    }
