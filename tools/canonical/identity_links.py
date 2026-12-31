"""identity_links: repositories proven for listings that do not name one.

identity_rules can only group what a listing says about itself. A listing that names just an endpoint or
a package can still belong to a repository in the register; identity_judge.py finds and proves that, and
writes one JSON line per decision to LINKS_FILE:
  {"server_id", "repo": "github.com/owner/name" | null, "why", "at", "run"}
The last line for a server_id wins; repo null withdraws the link (undo). Remove the file to withdraw all,
then run identity_sync.py --full --apply.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import replace

from identity_rules import _scope_near_owner

LINKS_FILE = os.environ.get("IDENTITY_LINKS", r"D:\zo\runs\identity\identity_links.jsonl" if os.name == "nt"
                            else "/tmp/identity_links.jsonl")
_REPO = re.compile(r"github\.com/[a-z0-9_.-]+/[a-z0-9_.-]+\Z")


def load(path=None) -> dict:
    """{server_id: repo or None}. An unreadable line is an error: a half-read file would undo links."""
    path, out = path or LINKS_FILE, {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for n, ln in enumerate(f, 1):
                if ln.strip():
                    j = json.loads(ln)
                    if j["repo"] is not None and not _REPO.match(j["repo"]):
                        raise ValueError(f"{path}:{n}: not a repository key: {j['repo']!r}")
                    out[j["server_id"]] = j["repo"]
    return out


def apply(listing, links):
    """The listing with its proven repository. What a listing says itself always comes first: a link to
    another repository than the one it names is not used."""
    repo = links.get(listing.server_id)
    if not repo or listing.repo or listing.mirror or listing.claimed_repo not in (None, repo):
        return listing
    pkg = listing.package or ""
    if pkg.startswith("npm/@"):          # the rules keep a scoped package apart from another owner's repository
        scope, owner = (re.sub(r"[^a-z0-9]", "", x) for x in (pkg[5:].split("/", 1)[0], repo.split("/")[1]))
        if not _scope_near_owner(scope, owner):
            return listing
    return replace(listing, repo=repo, claimed_repo=None, endpoint=None, unproven=False)
