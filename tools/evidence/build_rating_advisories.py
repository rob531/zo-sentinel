#!/usr/bin/env python3
"""Write rating_advisories.json from the advisory join's hit list.

Input: JSON lines, one per listing, as the tower's advisory join writes them
(server_id, advisories: [{advisory_id, aliases, severity, kind, ecosystem, package,
fixed_in_current, sources, whose}]). `whose` decides the class: rating_advisories.KEEPS keep the
rating; everything else is related. --status takes JSON lines {server_id, status} for the listings
asked about, so "none found" and "could not look up" stay apart. Withdrawn advisories must already be left out.

  python tools/evidence/build_rating_advisories.py --hits hits.jsonl --made-at 2026-12-31T16:07Z

Writes the file beside rating_advisories.py and prints the counts. Deterministic: same input,
same bytes. Undo: git revert the commit that carries the new file.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import rating_advisories as RA  # noqa: E402


# Removed-package name matches whose identity has been looked at and could not be tied to the
# listing from the public record: treated as a name clash from then on (rating judge, 2026-12-31).
# advisory id -> why.
SETTLED_AS_NAME_CLASH = {
    "MAL-2026-11472": "generic template name declared by several unrelated repositories; the registry "
                      "record names no publisher or repository (looked at 2026-12-31)",
}


def record(a: dict) -> dict:
    if a.get("whose") == "name_only_unproven" and str(a.get("advisory_id")) in SETTLED_AS_NAME_CLASH:
        a = dict(a, whose="name_coincidence")
    fixed = a.get("fixed_in_current")
    out = {"id": str(a["advisory_id"]), "package": a.get("package"),
           "fixed_in_current": fixed if isinstance(fixed, bool) else None, "whose": a.get("whose")}
    if a.get("whose") in RA.KEEPS:      # the related ones stay short: they decide nothing
        out.update(aliases=sorted(a.get("aliases") or []), severity=a.get("severity"), kind=a.get("kind"),
                   ecosystem=a.get("ecosystem"), sources=sorted(a.get("sources") or []))
    return out


def build(lines, made_at: str, status_lines=()) -> dict:
    records = {}
    for line in lines:
        if not line.strip():
            continue
        row = json.loads(line)
        own, related = [], []
        for a in row.get("advisories") or []:
            if a.get("withdrawn"):
                continue
            rec = record(a)
            (own if rec["whose"] in RA.KEEPS else related).append(rec)
        if own or related:
            records[str(row["server_id"])] = {"keeps_rating": sorted(own, key=lambda r: r["id"]),
                                              "related": sorted(related, key=lambda r: r["id"])}
    lookup = {}
    for line in status_lines:
        if line.strip():
            r = json.loads(line)
            if r.get("status") in ("none_found", "could_not_look_up") and str(r["server_id"]) not in records:
                lookup[str(r["server_id"])] = r["status"]
    return {"schema": RA.SCHEMA, "made_at": made_at, "lookup": dict(sorted(lookup.items())),
            "sources": ["osv_package", "osv_package_from_manifest", "github_repo_advisory"],
            "note": "A listing absent from this file was not necessarily looked up.",
            "records": dict(sorted(records.items()))}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--hits", type=Path, required=True)
    ap.add_argument("--made-at", required=True)
    ap.add_argument("--status", type=Path)
    ap.add_argument("--out", type=Path, default=RA.DATA)
    a = ap.parse_args(argv)
    doc = build(a.hits.read_text(encoding="utf-8").splitlines(), a.made_at,
                a.status.read_text(encoding="utf-8").splitlines() if a.status else ())
    a.out.write_text(json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n",
                     encoding="utf-8", newline="\n")
    recs = doc["records"].values()
    print(json.dumps({"listings": len(doc["records"]), "keep_rating": sum(1 for r in recs if r["keeps_rating"]),
                      "related_only": sum(1 for r in recs if not r["keeps_rating"]),
                      "none_found": sum(1 for v in doc["lookup"].values() if v == "none_found"),
                      "could_not_look_up": sum(1 for v in doc["lookup"].values() if v == "could_not_look_up")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
