#!/usr/bin/env python3
"""Sum the per-worker traffic rows in app_stats into a daily report.

Usage:  python tools/traffic_report.py [--days 7]     (needs DATABASE_URL, read-only)
Rows are written by app/traffic.py as traffic:<day>:<worker>; each is that
worker's cumulative count for the day, so a day's total is the sum of its rows.
"""
from __future__ import annotations

import argparse
import json
import os
from collections import Counter, defaultdict


def summarise(rows):
    days = defaultdict(lambda: {"by": Counter(), "ref": Counter(), "host": Counter(), "funnel": Counter()})
    for key, value in rows:
        v = value if isinstance(value, dict) else json.loads(value)
        d = days[v.get("day") or key.split(":")[1]]
        for f in ("by", "ref", "host", "funnel"):
            d[f].update(v.get(f) or {})
    out = {}
    for day, d in sorted(days.items()):
        cls = Counter()
        for k, n in d["by"].items():
            cls[k.split("|", 1)[0]] += n
        human_ok = sum(n for k, n in d["by"].items()
                       if k.startswith("human|") and k.endswith("|2xx") and "|/static|" not in k)
        out[day] = {"by_class": dict(cls), "human_pages_2xx": human_ok,
                    "funnel": dict(d["funnel"]), "top_referrers": d["ref"].most_common(10),
                    "hosts": dict(d["host"])}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    a = ap.parse_args()
    from sqlalchemy import create_engine, text
    eng = create_engine(os.environ["DATABASE_URL"])
    with eng.connect() as c:
        rows = c.execute(text(
            "SELECT key, value FROM app_stats WHERE key LIKE 'traffic:%' "
            "AND updated_at > now() - make_interval(days => :d)"), {"d": a.days}).all()
    print(json.dumps(summarise(rows), indent=1))


if __name__ == "__main__":
    main()
