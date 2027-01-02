#!/usr/bin/env python3
"""Which advisory links would a fetch-and-relink under VULN_LINK_PACKAGE_IDENTITY=1 add? Read-only.

It reads exported rows and OSV zips, and no database:

  --servers  JSON lines: server_id, url, name, meta (the text of the meta column, or null)
  --links    JSON lines: advisory_id, server_id, match_basis, match_value (the links that exist today)
  --osv      an OSV ecosystem all.zip (repeatable)

Every record in the zips is read the way an ingest with the switch set would store it (own
repositories only, no withdrawn records; see vuln_identity) and linked to the exported listings.
It writes to --out (outside the checkout):

  would_add.jsonl     links a relink would add, each with its basis (package_exact, repo_exact,
                      repo_other_package) and the advisory's package
  not_remade.jsonl    links that exist today and that the rules would not make again
  summary.json        counts (schema vuln-link-dry-run/2)

It writes nothing else and changes no link, rating or page. (--advisories is accepted and ignored:
stored advisory rows that the next ingest does not rewrite make no link.)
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
        out: dict = {}
        for rec in records:
            adv = normalize(rec) if isinstance(rec, dict) else None
            if not adv:
                continue
            if adv["id"] in out:      # the same advisory in a second ecosystem's export: its identities are added
                out[adv["id"]]["identities"] = sorted(set(out[adv["id"]]["identities"]) | set(adv["_identities"]))
                continue
            out[adv["id"]] = {"id": adv["id"], "severity": adv["severity"], "ecosystem": adv["ecosystem"],
                              "package": adv["package"], "identities": adv["_identities"]}
        return list(out.values())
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
    if not a.osv:
        print("give --osv: the stored advisory rows no longer say what a relink under the switch does", file=sys.stderr)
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
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
