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

With --osv FILE (an OSV ecosystem all.zip, repeatable) it answers the question a relink asks
instead: every record in the zips is read the way an ingest with the switch set would store it
(own repositories only, see vuln_identity.own_repositories) and linked to the exported listings.
It then writes

  would_add.jsonl     links a relink would add, each with its basis (package_exact, repo_exact,
                      repo_other_package) and the advisory's package
  not_remade.jsonl    links that exist today and that the rule would not make again
  summary.json        counts (schema vuln-link-dry-run/2)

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
        keys = (V.linkable(a["identities"]) if a.get("identities")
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


def osv_records(paths):
    """Each JSON record in the given OSV all.zip files, one at a time."""
    import zipfile
    for path in paths:
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                if n.endswith(".json"):
                    try:
                        yield json.loads(z.read(n))
                    except ValueError:
                        continue


def as_ingested(records) -> list:
    """Advisories as an ingest with the switch set would store them (id, severity, package, identities)."""
    os.environ.setdefault("DATABASE_URL", "sqlite://")
    from vuln_osv_ingestor import normalize
    before = os.environ.get(V.SWITCH)
    os.environ[V.SWITCH] = "1"
    try:
        out = []
        for rec in records:
            adv = normalize(rec) if isinstance(rec, dict) else None
            if adv:
                out.append({"id": adv["id"], "severity": adv["severity"], "ecosystem": adv["ecosystem"],
                            "package": adv["package"], "identities": adv["_identities"]})
        return out
    finally:
        os.environ.pop(V.SWITCH, None) if before is None else os.environ.__setitem__(V.SWITCH, before)


def relink_dry_run(servers: list, fresh: list, links: list) -> tuple:
    """(would_add, not_remade, summary) for a relink of `fresh` advisories with the switch set."""
    before = os.environ.get(V.SWITCH)
    os.environ[V.SWITCH] = "1"
    try:
        index: dict = {}
        for s in servers:
            for key, source in V.server_identity_sources(s.get("url"), s.get("name"), _meta(s.get("meta"))).items():
                index.setdefault(key, []).append((s["server_id"], source, V.repo_key(s.get("url")), s.get("url"),
                                                  s.get("name")))
        shared = V.shared_roots((key, e[4], e[3]) for key, rows in index.items()
                                if key.startswith("repo:") for e in rows if e[1] == "repo")
        made: dict = {}
        for a in fresh:
            keys = V.linkable(a["identities"])
            for key in sorted(keys):
                for sid, source, listing_repo, listing_url, listing_name in index.get(key, []):
                    basis = V.link_basis(keys, a.get("package"), key, source, listing_repo, listing_url,
                                         listing_name, key in shared)
                    if basis:
                        made.setdefault((a["id"], sid), (key, basis, a))
    finally:
        os.environ.pop(V.SWITCH, None) if before is None else os.environ.__setitem__(V.SWITCH, before)
    have = {(l["advisory_id"], l["server_id"]): l for l in links}
    url = {s["server_id"]: s.get("url") for s in servers}
    would_add = [{"advisory_id": aid, "server_id": sid, "url": url.get(sid), "match_value": key,
                  "match_basis": basis, "severity": (a.get("severity") or "UNKNOWN").upper(),
                  "ecosystem": a.get("ecosystem"), "package": a.get("package")}
                 for (aid, sid), (key, basis, a) in sorted(made.items()) if (aid, sid) not in have]
    fresh_ids = {a["id"] for a in fresh}
    not_remade = [{"advisory_id": aid, "server_id": sid, "url": url.get(sid),
                   "match_basis": l.get("match_basis"), "match_value": l.get("match_value"),
                   "advisory_in_the_zips": aid in fresh_ids}
                  for (aid, sid), l in sorted(have.items()) if (aid, sid) not in made]

    def count(rows, field):
        got: dict = {}
        for r in rows:
            got[str(r.get(field))] = got.get(str(r.get(field)), 0) + 1
        return got
    summary = {"schema": "vuln-link-dry-run/2", "servers": len(servers), "advisories_read": len(fresh),
               "links_today": len(have), "would_add": len(would_add),
               "would_add_by_basis": count(would_add, "match_basis"),
               "would_add_by_severity": count(would_add, "severity"),
               "servers_gaining_a_link": len({r["server_id"] for r in would_add}),
               "servers_gaining_their_first_link": len({r["server_id"] for r in would_add} - {s for _, s in have}),
               "links_today_not_remade": len(not_remade),
               "note": "A relink only adds: links_today_not_remade stay in the table unless someone removes "
                       "them. This counts links only; it moves no rating."}
    return would_add, not_remade, summary


def _write(path: Path, rows: list) -> None:
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for name in ("servers", "links", "out"):
        ap.add_argument("--" + name, type=Path, required=True)
    ap.add_argument("--advisories", type=Path)
    ap.add_argument("--osv", type=Path, action="append", default=[])
    a = ap.parse_args(argv)
    out = a.out.resolve()
    if out == ROOT or ROOT in out.parents:
        print("refusing to write inside the checkout", file=sys.stderr)
        return 2
    if not a.osv and not a.advisories:
        print("give --advisories (switch on versus off) or --osv (a relink under the switch)", file=sys.stderr)
        return 2
    os.environ.pop(V.SWITCH, None)
    if a.osv:
        servers, links = list(_rows(a.servers)), list(_rows(a.links))
        would_add, not_remade, summary = relink_dry_run(servers, as_ingested(osv_records(a.osv)), links)
        out.mkdir(parents=True, exist_ok=True)
        _write(out / "would_add.jsonl", would_add)
        _write(out / "not_remade.jsonl", not_remade)
        (out / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(summary, sort_keys=True))
        return 0
    servers, advisories, links = list(_rows(a.servers)), list(_rows(a.advisories)), list(_rows(a.links))
    gained, summary = dry_run(servers, advisories, links)
    out.mkdir(parents=True, exist_ok=True)
    (out / "gained.jsonl").write_text("".join(json.dumps(g, sort_keys=True) + "\n" for g in gained), encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, sort_keys=True))
    return 0 if summary["links_lost"] == 0 else 3


if __name__ == "__main__":
    raise SystemExit(main())
