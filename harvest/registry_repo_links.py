#!/usr/bin/env python3
"""registry_repo_links: which repository does a registry entry without one belong to?

An entry of the official MCP Registry may name only an endpoint or a package. Nothing then ties
it to the same server's GitHub row, so official_registry_import.py holds it back. This tool looks
for that repository among the ones already in the register, and accepts one only on proof:

  declared          npm or PyPI names the repository of the entry's package
  server.json       the repository's server.json carries the entry's registry name
  package file      the repository's package.json / pyproject.toml carries the entry's package
  endpoint          a file of the repository names the exact endpoint
  site and name     the repository names the server's site and has the server's name (weaker)

Names only choose which repositories to read; a name alone is never proof. Repositories that
list many servers' endpoints (awesome lists, benchmarks) prove nothing and are skipped.

Output: one JSON line per entry, appended to --links (the last line for a server_id wins):
  {"server_id", "name", "status": "linked" | "none", "repos": {key: evidence}, "at"}
An entry whose candidates could not all be read gets no line, so it stays held back.
It reads the register and GitHub (through `gh`), and writes only the --links file.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from official_registry_import import listing, norm_remote, to_row  # noqa: E402
from identity_rules import name_sig, norm_repo  # noqa: E402  (path set by the import above)

# Hosts that serve many unrelated servers: the subdomain identifies the server, the domain does not.
SHARED = ("apify.com", "apify.actor", "vercel.app", "workers.dev", "run.app", "onrender.com", "railway.app",
          "fly.dev", "netlify.app", "herokuapp.com", "mcpize.run", "mcpize.com", "sslip.io", "supabase.co",
          "azurewebsites.net", "amazonaws.com", "replit.app", "github.io", "pages.dev", "smithery.ai", "google.com",
          "hf.space", "deno.dev", "lovable.app", "cloudfunctions.net", "azurecontainerapps.io", "modal.run",
          "ngrok.app", "ngrok-free.app", "glama.ai", "pulsemcp.com", "web.app", "pipeworx.io", "github.com")
_SUFFIX = {"co", "com", "org", "net", "gov", "ac", "edu", "www", "api", "mcp", "app"}
# Names shared by too many servers to choose candidates by.
_GENERIC = {"mcp", "server", "api", "app", "mcpserver", "tools", "web", "docs", "data", "search", "agent", "agents",
            "remote", "public", "gateway", "ai", "cloud", "demo", "test", "hub", "chat", "memory", "browser",
            "weather", "calendar", "booking"}
_NAMESPACE = re.compile(r"io\.github\.([^/]+)/", re.I)
MAX_SAME_NAME = 15           # more repositories than this with one name: the name says nothing
LIST_ENDPOINTS = 12          # a repository naming more endpoint hosts than this is a list
FILES = {"readme": "README.md", "readme2": "readme.md", "server": "server.json", "package": "package.json",
         "pyproject": "pyproject.toml", "mcp": ".mcp.json", "gemini": "gemini-extension.json",
         "plugin": ".claude-plugin/plugin.json"}
_SAFE = re.compile(r"[A-Za-z0-9_.-]+\Z")


def squash(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def host(u):
    m = re.match(r"\s*https?://([^/?#\s:]+)", u or "", re.I)
    return re.sub(r"^www\.", "", m[1].lower()) if m else None


def _shared(h):
    return next((s for s in SHARED if h == s or h.endswith("." + s)), None)


def label(h):
    """The word of a host name that names the server: mcp.acme.co.uk -> acme, foo.fly.dev -> foo."""
    s = _shared(h)
    if s:
        return h[:-len(s) - 1].split(".")[0].split("--")[-1] or None
    parts = h.split(".")[:-1]
    while len(parts) > 1 and parts[-1] in _SUFFIX:
        parts.pop()
    return parts[-1] if parts else None


def hosts(row):
    return {h for h in map(host, [*row["meta"]["remotes"], row["meta"].get("website_url")]) if h}


class Register:
    """GitHub repositories in the register, findable by owner and by name."""
    def __init__(self, keys):
        self.repos, self.owner, self.name = set(), defaultdict(set), defaultdict(set)
        for k in {k.split("//")[0] for k in keys if k.split("/")[0] == "github.com"}:
            _, o, n = k.split("/")[:3]
            self.repos.add(k)
            self.owner[squash(o)].add(k)
            for s in {name_sig(n, (o,)), squash(n)}:
                self.name[s].add(k)

    def candidates(self, row):
        """Repositories worth reading for this entry."""
        out = set()

        def few(ks):
            if len(ks) <= MAX_SAME_NAME:
                out.update(ks)
        site = norm_repo(row["meta"].get("website_url"))
        if site and site.split("//")[0] in self.repos:
            out.add(site.split("//")[0])
        words = {squash(label(h)) for h in hosts(row)} | {name_sig(row["name"])}
        m = _NAMESPACE.match(row["name"])
        if m:
            few(self.owner.get(squash(m[1]), ()))
            sig = name_sig(row["name"], (m[1].lower(),))
            out.update(k for k in self.owner.get(squash(m[1]), ()) if k in self.name.get(sig, ()))
        for w in words:
            if len(w) >= 4 and w not in _GENERIC:
                few(self.name.get(w, ()))
                few(self.owner.get(w, ()))
        return out


def _names(text, needle):
    """needle appears as a whole address, not as the start of a longer one."""
    return re.search(r"(?<![a-z0-9.-])(?:www\.)?" + re.escape(needle) + r"(?![a-z0-9_/-]*[a-z0-9])", text) is not None


def _json_name(text):
    try:
        j = json.loads(text)
    except ValueError:
        return ""
    return str(j.get("name") or "").lower() if isinstance(j, dict) else ""


def evidence(row, key, repo):
    """Proof that repository `key` holds this entry's server, or None. repo: {file: text, 'homepage': url}."""
    if not repo:
        return None
    if _json_name(repo.get("server") or "") == row["name"].lower():
        return "server.json"
    pkg = listing(row).package
    if pkg:
        eco, name = pkg.split("/", 1)
        if eco == "npm" and _json_name(repo.get("package") or "") == name:
            return "package file"
        m = re.search(r'(?m)^\s*name\s*=\s*["\']([^"\']+)', repo.get("pyproject") or "")
        if eco == "pypi" and m and re.sub(r"[-_.]+", "-", m[1].lower()) == name:
            return "package file"
    text = "\n".join(v.lower() for f, v in repo.items() if f in FILES and v)
    listed = set(re.findall(r"https?://([^\s/)\"'>]+)[^\s)\"'>]*/(?:mcp|sse)\b", text))
    if len(listed) > LIST_ENDPOINTS or "awesome" in key:
        return None
    if any(_names(text, u) for u in map(norm_remote, row["meta"]["remotes"]) if u):
        return "endpoint"
    _, owner, rname = key.split("/")[:3]
    hs = hosts(row)
    words = {squash(label(h)) for h in hs} | {name_sig(row["name"])}
    sig = name_sig(rname, (owner,))
    if sig in words or squash(rname) in words or (squash(owner) in words and sig in ("mcp", "mcpserver", "server", "")):
        own = {h for h in hs if h not in SHARED}
        if host(repo.get("homepage")) in own or any(
                re.search(r"(?<![a-z0-9.-])(?:www\.)?" + re.escape(h) + r"(?![a-z0-9-])", text) for h in own):
            return "site and name"
    return None


# --------------------------------------------------------------------------- reading
def _gh(query):
    p = subprocess.run(["gh", "api", "graphql", "-F", "query=@-"], input=query, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=180)
    return json.loads(p.stdout)


def read_repos(keys, ask=_gh, sleep=time.sleep, tries=4):
    """({key: repo dict, or {} when GitHub has no such repository}, quota left). A key that could
    not be read is missing from the result."""
    keys = [k for k in keys if all(_SAFE.match(p) for p in k.split("/")[1:3])]
    blob = " ".join(f'{a}: object(expression: "HEAD:{f}") {{ ... on Blob {{ text }} }}' for a, f in FILES.items())
<<<<<<< HEAD
    who = " ".join(f"... on {t} {{ databaseId }}" for t in ("User", "Organization"))      # ids survive a rename
    parts = [f'x{i}: repository(owner: "{k.split("/")[1]}", name: "{k.split("/")[2]}") {{ databaseId owner {{ {who} }} homepageUrl {blob} }}'
=======
    parts = [f'x{i}: repository(owner: "{k.split("/")[1]}", name: "{k.split("/")[2]}") {{ homepageUrl {blob} }}'
>>>>>>> origin/main
             for i, k in enumerate(keys)]
    q = "{ " + " ".join(parts) + " rateLimit { remaining } }"
    for a in range(tries):
        try:
            j = ask(q)
        except (ValueError, OSError, subprocess.SubprocessError):
            j = {}
        d = j.get("data") if isinstance(j, dict) else None
        if d:
            gone = {e["path"][0] for e in j.get("errors") or [] if e.get("type") == "NOT_FOUND" and e.get("path")}
            out = {}
            for i, k in enumerate(keys):
                r = d.get(f"x{i}")
                if r:
<<<<<<< HEAD
                    out[k] = {"homepage": r.get("homepageUrl") or "", "id": r.get("databaseId"),
                              "owner_id": (r.get("owner") or {}).get("databaseId"), **{f: (r.get(f) or {}).get("text") or "" for f in FILES}}
=======
                    out[k] = {"homepage": r.get("homepageUrl") or "", **{f: (r.get(f) or {}).get("text") or "" for f in FILES}}
>>>>>>> origin/main
                elif f"x{i}" in gone:
                    out[k] = {}
            return out, (d.get("rateLimit") or {}).get("remaining")
        sleep(5 * 3 ** a)
    if len(keys) > 1:
        h = len(keys) // 2
        a, _ = read_repos(keys[:h], ask, sleep, 2)
        b, left = read_repos(keys[h:], ask, sleep, 2)
        return {**a, **b}, left
    return {}, None


def declared_repo(package):
    """Repository npm / PyPI names for a package; '' when it names none; None when unreadable."""
    eco, name = package.split("/", 1)
    u = f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}/latest" if eco == "npm" \
        else f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json"
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "registry-reader/1.0"}), timeout=30) as r:
            j = json.load(r)
    except urllib.error.HTTPError as e:
        return "" if e.code in (404, 410) else None
    except (OSError, ValueError):
        return None
    if eco == "npm":
        repo = j.get("repository")
        urls = [repo.get("url") if isinstance(repo, dict) else repo, j.get("homepage")]
    else:
        info = j.get("info") or {}
        urls = [*(info.get("project_urls") or {}).values(), info.get("home_page")]
    return next((r.split("//")[0] for r in map(norm_repo, urls) if r), "")


def load_links(path):
    out = {}
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for ln in f:
                try:
                    j = json.loads(ln)
                    out[j["server_id"]] = j
                except (ValueError, KeyError, TypeError):
                    continue             # a line cut short by a crash: that entry is checked again
    return out


# --------------------------------------------------------------------------- decide
def check(rows, reg, read=read_repos, declared=declared_repo, floor=1000, size=20, workers=4):
    """Yields one result per entry that could be fully checked."""
    known, want = {}, {}
    packs = {r["server_id"]: listing(r).package for r in rows}
    packs = {i: p for i, p in packs.items() if p and p.startswith(("npm/", "pypi/"))}
    with ThreadPoolExecutor(8) as ex:
        said = dict(zip(packs, ex.map(declared, packs.values())))
    for r in rows:
        want[r["server_id"]] = reg.candidates(r)
    todo = sorted(set().union(*want.values())) if want else []
    chunks = [todo[i:i + size] for i in range(0, len(todo), size)]
    with ThreadPoolExecutor(workers) as ex:
        for i in range(0, len(chunks), workers):         # small steps, so the quota floor is respected
            got = list(ex.map(read, chunks[i:i + workers]))
            for repos, _ in got:
                known.update(repos)
            left = [q for _, q in got if q is not None]
            if left and min(left) < floor:
                break
    for r in rows:
        i = r["server_id"]
        found = {k: e for k in sorted(want[i]) if (e := evidence(r, k, known.get(k)))}
        if said.get(i) and said[i] in reg.repos:
            found[said[i]] = "declared"
        complete = all(k in known for k in want[i]) and said.get(i, "") is not None
        if found or complete:
            yield {"server_id": i, "name": r["name"], "status": "linked" if found else "none", "repos": found}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", required=True, help="saved registry list")
    ap.add_argument("--links", required=True)
    ap.add_argument("--dsn-file")
    ap.add_argument("--max", type=int, default=50_000, help="check at most N entries")
    a = ap.parse_args(argv)
    from identity_sync import pg_conn
    with open(a.src, encoding="utf-8") as f:
        rows = [r for r in map(to_row, map(json.loads, f)) if r]
    done = load_links(a.links)
    con = pg_conn(a.dsn_file)
    try:
        con.set_session(readonly=True)
        cur = con.cursor()
        cur.execute("SET statement_timeout = '300s'")
        cur.execute("SELECT server_id FROM mcp_server_registry WHERE registry_source = 'mcp_registry'")
        have = {i for (i,) in cur}
        cur.execute("SELECT DISTINCT split_part(base_key, '//', 1) FROM server_identity WHERE base_key LIKE 'github.com/%'")
        # Repositories named elsewhere in the list count too: they are held, or about to be.
        reg = Register([k for (k,) in cur] + [k for k in (listing(r).repo for r in rows) if k])
    finally:
        con.close()
    todo = []
    for r in rows:
        item = listing(r)
        if r["server_id"] not in have and r["server_id"] not in done and not (item.repo or item.claimed_repo):
            todo.append(r)
    todo = todo[:a.max]
    at, n = datetime.now(timezone.utc).isoformat(timespec="seconds"), {"linked": 0, "none": 0}
    with open(a.links, "a", encoding="utf-8") as f:
        for res in check(todo, reg):
            n[res["status"]] += 1
            f.write(json.dumps({**res, "at": at}) + "\n")
    print(json.dumps({"at": at, "ok": True, "to_check": len(todo), **n, "not_checked": len(todo) - sum(n.values())}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
