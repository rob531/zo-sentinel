"""Rewrite the generated block of decided_rating_changes.py from the rating-change gate's table.

    python tools/evidence/decided_changes_import.py --table decided_rating_changes.json           # report only
    python tools/evidence/decided_changes_import.py --table decided_rating_changes.json --write   # rewrite the block

The table is written by zo-fleet-tools rating_change_gate.py. Only its "entries" are read: while the
gate's switch is off that list is empty, and so is the block. A row is taken only when it is one
GitHub repository moved on our own review, with a file link that holds the commit it was read at and
a verbatim marker. A raise to CRITICAL goes to DECIDED; any other movement goes to DECIDED_TIERS,
which has its own switch. Every other row is listed as "not published from here" and changes nothing. Reads one file, writes only decided_rating_changes.py and only with --write.
No network, no database.
"""
from __future__ import annotations

import argparse
import json
import pprint
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BEGIN = "# BEGIN GENERATED (tools/evidence/decided_changes_import.py)\n"
END = "# END GENERATED\n"
TABLE_SCHEMA = "decided-rating-changes/0.1"
OWN_BASES = ("own_code_read", "two_sided_review")
BANNED = ("malicious", "malware", "compromised", "backdoor")   # never in our own voice on a page
TIERS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
_REPO = re.compile(r"^github:([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100})$")
# An npm package decided from a reading of one published release: the key is "npm:<name>", the pin is
# that release's version and the link is the registry's own code view of it.
_NPM = re.compile(r"^npm:((?:@[a-z0-9~][a-z0-9._~-]*/)?[a-z0-9~][a-z0-9._~-]*)$")
_RELEASE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]{1,40})?$")
_SHA = re.compile(r"^[0-9a-f]{40}$")   # a full commit: own_review_refresh.py reads nothing shorter
_ID = re.compile(r"^[0-9a-f]{8,64}$")
_DECISION = re.compile(r"^RC-[0-9]{8}-[0-9a-f]{10}(-OWN)?$")


def clause(finding: str) -> str:
    """'Its install step runs X.' -> 'its install step runs X' (the page writes 'found that ...')."""
    text = " ".join(finding.split()).rstrip(".")
    return text[:1].lower() + text[1:]


# A listing shown as Unrated still has the scoring model's own tier underneath, and the site applies a
# decided tier only against that tier. The ledger row says old_tier UNRATED, so the tier underneath is
# given here by hand (--model-tier ID=TIER), from the switch's own before-and-after file.
MODEL_TIERS: dict = {}


def entry_from(row) -> tuple:
    """-> (repo key, entry) for a row this site can publish, else (None, why not)."""
    if not isinstance(row, dict):
        return None, "not an object"
    if row.get("old_tier") == "UNRATED":
        under = MODEL_TIERS.get(row.get("server_id"))
        if under not in TIERS:
            return None, "decided while shown as Unrated; the tier underneath was not given (--model-tier)"
        row = dict(row, old_tier=under)
    m = _REPO.match(row.get("locator") or "")
    pkg = None if m else _NPM.match(row.get("locator") or "")
    if not m and not pkg:
        return None, "not a single GitHub repository or npm package"
    tier, old_tier, direction = row.get("tier"), row.get("old_tier"), row.get("direction")
    if tier not in TIERS or old_tier not in TIERS or direction not in ("raise", "lower") \
            or (TIERS.index(tier) > TIERS.index(old_tier)) != (direction == "raise") or tier == old_tier:
        return None, "the tiers and the direction do not describe one movement"
    if row.get("basis") not in OWN_BASES:
        return None, "not our own review (reports and advisories have their own tables)"
    if not (isinstance(row.get("server_id"), str) and _ID.match(row["server_id"])):
        return None, "no usable server id"
    if not (isinstance(row.get("decision_id"), str) and _DECISION.match(row["decision_id"])):
        return None, "no usable decision id"
    day = (row.get("decided_at") or "")[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
        return None, "no decision date"
    finding = row.get("finding")
    if not (isinstance(finding, str) and 20 <= len(finding.strip()) <= 400) \
            or any(w in finding.lower() for w in BANNED) or any(ord(c) < 0x20 or c in "<>" for c in finding):
        return None, "the finding is not a plain sentence this page may show"
    repo = f"{m.group(1)}/{m.group(2)}".lower() if m else f"npm:{pkg.group(1)}"
    for ev in row.get("evidence") or []:
        if not isinstance(ev, dict):
            continue
        url, pinned, marker = ev.get("url"), ev.get("pinned"), ev.get("marker")
        if isinstance(marker, str) and "\n" not in marker and "\r" not in marker:
            marker = marker.strip()     # an indented source line: its trimmed text is still in the file
        if not (isinstance(url, str) and isinstance(pinned, str)):
            continue
        if m:
            linked = bool(_SHA.match(pinned)) and url.lower().startswith(f"https://github.com/{repo}/blob/{pinned}/")
        else:       # the registry's code view of exactly that release, nothing else
            linked = bool(_RELEASE.match(pinned)) and url in (
                f"https://www.npmjs.com/package/{pkg.group(1)}/v/{pinned}",
                f"https://www.npmjs.com/package/{pkg.group(1)}/v/{pinned}?activeTab=code")
        if linked \
                and isinstance(marker, str) and 4 <= len(marker) <= 300 and marker == marker.strip() \
                and "\n" not in marker and "\r" not in marker \
                and not any(c.isspace() or c in "<>\"'" for c in url):
            entry = {"decision_id": row["decision_id"], "server_id": row["server_id"], "date": day,
                     "finding": clause(finding), "url": url, "pinned": pinned, "marker": marker}
            if tier != "CRITICAL":       # DECIDED_TIERS: lowered, or raised below Critical
                entry.update(tier=tier, old_tier=old_tier, direction=direction)
            return repo, entry
    return None, "no evidence link to a file in this repository or release at a pinned commit or version, with a marker"


def build(table) -> tuple:
    """-> (DECIDED dict, ledger head, [(locator, why not)])."""
    if not isinstance(table, dict) or table.get("schema") != TABLE_SCHEMA \
            or not isinstance(table.get("entries"), list) or not isinstance(table.get("live"), bool):
        raise ValueError(f"not a {TABLE_SCHEMA} table")
    if not table["live"] and table["entries"]:
        raise ValueError("the table says it is not live but lists entries")
    decided, tiers, skipped = {}, {}, []
    for row in table["entries"]:
        key, entry = entry_from(row)
        if key is None:
            skipped.append(((row.get("locator") if isinstance(row, dict) else None) or "?", entry))
        elif key in decided or key in tiers:
            first = decided.get(key) or tiers[key]
            if (first.get("old_tier"), first.get("tier")) != (entry.get("old_tier"), entry.get("tier")):
                raise ValueError(f"two rows for {key} that disagree")
            # two listings of one repository, decided the same way: the table is keyed by
            # repository, so the first row already covers both
            skipped.append((row.get("locator") or key, "second listing of a repository already in the table, same change"))
        elif "tier" in entry:
            tiers[key] = entry
        else:
            decided[key] = entry
    head = table.get("ledger_head")
    return decided, tiers, head if isinstance(head, str) and re.match(r"^[0-9a-f]{64}$", head) else None, skipped


def render(decided: dict, tiers: dict, head) -> str:
    def fmt(d):
        return pprint.pformat(dict(sorted(d.items())), width=110, sort_dicts=True)
    return (BEGIN + "DECIDED: dict = " + fmt(decided) + "\nLEDGER_HEAD = " + repr(head)
            + "\nDECIDED_TIERS: dict = " + fmt(tiers) + "\n" + END)


def rewrite(source: str, block: str) -> str:
    a, b = source.index(BEGIN), source.index(END) + len(END)
    return source[:a] + block + source[b:]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--table", required=True)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--module", default=str(ROOT / "decided_rating_changes.py"))
    ap.add_argument("--model-tier", action="append", default=[], metavar="SERVER_ID=TIER",
                    help="the model's own tier under a listing that was decided while shown as Unrated")
    a = ap.parse_args(argv)
    MODEL_TIERS.clear()
    MODEL_TIERS.update(x.split("=", 1) for x in a.model_tier if "=" in x)
    try:
        decided, tiers, head, skipped = build(json.loads(Path(a.table).read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(f"REFUSED, nothing written: {exc}", file=sys.stderr)
        return 3
    for repo, e in sorted(decided.items()):
        print(f"publish  {repo}  CRITICAL  {e['decision_id']}  {e['url']}")
    for repo, e in sorted(tiers.items()):
        print(f"decided tier (own switch)  {repo}  {e['old_tier']} to {e['tier']}  {e['decision_id']}  {e['url']}")
    for locator, why in skipped:
        print(f"not published from here  {locator}: {why}")
    if a.write:
        path = Path(a.module)
        new = rewrite(path.read_text(encoding="utf-8"), render(decided, tiers, head))
        compile(new, str(path), "exec")
        path.write_text(new, encoding="utf-8", newline="\n")
        print(f"wrote {len(decided)} Critical and {len(tiers)} other entr{'y' if len(decided) + len(tiers) == 1 else 'ies'} to {path.name}")
    else:
        print(f"{len(decided)} Critical, {len(tiers)} other tiers, {len(skipped)} not published from here. "
              f"Nothing written (no --write).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
