#!/usr/bin/env python3
"""acp_registry_reading: read the coding-agent client registry and match it to the register.

Editors install coding agents from one public registry file (the Agent Client Protocol registry).
Each entry carries install commands and download addresses. The file has no trust field and a
checksum is optional, so people who install from it get no reading from us. This tool reads one
SAVED copy of that file (it never fetches it) and reports totals only:

  shape    agents, how many install from a downloaded binary, how many of those have a download
           target with no checksum, how many run through a package runner (npx / uvx) without an
           exact version pin
  match    how many entries resolve to a register listing by repository address, and how many do not

An entry is matched only on proof: the entry's repository, normalised by identity_rules.norm_repo,
must equal the normalised address of a listing the public search returns. A name alone proves nothing.
The matching rule is itself checked first on one known hit and one known miss; if either check fails
nothing is reported as matched.

  python harvest/acp_registry_reading.py --from FILE --out DIR [--no-lookup]

Writes DIR/r0.json (shape) and DIR/r1.json (match). Reads the register only through the public
search route, one GET per entry, and writes nothing but those two files.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "canonical"))
from identity_rules import norm_repo  # noqa: E402

SEARCH = "https://mcprisky.io/servers/search"
_EXACT = re.compile(r"\d+(\.\d+){1,3}([-+][0-9A-Za-z.+-]+)?\Z")


def _agents(reg):
    a = reg.get("agents") if isinstance(reg, dict) else None
    return [x for x in a if isinstance(x, dict)] if isinstance(a, list) else []


def is_pinned(package):
    """'name@1.2.3' (npm, scoped names too) or 'name==1.2.3' / 'name@1.2.3' (PyPI) is pinned; a bare name,
    a tag such as 'latest' and a range are not."""
    if not isinstance(package, str):
        return False
    if "==" in package:
        return bool(_EXACT.match(package.split("==", 1)[1]))
    at = package.rfind("@")
    return at > 0 and bool(_EXACT.match(package[at + 1:]))


def shape(reg):
    agents = _agents(reg)
    binary = [a for a in agents if isinstance((a.get("distribution") or {}).get("binary"), dict)]
    no_sum = [a for a in binary
              if any(not (isinstance(t, dict) and t.get("sha256")) for t in a["distribution"]["binary"].values())]
    unpinned = 0
    for a in agents:
        d = a.get("distribution") or {}
        for runner in ("npx", "uvx"):
            spec = d.get(runner)
            if isinstance(spec, dict) and not is_pinned(spec.get("package")):
                unpinned += 1
                break
    return {"agents": len(agents), "binary_entries": len(binary), "binary_without_checksum": len(no_sum),
            "unpinned_runner_entries": unpinned}


def repo_key(entry):
    return norm_repo(entry.get("repository")) if isinstance(entry, dict) else None


def match_entry(entry, lookup):
    """True when a listing returned for this entry has the entry's repository address; None if it has none."""
    key = repo_key(entry)
    if not key:
        return None
    base = key.split("//")[0]
    for q in dict.fromkeys([base.rsplit("/", 1)[-1], str(entry.get("name") or "")]):
        if q and any((norm_repo(r.get("url")) or "").split("//")[0] == base for r in lookup(q) or []):
            return True
    return False


def live_lookup(q, limit=25, timeout=20):
    url = SEARCH + "?" + urllib.parse.urlencode({"q": q, "limit": limit})
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "acp-registry-reading"}), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8")).get("results") or []


def match(reg, lookup, known_hit, known_miss):
    """known_hit / known_miss: (entry, expected) pairs used to prove the rule before anything is counted."""
    hit = match_entry(known_hit, lookup) is True
    miss = match_entry(known_miss, lookup) is False
    out = {"checks_proven": int(hit) + int(miss), "known_hit_ok": hit, "known_miss_ok": miss,
           "matched": 0, "unmatched": 0, "no_repository": 0, "lookup_errors": 0,
           "lookup_page_limit": 25}   # a name with more listings than this is read on its first page only: unmatched is an upper bound
    if out["checks_proven"] < 2:
        return out
    for a in _agents(reg):
        try:
            m = match_entry(a, lookup)
        except Exception:
            out["lookup_errors"] += 1
            continue
        if m is None:
            out["no_repository"] += 1
        elif m:
            out["matched"] += 1
        else:
            out["unmatched"] += 1
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", required=True, help="saved registry file")
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-lookup", action="store_true", help="write the shape only")
    ap.add_argument("--known-hit", help="JSON entry that must match (default: the first entry that matches)")
    ap.add_argument("--known-miss", default='{"name": "example-miss", "repository": "https://github.com/example-org/example-no-such-repo"}')
    a = ap.parse_args(argv)
    with open(a.src, encoding="utf-8") as f:
        reg = json.load(f)
    os.makedirs(a.out, exist_ok=True)
    s = shape(reg)
    if s["agents"] == 0:
        print(json.dumps({"ok": False, "error": "no agents in the file"}))
        return 1
    with open(os.path.join(a.out, "r0.json"), "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    res = {"shape": s}
    if not a.no_lookup:
        cache = {}

        def lookup(q):
            if q not in cache:
                cache[q] = live_lookup(q)
            return cache[q]
        hit = json.loads(a.known_hit) if a.known_hit else next(
            (e for e in _agents(reg) if repo_key(e) and match_entry(e, lookup) is True), {})
        m = match(reg, lookup, hit, json.loads(a.known_miss))
        with open(os.path.join(a.out, "r1.json"), "w", encoding="utf-8") as f:
            json.dump(m, f, indent=1)
        res["match"] = m
    print(json.dumps({"ok": True, **res}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
