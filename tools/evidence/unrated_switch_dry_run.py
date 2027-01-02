#!/usr/bin/env python3
"""unrated_switch_dry_run.py -- READ ONLY: every listing whose shown rating would change if the
"Unrated" display (UNRATED_DISPLAY, rating_evidence.py) were switched on, for the rating judge.

Writes two files into --out, in the shape zo-fleet-tools rating_switch_gate.py reads:
  dry_run.jsonl  one line per listing whose shown rating changes: old, new, protected flags,
                 official flag, prominence numbers and the evidence the rule looked at
  packet.json    the rule, the commit, the totals and where each number came from

"Shown" is what the listing's page shows: a second listing of a server shows its main listing's
rating (app/identity), so it is listed when the main listing changes. Listings in the held-back
agent-payments pool show no rating and are left out.

The planner is the registry sync's own (tools/rescore/apply_risk_tier_backfill.py), run twice per
batch: switch off (old) and switch on (new). The protected flags are worked out here a second time,
on their own, as a check on the planner: a correct dry run has none on a row that goes to Unrated.
Nothing is written to the database: the session is read-only. Prints totals only.

    python tools/evidence/unrated_switch_dry_run.py --dsn-file <path> --out <dir> --commit <sha>
        [--lookups <file.jsonl with server_id, lookups_30d>] [--tests-green]
"""
from __future__ import annotations

import argparse
import collections
import datetime as _dt
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tools" / "rescore")]

import apply_risk_tier_backfill as B  # noqa: E402
import rating_advisories as RA  # noqa: E402
import rating_evidence as R  # noqa: E402
import served_tier as ST  # noqa: E402
import decided_rating_changes as DRC  # noqa: E402
from trust_gating_override import _repo_key, is_masquerade, reported, trust_gate  # noqa: E402

RULE_ID = "unrated-0.60-low-medium-5"
RULE = ("A listing rated Low or Medium shows as Unrated when fewer than 60% of the axes that apply to its kind of server "
        "(open, refuses strangers, code or package only, not reached) could be checked. A listing named in a "
        "report, version floor or judge decision, flagged as a possible impersonation, or with an advisory or "
        "threat record on file keeps its rating. A High or Critical rating is a warning and is never withheld, also when a publisher cap shows it as "
        "Medium. A listing that says of itself that it is built to be vulnerable or to attack keeps its rating, and so does a listing the judge holds by id. "
        "A public advisory about the listing's own package or its own repository keeps its rating, fixed or not, and "
        "so does a listing with the name of a package its registry removed until someone has looked at whether it is that "
        "package (if the public record cannot tie them, it is a name clash); an advisory about another package from the same repository, or a name clash, does not. "
        "Version 5: a description that only repeats the name (whatever the punctuation, with or without the owner) is no description; "
        "words such as 'malicious MCP' or 'MCP attack' count as self-declared only when nothing in the text reads as defence (detect, scan, protect, block, guard, against); "
        "a listing whose address is a websocket or has no scheme is a running endpoint we have not reached, not a package; "
        "when our newest handshake got no clear answer, an older probe no longer makes the server 'open to anyone'; "
        "a package whose version record names an advisory or compromise report on any release keeps its rating; "
        "access control applies to a package on the reviewed list of repositories whose own code opens a network listener.")
UNDO = ("Unset UNRATED_DISPLAY on Fly, set tools/rescore/unrated_display.txt to 0 on main, then one full "
        "apply_risk_tier_backfill.py --apply.")
_REPORT_KINDS = {"version_floor": "version_floor", "decided_tier": "judge_decision", "own_review": "judge_decision"}
_STARS = ("stargazers_count", "stars")
_DOWNLOADS = ("downloads", "weekly_downloads", "download_count", "use_count", "installs")


def _switch(on: bool) -> None:
    os.environ[R.ENV_SWITCH] = "1" if on else "0"


def _number(meta: dict, keys: tuple) -> int:
    for k in keys:
        v = meta.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            return int(v)
    return 0


def basis(targets: dict, canon: dict, sid: str) -> str:
    """The listing whose rating this listing's page shows: its main listing, unless that one is hidden."""
    main = canon.get(sid, sid)
    return main if targets.get(main) is not None else sid


def shown(targets: dict, canon: dict, sid: str):
    """The tier the listing's page shows. None for a held-back listing: its page shows no rating."""
    return None if targets.get(sid) is None else targets.get(basis(targets, canon, sid))


def listing_flags(url, name, description=None) -> set:
    out = set()
    rep = reported(url)
    if rep is not None:
        out.add(_REPORT_KINDS.get(rep.get("kind"), "public_report"))
    if is_masquerade(url, name):
        out.add("impersonation")
    if _repo_key(url) in DRC.DECIDED or _repo_key(url) in DRC.DECIDED_TIERS:
        out.add("judge_decision")                    # read from the tables, whatever their switches say
    if R.self_declared_risk(name, description):
        out.add("self_declared_risk")                # not one of S1's flags, but the rule keeps these too
    return out


def _decided_ids() -> frozenset:
    return frozenset(e["server_id"] for t in (DRC.DECIDED, DRC.DECIDED_TIERS) for e in t.values())


_LOOKUP_WORDS = {"hit": "advisories found, none about this listing itself (see related)",
                 "none_found": "none found",
                 "could_not_look_up": "advisories could not be looked up",
                 "not_asked": "not looked up"}


def advisories_made_at():
    try:
        return json.loads(RA.DATA.read_text(encoding="utf-8")).get("made_at")
    except (OSError, ValueError, AttributeError):
        return None


def family_flags(cur, ids) -> dict:
    """{server_id: protected flags} over every listing of each server, read here on its own."""
    from app import rating_view as RV
    flags, hosts = {s: set() for s in ids}, {}
    for i in range(0, len(ids), 5000):
        part = ids[i:i + 5000]
        cur.execute(B._RECORD_SQL, (part,))
        for (sid,) in cur.fetchall():
            flags[sid].add("vulnerability")
        cur.execute(B._LISTINGS_SQL, (part,))
        for sid, _member, url, name, description in cur.fetchall():
            flags[sid] |= listing_flags(url, name, description)
            if RV.threat_host(url):
                hosts.setdefault(RV.threat_host(url), set()).add(sid)
    cur.execute("SELECT DISTINCT indicator_value FROM threat_intel_refs WHERE indicator_type = 'domain' "
                "AND indicator_value = ANY(%s)", (sorted(hosts),))
    for (host,) in cur.fetchall():
        for sid in hosts[host]:
            flags[sid].add("threat")
    return flags


def collect(cur) -> tuple:
    """(old targets, new targets, evidence by id, planner rows that change) over the whole register."""
    old, new, detail, moved, kept = {}, {}, {}, {}, {}
    for batch in B.iter_rows(cur, None):
        _switch(False)
        for r in batch:
            old[r[0]] = B.plan_row(*r)[0]
        _switch(True)
        held = B.withheld(cur, batch, detail, kept)
        for r in batch:
            new[r[0]] = B.plan_row(*r, withhold=r[0] in held)[0]
            if new[r[0]] != old[r[0]]:
                moved[r[0]] = r
    _switch(False)
    return old, new, detail, moved, kept


def undo_gives_back(old: dict, new: dict, moved: dict) -> bool:
    """Undo, dry: with the switch off, the planner turns each stored new value back into the old one."""
    _switch(False)
    return not B.unrated_on() and all(
        B.plan_row(*r[:4], new[s], *r[5:]) == (old[s], (s, new[s], old[s])) for s, r in moved.items())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dsn-file", required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=15432)
    ap.add_argument("--no-proxy-check", action="store_true")
    ap.add_argument("--out", required=True)
    ap.add_argument("--commit", required=True, help="the 40-hex commit on main this was run from")
    ap.add_argument("--lookups", help="JSONL of {server_id, lookups_30d}; without it every row says 0")
    ap.add_argument("--tests-green", action="store_true", help="CI was green on that commit, switch on and off")
    ap.add_argument("--chosen-by", default="Robin, decision card 2026-12-22 23:02Z (rule); rating judge decides the switch")
    ap.add_argument("--authors", default="claude-opus-5-6,claude-fable-5-2")
    a = ap.parse_args(argv)
    a.apply = False
    lookups = {}
    if a.lookups:
        for line in open(a.lookups, encoding="utf-8"):
            if line.strip():
                d = json.loads(line)
                lookups[d["server_id"]] = int(d["lookups_30d"])

    conn = B._connect(a)                             # read-only session
    B.prepare_session(conn, B.STATEMENT_TIMEOUT_S)
    B.take_tier_lock(conn, 900.0)
    cur = conn.cursor()
    made_at = _dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    old, new, detail, moved, kept = collect(cur)
    B.release_tier_lock(conn)

    cur.execute("SELECT si.server_id, si.canonical_server_id FROM server_identity si "
                "WHERE si.canonical_server_id <> si.server_id AND EXISTS (SELECT 1 FROM mcp_server_registry r "
                "WHERE r.server_id = si.canonical_server_id)")
    canon = dict(cur.fetchall())
    rated_total = sum(1 for s in old if shown(old, canon, s) in ST.TIERS)
    changed = sorted(s for s in old if shown(old, canon, s) != shown(new, canon, s))
    based = {s: basis(new, canon, s) for s in changed}
    mains = sorted(set(based.values()))
    need = sorted(set(changed) | set(mains))

    reg, labels = {}, {}
    for i in range(0, len(need), 5000):
        cur.execute("SELECT server_id, name, url, description, registry_source, metadata FROM mcp_server_registry "
                    "WHERE server_id = ANY(%s)", (need[i:i + 5000],))
        reg.update((r[0], r[1:]) for r in cur.fetchall())
    from app import axis_evidence as AE
    flags = family_flags(cur, mains)
    cur.execute("SELECT s.server_id, s.axis_name, s.label FROM mcp_llm_axis_scores s JOIN ("
                "SELECT DISTINCT ON (server_id) server_id, model_version FROM mcp_llm_axis_scores "
                "WHERE server_id = ANY(%s) ORDER BY server_id, scored_at DESC NULLS LAST, model_version DESC) m "
                "ON m.server_id = s.server_id AND m.model_version = s.model_version", (mains,))
    for sid, axis, label in cur.fetchall():
        labels.setdefault(sid, {})[axis] = label
    conn.close()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    buckets, kinds, flagged, warnings = collections.Counter(), collections.Counter(), 0, 0
    lookup_counts = collections.Counter()
    decided = _decided_ids()
    lines = []
    for sid in changed:
        main_id = based[sid]
        name, url, description, source, meta = reg.get(sid) or (None, None, None, None, None)
        m_name, m_url, m_desc, m_source, m_meta = reg.get(main_id) or (name, url, description, source, meta)
        was, now = shown(old, canon, sid), shown(new, canon, sid)
        prot = listing_flags(url, name, description) | flags.get(main_id, set())
        if {sid, main_id} & decided or R.held_at_rating([sid, main_id]):
            prot.add("judge_decision")
        if RA.keeps_rating([sid, main_id]):
            prot.add("public_advisory")
        prot = sorted(prot)
        warnings += was not in R.WITHHOLDABLE or R.is_warning((labels.get(main_id) or {}).get("overall_risk"))
        flagged += bool(prot)
        ev = detail.get(main_id) or {}
        own_meta, main_meta = AE._meta(meta), AE._meta(m_meta)
        official = bool(trust_gate(m_url, m_name, {}, m_source).get("trusted") or AE.maintainer_from_registry(m_source, m_name)
                        or m_source == "curated_hosted")
        row = {"server_id": sid, "old": was, "new": now, "protected": prot, "official": official,
               "lookups_30d": lookups.get(sid, 0) + (lookups.get(main_id, 0) if main_id != sid else 0),
               "stars": _number(own_meta, _STARS) or _number(main_meta, _STARS),
               "downloads": _number(own_meta, _DOWNLOADS) or _number(main_meta, _DOWNLOADS),
               "name": name, "url": url,
               "evidence": {
                   "main_listing": main_id if main_id != sid else None, "source": m_source,
                   "kind": ev.get("kind"), "kind_label": R.KIND_PHRASES.get(ev.get("kind")),
                   "axes_that_apply": ev.get("of"), "axes_checked": ev.get("count"),
                   "checked": ev.get("checked"), "not_checked": ev.get("missing"),
                   "does_not_apply": ev.get("not_applicable"), "own_checks": ev.get("own_checks"),
                   "has_description": R.has_description(m_desc, m_name),
                   # Our own tables at the time of the run, over every listing of the server. This
                   # is what the rule read; it is not a fresh lookup at an advisory database.
                   "advisory_on_file": "vulnerability" in flags.get(main_id, set()),
                   "threat_on_file": "threat" in flags.get(main_id, set()),
                   # Public sources read on the tower (rating_advisories.py). A row here has none
                   # that keeps a rating, or it would not be in this file; "related" ones were
                   # considered and are not about this listing.
                   "public_advisory_lookup": _LOOKUP_WORDS[RA.lookup_status([sid, main_id])],
                   "public_advisories_related_not_its_own": [
                       {k: r.get(k) for k in ("id", "package", "fixed_in_current", "whose")}
                       for r in RA.related([sid, main_id])],
                   "description": (m_desc or "")[:400],
                   "labels": {k: v for k, v in sorted((labels.get(main_id) or {}).items()) if k != "overall_risk"}}}
        lines.append(json.dumps(row, ensure_ascii=False, sort_keys=True))
        lookup_counts[row["evidence"]["public_advisory_lookup"]] += 1
        buckets[f"{was}->{now}"] += 1
        kinds[ev.get("kind")] += 1
    body = "\n".join(lines) + ("\n" if lines else "")
    (out / "dry_run.jsonl").write_text(body, encoding="utf-8", newline="\n")
    undo_ok = undo_gives_back(old, new, moved)
    packet = {
        "schema": "rating-switch-packet/0.1", "switch_id": R.ENV_SWITCH, "rule_id": RULE_ID, "commit": a.commit,
        "rule": RULE, "chosen_by": a.chosen_by, "dry_run_made_at": made_at,
        "rated_total": rated_total,
        "rated_total_source": "this run: listings whose page shows LOW, MEDIUM, HIGH or CRITICAL with the switch off "
                              "(apply_risk_tier_backfill planner over mcp_server_registry, second listings via server_identity)",
        "tests_green_on": bool(a.tests_green), "tests_green_off": bool(a.tests_green),
        "undo": UNDO, "undo_dry_run": bool(undo_ok),
        "prominence_source": ("official: verified publisher list, publisher-verified official MCP Registry namespace, "
                              "or curated_hosted source. stars/downloads: the listing's stored metadata. lookups_30d: "
                              + ("file " + os.path.basename(a.lookups) if a.lookups else
                                 "not held per listing anywhere; every row says 0, use stars")),
        "author_models": [m for m in a.authors.split(",") if m],
        "equal_passes": False,
        "changed_total": len(changed), "changed_main_listings": len(mains),
        "advisory_source": "evidence.advisory_on_file / threat_on_file: our vuln_links and threat_intel_refs tables "
                           "at the time of the run, over every listing of the server; false means none on file, "
                           "not that an advisory database was asked again. evidence.public_advisory_lookup: "
                           "rating_advisories.json made " + str(advisories_made_at()) + " from three public sources "
                           "(OSV export by package; OSV export by the package name in the repository's root "
                           "manifest; GitHub repository advisories). Classes that keep a rating: own_package, "
                           "own_repository, name_only_unproven (none in this file once looked at). Classes that do not: other_package_same_repository, "
                           "name_coincidence. 'none found' can rest on the package alone when the repository could "
                           "not be read, and monorepo subfolders were not read",
        "kept_for_a_public_advisory": sum(1 for why in kept.values() if "public_advisory" in why),
        "public_advisory_lookup": dict(sorted(lookup_counts.items())),
        "rows_with_a_protected_flag": flagged, "rows_that_were_high_or_critical": warnings,
        "thin_but_kept_for_a_record_on_file": dict(sorted(collections.Counter(
            w for why in kept.values() for w in why).items())),
        "buckets": dict(sorted(buckets.items())),
        "kinds": {str(k): v for k, v in sorted(kinds.items(), key=lambda kv: str(kv[0]))},
        "dry_run_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
    }
    (out / "packet.json").write_text(json.dumps(packet, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: packet[k] for k in ("rated_total", "changed_total", "changed_main_listings",
                                             "rows_with_a_protected_flag", "rows_that_were_high_or_critical",
                                             "thin_but_kept_for_a_record_on_file", "buckets", "kinds", "undo_dry_run",
                                             "dry_run_sha256")}, indent=1))
    return 0 if not (flagged or warnings) else 2


if __name__ == "__main__":
    sys.exit(main())
