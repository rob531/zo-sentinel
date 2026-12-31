#!/usr/bin/env python3
"""Which advisory links would VULN_LINK_PACKAGE_IDENTITY=1 add? Read-only, from exported rows.

It reads three JSON-lines files someone exported with plain SELECTs and reads no database itself:

  --servers     server_id, url, name, meta (the text of the meta column, or null)
  --advisories  id, severity, ecosystem, package, identities (list or null), source_url
  --links       advisory_id, server_id (the links that exist today)

and writes to --out (outside the checkout):

  gained.jsonl   one row per link the switch would add: advisory, severity, server, the identity
                 that matched, and why (package_page or pypi_spelling)
  summary.json   counts by reason and severity, servers that gain their first link, and the
                 number of links the switch would take away (must be 0: it only adds)

It writes nothing else and changes no link, rating or page.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import vuln_identity as V  # noqa: E402


def _rows(path: Path):
    with path.open(encoding="utf-8-sig") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def _meta(raw):
    if isinstance(raw, dict):
        return raw
    try:
        got = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def _pairs(servers: list, advisories: list, on: bool) -> dict:
    """{(advisory id, server id): identity key} as the linker would make them with the switch set."""
    if on:
        os.environ[V.SWITCH] = "1"
    else:
        os.environ.pop(V.SWITCH, None)
    index: dict = {}
    for s in servers:
        for key in V.server_identities(s.get("url"), s.get("name"), _meta(s.get("meta"))):
            index.setdefault(key, []).append(s["server_id"])
    out: dict = {}
    for a in advisories:
        keys = ({V.canonical(k) for k in a["identities"]} if a.get("identities")
                else V.advisory_identities(a.get("ecosystem"), a.get("package"), None,
                                           [a["source_url"]] if a.get("source_url") else []))
        for key in keys:
            for sid in index.get(key, []):
                out.setdefault((a["id"], sid), key)
    return out


def dry_run(servers: list, advisories: list, links: list) -> tuple:
    before_env = os.environ.get(V.SWITCH)
    try:
        off, on = _pairs(servers, advisories, False), _pairs(servers, advisories, True)
    finally:
        if before_env is None:
            os.environ.pop(V.SWITCH, None)
        else:
            os.environ[V.SWITCH] = before_env
    have = {(l["advisory_id"], l["server_id"]) for l in links}
    linked_servers = {sid for _, sid in have}
    severity = {a["id"]: (a.get("severity") or "UNKNOWN").upper() for a in advisories}
    url = {s["server_id"]: s.get("url") for s in servers}
    gained = []
    for (aid, sid), key in sorted(on.items()):
        if (aid, sid) in off or (aid, sid) in have:
            continue
        os.environ[V.SWITCH] = "1"
        try:
            page = bool(url.get(sid)) and V.package_page_key(url.get(sid)) == key
        finally:
            os.environ.pop(V.SWITCH, None) if before_env is None else os.environ.__setitem__(V.SWITCH, before_env)
        gained.append({"advisory_id": aid, "severity": severity.get(aid, "UNKNOWN"), "server_id": sid,
                       "url": url.get(sid), "match_value": key,
                       "why": "package_page" if page else "pypi_spelling"})
    by_why, by_sev = {}, {}
    for g in gained:
        by_why[g["why"]] = by_why.get(g["why"], 0) + 1
        by_sev[g["severity"]] = by_sev.get(g["severity"], 0) + 1
    summary = {"schema": "vuln-link-dry-run/1", "servers": len(servers), "advisories": len(advisories),
               "links_today": len(have), "links_gained": len(gained), "by_reason": by_why, "by_severity": by_sev,
               "servers_gaining_a_link": len({g["server_id"] for g in gained}),
               "servers_gaining_their_first_link": len({g["server_id"] for g in gained} - linked_servers),
               "links_lost": len(set(off) - set(on)),
               "note": "Links are advisory records attached to a listing. This counts links only; it moves no rating."}
    return gained, summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for name in ("servers", "advisories", "links", "out"):
        ap.add_argument("--" + name, type=Path, required=True)
    a = ap.parse_args(argv)
    out = a.out.resolve()
    if out == ROOT or ROOT in out.parents:
        print("refusing to write inside the checkout", file=sys.stderr)
        return 2
    os.environ.pop(V.SWITCH, None)
    servers, advisories, links = list(_rows(a.servers)), list(_rows(a.advisories)), list(_rows(a.links))
    gained, summary = dry_run(servers, advisories, links)
    out.mkdir(parents=True, exist_ok=True)
    (out / "gained.jsonl").write_text("".join(json.dumps(g, sort_keys=True) + "\n" for g in gained), encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, sort_keys=True))
    return 0 if summary["links_lost"] == 0 else 3


if __name__ == "__main__":
    raise SystemExit(main())
