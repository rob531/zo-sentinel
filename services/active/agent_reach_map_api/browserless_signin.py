"""Report-only reader: does a sign-in service offer a sign-in that needs no browser on the device?

A speaker, pendant or television has no browser for the usual consent page. Two standard flows let the
person approve on another device instead:

* the device grant (RFC 8628): ``device_authorization_endpoint`` or the grant
  ``urn:ietf:params:oauth:grant-type:device_code``;
* backchannel authentication (OpenID CIBA Core 1.0): ``backchannel_authentication_endpoint`` or the grant
  ``urn:openid:params:grant-type:ciba``.

A ``yes`` means the SIGN-IN SERVICE offers it, not that a given MCP server accepts it: many servers share
one sign-in service, so the answer also names the operator that runs the document, and totals count
operators beside hosts. Pure function: no network, no database, no rating moved, nothing stored.
"""
from __future__ import annotations

import json
from typing import Any, Iterable, Optional
from urllib.parse import urlsplit

DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
CIBA_GRANT = "urn:openid:params:grant-type:ciba"

# Hosting suffixes where the registrable name belongs to the platform, not the tenant.
_SHARED = frozenset({
    "workers.dev", "onrender.com", "fly.dev", "railway.app", "run.app", "vercel.app", "herokuapp.com",
    "netlify.app", "supabase.co", "api.aws", "com.br", "co.uk", "com.au", "pages.dev", "modal.run",
    "azurewebsites.net", "amazonaws.com", "replit.app", "hf.space",
})

YES, NO, UNKNOWN = "yes", "no", "unknown"


def operator_of(host: Optional[str]) -> str:
    """Registrable-name approximation of who runs a host ('' when there is no host)."""
    parts = (host or "").strip().lower().rstrip(".").split(".")
    if not parts or parts == [""]:
        return ""
    tail2 = ".".join(parts[-2:])
    return ".".join(parts[-3:]) if tail2 in _SHARED else tail2


def _load(document: Any) -> Optional[dict]:
    if isinstance(document, (bytes, bytearray)):
        try:
            document = bytes(document).decode("utf-8-sig")
        except UnicodeDecodeError:
            return None
    if isinstance(document, str):
        try:
            document = json.loads(document.lstrip("\ufeff"))
        except ValueError:
            return None
    return document if isinstance(document, dict) else None


def _grants(doc: dict) -> list:
    grants = doc.get("grant_types_supported")
    return [g for g in grants if isinstance(g, str)] if isinstance(grants, list) else []


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def read_browserless_signin(document: Any) -> dict:
    """Read one saved authorization server document.

    Returns ``{"answer", "device_grant", "backchannel", "operator"}``. ``answer`` is ``yes`` when either flow is
    advertised, ``no`` for a readable document that advertises neither, ``unknown`` for a missing, broken or
    non-object document, or one with no issuer and no ``token_endpoint`` (nothing shows it is a sign-in service
    document at all). The per-flow fields are ``None`` when the answer is ``unknown``.
    """
    doc = _load(document)
    if doc is None or not (_nonempty(doc.get("issuer")) or _nonempty(doc.get("token_endpoint"))):
        return {"answer": UNKNOWN, "device_grant": None, "backchannel": None, "operator": ""}
    grants = _grants(doc)
    device = _nonempty(doc.get("device_authorization_endpoint")) or DEVICE_GRANT in grants
    backchannel = _nonempty(doc.get("backchannel_authentication_endpoint")) or CIBA_GRANT in grants
    host = urlsplit(str(doc.get("issuer") or doc.get("token_endpoint"))).hostname
    return {
        "answer": YES if (device or backchannel) else NO,
        "device_grant": device,
        "backchannel": backchannel,
        "operator": operator_of(host),
    }


def total_browserless_signin(documents: Iterable[Any]) -> dict:
    """Totals over saved documents, counting hosts (one per document) and distinct operators side by side."""
    counts = {"documents": 0, "yes": 0, "no": 0, "unknown": 0, "device_grant": 0, "backchannel": 0}
    yes_ops: set = set()
    all_ops: set = set()
    for document in documents:
        read = read_browserless_signin(document)
        counts["documents"] += 1
        counts[read["answer"]] += 1
        if read["operator"]:
            all_ops.add(read["operator"])
        if read["answer"] == YES:
            counts["device_grant"] += bool(read["device_grant"])
            counts["backchannel"] += bool(read["backchannel"])
            if read["operator"]:
                yes_ops.add(read["operator"])
    counts["operators"] = len(all_ops)
    counts["operators_yes"] = len(yes_ops)
    return counts
