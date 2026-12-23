"""Re-read every version floor and candidate, and rewrite the generated block of version_floors.py.

    python tools/evidence/version_floor_refresh.py                      # report what would change
    python tools/evidence/version_floor_refresh.py --write              # rewrite version_floors.py
    python tools/evidence/version_floor_refresh.py --candidates c.txt   # also consider new packages

A candidate line is  ecosystem:package=ADVISORY_ID[+ADVISORY_ID...]@server_id[,server_id...]  : a
package whose exact registry link is a listing in the register, and every malicious-package
record that names it (a later record for a later release must be read too).
Finding candidates (matching the feed against the register) is a separate step.

The decision is version_status.tier_floor with the switch forced on for this process only, so the
table is always ready and version_floors.enabled() alone decides whether anything reads it:
  * a floor starts when the current release is confirmed malicious, or the package was withdrawn
    while malicious
  * it ends when this refresh has read the same current release clean for COOL_OFF_DAYS and no
    named version can still be installed, or the record is withdrawn
  * any reading that cannot be told keeps what was there: nothing starts, nothing ends
Reads public registries and the public OSV export. Writes only version_floors.py, and only with --write.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import version_floors as VF  # noqa: E402
import version_status as VS  # noqa: E402
import version_status_report as REPORT  # noqa: E402

BEGIN = "# BEGIN GENERATED (tools/evidence/version_floor_refresh.py)\n"
END = "# END GENERATED\n"


def _days(today: str, since: str | None) -> int | None:
    try:
        return (_dt.date.fromisoformat(today) - _dt.date.fromisoformat(since)).days if since else None
    except ValueError:
        return None


def decide(entry: dict | None, status: dict, today: str) -> tuple:
    """(new entry or None, what happened). entry is the existing floor, or a candidate with no `since`.

    The cool-off clock is ours, not the publisher's: it starts the day this refresh first reads a
    release clean (entry["clean_since"], for entry["clean_release"]) and restarts whenever the
    current release changes or a read is anything but clean. It never starts before the record's
    own date or the floor's start. A release's publish date plays no part, so pointing "latest" at
    an old release buys nothing."""
    had = bool(entry and entry.get("since"))
    out = dict(entry or {})
    clean_days = None
    if had and status.get("state") == VS.PAST_ONLY and status.get("current_release"):
        if out.get("clean_release") != status["current_release"] or not out.get("clean_since"):
            out.update(clean_release=status["current_release"],
                       clean_since=max(today, out.get("date") or "", out.get("since") or ""))
        clean_days = _days(today, out["clean_since"])
    elif status.get("state") != VS.UNKNOWN:              # an unreadable day neither helps nor restarts
        out.pop("clean_release", None)
        out.pop("clean_since", None)
    before = os.environ.get(VS.ENV_SWITCH)
    os.environ[VS.ENV_SWITCH] = "1"                       # the rule itself, whatever the site's switch says
    try:
        floor = VS.tier_floor(status, VS.FLOOR_TIER if had else None, clean_days)
    finally:
        if before is None:
            del os.environ[VS.ENV_SWITCH]
        else:
            os.environ[VS.ENV_SWITCH] = before
    if not floor:
        return None, ("ended" if had else "not_started")
    mal = [a for a in status.get("advisories") or [] if a["kind"] == VS.MALICIOUS]
    fresh = status.get("state") in (VS.CURRENT_AFFECTED, VS.WITHDRAWN) and status.get("malicious")
    if fresh:
        first = sorted(mal, key=lambda a: a.get("published") or "9")[0]
        out.update(advisory=first["id"], date=first.get("published") or today, state=status["state"], checked=today)
    out.setdefault("since", today)
    what = "kept" if had and fresh else "cooling_off" if clean_days is not None else "held_unread" if had else "started"
    return out, what


def render(floors: dict, lapsed: list) -> str:
    lines = [BEGIN, "FLOORS = {\n"]
    for (eco, pkg), e in sorted(floors.items()):
        ids = "".join(f'"{i}", ' for i in sorted(e.get("server_ids") or ())).rstrip()
        lines += [f'    ("{eco}", "{pkg}"): {{\n',
                  f'        "advisory": "{e["advisory"]}", "date": "{e["date"]}", "state": "{e["state"]}",\n',
                  f'        "since": "{e["since"]}", "checked": "{e["checked"]}",\n',
                  *([f'        "clean_release": "{e["clean_release"]}", "clean_since": "{e["clean_since"]}",\n']
                    if e.get("clean_since") else []),
                  *([f'        "also": ({"".join(repr(i).replace(chr(39), chr(34)) + ", " for i in e["also"]).rstrip()}),\n']
                    if e.get("also") else []),
                  f'        "server_ids": ({ids}),\n', "    },\n"]
    lines += ["}\n", "# Listings whose floor ended at the last refresh: the registry sync revisits them once more.\n",
              "LAPSED_SERVER_IDS: tuple = (" + "".join(f'"{i}", ' for i in sorted(lapsed)).rstrip() + ")\n", END]
    return "".join(lines)


def parse_candidates(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        m = re.fullmatch(r"(npm|pypi):([^=\s]+)=([A-Za-z0-9+-]+)@([0-9a-f,]+)", line)
        if m:
            ids = [i for i in m.group(3).split("+") if i]
            out[(m.group(1), m.group(2))] = {"advisory": ids[0], "server_ids": tuple(m.group(4).split(",")),
                                             **({"also": tuple(ids[1:])} if ids[1:] else {})}
    return out


def refresh(floors: dict, candidates: dict, today: str, status_for=REPORT.status_for) -> tuple:
    new, lapsed, log = {}, [], []
    for key in sorted({*floors, *candidates}):
        entry = dict(floors.get(key) or candidates[key])
        if key in candidates:                              # a re-match may add listings, never drop them
            entry["server_ids"] = tuple(sorted({*entry.get("server_ids", ()), *candidates[key]["server_ids"]}))
            also = tuple(sorted({*entry.get("also", ()), *candidates[key].get("also", ()),
                                 candidates[key]["advisory"]} - {entry["advisory"]}))
            if also:
                entry["also"] = also                       # every record known for the package is read
        try:
            status = status_for(key[0], key[1], [entry["advisory"], *entry.get("also", ())], today)
        except Exception as exc:  # noqa: BLE001 -- an unreadable package keeps what it had
            status = {"state": VS.UNKNOWN, "reason": repr(exc), "advisories": []}
        kept, what = decide(entry, status, today)
        log.append({"package": f"{key[0]}:{key[1]}", "state": status.get("state"),
                    "reason": status.get("reason"), "result": what})
        if kept:
            new[key] = kept
        elif what == "ended":
            lapsed += list(entry.get("server_ids", ()))
    return new, lapsed, log


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--candidates")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    today = _dt.datetime.now(_dt.timezone.utc).date().isoformat()
    candidates = parse_candidates(Path(args.candidates).read_text()) if args.candidates else {}
    new, lapsed, log = refresh(dict(VF.FLOORS), candidates, today)
    for row in log:
        print(json.dumps(row, sort_keys=True))
    if args.write:
        path = ROOT / "version_floors.py"
        text = path.read_text(encoding="utf-8")
        head, rest = text.split(BEGIN, 1)
        path.write_text(head + render(new, lapsed) + rest.split(END, 1)[1], encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
