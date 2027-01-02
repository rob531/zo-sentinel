#!/usr/bin/env python3
"""Fetch-and-relink of advisory links under VULN_LINK_PACKAGE_IDENTITY, as one run that can be undone.

  --osv FILE         an OSV ecosystem all.zip already on disk (repeatable); this tool downloads nothing
  --dsn-file FILE    a file holding the database URL (read, never printed); else DATABASE_URL is used
  --out DIR          where the run's files go (outside the checkout)
  --hold-servers F   a file of server ids, one a line, that take no new link in this run
  --apply            write; without it the tool only says what it would read
  --undo-links T     delete the links one run wrote, T being that run's run_at from manifest.json

A run with --apply:
  1. copies every row of vuln_advisories to DIR/vuln_advisories_before.jsonl.gz (the way back);
  2. ingests the zips with the switch set in this process only (own repositories, no withdrawn records);
  3. relinks; every link it writes carries one linked_at, the run's id;
  4. writes DIR/manifest.json with the counts and that run id.

Off switch: tools/evidence/vuln_link_apply.txt set to 0. It changes no rating; ratings read links.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
SWITCH_FILE = Path(__file__).with_suffix(".txt")
COLUMNS = ("id", "feed", "summary", "severity", "ecosystem", "package", "affected_ranges", "aliases",
           "source_url", "published_at", "fetched_at", "identities", "content_hash")


def allowed() -> bool:
    try:
        lines = [l.strip() for l in SWITCH_FILE.read_text(encoding="utf-8").splitlines()]
    except OSError:
        return False
    return [l for l in lines if l and not l.startswith("#")][:1] == ["1"]


def dump_advisories(db, path: Path) -> int:
    from sqlalchemy import select
    from app.models import VulnAdvisory
    n = 0
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for row in db.execute(select(VulnAdvisory)).scalars():
            fh.write(json.dumps({c: getattr(row, c, None) for c in COLUMNS}, default=str, sort_keys=True) + "\n")
            n += 1
    return n


def apply(db, zips: list, out: Path, hold=()) -> dict:
    import vuln_identity as V
    from vuln_link_dry_run import osv_records
    from vuln_osv_ingestor import ingest
    from vuln_registry_linker import relink
    out.mkdir(parents=True, exist_ok=True)
    before = dump_advisories(db, out / "vuln_advisories_before.jsonl.gz")
    was = os.environ.get(V.SWITCH)
    os.environ[V.SWITCH] = "1"
    try:
        ingested = ingest(db, lambda: osv_records(zips))
        linked = relink(db, hold=hold)
    finally:
        os.environ.pop(V.SWITCH, None) if was is None else os.environ.__setitem__(V.SWITCH, was)
    manifest = {"schema": "vuln-link-apply/1", "zips": [Path(z).name for z in zips], "advisories_before": before,
                "ingest": ingested, "relink": linked, "held_servers": sorted(hold),
                "undo": "vuln_link_apply.py --undo-links " + linked["run_at"]}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def undo_links(db, run_at: str) -> int:
    """Delete exactly the links whose linked_at is that run's instant. Returns how many."""
    from sqlalchemy import delete
    from app.models import VulnLink
    when = datetime.fromisoformat(run_at).replace(tzinfo=None)
    gone = db.execute(delete(VulnLink).where(VulnLink.linked_at == when)).rowcount
    db.commit()
    return gone


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--osv", type=Path, action="append", default=[])
    ap.add_argument("--dsn-file", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--hold-servers", type=Path)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--undo-links")
    a = ap.parse_args(argv)
    if not allowed():
        print("off: tools/evidence/vuln_link_apply.txt is not 1")
        return 0
    if a.dsn_file:
        os.environ["DATABASE_URL"] = a.dsn_file.read_text(encoding="utf-8-sig").strip()
    from app.db import SessionLocal
    if a.undo_links:
        print(json.dumps({"links_deleted": undo_links(SessionLocal(), a.undo_links)}))
        return 0
    if not a.osv or not a.out:
        print("give --osv and --out", file=sys.stderr)
        return 2
    out = a.out.resolve()
    if out == ROOT or ROOT in out.parents:
        print("refusing to write inside the checkout", file=sys.stderr)
        return 2
    if not a.apply:
        print(json.dumps({"would_read": [str(z) for z in a.osv], "writes": "nothing without --apply"}))
        return 0
    hold = ()
    if a.hold_servers:
        hold = [l.strip() for l in a.hold_servers.read_text(encoding="utf-8-sig").splitlines() if l.strip()]
    manifest = apply(SessionLocal(), a.osv, out, hold)
    print(json.dumps({k: manifest[k] for k in ("advisories_before", "ingest", "relink", "undo")}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
