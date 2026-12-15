#!/usr/bin/env python3
"""Which scheduled lane actually ships an image to Fly prod (app `mcplookup`)?

WHY THIS EXISTS (FU-1840 / FU-1842, 2026-12-14..15). A fire-eligible Class-A cut
(d9de090c, rate ceiling CLEAR, fire_gate SAFE, bootproof PROVEN) was DEFERRED by
prod-drift-sentinel to "the healthy scheduled owner ZoLaneCron_DeployRuntime @09:00Z,
which fires carrying origin/main". That owner runs lane `deploy-runtime-from-main`,
whose job is `ops/host/safe_ff.sh` over the ZoComputer bus: it fast-forwards the Zo
runtime checkout. It never runs `deploy_prod.ps1` / `flyctl deploy`, so it can never
move Fly prod. The deferral therefore shipped nothing, and the next sentinel slot
read the same "owner" and deferred again. Nothing in code ever routed prod fires to
that lane -- the routing was a prose belief copied between lane notes.

This tool makes the question mechanical: map each `ZoLaneCron_*` task to its lane
slug, read that lane's SKILL.md, and call the lane a FLY DEPLOYER only if its
procedure carries a Fly deploy command. Read-only, $0, idempotent.

    python tools/fly_fire_owner.py --list
    python tools/fly_fire_owner.py --check ZoLaneCron_DeployRuntime   # rc 1 = NOT a Fly deployer
    python tools/fly_fire_owner.py --check prod-drift-sentinel        # rc 0 = Fly deployer

Exit codes for --check: 0 = reaches Fly, 1 = does NOT reach Fly (deferring a
fire-eligible cut to it ships nothing), 2 = UNKNOWN (task/SKILL unreadable).
UNKNOWN is never "reaches Fly".
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys

SKILL_ROOT = pathlib.Path(
    os.environ.get("ZO_SKILLS_ROOT", "").strip() or r"D:\zo\Zocomputer Agents\_scheduled"
)

# A lane reaches Fly only if its procedure carries one of these deploy commands.
FLY_DEPLOY_MARKERS = (
    re.compile(r"deploy_prod\.ps1", re.I),
    re.compile(r"\bfly(?:ctl)?\s+deploy\b", re.I),
)
_LANE_ARG = re.compile(r"--lane\s+[\"']?([A-Za-z0-9_.\-]+)")


def lane_from_args(text: str) -> str | None:
    """The `--lane <slug>` a lane_cron task action launches, or None."""
    m = _LANE_ARG.search(text or "")
    return m.group(1) if m else None


# A mention inside a prohibition is not a procedure: deploy-runtime-from-main's SKILL says
# "ESCALATE ONLY: flyctl deploy or any Fly prod write" -- that lane must read NOT-FLY.
_PROHIBITION = re.compile(r"ESCALATE|HELD|\bnever\b|\bdo not\b|\bMUST NOT\b|\bforbidden\b", re.I)
_WINDOW = 160


def skill_reaches_fly(skill_text: str) -> bool:
    text = skill_text or ""
    for p in FLY_DEPLOY_MARKERS:
        for m in p.finditer(text):
            line_start = text.rfind("\n", 0, m.start()) + 1
            line_end = text.find("\n", m.end())
            line_end = len(text) if line_end < 0 else line_end
            ctx = (text[max(line_start, m.start() - _WINDOW):m.start()] + " "
                   + text[m.end():min(line_end, m.end() + _WINDOW)])
            if not _PROHIBITION.search(ctx):
                return True
    return False


def read_skill(slug: str, root: pathlib.Path = SKILL_ROOT) -> str | None:
    p = root / slug / "SKILL.md"
    try:
        return p.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None


def list_lane_tasks() -> list[dict]:
    """[{task, lane}] for every scheduled task whose action launches a lane."""
    ps = (
        "Get-ScheduledTask | ForEach-Object { $t=$_; $t.Actions | ForEach-Object { "
        "[pscustomobject]@{task=$t.TaskName; state=[string]$t.State; "
        "args=([string]$_.Execute + ' ' + [string]$_.Arguments)} } } | ConvertTo-Json -Compress"
    )
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
        capture_output=True, text=True, timeout=120,
    ).stdout.strip()
    rows = json.loads(out) if out else []
    if isinstance(rows, dict):
        rows = [rows]
    res = []
    for r in rows:
        lane = lane_from_args(r.get("args", ""))
        if lane:
            res.append({"task": r["task"], "state": r.get("state"), "lane": lane})
    return res


def classify(rows: list[dict], root: pathlib.Path = SKILL_ROOT) -> list[dict]:
    out = []
    for r in rows:
        text = read_skill(r["lane"], root)
        verdict = "UNKNOWN" if text is None else ("FLY" if skill_reaches_fly(text) else "NOT-FLY")
        out.append({**r, "verdict": verdict})
    return out


def check(name: str, rows: list[dict]) -> tuple[int, str]:
    """rc 0 FLY / 1 NOT-FLY / 2 UNKNOWN for a task name or lane slug."""
    hits = [r for r in rows if name in (r["task"], r["lane"])]
    if not hits:
        return 2, f"UNKNOWN: no scheduled lane task or lane slug named {name!r}"
    vs = {h["verdict"] for h in hits}
    who = ", ".join(f"{h['task']}->{h['lane']}" for h in hits)
    if "FLY" in vs:
        return 0, f"FLY DEPLOYER: {who} carries a Fly deploy command"
    if "UNKNOWN" in vs:
        return 2, f"UNKNOWN: {who} -- SKILL.md unreadable; UNKNOWN is never 'reaches Fly'"
    return 1, (f"NOT A FLY DEPLOYER: {who} never runs deploy_prod.ps1/flyctl deploy. "
               "Deferring a fire-eligible cut to it ships NOTHING to Fly prod.")


def owner_line(rows: list[dict] | None = None) -> str:
    """One line for fire_gate: who can actually fire. Never raises."""
    try:
        rows = classify(rows if rows is not None else list_lane_tasks())
        fly = sorted({r["lane"] for r in rows
                      if r["verdict"] == "FLY" and r.get("state") != "Disabled"})
        return ("fire owner: Fly deployers among scheduled lanes = "
                f"{fly or 'NONE FOUND'}. A SAFE verdict with authority ALLOWED + rate CLEAR "
                "is fired by one of THESE; deferring to any other lane ships nothing "
                "(check: tools/fly_fire_owner.py --check <task|lane>).")
    except Exception as exc:  # noqa: BLE001
        return f"fire owner: UNKNOWN ({exc.__class__.__name__}) -- run tools/fly_fire_owner.py --list"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--list", action="store_true")
    g.add_argument("--check", metavar="TASK_OR_LANE")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    try:
        rows = classify(list_lane_tasks())
    except Exception as exc:  # noqa: BLE001
        print(f"UNKNOWN: could not enumerate scheduled tasks: {exc}")
        return 2
    if a.list:
        if a.json:
            print(json.dumps(rows, indent=1))
        else:
            for r in sorted(rows, key=lambda r: (r["verdict"], r["task"])):
                print(f"{r['verdict']:8} {r['task']} -> {r['lane']} ({r['state']})")
        return 0
    rc, msg = check(a.check, rows)
    print(msg)
    return rc


if __name__ == "__main__":
    sys.exit(main())
