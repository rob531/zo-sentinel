#!/usr/bin/env python3
"""registry_refresh.py -- official MCP Registry -> dated jsonl for sprint_import.py.

WHY: the finished-product check "finds new servers soon" samples official MCP Registry entries
published 2 to 7 days ago and looks each one up on the live site. On 2026-12-23 it found 15 of 40
(the same check found 20 of 20 servers we already hold, so the lookup works). harvest_refresh.py
covers GitHub only, and the registry lane that used to feed prod runs on a host that has been down
for days at a time. This is a second, independent producer for that one source, on the same rails
as the GitHub harvest: it writes a dated jsonl into the harvest directory and sprint_import.py
loads it (ON CONFLICT DO NOTHING, risk_tier 'unassessed').

The registry API is public and needs no token. Rows are keyed exactly as the existing registry lane
keys them, md5("mcp_registry|<name>"), so a server both lanes see is one row, never two.

USAGE
  python registry_refresh.py --since 2026-12-16      # entries updated on/after this date
  python registry_refresh.py --days 8                # the same, counted back from today (default 8)
  python registry_refresh.py --days 8 --dry-run      # count only, write nothing
Then:  python sprint_import.py

Undo: delete the jsonl before the import runs. After an import, the rows it added carry
metadata.harvest_lane = "registry_refresh" and can be removed by that.
"""
import argparse, datetime, hashlib, json, os, sys, time, urllib.error, urllib.parse, urllib.request

REGISTRY = "https://registry.modelcontextprotocol.io/v0/servers"
OFFICIAL = "io.modelcontextprotocol.registry/official"
SOURCE = "mcp_registry"
LANE = "registry_refresh"
MAX_PAGES = 2000          # 100 a page; a week is under 100 pages today
DIR = os.environ.get("HARVEST_DIR") or r"D:\zo\runs\sprint200k"
HOST_TAG = os.environ.get("HARVEST_HOST_TAG", "").strip()


def server_id(name):
    """The existing registry lane's key (discovery_mcp_registry_paginator.compute_server_id)."""
    return hashlib.md5(("mcp_registry|%s" % name).encode("utf-8")).hexdigest()


def row_from_entry(entry, fetched_at):
    """One registry list entry -> one jsonl row, or None when it is not a current, active entry
    with a name. Pure. Field choices mirror discovery_mcp_registry_paginator.normalize_entry, so the
    page code that reads metadata (remotes, packages) sees the same shape from either lane."""
    if not isinstance(entry, dict):
        return None
    server = entry.get("server") if isinstance(entry.get("server"), dict) else entry
    official = (entry.get("_meta") or {}).get(OFFICIAL) or {}
    name = (server.get("name") or "").strip()
    if not name or len(name) > 512:
        return None
    if official.get("isLatest") is False or (official.get("status") or "active") != "active":
        return None
    repo = server.get("repository")
    repo_url = (repo.get("url") or "") if isinstance(repo, dict) else (repo if isinstance(repo, str) else "")
    remotes = [r.get("url") for r in (server.get("remotes") or []) if isinstance(r, dict) and r.get("url")]
    url = repo_url or (remotes[0] if remotes else "") or "%s?search=%s" % (REGISTRY, urllib.parse.quote(name))
    if not url.startswith(("https://", "http://")):
        return None
    packages = [{"registry": p.get("registryType") or p.get("registry_name") or p.get("registry") or "",
                 "identifier": p.get("identifier") or p.get("name") or "",
                 "version": p.get("version") or ""}
                for p in (server.get("packages") or []) if isinstance(p, dict)]
    return {"source": SOURCE, "name": name, "url": url,
            "description": (server.get("description") or "")[:1000],
            "published_at": official.get("publishedAt") or "",
            "fetched_at": fetched_at,
            "meta": {"version": server.get("version") or "",
                     "repository_url": repo_url,
                     "repository_source": repo.get("source") if isinstance(repo, dict) else "",
                     "packages": packages, "remotes": remotes,
                     "registry_status": official.get("status", ""),
                     "registry_is_latest": official.get("isLatest"),
                     "registry_published_at": official.get("publishedAt", ""),
                     "registry_updated_at": official.get("updatedAt", ""),
                     "schema": server.get("$schema", "")}}


def get_page(since, cursor, timeout=40, tries=4):
    """One page as a dict. Raises after the retries: a partial harvest must not look complete."""
    q = {"limit": 100, "updated_since": since, "version": "latest"}
    if cursor:
        q["cursor"] = cursor
    req = urllib.request.Request(REGISTRY + "?" + urllib.parse.urlencode(q),
                                 headers={"User-Agent": "registry-refresh/1.0", "Accept": "application/json"})
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            last = e
            if e.code not in (429, 500, 502, 503, 504):
                raise
        except Exception as e:  # noqa: BLE001 -- timeouts and resets are retried
            last = e
        time.sleep(5 * (i + 1))
    raise RuntimeError("registry page failed after %d tries: %s" % (tries, last))


def harvest(since, fetch=get_page, now=None):
    """(rows, stats). Reads every page or raises. Rows are unique by name."""
    fetched_at = (now or datetime.datetime.now(datetime.timezone.utc)).isoformat()
    rows, seen, cursor, stats = [], set(), None, {"pages": 0, "entries": 0, "skipped": 0}
    for _ in range(MAX_PAGES):
        page = fetch(since, cursor)
        stats["pages"] += 1
        for entry in page.get("servers") or []:
            stats["entries"] += 1
            row = row_from_entry(entry, fetched_at)
            if row is None or row["name"] in seen:
                stats["skipped"] += 1
                continue
            seen.add(row["name"])
            rows.append(row)
        cursor = (page.get("metadata") or {}).get("nextCursor")
        if not cursor:
            return rows, stats
    raise RuntimeError("registry did not end within %d pages" % MAX_PAGES)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", help="YYYY-MM-DD; entries updated on or after this date")
    ap.add_argument("--days", type=int, default=8, help="window when --since is not given")
    ap.add_argument("--out", help="output jsonl path")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    today = datetime.datetime.now(datetime.timezone.utc).date()
    since_day = a.since or (today - datetime.timedelta(days=max(1, a.days))).isoformat()
    datetime.date.fromisoformat(since_day)                     # fail on a malformed date
    rows, stats = harvest(since_day + "T00:00:00Z")
    print("registry_refresh: since=%s pages=%d entries=%d rows=%d skipped=%d"
          % (since_day, stats["pages"], stats["entries"], len(rows), stats["skipped"]), flush=True)
    if a.dry_run:
        return 0
    tag = ("_%s" % HOST_TAG) if HOST_TAG else ""
    out = a.out or os.path.join(DIR, "refresh_%s%s_registry_since%s.jsonl" % (today.isoformat(), tag, since_day))
    tmp = out + ".tmp"                                         # the importer globs *.jsonl only
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, out)
    print("registry_refresh: wrote %s" % out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
