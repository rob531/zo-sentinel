#!/usr/bin/env python3
"""Count how many repository advisories reach the Versions answers, and why the rest do not.

    python tools/evidence/repo_advisory_coverage.py --advisories repo_advisories.json [--out DIR]

Read-only. The advisories file is the report repo_advisory_reader.py writes (outside the checkout).
This compares each critical or high advisory's packages with app/version_ratings.json and runs the
advisory's version range through the existing rules in version_status.py (the ones version_ratings.py
uses), so every misfit has a reason. It writes no rating, moves no tier, contacts nobody and edits
neither input. An advisory never floors a rating; this only says which advisories the Versions file
cannot show yet. Text read from an advisory is data: names, ids and ranges are taken from it, nothing
in it is run.

Reasons, one per advisory x package row:
  covered                  the package has a row and the advisory id is on one of its releases
  id_not_on_record         the package has a row, the advisory id is not on it
  package_not_in_file      the package is not in app/version_ratings.json
  ecosystem_not_supported  the Versions file only holds npm and pypi
  range_unparseable        the vulnerable range could not be read into version bounds
Each readable row also carries `rules`: agree, rules_cannot_tell (the rules cannot place a version of
the range) or rules_mismatch (the rules do not name the range's lower bound, or do name the patched
release, so the advisory as published would be read wrongly). Those are what a fix must settle first.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Optional

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT),):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import version_status as VS  # noqa: E402

VERSIONS = ROOT / "app" / "version_ratings.json"
SEVERE = ("critical", "high")
ECOSYSTEMS = {"npm": "npm", "pip": "pypi", "pypi": "pypi"}
REASONS = ("covered", "id_not_on_record", "package_not_in_file", "ecosystem_not_supported", "range_unparseable")
RULES = ("agree", "rules_cannot_tell", "rules_mismatch")
_TERM = re.compile(r"^(>=|<=|>|<|=)\s*([0-9A-Za-z][0-9A-Za-z.+_-]{0,40})$")
_ID = re.compile(r"[A-Za-z0-9-]{4,40}")


def parse_range(text: Any) -> Optional[list]:
    """GitHub's "vulnerable_version_range" ('>= 0.2.0, <= 0.6.0', '< 1.2', '= 0.1.0') as terms
    [(op, version)], or None when it is not that shape."""
    if not isinstance(text, str) or not text.strip():
        return None
    terms = []
    for part in re.split(r"\s*,\s*|\s+and\s+|\s+(?=[<>=])", text.strip(), flags=re.I):
        m = _TERM.match(part.strip())
        if not m:
            return None
        terms.append((m.group(1), re.sub(r"^[vV](?=\d)", "", m.group(2))))
    return terms if 1 <= len(terms) <= 2 else None


def osv_advisory(adv_id: str, eco: str, name: str, terms: list) -> dict:
    """The advisory in the shape version_status.affects reads. An exact '= v' is a version list."""
    entry: dict = {"package": {"ecosystem": eco, "name": name}}
    if len(terms) == 1 and terms[0][0] == "=":
        entry["versions"] = [terms[0][1]]
        return {"id": adv_id, "affected": [entry]}
    events = []
    for op, v in terms:
        if op in (">=", ">"):
            events.append({"introduced": v})
        elif op == "<":
            events.append({"fixed": v})
        elif op == "<=":
            events.append({"last_affected": v})
        elif op == "=":
            return {"id": adv_id, "affected": [{**entry, "versions": [v]}]}
    if not any("introduced" in e for e in events):
        events.insert(0, {"introduced": "0"})
    entry["ranges"] = [{"type": "ECOSYSTEM", "events": events}]
    return {"id": adv_id, "affected": [entry]}


def _rules_check(adv: dict, eco: str, name: str, terms: list, patched: str) -> Optional[str]:
    """None when the existing rules agree with the range, else the reason."""
    lows = [v for op, v in terms if op in (">=", "=")]
    probe = lows[0] if lows else None
    if probe is not None:
        hit = VS.affects(adv, eco, name, probe)
        if hit is None:
            return "rules_cannot_tell"
        if hit is not True:
            return "rules_mismatch"
    if patched:
        hit = VS.affects(adv, eco, name, patched)
        if hit is None:
            return "rules_cannot_tell"
        if hit is not False:
            return "rules_mismatch"
    return None


def _record_ids(packages: Mapping) -> dict:
    out: dict = {}
    for key, rec in packages.items():
        ids = set()
        for entry in (rec or {}).get("versions") or []:
            for ref in entry.get("advisories") or []:
                if isinstance(ref, Mapping) and isinstance(ref.get("id"), str):
                    ids.add(ref["id"])
        out[key] = ids
    return out


def classify(advisories: list, packages: Mapping) -> list:
    """One row per critical/high advisory x package: {advisory, package, ecosystem, reason}."""
    held = _record_ids(packages)
    rows = []
    for adv in advisories:
        if not isinstance(adv, Mapping) or str(adv.get("severity")).lower() not in SEVERE or adv.get("withdrawn"):
            continue
        adv_id = str(adv.get("id") or "")
        pkgs = [p for p in adv.get("packages") or [] if isinstance(p, Mapping)] or [{}]
        for p in pkgs:
            raw_eco, name = str(p.get("ecosystem") or ""), str(p.get("name") or "")
            eco = ECOSYSTEMS.get(raw_eco.lower())
            row = {"advisory": adv_id, "package": name, "ecosystem": raw_eco, "reason": ""}
            rows.append(row)
            if eco is None or not name:
                row["reason"] = "ecosystem_not_supported"
                continue
            terms = parse_range(p.get("vulnerable"))
            if not _ID.fullmatch(adv_id) or terms is None:
                row["reason"] = "range_unparseable"
                continue
            bad = _rules_check(osv_advisory(adv_id, eco, name, terms), eco, name, terms,
                               re.sub(r"^[vV](?=\d)", "", str(p.get("patched") or "").strip()))
            row["rules"] = bad or "agree"
            key = f"{eco}:{name}"
            if key not in held:
                row["reason"] = "package_not_in_file"
            elif adv_id not in held[key]:
                row["reason"] = "id_not_on_record"
            else:
                row["reason"] = "covered"
    return rows


def summarize(advisories: list, rows: list, packages: Mapping) -> dict:
    """advisories_missing counts critical/high advisories with no covered package row."""
    by_adv: dict = {}
    for r in rows:
        by_adv.setdefault(r["advisory"], []).append(r["reason"])
    missing = sorted(a for a, rs in by_adv.items() if "covered" not in rs)
    held = sum(1 for a, rs in by_adv.items() if "covered" in rs)
    reasons = Counter(r["reason"] for r in rows)
    rules = Counter(r["rules"] for r in rows if "rules" in r)
    return {"schema": "repo_advisory_coverage/1", "critical_high_advisories": len(by_adv),
            "advisories_covered": held, "advisories_missing": len(missing),
            "versions_file_packages": len(packages),
            "reasons": {k: reasons.get(k, 0) for k in REASONS},
            "rules": {k: rules.get(k, 0) for k in RULES}, "missing_ids": missing,
            "note": "Report only. No rating moved. An advisory never floors a rating."}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--advisories", required=True, type=Path)
    ap.add_argument("--versions", type=Path, default=VERSIONS)
    ap.add_argument("--out", type=Path, help="write misfits.json here (outside the checkout)")
    a = ap.parse_args(argv)
    try:
        advisories = json.loads(a.advisories.read_text(encoding="utf-8"))["advisories"]
        packages = json.loads(a.versions.read_text(encoding="utf-8"))["packages"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"cannot read inputs: {e}", file=sys.stderr)
        return 2
    rows = classify(advisories, packages)
    summary = summarize(advisories, rows, packages)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "misfits.json").write_text(json.dumps({**summary, "rows": [r for r in rows if r["reason"] != "covered"]},
                                                       indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
