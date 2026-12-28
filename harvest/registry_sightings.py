#!/usr/bin/env python3
"""registry_sightings: dated, append-only history of the official MCP Registry list.

The saved list is replaced every day, and the register keeps one row per server. This keeps what those
forget: who a name belonged to, what it pointed at, and when it appeared, changed or was taken away.

Reads one saved list and appends JSON lines to --log. Nothing in the log is ever rewritten.
  {"event": "read", "source", "at", "listed", "sha256"}            every reading, changed or not
  {"event": "first_seen" | "changed" | "listed_again", "source", "server_id", "name", "owner", "at", "facts"}
  {"event": "not_listed", "source", "server_id", "name", "at", "last_seen"}
last_seen of a name still listed = the time of the latest reading. facts: registry status and dates,
version, repository (with the registry's repository id, which survives a rename), packages, endpoints.
A list more than MAX_DROP smaller than the previous one is refused: it is more likely a bad read.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from official_registry_import import OFFICIAL, SOURCE, server_id  # noqa: E402

MAX_DROP = 0.10


def facts(entry):
    s, o = entry["server"], (entry.get("_meta") or {}).get(OFFICIAL) or {}
    repo = s.get("repository") if isinstance(s.get("repository"), dict) else {}
    return {"status": o.get("status"), "published": o.get("publishedAt"), "updated": o.get("updatedAt"),
            "version": s.get("version"), "website": s.get("websiteUrl"),
            "repository": {k: repo[k] for k in ("url", "id", "source", "subfolder") if repo.get(k)},
            "packages": sorted(f"{p.get('registryType')}/{p.get('identifier')}" for p in s.get("packages") or [] if isinstance(p, dict)),
            "remotes": sorted(r["url"] for r in s.get("remotes") or [] if isinstance(r, dict) and r.get("url"))}


def replay(path):
    """({name: (facts, listed?)}, time of the last reading, its size)."""
    state, last, size = {}, None, 0
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for ln in f:
                try:
                    j = json.loads(ln)
                except ValueError:
                    continue                 # a line cut short by a crash; that name is recorded again
                if j["event"] == "read":
                    last, size = j["at"], j["listed"]
                elif j["event"] == "not_listed":
                    state[j["name"]] = (state[j["name"]][0], False)
                else:
                    state[j["name"]] = (j["facts"], True)
    return state, last, size


def compare(entries, state, last, at):
    now, out = {}, []
    for e in entries:
        if isinstance(e, dict) and isinstance(e.get("server"), dict) and e["server"].get("name"):
            now[e["server"]["name"]] = facts(e)
    base = {"source": SOURCE, "at": at}
    for name, f in sorted(now.items()):
        old = state.get(name)
        event = "first_seen" if old is None else "listed_again" if not old[1] else "changed" if old[0] != f else None
        if event:
            out.append({"event": event, **base, "server_id": server_id(name), "name": name,
                        "owner": name.split("/")[0].lower(), "facts": f})
    out += [{"event": "not_listed", **base, "server_id": server_id(n), "name": n, "last_seen": last}
            for n, (_, listed) in sorted(state.items()) if listed and n not in now]
    return out, len(now)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", required=True, help="saved registry list")
    ap.add_argument("--log", required=True)
    ap.add_argument("--at", help="when the list was read (ISO time; default now)")
    a = ap.parse_args(argv)
    at = a.at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    with open(a.src, "rb") as f:
        raw = f.read()
    state, last, size = replay(a.log)
    if last and datetime.fromisoformat(at) <= datetime.fromisoformat(last):
        print(json.dumps({"ok": False, "error": f"{at} is not after the last reading, {last}"}))
        return 1
    events, n = compare(map(json.loads, raw.decode("utf-8").splitlines()), state, last, at)
    if not n or n < size * (1 - MAX_DROP):
        print(json.dumps({"ok": False, "error": f"list has {n} names, the last one had {size}: not recorded"}))
        return 1
    # The reading goes last: without that line the reading did not finish, and the next one completes it.
    events.append({"event": "read", "source": SOURCE, "at": at, "listed": n, "sha256": hashlib.sha256(raw).hexdigest()})
    torn = False
    if os.path.exists(a.log) and os.path.getsize(a.log):
        with open(a.log, "rb") as f:
            f.seek(-1, os.SEEK_END)
            torn = f.read(1) != b"\n"
    with open(a.log, "a", encoding="utf-8") as f:
        f.write("\n" if torn else "")
        f.writelines(json.dumps(e) + "\n" for e in events)
        f.flush()
        os.fsync(f.fileno())
    count = {}
    for e in events:
        count[e["event"]] = count.get(e["event"], 0) + 1
    print(json.dumps({"ok": True, "at": at, "listed": n, **count}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
