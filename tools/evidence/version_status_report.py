"""Report-only collector for version_status: reads public registries and advisories, prints JSON lines.

    python tools/evidence/version_status_report.py npm:@postman/postman-mcp-server=MAL-2025-190909 ...
    python tools/evidence/version_status_report.py --file packages.txt

Each argument is ecosystem:package, optionally followed by =ADVISORY_ID[,ADVISORY_ID...]. Advisory
records are read by id from the public OSV export (osv-vulnerabilities.storage.googleapis.com), and
releases from registry.npmjs.org or pypi.org. Writes nothing but stdout, touches no database, and
is not scheduled. Finding the advisories for a package by name is a separate step (the OSV query
API or the per-ecosystem export): this tool takes the ids as given.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import version_status as VS  # noqa: E402

OSV_EXPORT = "https://osv-vulnerabilities.storage.googleapis.com/{eco}/{id}.json"
UA = {"User-Agent": "version-status-report/1"}


def _get(url: str):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as resp:  # noqa: S310
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


NPM_PLACEHOLDER = "security holding package"


_HOLDER_VERSION = re.compile(r"^0\.0\.[01]-(security|stage)(\.\d+)?$")


def _npm_holder(version: str, meta: dict) -> bool:
    """A release npm itself published to hold a removed package's name."""
    if NPM_PLACEHOLDER in str(meta.get("description") or "").lower():
        return True
    user = meta.get("_npmUser")
    return bool(_HOLDER_VERSION.match(version)) and isinstance(user, dict) and user.get("name") == "npm"


def releases(ecosystem: str, package: str) -> dict:
    """{latest, installable, ever_published, also_current, registry_removed, repository}, or {} if absent."""
    if ecosystem == "npm":
        doc = _get("https://registry.npmjs.org/" + urllib.parse.quote(package, safe="@"))
        if not doc:
            return {}
        versions = doc.get("versions") or {}
        # npm replaces removed malware with holding releases of its own ("0.0.1-security", and a
        # "0.0.0-stage" step before it): they are not releases of the package
        holders = {v for v, meta in versions.items() if _npm_holder(v, meta or {})}
        tags = {k: v for k, v in (doc.get("dist-tags") or {}).items() if v not in holders}
        ever = [k for k in (doc.get("time") or {})
                if k not in ("created", "modified", "unpublished") and k not in holders]
        repo = doc.get("repository")
        return {"latest": tags.get("latest"), "installable": [v for v in versions if v not in holders],
                "ever_published": ever, "also_current": sorted(set(tags.values()) - {tags.get("latest")}),
                "registry_removed": bool(holders) and len(holders) == len(versions),
                "latest_published": ((doc.get("time") or {}).get(tags.get("latest") or "") or "")[:10] or None,
                "repository": repo.get("url") if isinstance(repo, dict) else repo}
    if ecosystem == "pypi":
        doc = _get(f"https://pypi.org/pypi/{urllib.parse.quote(package)}/json")
        if not doc:
            return {}
        rel = doc.get("releases") or {}
        # a yanked file still downloads when pinned, so it stays installable; deleted releases vanish
        latest = (doc.get("info") or {}).get("version")
        uploaded = sorted(f.get("upload_time") or "" for f in rel.get(latest) or [])
        return {"latest": latest, "installable": [v for v, f in rel.items() if f],
                "ever_published": list(rel), "repository": None,
                "latest_published": (uploaded[0][:10] or None) if uploaded else None}
    raise ValueError(f"unsupported ecosystem: {ecosystem}")


def status_for(ecosystem: str, package: str, advisory_ids: list, today: str) -> dict:
    advisories, missing = [], []
    for aid in advisory_ids:
        doc = _get(OSV_EXPORT.format(eco=VS.ECOSYSTEMS[ecosystem], id=aid))
        (advisories if doc else missing).append(doc or aid)
    rel = releases(ecosystem, package)
    out = VS.listing_status(ecosystem, package, rel.get("latest"), rel.get("installable"),
                            rel.get("ever_published"), advisories, observed_at=today,
                            also_current=rel.get("also_current"),
                            registry_removed=bool(rel.get("registry_removed")))
    if missing:
        out["advisories_not_found"] = missing
        if not out["malicious"]:                             # a firm finding stands; anything else is doubt
            out["state"], out["reason"] = VS.UNKNOWN, "advisory_not_found"
    out["repository"] = rel.get("repository")
    out["current_release_published"] = rel.get("latest_published")
    out["note"] = VS.page_note(out)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("packages", nargs="*")
    ap.add_argument("--file", help="one ecosystem:package[=IDS] per line; # starts a comment")
    args = ap.parse_args(argv)
    items = list(args.packages)
    if args.file:
        items += [ln.split("#", 1)[0].strip() for ln in Path(args.file).read_text().splitlines()]
    today = _dt.datetime.now(_dt.timezone.utc).date().isoformat()
    for item in filter(None, items):
        spec, _, ids = item.partition("=")
        ecosystem, _, package = spec.partition(":")
        try:
            row = status_for(ecosystem.lower(), package, [i for i in ids.split(",") if i], today)
        except Exception as exc:  # noqa: BLE001 -- one unreadable package must not stop the report
            row = {"ecosystem": ecosystem, "package": package, "state": VS.UNKNOWN, "error": repr(exc)}
        print(json.dumps(row, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
