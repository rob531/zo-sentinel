"""
rate_guard.py -- spread PR opens so the builder cannot jam GitHub Actions.

WHY (2026-12-29): the daily cap (500) resets at 00:00Z and the outbox always
holds a backlog, so every night the publisher opened its whole day's 500 PRs
in the first four hours (~125/h). GitHub-hosted runners are one FIFO queue per
account with 20 concurrent jobs, so each burst put the queue ~5 hours behind
for every repo (measured 12-26..12-29; a hand PR waited 6h on 12-29).

Two checks, both made BEFORE a PR is opened; a deferred build stays pending in
the outbox and is opened on a later cycle -- nothing is dropped:

  hourly cap   at most N real PR opens in any rolling 60 minutes
               (PR_PUBLISHER_HOURLY_CAP, default 25; 25 x 24 = 600, so the
               daily cap of 500 is still reachable -- same output, spread out).
  queue check  no opens while more than M Actions runs are queued
               (PR_PUBLISHER_QUEUE_MAX, default 100). Read once per cycle and
               FAIL-OPEN: if the count cannot be read the hourly cap still holds.

OFF SWITCH (one step, no restart; the daemon starts a fresh process per cycle):
  touch <home>/.pr_rate_guard_off        or        PR_PUBLISHER_RATE_GUARD=0
Either restores the old behaviour exactly (daily cap + PR spacing only).
A cap of 0 disables just that one check.
"""
from __future__ import annotations

import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, List, Optional

OFF_SENTINEL = ".pr_rate_guard_off"
DEFAULT_HOURLY_CAP = 25
DEFAULT_QUEUE_MAX = 100
WINDOW = timedelta(hours=1)
_FALSY = ("0", "false", "off", "no")


def guard_enabled(home) -> bool:
    env = os.environ.get("PR_PUBLISHER_RATE_GUARD")
    if env is not None and env.strip().lower() in _FALSY:
        return False
    return not (Path(home) / OFF_SENTINEL).exists()


def env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


def _parse(ts: str) -> Optional[datetime]:
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def recent_opens(opens: Optional[List[str]], now: datetime) -> List[str]:
    """The open timestamps still inside the rolling window. Unparseable or
    future-dated entries are discarded (a bad clock must not block forever)."""
    out = []
    for ts in opens or []:
        d = _parse(ts)
        if d is not None and timedelta(0) <= (now - d) < WINDOW:
            out.append(ts)
    return out


def queued_actions_runs(repo: str = "rob531/zo-sentinel",
                        run: Optional[Callable[..., "subprocess.CompletedProcess"]] = None,
                        timeout: int = 30) -> Optional[int]:
    """Number of queued Actions runs for the repo, or None if it cannot be
    read (caller fails open). Uses the gh CLI's stored auth, like gitops."""
    run = run or subprocess.run
    try:
        p = run(["gh", "api", "-X", "GET", f"repos/{repo}/actions/runs",
                 "-f", "status=queued", "-f", "per_page=1", "--jq", ".total_count"],
                capture_output=True, text=True, timeout=timeout)
        if p.returncode != 0:
            return None
        return int((p.stdout or "").strip())
    except Exception:
        return None
