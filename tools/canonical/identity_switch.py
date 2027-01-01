"""identity_switch: what a set of new links would change on the public pages, before anything is applied.

identity_judge.py proposes links; the hourly identity_sync.py applies them. This runs the sync's own grouping
(identity_rules.assign) over every group a link leaves or joins, read only, and compares the rating each
listing shows now (its main listing's) with the rating it would show. It is used twice:

  vet()     drops links that must not be made: anything touching a listing whose rating rests on a public
            report, a version floor, an impersonation flag or a decision of the rating judge, or whose rating
            is withheld (agent payments); and a link that would split a group it leaves.
  packet()  writes dry_run.jsonl, one line per listing whose shown rating would change, for the rating judge
            (zo-fleet-tools rating_switch_gate.py, rule S1). It decides whether the links are applied.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(os.path.dirname(HERE))]
import decided_rating_changes as D  # noqa: E402
import identity_links  # noqa: E402
import served_tier  # noqa: E402
import trust_gating_override as T  # noqa: E402
import version_floors as V  # noqa: E402
from identity_rules import HELD_PLACE, SCORED_TIERS, assign, parse_listing  # noqa: E402

ASK_JUDGE = "changes a shown rating: for the rating judge"
COLS = ("server_id", "source", "url", "name", "metadata", "tier", "description", "base_key", "identity_key", "main")
_SQL = ("SELECT r.server_id, r.registry_source, r.url, r.name, r.metadata, r.risk_tier, r.description, si.base_key, "
        "si.identity_key, si.canonical_server_id FROM server_identity si JOIN mcp_server_registry r USING (server_id) ")


def load(con, links) -> dict:
    """{server_id: row} for every complete group the links leave or join."""
    cur, rows, ids = con.cursor(), {}, sorted(links)
    keys = {k for k in links.values() if k}
    for i in range(0, len(ids), 5000):
        cur.execute("SELECT DISTINCT base_key FROM server_identity WHERE server_id = ANY(%s)", (ids[i:i + 5000],))
        keys |= {k for (k,) in cur.fetchall()}
    keys = sorted(keys)
    for i in range(0, len(keys), 1000):
        cur.execute(_SQL + "WHERE si.base_key = ANY(%s)", (keys[i:i + 1000],))
        rows.update((r[0], dict(zip(COLS, r))) for r in cur.fetchall())
    return rows


def protected(r) -> list:
    """Why this listing's rating may not be moved by a rule, whatever switches are on."""
    out, repo = [], T._repo_key(r["url"])
    if T.reported_repo(r["url"]) or r["server_id"] in T.REPORTED_SERVER_IDS:
        out.append("public_report")
    if V.entry_for(r["url"]) or any(r["server_id"] in e.get("server_ids", ()) for e in V.FLOORS.values()):
        out.append("version_floor")
    if T.is_masquerade(r["url"], r["name"]):
        out.append("impersonation")
    if repo in D.DECIDED or repo in D.DECIDED_TIERS or r["server_id"] in _decided_ids():
        out.append("judge_decision")
    return out


def _decided_ids():
    return {e.get("server_id") for t in (D.DECIDED, D.DECIDED_TIERS) for e in t.values()}


def withheld(r) -> bool:
    """Not rated on purpose: held back by rule, or stored as Unrated by a switch of the rating judge. A link
    must not give such a listing another listing's rating, nor put it in front of a rated one."""
    return (r["tier"] or "").strip().upper() == HELD_PLACE or served_tier.held_back(r["name"], r["description"], r["url"])


def shown(r) -> str:
    t = (r["tier"] or "").strip().upper()
    return t if t in SCORED_TIERS and not withheld(r) else "UNRATED"


def simulate(rows, links, live=None) -> list:
    """[(row, main now, main after)] for every listing whose main listing would change.
    live: the links already applied."""
    both = {**(live or {}), **links}
    items = [identity_links.apply(parse_listing(*(r[c] for c in COLS[:6])), both) for r in rows.values()]
    after = {a.server_id: a.canonical_server_id for a in assign(items, {r["identity_key"]: r["main"] for r in rows.values()})}
    return [(r, r["main"], after[i]) for i, r in rows.items() if after[i] != r["main"]]


def vet(rows, links, by, live=None, only=None):
    """(links to keep, {server_id: why a link was dropped}, the listings that would move).
    only "same": also drop every link that would change what a listing shows. "from_unrated": drop those that
    change a rating already shown."""
    keep, dropped = dict(links), {}
    while True:
        moved, bad = simulate(rows, keep, live), {}
        leaving = {rows[i]["base_key"] for i in keep if i in rows}
        for r, old, new in moved:
            i, why = r["server_id"], None
            sides = [x for x in (r, rows.get(old), rows.get(new)) if x]
            if old not in rows or new not in rows:
                why = "main listing not found"
            elif protected(r):
                why = "protected listing: " + ", ".join(protected(r))
            elif any(map(withheld, sides)):
                why = "rating withheld"
            elif i not in keep and r["base_key"] in leaving:
                why = "would split a group"
            elif by.get(i) == "model" and _rank(rows[new]) < _rank(rows[old]):
                why = "would lower a rating without fixed proof"
            elif only and shown(rows[old]) != shown(rows[new]) and (only == "same" or shown(rows[old]) != "UNRATED"):
                why = ASK_JUDGE
            if why:
                own = {i} if i in keep else {j for j, k in keep.items()
                                             if j in rows and r["base_key"] in (k, rows[j]["base_key"])}
                bad.update({j: why for j in own})
                if not own:
                    raise RuntimeError(f"{i} would move ({why}) and no link explains it")
        for i in keep:
            if i not in rows:
                bad[i] = "listing gone"
            elif protected(rows[i]):             # even where the link moves nothing today
                bad[i] = "protected listing: " + ", ".join(protected(rows[i]))
            elif withheld(rows[i]):
                bad[i] = "rating withheld"
        if not bad:
            return keep, dropped, moved
        dropped.update(bad)
        keep = {i: k for i, k in keep.items() if i not in bad}


def _rank(r):
    return ("UNRATED", "LOW", "MEDIUM", "HIGH", "CRITICAL").index(shown(r))


def _meta(r) -> dict:
    try:
        m = r["metadata"] if isinstance(r["metadata"], dict) else json.loads(r["metadata"] or "{}")
    except ValueError:
        m = {}
    return m if isinstance(m, dict) else {}


def _count(r, *names) -> int:
    m = _meta(r)
    return max([int(m[n]) for n in names if isinstance(m.get(n), (int, float)) and not isinstance(m.get(n), bool)] or [0])


def official(r) -> bool:
    """A recognised publisher (the page says so), or the vendor's own hosted server."""
    return (T.github_org(r["url"]) in T.VERIFIED_GITHUB_ORGS or T._host_verified(T.host_of(r["url"]))
            or (r["source"] == "curated_hosted" and _meta(r).get("ownership_status") != "not_confirmed"))


def _side(r) -> dict:
    m, item = _meta(r), parse_listing(*(r[c] for c in COLS[:6]))
    author = m.get("author") or m.get("publisher") or m.get("maintainers")
    return {"server_id": r["server_id"], "source": r["source"], "name": r["name"], "url": r["url"], "own_rating": shown(r),
            "repository": item.repo or item.claimed_repo, "package": item.package,
            "publisher": re.sub(r"\s+", " ", json.dumps(author))[:200] if author else None,
            "description": (r["description"] or "")[:300]}


def dry_rows(rows, moved, links, why, viewed=frozenset()) -> list:
    """The judge's file: every listing whose SHOWN rating changes, both sides, and what tied them together."""
    out = []
    for r, old, new in sorted(moved, key=lambda x: x[0]["server_id"]):
        a, b = shown(rows[old]), shown(rows[new])
        if a == b:
            continue
        i, main = r["server_id"], rows[new]
        out.append({"server_id": i, "old": a, "new": b, "protected": protected(r), "official": official(r) or official(main),
                    "lookups_30d": int(i in viewed) + int(new in viewed),
                    "stars": max(_count(x, "stars", "stargazers_count", "github_stars") for x in (r, main)),
                    "downloads": max(_count(x, "downloads", "package_download_count", "weekly_downloads") for x in (r, main)),
                    "name": r["name"], "url": r["url"],
                    "evidence": {"proof": why.get(i, "another link gives this listing a rated main listing"),
                                 "linked_repository": links.get(i), "listing": _side(r),
                                 # what "old" comes from: the listing itself, or the main listing it already redirects to
                                 "shows_now": None if old == i else _side(rows[old]), "main_listing": _side(main)}})
    return out


def packet(folder, rows, moved, links, why, viewed=frozenset()) -> dict:
    os.makedirs(folder, exist_ok=True)
    out = dry_rows(rows, moved, links, why, viewed)
    with open(os.path.join(folder, "dry_run.jsonl"), "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(x, sort_keys=True) + "\n" for x in out)
    return {"links": len(links), "listings_moved": len(moved), "shown_rating_changes": len(out),
            "movements": dict(sorted(Counter(f"{x['old']}>{x['new']}" for x in out).items())),
            "official": sum(x["official"] for x in out)}
