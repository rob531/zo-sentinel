"""Public advisories about a listing itself, held for one purpose: a thin Low or Medium rating
with such an advisory keeps showing (rating_evidence.py, "Unrated" display).

The file beside this module (rating_advisories.json) is written by
tools/evidence/build_rating_advisories.py from three public sources read on the tower: the OSV
export by package, the OSV export by the package name in the repository's manifest, and GitHub
repository advisories. Nothing here reaches the network or a database.

"keeps_rating" = the advisory names this listing's own package or its own repository, or the
listing has the name of a package the registry removed and nobody has yet looked at whether it is
that package (rating judge, 2026-12-31; once looked at and not tied to the listing, the builder
files it as a name clash). It keeps the rating whether or not the current release
is fixed; each record says which (fixed_in_current true, false, or null when it could not be
told). "related" = an advisory about another package from the same repository, or a name clash
with a package that points elsewhere. It is kept so a reader can see it was considered and never
keeps a rating. "lookup" says, for the listings that were asked about, whether the sources could
be read at all: "none_found" or "could_not_look_up".

This file feeds no visitor-facing advisory answer: those read vuln_links, which has no notion of
"fixed". A listing absent from the file was not necessarily looked up, so absence is not a finding.

Undo: empty "records" in the json (or delete both files and the three call sites).
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Iterable

DATA = Path(__file__).with_name("rating_advisories.json")
SCHEMA = "rating-advisories/1"
KEEPS = ("own_package", "own_repository", "name_only_unproven")
NOT_ASKED = "not_asked"


@lru_cache(maxsize=1)
def load() -> dict:
    """{"records": {server_id: {"keeps_rating": [...], "related": [...]}}, "lookup": {server_id: status}};
    both empty when the file is absent or malformed."""
    try:
        d = json.loads(DATA.read_text(encoding="utf-8"))
        if d.get("schema") != SCHEMA or not isinstance(d.get("records"), dict):
            return {"records": {}, "lookup": {}}
        out = {}
        for sid, rec in d["records"].items():
            if not (isinstance(sid, str) and isinstance(rec, dict)):
                continue
            own = [a for a in rec.get("keeps_rating") or [] if isinstance(a, dict) and a.get("id")]
            related = [a for a in rec.get("related") or [] if isinstance(a, dict) and a.get("id")]
            if own or related:
                out[sid] = {"keeps_rating": own, "related": related}
        lookup = {s: v for s, v in (d.get("lookup") or {}).items() if isinstance(s, str) and isinstance(v, str)}
        return {"records": out, "lookup": lookup}
    except (OSError, ValueError, TypeError, AttributeError):
        return {"records": {}, "lookup": {}}


def reset() -> None:
    load.cache_clear()


def keeping(server_ids: Iterable[str]) -> list:
    """The advisories that keep the rating of any of these listings showing."""
    recs = load()["records"]
    return [a for s in server_ids for a in (recs.get(s) or {}).get("keeps_rating", [])]


def related(server_ids: Iterable[str]) -> list:
    recs = load()["records"]
    return [a for s in server_ids for a in (recs.get(s) or {}).get("related", [])]


def keeps_rating(server_ids: Iterable[str]) -> bool:
    return bool(keeping(server_ids))


def lookup_status(server_ids: Iterable[str]) -> str:
    """"hit", "none_found", "could_not_look_up" or "not_asked", the most informative over the ids."""
    d, seen = load(), set()
    for s in server_ids:
        seen.add("hit" if s in d["records"] else d["lookup"].get(s, NOT_ASKED))
    return next((v for v in ("hit", "none_found", "could_not_look_up") if v in seen), NOT_ASKED)
