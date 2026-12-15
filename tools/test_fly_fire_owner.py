#!/usr/bin/env python3
"""Two-pole offline test for fly_fire_owner.py (FU-1842).

POLE A: a lane whose SKILL carries deploy_prod.ps1 / flyctl deploy is a FLY deployer.
POLE B: the deploy-runtime-from-main shape (safe_ff over the bus, "Fly app" named only
as topology) is NOT a Fly deployer; an unreadable SKILL / unknown name is UNKNOWN,
never FLY. And fire_gate's owner line never raises.
"""
from __future__ import annotations

import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fly_fire_owner as f  # noqa: E402

FAILS = []


def check(name, got, want):
    ok = got == want
    print(f"  {'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILS.append(name)


SENTINEL = ('python friction.py --spawn "D:\\zo\\_lanes\\prod-drift\\ops\\host\\deploy_prod.ps1" '
            "--tag t --args -Sha x")
RUNTIME = ("deploy latest merged main to the zo-sentinel runtime (refresh_code). "
           "bash /home/workspace/zo_sentinel/ops/host/safe_ff.sh. Tower vs ZoComputer vs "
           "Fly app vs Fly Postgres vs Clerk.\n"
           "ACT-AUTHORITY: run safe_ff.sh. ESCALATE ONLY: flyctl deploy or any Fly prod write.\n"
           "flyctl deploy remains chairman-HELD; this only sharpens the WARN split.")

print("lane_from_args:")
check("plain", f.lane_from_args('cmd /s /c ""python.exe" lane_cron.py --lane deploy-runtime-from-main >> x'),
      "deploy-runtime-from-main")
check("quoted", f.lane_from_args("lane_cron.py --lane 'prod-drift-sentinel'"), "prod-drift-sentinel")
check("none", f.lane_from_args("governance_drift.py"), None)

print("POLE A (reaches Fly):")
check("deploy_prod", f.skill_reaches_fly(SENTINEL), True)
check("flyctl deploy", f.skill_reaches_fly("run `flyctl deploy -a mcplookup`"), True)

print("POLE B (does not reach Fly / unknown):")
check("runtime_ff", f.skill_reaches_fly(RUNTIME), False)
check("flyctl releases is not a deploy", f.skill_reaches_fly("flyctl releases -a mcplookup --json"), False)

with tempfile.TemporaryDirectory() as d:
    root = pathlib.Path(d)
    for slug, text in (("prod-drift-sentinel", SENTINEL), ("deploy-runtime-from-main", RUNTIME)):
        (root / slug).mkdir()
        (root / slug / "SKILL.md").write_text(text, encoding="utf-8")
    rows = f.classify([
        {"task": "ZoLaneCron_ProdDriftSentinel", "state": "Ready", "lane": "prod-drift-sentinel"},
        {"task": "ZoLaneCron_DeployRuntime", "state": "Ready", "lane": "deploy-runtime-from-main"},
        {"task": "ZoLaneCron_Ghost", "state": "Ready", "lane": "no-such-lane"},
    ], root)
    check("check sentinel", f.check("ZoLaneCron_ProdDriftSentinel", rows)[0], 0)
    check("check runtime task", f.check("ZoLaneCron_DeployRuntime", rows)[0], 1)
    check("check runtime slug", f.check("deploy-runtime-from-main", rows)[0], 1)
    check("missing skill is UNKNOWN", f.check("ZoLaneCron_Ghost", rows)[0], 2)
    check("unknown name is UNKNOWN", f.check("ZoLaneCron_Nope", rows)[0], 2)
    line = f.owner_line([])  # classify([]) -> no deployers, must not raise
    check("owner_line empty", "NONE FOUND" in line, True)


def boom():
    raise RuntimeError("x")


orig = f.list_lane_tasks
f.list_lane_tasks = boom
try:
    check("owner_line never raises", f.owner_line().startswith("fire owner: UNKNOWN"), True)
finally:
    f.list_lane_tasks = orig

print("RESULT:", "FAIL " + ",".join(FAILS) if FAILS else "PASS")
sys.exit(1 if FAILS else 0)
