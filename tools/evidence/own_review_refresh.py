#!/usr/bin/env python3
"""own_review_refresh.py -- does the code still show what a rating from our own review says it shows?

A rating that rests on our own reading of a repository's code is pinned to the commit that was
read: each row of decided_rating_changes.DECIDED carries the commit, a link to the file at that
commit, and a short verbatim marker taken from the file. This tool re-reads the same file at the
repository's current head and says, per row:

    unchanged            the file at head is byte-for-byte the file that was read
    marker_present       the file changed, the marker is still in it
    marker_gone          the file is still there, the marker is not
    file_gone            the repository is there, the file is not
    repository_gone      neither the pinned file nor the head file can be read
    not_read             a network fault; says nothing about the code
    bad_row              the row itself does not hold together (link, commit and key disagree,
                         or the marker is not in the pinned file)

REPORT-ONLY. It never lowers, removes or edits a row. With --out it writes one JSON flag file
listing the rows whose state is marker_gone, file_gone or repository_gone; the rating-change gate
turns each into a case and decides. A row it could not read is never flagged.

    python tools/evidence/own_review_refresh.py                  # print the readings
    python tools/evidence/own_review_refresh.py --out flags.json # and write the flag file
Exit: 0 nothing flagged, 1 at least one row flagged or bad, 2 at least one row not read.

It reads public files from raw.githubusercontent.com only, as bytes: nothing fetched is run,
parsed as code or followed as a link.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Callable, Mapping, Optional
from urllib.parse import quote, unquote, urlsplit

RAW_HOST = "raw.githubusercontent.com"
MAX_BYTES = 2_000_000
SCHEMA = "own-review-refresh/1"
FLAGGED = ("marker_gone", "file_gone", "repository_gone")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_SEGMENT = re.compile(r"[A-Za-z0-9._@+~ -]{1,200}")

GONE = object()          # the address answers "no such file"


class NotRead(Exception):
    """The file could not be fetched for a reason that says nothing about the code."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):      # a moved repository is read as gone, never followed
        return None


def fetch(owner: str, repo: str, ref: str, path: str):
    """The file's bytes, GONE on 404, NotRead on anything else."""
    url = f"https://{RAW_HOST}/{quote(owner)}/{quote(repo)}/{quote(ref)}/{quote(path)}"
    req = urllib.request.Request(url, headers={"User-Agent": "own-review-refresh"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=20) as resp:
            body = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return GONE
        raise NotRead(f"HTTP {e.code}") from None
    except (OSError, ValueError) as e:
        raise NotRead(type(e).__name__) from None
    if len(body) > MAX_BYTES:
        raise NotRead("file larger than this tool reads")
    return body


def parse_row(key: str, row: Mapping) -> Optional[dict]:
    """owner, repo, commit, path and marker of one row, or None when the row does not hold together."""
    try:
        pinned, marker, url = row["pinned"], row["marker"], row["url"]
        if not (isinstance(key, str) and isinstance(pinned, str) and isinstance(marker, str)
                and isinstance(url, str) and _COMMIT.fullmatch(pinned)):
            return None
        if not 4 <= len(marker) <= 300 or "\n" in marker or marker != marker.strip():
            return None
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.hostname != "github.com" or parts.port is not None
                or parts.username is not None or parts.query):
            return None
        seg = [unquote(s) for s in parts.path.strip("/").split("/")]
        if len(seg) < 5 or seg[2] != "blob" or seg[3] != pinned:
            return None
        owner, repo, path = seg[0], seg[1], seg[4:]
        if not (_NAME.fullmatch(owner) and _NAME.fullmatch(repo) and f"{owner}/{repo}".lower() == key):
            return None
        if any(s in (".", "..") or not _SEGMENT.fullmatch(s) for s in path):
            return None
        return {"owner": owner, "repo": repo, "pinned": pinned, "path": "/".join(path), "marker": marker}
    except (KeyError, TypeError, ValueError):
        return None


def read_row(key: str, row: Mapping, get: Callable = fetch) -> dict:
    """One row's reading: {"repo", "state", "detail", ...}."""
    out = {"repo": key, "decision_id": row.get("decision_id") if isinstance(row, Mapping) else None,
           "server_id": row.get("server_id") if isinstance(row, Mapping) else None}
    if isinstance(key, str) and key.startswith("npm:") and isinstance(row, Mapping):
        # A decision pinned to one published npm release. A release never changes once published,
        # so there is nothing at a "head" to compare; this tool does not read the registry.
        return {**out, "state": "release_pinned", "pinned": row.get("pinned"),
                "detail": "decided from one published release; not re-read by this tool"}
    p = parse_row(key, row) if isinstance(row, Mapping) else None
    if p is None:
        return {**out, "state": "bad_row", "detail": "the link, the pinned commit and the key do not agree"}
    out.update(pinned=p["pinned"], path=p["path"])
    marker = p["marker"].encode("utf-8")
    try:
        then = get(p["owner"], p["repo"], p["pinned"], p["path"])
        now = get(p["owner"], p["repo"], "HEAD", p["path"])
    except NotRead as e:
        return {**out, "state": "not_read", "detail": str(e)}
    if then is not GONE and marker not in then:
        return {**out, "state": "bad_row", "detail": "the marker is not in the file at the pinned commit"}
    if now is GONE:
        if then is GONE:
            return {**out, "state": "repository_gone",
                    "detail": "neither the pinned file nor the file at head can be read"}
        return {**out, "state": "file_gone", "detail": "the file is not at the repository's head"}
    out["head_sha256"] = hashlib.sha256(now).hexdigest()
    if then is not GONE and now == then:
        return {**out, "state": "unchanged", "detail": "the file at head is the file that was read"}
    if marker in now:
        return {**out, "state": "marker_present", "detail": "the file changed; the marker is still in it"}
    return {**out, "state": "marker_gone", "detail": "the file at head no longer holds the marker"}


def refresh(decided: Mapping, get: Optional[Callable] = None, now: Optional[str] = None) -> dict:
    get = get or fetch
    rows = [read_row(k, decided[k], get) for k in sorted(decided)]
    return {"schema": SCHEMA,
            "read_at": now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "rows": rows,
            "flagged": [r for r in rows if r["state"] in FLAGGED],
            "note": "A flagged row is a case for the rating-change gate. This tool changes no rating."}


def exit_code(report: Mapping) -> int:
    states = {r["state"] for r in report["rows"]}
    if "not_read" in states:
        return 2
    return 1 if states & {*FLAGGED, "bad_row"} else 0


def _table() -> dict:
    try:
        import decided_rating_changes
    except ImportError:
        return {}
    rows = {}
    for name in ("DECIDED", "DECIDED_TIERS"):      # the tier rows promise "until re-checked": re-check them
        table = getattr(decided_rating_changes, name, {})
        if isinstance(table, Mapping):
            rows.update(table)
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", help="write the flag file (JSON) here")
    ap.add_argument("--table", help="read rows from this JSON file instead of decided_rating_changes.DECIDED")
    args = ap.parse_args(argv)
    if args.table:
        with open(args.table, encoding="utf-8") as fh:
            decided = json.load(fh)
        if not isinstance(decided, dict):
            print("the table file is not a JSON object")
            return 2
    else:
        decided = _table()
    report = refresh(decided)
    for r in report["rows"]:
        print(f"{r['state']:<16} {r['repo']}  {r['detail']}")
    print(f"rows: {len(report['rows'])}  flagged: {len(report['flagged'])}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(report, indent=1, sort_keys=True) + "\n")
    return exit_code(report)


if __name__ == "__main__":
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
    sys.exit(main())
