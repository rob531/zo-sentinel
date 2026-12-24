"""Rebuild app/compromised_versions.json from public advisories and the package registries.

    python tools/advisories/refresh_compromised_versions.py            # dry run, prints what would change
    python tools/advisories/refresh_compromised_versions.py --write    # rewrite the file
    python tools/advisories/refresh_compromised_versions.py --names names.txt   # also report candidates

Sources: the OpenSSF malicious-packages repository (OSV records, which carry the GitHub advisories)
and the npm / PyPI registry record of each package. Read-only: no database, no threat table.

Two lists, on purpose:

* "reviewed" in the JSON file is the set of packages a person has confirmed are genuine projects that
  had releases hijacked. Only these are published. Their versions, removal state and current version
  are refreshed on every run, so a new advisory for a reviewed package appears by itself.
* --names takes other package keys ("npm:<name>", one per line), for example every npm package in the
  register. Any of them with an advisory is printed as a candidate and is NOT written: a package
  built to do harm can also publish a later "clean" release, so a person adds it to "reviewed" first.

A reviewed package is dropped from the output, with a printed reason, when it no longer qualifies:
no advisory naming exact versions, no current release, a current release the advisory names, or a
current release that is only npm's "-security" placeholder. Ranges in a record are ignored on purpose:
some merged records carry a blanket "introduced 0" range beside the exact versions.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "app" / "compromised_versions.json"
FEED = "https://github.com/ossf/malicious-packages.git"
KEY = re.compile(r"^(npm|pypi):((?:@[a-z0-9._~-]+/)?[a-z0-9._~-]+)$")


def norm_key(key: str) -> str:
    """Lower-case; for PyPI also PEP 503 (runs of - _ . become one -), as app.compromised_versions does."""
    eco, _, name = key.strip().lower().partition(":")
    return f"{eco}:{re.sub(r'[-_.]+', '-', name) if eco == 'pypi' else name}"


def _vkey(v: str):
    return [int(p) if p.isdigit() else -1 for p in re.split(r"[.+_-]", v)], v


def clone_feed(dest: Path) -> Path:
    subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", "--depth", "1", FEED, str(dest)],
                   check=True, timeout=900)
    return dest


def advisory_paths(feed: Path) -> dict:
    out = subprocess.run(["git", "-C", str(feed), "ls-tree", "-r", "--name-only", "HEAD", "osv/malicious/npm",
                          "osv/malicious/pypi"], check=True, capture_output=True, text=True, timeout=600).stdout
    by = {}
    for p in out.splitlines():
        m = re.match(r"osv/malicious/(npm|pypi)/(.+)/(MAL-[0-9-]+)\.json$", p)
        if m:
            by.setdefault(norm_key(f"{m.group(1)}:{m.group(2)}"), []).append(p)
    return by


def read_advisories(feed: Path, paths: list) -> list:
    recs = []
    for p in paths:
        raw = subprocess.run(["git", "-C", str(feed), "show", f"HEAD:{p}"], check=True, capture_output=True,
                             text=True, timeout=120).stdout
        j = json.loads(raw)
        versions = sorted({v for a in j.get("affected", []) for v in a.get("versions", [])}, key=_vkey)
        refs = [r.get("url") for r in j.get("references", []) if str(r.get("url", "")).startswith("https://")]
        recs.append({"id": j["id"], "published": str(j.get("published", ""))[:10], "versions": versions,
                     "references": list(dict.fromkeys(refs))[:4]})
    return recs


def registry_state(key: str) -> dict:
    eco, name = key.split(":", 1)
    url = ("https://registry.npmjs.org/" + urllib.parse.quote(name, safe="@") if eco == "npm"
           else f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json")
    req = urllib.request.Request(url, headers={"User-Agent": "advisory-refresh/1", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            j = json.loads(r.read(60_000_000))
    except Exception as e:  # a missing package is a normal answer here
        return {"current": None, "published": [], "error": str(e)[:80]}
    if eco == "npm":
        return {"current": (j.get("dist-tags") or {}).get("latest"), "published": list(j.get("versions") or {})}
    # A yanked release still installs when pinned, so it counts as published; the current release is
    # the registry's own answer only if it still has a file that is not yanked.
    releases = j.get("releases") or {}
    current = (j.get("info") or {}).get("version")
    if not any(not f.get("yanked") for f in releases.get(current) or []):
        current = None
    return {"current": current, "published": [v for v, files in releases.items() if files]}


def build_entry(recs: list, reg: dict):
    """(entry, None) for a package that qualifies, else (None, reason)."""
    recs = [r for r in recs if r["versions"]]
    if not recs:
        return None, "no advisory names exact versions"
    versions = sorted({v for r in recs for v in r["versions"]}, key=_vkey)
    if not reg.get("current"):
        return None, "no current release on the registry"
    if str(reg["current"]).endswith("-security"):
        return None, "the current release is the registry's security placeholder, not a clean release"
    if reg["current"] in versions:
        return None, "the current release is one the advisory names"
    first = min(recs, key=lambda r: (r["published"], r["id"]))
    return {"versions": versions, "advisory": first["id"], "published": first["published"],
            "other_advisories": sorted(r["id"] for r in recs if r["id"] != first["id"]),
            "references": list(dict.fromkeys(u for r in recs for u in r["references"]))[:4],
            "removed": not any(v in reg["published"] for v in versions),
            "current_version": reg["current"]}, None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--feed", help="existing clone of the advisory repository (default: a fresh temporary clone)")
    ap.add_argument("--names", help="file of extra package keys to report as candidates, never written")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)

    out = Path(a.out)
    old = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"reviewed": [], "packages": {}}
    reviewed = sorted({k for k in map(norm_key, old.get("reviewed", [])) if KEY.match(k)})
    with tempfile.TemporaryDirectory() as tmp:
        feed = Path(a.feed) if a.feed else clone_feed(Path(tmp) / "feed")
        paths = advisory_paths(feed)
        packages = {}
        for k in reviewed:
            entry, why = build_entry(read_advisories(feed, paths.get(k, [])), registry_state(k))
            if entry:
                packages[k] = entry
                if entry != old.get("packages", {}).get(k):
                    print(f"changed  {k}: {', '.join(entry['versions'])} current {entry['current_version']}")
            else:
                print(f"dropped  {k}: {why}")
        if a.names:
            extra = {norm_key(l) for l in Path(a.names).read_text(encoding="utf-8").splitlines() if l.strip()}
            for k in sorted(k for k in extra if KEY.match(k) and k not in reviewed and k in paths):
                recs = read_advisories(feed, paths[k])
                print(f"candidate {k}: {', '.join(r['id'] for r in recs)} (review before adding to 'reviewed')")
    new = {"checked": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
           "source": "OpenSSF malicious-packages (OSV) and the package registries",
           "reviewed": reviewed, "packages": packages}
    if a.write:
        out.write_text(json.dumps(new, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {out} ({len(packages)} of {len(reviewed)} reviewed packages)")
    else:
        print(f"dry run: {len(packages)} of {len(reviewed)} reviewed packages qualify; --write to save")
    return 0


if __name__ == "__main__":
    sys.exit(main())
