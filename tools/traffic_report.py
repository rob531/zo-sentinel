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
    days = defaultdict(lambda: {"by": Counter(), "ref": Counter(), "host": Counter(), "funnel": Counter(),
                                "embed": Counter(), "mcp": Counter(), "funnel_bot": Counter(),
                                "note": Counter(), "badge_ids": set()})
    for key, value in rows:
        v = value if isinstance(value, dict) else json.loads(value)
        d = days[v.get("day") or key.split(":")[1]]
        for f in ("by", "ref", "host", "funnel", "embed", "mcp", "funnel_bot", "note"):
            d[f].update(v.get(f) or {})
        d["badge_ids"].update(v.get("badge_ids") or [])
    out = {}
    for day, d in sorted(days.items()):
        cls = Counter()
        for k, n in d["by"].items():
            cls[k.split("|", 1)[0]] += n
        human_ok = sum(n for k, n in d["by"].items()
                       if k.startswith("human|") and k.endswith("|2xx") and "|/static|" not in k)
        out[day] = {"by_class": dict(cls), "human_pages_2xx": human_ok,
                    "funnel": dict(d["funnel"]), "funnel_bot": dict(d["funnel_bot"]),
                    "notes": dict(d["note"]), "top_referrers": d["ref"].most_common(10),
                    "hosts": dict(d["host"]),
                    "badge_embedders": dict(d["embed"]), "badge_ids": sorted(d["badge_ids"]),
                    "mcp": dict(d["mcp"])}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--usage", action="store_true",
                    help="print only the take-up counts: badges shown on outside sites, MCP clients")
    a = ap.parse_args()
    from sqlalchemy import create_engine, text
    eng = create_engine(os.environ["DATABASE_URL"])
    with eng.connect() as c:
        rows = c.execute(text(
            "SELECT key, value FROM app_stats WHERE key LIKE 'traffic:%' "
            "AND updated_at > now() - make_interval(days => :d)"), {"d": a.days}).all()
    if a.usage:
        from app.traffic import usage_summary
        print(json.dumps(usage_summary(v for _k, v in rows), indent=1))
        return
    print(json.dumps(summarise(rows), indent=1))


if __name__ == "__main__":
    main()
