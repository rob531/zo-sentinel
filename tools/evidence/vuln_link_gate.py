#!/usr/bin/env python3
"""May a scheduled advisory-link write go ahead? Reads files, decides, writes nothing to any database.

  --would-add F   would_add.jsonl from vuln_link_dry_run.py
  --effects F     JSON lines, one per listing that would gain a link:
                  server_id, shown_before, shown_after, judge_decision (true when the rating judge has
                  decided that listing's rating)
  --hold F        listings that take no link until someone removes them from this file (one id a line)
  --day-log F     JSON lines of earlier writes: {"day": "YYYY-MM-DD", "shown_changes": n}
  --day D         the UTC day of this run (default: today)
  --hold-shown-changes   also hold every listing whose shown rating would change (the scheduled
                  run uses this: it writes only links that change nothing a visitor sees)
  --out DIR       decision.json, hold.txt (what to pass to vuln_link_apply.py --hold-servers) and
                  packet.jsonl (the rows for the rating judge)

The limits are the rating judge's (2 January 2027):

  * a listing that would leave Critical, a listing with a judge decision, and a listing whose effect
    is not known take no link: they are held and go to the judge as a packet; the rest may be written;
  * if the write, with those held, would bring the shown-rating changes of the UTC day above 25,
    nothing is written and the whole run goes to the judge.

Exit code 0: decision "write" or "nothing_to_write". Exit code 3: "pause". This tool never writes a
link; the caller runs vuln_link_apply.py only on "write", with --hold-servers DIR/hold.txt.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DAY_LIMIT = 25
CRITICAL = "CRITICAL"


def _tier(value) -> str:
    return str(value or "").strip().upper()


def decide(would_add: list, effects: list, hold=(), changed_today: int = 0, hold_shown_changes: bool = False) -> dict:
    """The decision for one run. Pure: same rows in, same answer out."""
    gaining: dict = {}
    for row in would_add:
        gaining[row["server_id"]] = gaining.get(row["server_id"], 0) + 1
    effect = {e["server_id"]: e for e in effects}
    standing = {h for h in hold if h}
    packet, held = [], set(standing & set(gaining))
    for sid in sorted(set(gaining) - standing):
        e = effect.get(sid)
        if e is None:
            why = "effect_not_known"
        elif e.get("judge_decision"):
            why = "judge_decision"
        elif _tier(e.get("shown_before")) == CRITICAL and _tier(e.get("shown_after")) != CRITICAL:
            why = "leaves_critical"
        elif hold_shown_changes and _tier(e.get("shown_before")) != _tier(e.get("shown_after")):
            why = "shown_change"
        else:
            continue
        held.add(sid)
        packet.append({"server_id": sid, "why": why, "links": gaining[sid],
                       "shown_before": (e or {}).get("shown_before"), "shown_after": (e or {}).get("shown_after")})
    writable = sorted(set(gaining) - held)
    changes = [sid for sid in writable if _tier(effect[sid].get("shown_before")) != _tier(effect[sid].get("shown_after"))]
    links = sum(gaining[s] for s in writable)
    out = {"schema": "vuln-link-gate/1", "limit_shown_changes_a_day": DAY_LIMIT,
           "links_in_dry_run": len(would_add), "links_to_write": links, "listings_to_write": len(writable),
           "links_held": len(would_add) - links, "hold_servers": sorted(held),
           "held_by_this_run": [p["server_id"] for p in packet], "shown_changes_this_run": len(changes),
           "shown_changes_earlier_today": changed_today, "packet": packet}
    if changed_today + len(changes) > DAY_LIMIT:
        out["decision"] = "pause"
        out["reason"] = "shown-rating changes of the day would pass the limit"
        out["packet"] = packet + [{"server_id": sid, "why": "shown_change", "links": gaining[sid],
                                   "shown_before": effect[sid].get("shown_before"),
                                   "shown_after": effect[sid].get("shown_after")} for sid in changes]
    elif not links:
        out["decision"] = "nothing_to_write"
    else:
        out["decision"] = "write"
    return out


def _rows(path):
    if not path or not path.exists():
        return []
    with path.open(encoding="utf-8-sig") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _ids(path):
    if not path or not path.exists():
        return []
    return [l.strip() for l in path.read_text(encoding="utf-8-sig").splitlines()
            if l.strip() and not l.startswith("#")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--would-add", type=Path, required=True)
    ap.add_argument("--effects", type=Path, required=True)
    ap.add_argument("--hold", type=Path)
    ap.add_argument("--day-log", type=Path)
    ap.add_argument("--day")
    ap.add_argument("--hold-shown-changes", action="store_true")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    out = a.out.resolve()
    if out == ROOT or ROOT in out.parents:
        print("refusing to write inside the checkout", file=sys.stderr)
        return 2
    day = a.day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    earlier = sum(int(r.get("shown_changes") or 0) for r in _rows(a.day_log) if r.get("day") == day)
    got = decide(_rows(a.would_add), _rows(a.effects), _ids(a.hold), earlier, a.hold_shown_changes)
    got["day"] = day
    out.mkdir(parents=True, exist_ok=True)
    packet = got.pop("packet")
    (out / "decision.json").write_text(json.dumps(got, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    (out / "hold.txt").write_text("".join(s + "\n" for s in got["hold_servers"]), encoding="utf-8")
    (out / "packet.jsonl").write_text("".join(json.dumps(p, sort_keys=True) + "\n" for p in packet), encoding="utf-8")
    print(json.dumps({k: got[k] for k in ("decision", "links_to_write", "links_held", "shown_changes_this_run")},
                     sort_keys=True))
    return 3 if got["decision"] == "pause" else 0


if __name__ == "__main__":
    raise SystemExit(main())
