"""ucp_profile.checks -- DRAFT method: read a merchant's published UCP profile (/.well-known/ucp).

Why (track ucp_profile_method_checks, spawned by mcp_corpus_schedule_lane, goal SCORING.method_per_protocol):
merchants that publish a Universal Commerce Protocol profile are rated, if at all, by the seven-axis method
made for MCP listings. The profile states a version, services and endpoints; nothing in tools/, app/ or
harvest/ read one. This module is the missing reader-side method. It is report-only: pure functions, no
network, no DB, no rating moved. served_tier.py (the reader named by the track) may call `check_profile`
once the rating judge accepts the method; this draft does not edit it.

Every check answers PASS, FAIL or UNKNOWN for one saved document. UNKNOWN is a stated answer: the saved
text of a profile is cut at 1500 characters by the sweep, so a cut document is never graded on what it
does not show. Checks on a cut document use only the text that is there, and FAIL only on what is visible.

Checks, read against the published specification (https://ucp.dev/<version>/specification/overview/, releases
2026-01-11, 2026-04-08 and 2026-08-25, read on 2027-01-01). FAIL is kept for what that text requires:
  schema           a top-level "ucp" object with a version and a "services" object, which may be empty. A service is
                   either a list of entries, each with a version, a transport and a spec/endpoint/schema, or (release
                   2026-01-11) one object with a version and its bindings under rest / mcp / a2a / embedded.
  version          the profile version and every service version are real YYYY-MM-DD dates, none in the future.
  endpoint_domain  every stated service endpoint is a valid https URL, else FAIL. On the merchant's own domain -> PASS.
                   On another host -> UNKNOWN: the specification does not ask for the merchant's own domain, and a
                   hosted shop is normal. No endpoint stated -> UNKNOWN.
  signing_keys     keys, when stated, are a list of JWK-shaped objects with kty and kid and no private member "d".
                   Read from "keys" (release 2026-08-25) and "signing_keys" (before). None stated -> UNKNOWN.
A document with no "ucp" object fails schema only; the other three have nothing to read and answer UNKNOWN.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

PASS, FAIL, UNKNOWN = "PASS", "FAIL", "UNKNOWN"
CHECKS = ("schema", "version", "endpoint_domain", "signing_keys")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ENDPOINT_TEXT = re.compile(r'"endpoint"\s*:\s*"([^"\\]*)"')
_VERSION_TEXT = re.compile(r'"ucp"\s*:\s*\{\s*"version"\s*:\s*"([^"\\]*)"')


def _r(status: str, why: str) -> dict:
    return {"status": status, "why": why}


def parse(text: Any) -> tuple[Optional[Any], bool]:
    """(document, cut). cut=True when the text does not parse: the sweep keeps only the first 1500 chars."""
    if isinstance(text, (dict, list)):
        return text, False
    try:
        return json.loads(text), False
    except (TypeError, ValueError):
        return None, True


def _ucp(doc: Any) -> Optional[dict]:
    u = doc.get("ucp") if isinstance(doc, dict) else None
    return u if isinstance(u, dict) else None


def _real_date(v: Any, today: _dt.date) -> str:
    """'' when v is a real date not after today, else the reason."""
    if not isinstance(v, str) or not _DATE.match(v):
        return "%r is not YYYY-MM-DD" % (v,)
    try:
        d = _dt.date.fromisoformat(v)
    except ValueError:
        return "%s is not a calendar date" % v
    return "%s is in the future" % v if d > today else ""


BINDINGS = ("rest", "mcp", "a2a", "embedded")


def _entries(u: dict):
    """Yield (service_name, entry) for every service entry that is a dict. A 2026-01-11 service is one
    object holding its bindings; each binding is yielded as an entry with the service's own version."""
    svc = u.get("services")
    if isinstance(svc, dict):
        for name, lst in svc.items():
            if isinstance(lst, list):
                for e in lst:
                    if isinstance(e, dict):
                        yield name, e
            elif isinstance(lst, dict):
                bound = [b for b in BINDINGS if isinstance(lst.get(b), dict)]
                for b in bound:
                    yield name, {**lst[b], "version": lst.get("version"), "transport": b}
                if not bound:
                    yield name, lst


def check_schema(doc: Any, cut: bool, text: Any = "") -> dict:
    if cut:
        return _r(UNKNOWN, "document cut at the sweep limit; shape not gradable")
    u = _ucp(doc)
    if u is None:
        return _r(FAIL, "no top-level 'ucp' object")
    if not isinstance(u.get("version"), str) or not u["version"]:
        return _r(FAIL, "ucp.version missing")
    svc = u.get("services")
    if not isinstance(svc, dict):
        return _r(FAIL, "ucp.services missing or not an object")
    for name, lst in svc.items():
        if isinstance(lst, dict):           # release 2026-01-11
            if not lst.get("version"):
                return _r(FAIL, "service %s has no version" % name)
            if not any(isinstance(lst.get(b), dict) for b in BINDINGS):
                return _r(FAIL, "service %s has no transport binding" % name)
            continue
        if not isinstance(lst, list) or not lst or not all(isinstance(e, dict) for e in lst):
            return _r(FAIL, "service %s is not a non-empty list of objects" % name)
        for e in lst:
            if not e.get("version"):
                return _r(FAIL, "service %s entry has no version" % name)
            if not e.get("transport"):
                return _r(FAIL, "service %s entry has no transport" % name)
            if not (e.get("spec") or e.get("endpoint") or e.get("schema")):
                return _r(FAIL, "service %s entry names no spec, endpoint or schema" % name)
    return _r(PASS, "%d service(s), all entries carry version, transport and a spec/endpoint/schema" % len(svc))


def check_version(doc: Any, cut: bool, text: Any = "", today: Optional[_dt.date] = None) -> dict:
    today = today or _dt.date.today()
    if cut:
        m = _VERSION_TEXT.search(text if isinstance(text, str) else "")
        if not m:
            return _r(UNKNOWN, "document cut before ucp.version")
        bad = _real_date(m.group(1), today)
        return _r(FAIL, "ucp.version " + bad) if bad else _r(UNKNOWN, "ucp.version ok, rest cut")
    u = _ucp(doc)
    if u is None:
        return _r(UNKNOWN, "no top-level 'ucp' object")
    bad = _real_date(u.get("version"), today)
    if bad:
        return _r(FAIL, "ucp.version " + bad)
    for name, e in _entries(u):
        bad = _real_date(e.get("version"), today)
        if bad:
            return _r(FAIL, "service %s version %s" % (name, bad))
    return _r(PASS, "ucp.version %s and every service version are valid dates" % u["version"])


def _own_host(host: str, origin: Any) -> bool:
    """origin: one domain or several (the saved row's origin and operator): a host on any of them is own."""
    host = (host or "").lower().strip(".")
    for o in ([origin] if isinstance(origin, str) else list(origin or ())):
        o = (o or "").lower().strip(".")
        if o.startswith("www."):
            o = o[4:]
        if o and (host == o or host.endswith("." + o)):
            return True
    return False


def _judge_endpoint(url: Any, origin: Any) -> tuple[str, str]:
    """(status, why) for one stated endpoint."""
    try:
        p = urlsplit(url) if isinstance(url, str) else None
    except ValueError:
        p = None
    if p is None or not p.hostname:
        return FAIL, "%r is not a URL" % (url,)
    if p.scheme != "https":
        return FAIL, "%s is not https" % url
    if not _own_host(p.hostname, origin):
        return UNKNOWN, "%s is not on the merchant's own domain; the specification allows that" % p.hostname
    return PASS, ""


def check_endpoint_domain(doc: Any, cut: bool, text: Any = "", origin: Any = "") -> dict:
    if cut:
        urls = _ENDPOINT_TEXT.findall(text if isinstance(text, str) else "")
    else:
        u = _ucp(doc)
        if u is None:
            return _r(UNKNOWN, "no top-level 'ucp' object")
        urls = [e["endpoint"] for _, e in _entries(u) if "endpoint" in e]
    found = [_judge_endpoint(url, origin) for url in urls]
    for want in (FAIL, UNKNOWN):
        for status, why in found:
            if status == want:
                return _r(status, why)
    if cut:
        return _r(UNKNOWN, "document cut; %d endpoint(s) visible, no fault seen" % len(urls))
    if not urls:
        return _r(UNKNOWN, "no service endpoint stated")
    return _r(PASS, "%d endpoint(s), all https on the merchant's own domain" % len(urls))


def check_signing_keys(doc: Any, cut: bool, text: Any = "") -> dict:
    if cut:
        return _r(UNKNOWN, "document cut; signing keys not gradable")
    u = _ucp(doc)
    if u is None:
        return _r(UNKNOWN, "no top-level 'ucp' object")
    stated = [(f, h[f]) for f, h in (("keys", doc), ("signing_keys", doc), ("signing_keys", u)) if h.get(f) not in (None, [])]
    if not stated:
        return _r(UNKNOWN, "no signing keys stated")
    for field, value in stated:
        if not isinstance(value, list):
            return _r(FAIL, "%s is not a list" % field)
    keys = [k for _, value in stated for k in value]
    for i, k in enumerate(keys):
        if not isinstance(k, dict) or not k.get("kty") or not k.get("kid"):
            return _r(FAIL, "key %d lacks kty or kid" % i)
        if "d" in k:
            return _r(FAIL, "key %d carries a private member" % i)
    return _r(PASS, "%d signing key(s), each with kty and kid, no private member" % len(keys))


def check_profile(text: Any, origin: Any = "", today: Optional[_dt.date] = None) -> dict:
    """All four checks on one saved document. Returns {cut, checks:{name:{status,why}}, verdict}.
    verdict: FAIL if any check fails, PASS if all pass, else UNKNOWN."""
    doc, cut = parse(text)
    checks = {
        "schema": check_schema(doc, cut, text),
        "version": check_version(doc, cut, text, today),
        "endpoint_domain": check_endpoint_domain(doc, cut, text, origin),
        "signing_keys": check_signing_keys(doc, cut, text),
    }
    st = [c["status"] for c in checks.values()]
    return {"cut": cut, "checks": checks,
            "verdict": FAIL if FAIL in st else (PASS if all(s == PASS for s in st) else UNKNOWN)}


def merge(statuses: list[str]) -> str:
    """One operator serving several profiles: FAIL if any fails, PASS if all pass, else UNKNOWN."""
    return FAIL if FAIL in statuses else (PASS if statuses and all(s == PASS for s in statuses) else UNKNOWN)


def run_rows(rows: list[dict], today: Optional[_dt.date] = None,
             key: str = "served_text_first_1500_chars") -> list[dict]:
    """One result per operator (every saved row of that operator is checked; a result or a stated UNKNOWN)."""
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(r.get("operator") or r.get("origin") or "", []).append(
            check_profile(r.get(key), (r.get("origin") or "", r.get("operator") or ""), today))
    out = []
    for op in sorted(by):
        res = by[op]
        row = {"operator": op, "profiles": len(res), "cut": sum(1 for x in res if x["cut"])}
        for c in CHECKS:
            row[c] = merge([x["checks"][c]["status"] for x in res])
        row["verdict"] = merge([x["verdict"] for x in res])
        row["notes"] = [x["checks"][c]["why"] for x in res for c in CHECKS if x["checks"][c]["status"] == FAIL][:3]
        out.append(row)
    return out


def table_md(results: list[dict]) -> str:
    lines = ["| operator | profiles | cut | schema | version | endpoint_domain | signing_keys | verdict |",
             "|---|---|---|---|---|---|---|---|"]
    for r in results:
        lines.append("| %s | %d | %d | %s | %s | %s | %s | %s |" % (
            r["operator"], r["profiles"], r["cut"], r["schema"], r["version"],
            r["endpoint_domain"], r["signing_keys"], r["verdict"]))
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    import collections
    ap = argparse.ArgumentParser(description="Run the UCP profile checks on saved profile rows (jsonl).")
    ap.add_argument("jsonl")
    ap.add_argument("--out-json")
    ap.add_argument("--out-md")
    a = ap.parse_args(argv)
    with open(a.jsonl, encoding="utf-8") as f:
        rows = [json.loads(x) for x in f if x.strip()]
    res = run_rows(rows)
    summ = {c: dict(collections.Counter(r[c] for r in res)) for c in (*CHECKS, "verdict")}
    payload = {"operators": len(res), "profiles": len(rows), "summary": summ, "results": res}
    if a.out_json:
        with open(a.out_json, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=1)
    if a.out_md:
        with open(a.out_md, "w", encoding="utf-8") as f:
            f.write(table_md(res) + "\n")
    print(json.dumps({k: payload[k] for k in ("operators", "profiles", "summary")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
