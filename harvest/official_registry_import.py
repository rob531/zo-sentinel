#!/usr/bin/env python3
"""official_registry_import: official MCP Registry -> mcp_server_registry.

It keeps no cursor: every run reads the whole public list, so a missed day is made good
by the next run, and a list that is cut short is an error, never a small result.

What it adds: only entries that are a NEW server under tools/canonical/identity_rules.
A registry entry for a server we already hold through GitHub, Glama, npm ... is
counted and skipped. The decision is made on complete groups (every registry entry
and every stored listing that share a base key), because two entries in one repo are
two servers only when seen together.

What it holds back (counted, never inserted, see hold_back()):
  no_repository  the entry names no repository, only an endpoint, a package or nothing,
                 and has not been checked by registry_repo_links.py (--links). The same
                 server's GitHub row then has a different base key, so the identity rules
                 cannot see that both are one server and it would show two ratings.
  repo_linked    it was checked, and belongs to a repository we hold or list.
  endpoint_held  its endpoint belongs to a stored listing, or (when it names no
                 repository) to a listed entry that does.
An entry that was checked and belongs to no known repository is added.

Rows are inserted 'unassessed' with ON CONFLICT DO NOTHING. Nothing is updated or
deleted. Undo one run: DELETE ... WHERE metadata::jsonb->>'harvest_run' = '<run id>'.

  --fetch PATH      save the list and stop
  --from PATH       use a saved list instead of the network
  --days N          only insert entries published in the last N days (default 7)
  --backlog         no date limit; needs --max-new
  --max-new N       insert at most N, newest first (default 5000; the identity sync
                    refuses more than 20,000 unassigned listings)
  --apply           write. Without it, report only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "canonical"))
sys.path.append(ROOT)
from identity_rules import assign, base_key, parse_listing  # noqa: E402
from trust_gating_override import VERIFIED_GITHUB_ORGS, _other_account, github_org, trust_gate  # noqa: E402

BASE = "https://registry.modelcontextprotocol.io"
OFFICIAL = "io.modelcontextprotocol.registry/official"
SOURCE = "mcp_registry"
LANE = "official_registry"
MIN_LIST = 50_000            # a shorter list means a broken read
PENDING_CAP = 15_000         # stay clear of the identity sync's 20,000 limit
HARD_MAX_NEW = 5_000


class ShortList(Exception):
    """The list ended early or is implausibly small: never act on part of it."""


# --------------------------------------------------------------------------- fetch
def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "registry-reader/1.0",
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)


def fetch_all(get=_get, sleep=time.sleep, retries=6, pause=0.15, max_pages=20_000):
    """Every latest-version entry. Raises instead of returning a partial list."""
    out, cur, seen = [], None, set()
    for _ in range(max_pages):
        q = {"limit": 100, "version": "latest"}
        if cur:
            q["cursor"] = cur
        for a in range(retries):
            try:
                d = get(BASE + "/v0/servers?" + urllib.parse.urlencode(q))
                break
            except Exception as e:  # noqa: BLE001 -- any transport or parse fault is retried
                err = e
                sleep(3 * 2 ** a)
        else:
            raise ShortList(f"page fetch failed {retries} times after {len(out)} entries: {err}")
        if not isinstance(d.get("servers"), list):
            raise ShortList(f"page without a servers list after {len(out)} entries")
        out += d["servers"]
        cur = (d.get("metadata") or {}).get("nextCursor")
        if not cur:
            return out
        if cur in seen:
            raise ShortList(f"cursor repeats after {len(out)} entries")
        seen.add(cur)
        sleep(pause)
    raise ShortList(f"no end of list after {max_pages} pages")


# --------------------------------------------------------------------------- normalise
def server_id(name: str) -> str:
    """Same id the first reader minted, so rows it wrote are recognised."""
    return hashlib.md5(f"{SOURCE}|{name}".encode(), usedforsecurity=False).hexdigest()


def _ts(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def to_row(entry):
    """One list entry -> row dict, or None when it is not an active latest entry."""
    s = entry.get("server") if isinstance(entry, dict) else None
    o = ((entry.get("_meta") or {}).get(OFFICIAL) or {}) if isinstance(entry, dict) else {}
    if not isinstance(s, dict) or not s.get("name") or o.get("status") != "active" \
            or o.get("isLatest") is False:
        return None
    name = s["name"].replace("\x00", "")
    repo = s.get("repository") if isinstance(s.get("repository"), dict) else {}
    remotes = [r["url"] for r in s.get("remotes") or [] if isinstance(r, dict) and r.get("url")]
    url = repo.get("url") or (remotes[0] if remotes else None) \
        or f"{BASE}/v0/servers?search={urllib.parse.quote(name)}"
    # registry_type / identifier are the key names identity_rules reads.
    packages = [{"registry_type": p.get("registryType") or "", "identifier": p.get("identifier") or "",
                 "version": p.get("version") or ""}
                for p in s.get("packages") or [] if isinstance(p, dict)]
    meta = {"harvest_lane": LANE, "title": s.get("title") or "", "version": s.get("version") or "",
            "repository": {k: repo[k] for k in ("url", "id", "source", "subfolder") if repo.get(k)} or None,
            "packages": packages, "remotes": remotes, "website_url": s.get("websiteUrl") or "",
            "registry_published_at": o.get("publishedAt") or "",
            "registry_updated_at": o.get("updatedAt") or ""}
    return {"server_id": server_id(name), "name": name[:512], "url": url.replace("\x00", ""),
            "description": (s.get("description") or "").replace("\x00", "")[:1000],
            "published": _ts(o.get("publishedAt")), "meta": meta}


def listing(row):
    return parse_listing(row["server_id"], SOURCE, row["url"], row["name"], row["meta"])


def owner_standing(rows):
    """Entries listed by a GitHub account other than the verified organisation their repository is in, and
    how many of those the trust gate still gives that organisation's standing. The second must be 0.
    An account that is itself a verified organisation has its own standing, which is not counted."""
    other = [r for r in rows if github_org(r["url"]) in VERIFIED_GITHUB_ORGS
             and _other_account(github_org(r["url"]), r["name"], SOURCE)]
    return {"listed_by_another_account": len(other),
            "still_with_standing": sum(trust_gate(r["url"], r["name"], {}, SOURCE)["standing_org"]
                                       == github_org(r["url"]) for r in other)}


# --------------------------------------------------------------------------- decide
def choose_new(rows, stored, current=None):
    """rows: every active registry entry. stored: Listing objects for the base keys the
    entries touch. Returns (new rows, counts). An entry is new when the identity it is
    given holds no stored listing; of several new entries with one identity, one is kept."""
    have = {l.server_id for l in stored}
    by_id = {r["server_id"]: r for r in rows}
    assigned = assign(list(stored) + [listing(r) for r in by_id.values() if r["server_id"] not in have],
                      current or {})
    taken = {a.identity_key for a in assigned if a.server_id in have}
    new, counts = {}, {"already_listed": len(have & set(by_id)), "same_server_held": 0,
                       "same_server_twice_in_list": 0}
    for a in assigned:
        if a.server_id in have:
            continue
        if a.identity_key in taken:
            counts["same_server_held"] += 1
        elif a.identity_key in new:
            counts["same_server_twice_in_list"] += 1
            old = new[a.identity_key]
            new[a.identity_key] = min(old, a.server_id)
        else:
            new[a.identity_key] = a.server_id
    counts["new"] = len(new)
    return [by_id[i] for i in new.values()], counts


def norm_remote(u):
    """Comparable form of an endpoint (query kept), or None for a template or docs host."""
    if not isinstance(u, str) or not re.match(r"\s*https?://", u, re.I):
        return None
    s = re.sub(r"^www\.", "", re.sub(r"^https?://", "", u.strip().lower())).rstrip("/")
    return None if "{" in s or "<" in s or re.match(r"(example\.|localhost|127\.|0\.0\.0\.0)", s) else s


def hold_back(new, held_remotes=(), rows=(), links=None):
    """(rows safe to add, counts by reason). rows: every active entry. links: load_links()."""
    links = links or {}
    held = {norm_remote(u) for u in held_remotes} - {None}
    listed = {norm_remote(u) for r in rows if listing(r).repo for u in r["meta"]["remotes"]} - {None}
    keep, why = [], {"no_repository": 0, "repo_linked": 0, "endpoint_held": 0}
    for r in new:
        item, mine = listing(r), {norm_remote(u) for u in r["meta"]["remotes"]}
        bare = not (item.repo or item.claimed_repo)
        status = (links.get(r["server_id"]) or {}).get("status")
        if bare and status == "linked":
            why["repo_linked"] += 1
        elif mine & held or (bare and mine & listed):
            why["endpoint_held"] += 1
        elif bare and status != "none":
            why["no_repository"] += 1
        else:
            keep.append(r)
    return keep, why


def pick(new, days, max_new, now):
    """Newest first, inside the date window (days=None: no window)."""
    floor = datetime.min.replace(tzinfo=timezone.utc)
    due = [r for r in new if days is None or (r["published"] or floor) >= now - timedelta(days=days)]
    due.sort(key=lambda r: (r["published"] or floor, r["server_id"]), reverse=True)
    return due[:max_new], len(due)


# --------------------------------------------------------------------------- db
def stored_listings(con, keys, ids):
    """Complete stored groups for these base keys, plus any row with one of these ids."""
    cur = con.cursor()
    cur.execute("CREATE TEMP TABLE _k (k text PRIMARY KEY) ON COMMIT DROP")
    cur.execute("CREATE TEMP TABLE _i (i text PRIMARY KEY) ON COMMIT DROP")
    from psycopg2.extras import execute_values
    execute_values(cur, "INSERT INTO _k VALUES %s ON CONFLICT DO NOTHING", [(k[:700],) for k in keys], page_size=5000)
    execute_values(cur, "INSERT INTO _i VALUES %s ON CONFLICT DO NOTHING", [(i,) for i in ids], page_size=5000)
    cur.execute("ANALYZE _k")
    cur.execute("ANALYZE _i")
    cols = "r.server_id, r.registry_source, r.url, r.name, r.metadata, r.risk_tier"
    out = {}
    for sql in (f"SELECT {cols} FROM _k JOIN server_identity si ON si.base_key = _k.k "
                "JOIN mcp_server_registry r ON r.server_id = si.server_id",
                f"SELECT {cols} FROM _i JOIN mcp_server_registry r ON r.server_id = _i.i"):
        cur.execute(sql)
        out.update({r[0]: parse_listing(*r) for r in cur})
    return list(out.values())


def held_remotes(con):
    """Endpoints named by stored directory listings. This lane's own rows are left out:
    they are in the list being read, and several servers may share one endpoint there."""
    cur = con.cursor()
    cur.execute("SELECT url, metadata::jsonb->'remotes' FROM mcp_server_registry "
                "WHERE registry_source NOT IN ('github', 'npm', 'npm_official', 'pypi', 'candidate_promoter') "
                "AND metadata LIKE '%%\"remotes\": [%%' AND metadata NOT LIKE %s", (f'%"harvest_lane": "{LANE}"%',))
    out = []
    for url, remotes in cur:
        out.append(url)
        for x in remotes if isinstance(remotes, list) else []:
            out.append(x if isinstance(x, str) else (x.get("url") or x.get("url_direct")) if isinstance(x, dict) else None)
    return out


def pending_identities(con):
    cur = con.cursor()
    cur.execute("SELECT count(*) FROM mcp_server_registry r WHERE NOT EXISTS "
                "(SELECT 1 FROM server_identity si WHERE si.server_id = r.server_id)")
    return cur.fetchone()[0]


def insert(con, rows, run_id, page=500, pause=1.0):
    """Small committed pages with a pause: the database has limited CPU credit."""
    from psycopg2.extras import execute_values
    cur, n = con.cursor(), 0
    now = datetime.now(timezone.utc)
    vals = [(r["server_id"], r["name"], SOURCE, r["url"], r["description"], "unknown", now, now, 0,
             "unassessed", json.dumps({**r["meta"], "harvest_run": run_id})) for r in rows]
    for i in range(0, len(vals), page):
        got = execute_values(
            cur, "INSERT INTO mcp_server_registry (server_id, name, registry_source, url, description, verdict, "
                 "first_seen, last_seen, scan_count, risk_tier, metadata) VALUES %s "
                 "ON CONFLICT (server_id) DO NOTHING RETURNING server_id", vals[i:i + page],
            page_size=page, fetch=True)
        con.commit()
        n += len(got)
        time.sleep(pause)
    return n


# --------------------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch")
    ap.add_argument("--from", dest="src")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--backlog", action="store_true")
    ap.add_argument("--max-new", type=int)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--links", help="file written by registry_repo_links.py")
    ap.add_argument("--dsn-file")
    ap.add_argument("--status-out")
    a = ap.parse_args(argv)
    if a.backlog and not a.max_new:
        ap.error("--backlog needs --max-new")
    max_new = min(a.max_new or HARD_MAX_NEW, HARD_MAX_NEW)
    now = datetime.now(timezone.utc)
    out = {"at": now.isoformat(timespec="seconds"), "ok": False, "applied": a.apply}
    try:
        if a.src:
            with open(a.src, encoding="utf-8") as f:
                entries = [json.loads(ln) for ln in f]
        else:
            entries = fetch_all()
        out["list_entries"] = len(entries)
        if len(entries) < MIN_LIST:
            raise ShortList(f"only {len(entries)} entries, expected at least {MIN_LIST}")
        if a.fetch:
            with open(a.fetch, "w", encoding="utf-8") as f:
                f.writelines(json.dumps(e) + "\n" for e in entries)
            out["ok"] = True
            return 0
        rows = [r for r in map(to_row, entries) if r]
        out["active_entries"] = len(rows)
        if len(rows) < MIN_LIST:
            raise ShortList(f"only {len(rows)} usable entries: has the list format changed?")
        out["owner_standing"] = owner_standing(rows)
        from identity_sync import pg_conn
        con = pg_conn(a.dsn_file)
        con.cursor().execute("SET statement_timeout = '300s'")
        con.commit()
        keys = {base_key(listing(r)) for r in rows}
        stored = stored_listings(con, keys, [r["server_id"] for r in rows])
        con.rollback()
        new, counts = choose_new(rows, stored)
        known = held_remotes(con)
        con.rollback()
        from registry_repo_links import load_links
        new, why = hold_back(new, known, rows, load_links(a.links))
        counts.update(new=len(new), held_back=why)
        batch, due = pick(new, None if a.backlog else a.days, max_new, now)
        out.update(counts, due=due, to_insert=len(batch), left_for_later=due - len(batch))
        if a.apply and batch:
            waiting = pending_identities(con)
            con.rollback()
            if waiting + len(batch) > PENDING_CAP:
                raise RuntimeError(f"{waiting} listings still wait for an identity; let ZoIdentitySync catch up first")
            out["run_id"] = LANE + "-" + now.strftime("%Y%m%dT%H%M%SZ")
            out["inserted"] = insert(con, batch, out["run_id"])
        con.close()
        out["ok"] = True
        return 0
    except Exception as e:  # noqa: BLE001 -- reported in the status file and the exit code
        out["error"] = f"{type(e).__name__}: {e}"[:500]
        return 1
    finally:
        line = json.dumps(out)
        print(line, flush=True)
        if a.status_out:
            with open(a.status_out, "a", encoding="utf-8") as f:
                f.write(line + "\n")


if __name__ == "__main__":
    sys.exit(main())
