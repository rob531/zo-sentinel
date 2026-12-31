#!/usr/bin/env python3
"""Find public advisories that name packages in the register, without anyone forwarding a report.

Report-only. It reads the public OSV export (npm and PyPI, one download each), keeps the records
changed in the last --since-days that name a package the register lists, and writes what it found:

  <out>/report.json          every hit: advisory, package, the register's listings, what it proposes
  <out>/proposed_lines.txt   lines for tools/evidence/version_ratings_packages.txt, not yet applied
  <out>/for_the_judge.md     the hits a person or the rating judge should see, in plain words

It changes no rating, no page and no file in the checkout. A proposed line reaches the Versions
table only when someone (or a later step) adds it to the package list and runs
version_ratings_refresh.py; a compromised-package record reaches the version floor only through
version_floor_refresh.py. Ids given with --ids (for example the `top=` id of a weekly watch line)
are looked up by id as well, also among source-repository records, and an id found nowhere is
reported as "not in the export" so a miss is visible.

The register's packages come from --crosswalk: a JSON-lines or tab-separated file with server_id,
ecosystem (npm or pypi) and package for each listing. This tool does not read the database.

Switch: tools/evidence/advisory_reader.txt. 1 = run, anything else = exit at once, writing nothing.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Iterable, Mapping, Optional

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import version_ratings_refresh as R  # noqa: E402

VS = R.VS
SCHEMA = "advisory-reader/1"
SWITCH_FILE = HERE / "advisory_reader.txt"
ID = re.compile(r"\b(CVE-\d{4}-\d{4,7}|GHSA(?:-[23456789cfghjmpqrvwx]{4}){3}|MAL-\d{4}-\d+|PYSEC-\d{4}-\d+)\b", re.I)
_MODIFIED = re.compile(rb'"modified"\s*:\s*"(\d{4}-\d{2}-\d{2})')
_ECOS = ("npm", "pypi")
MAX_PROPOSED = 25            # more than this in one run is reported and left for a person
MAX_SOURCE_LOOKUPS = 40      # registry pages read for one source-repository record, per ecosystem


def switched_on(path: Optional[Path] = None) -> bool:
    try:
        lines = [l.strip() for l in (path or SWITCH_FILE).read_text(encoding="utf-8").splitlines()]
    except OSError:
        return False
    return [l for l in lines if l and not l.startswith("#")] == ["1"]


def pypi_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def read_crosswalk(path: Path) -> dict:
    """{ecosystem: {package: [server ids]}} from JSON lines or a tab-separated file with a header.
    A row with an unknown ecosystem, or a name that is not a package key, is counted and left out."""
    out: dict = {eco: {} for eco in _ECOS}
    out["left_out"] = 0
    text = path.read_text(encoding="utf-8-sig")
    rows: Iterable[Mapping]
    first = next((l for l in text.splitlines() if l.strip()), "")
    if first.lstrip().startswith("{"):
        rows = (json.loads(l) for l in text.splitlines() if l.strip())
    else:
        head = [h.strip() for h in first.split("\t")]
        rows = (dict(zip(head, l.split("\t"))) for l in text.splitlines()[1:] if l.strip())
    for row in rows:
        eco = str(row.get("ecosystem") or "").strip().lower()
        name = str(row.get("package") or "").strip()
        sid = str(row.get("server_id") or "").strip()
        key = R.norm_key(f"{eco}:{name}") if eco in _ECOS else None
        if key is None or not re.fullmatch(r"[0-9a-f]{8,64}", sid):
            out["left_out"] += 1
            continue
        ids = out[eco].setdefault(key.split(":", 1)[1], [])
        if sid not in ids:
            ids.append(sid)
    return out


def ids_in(text: str) -> list:
    """Advisory ids in free text, in first-seen order, spelled as the databases spell them."""
    seen: list = []
    for m in ID.finditer(text or ""):
        raw = m.group(1)
        aid = raw.upper() if not raw.upper().startswith("GHSA") else "GHSA" + raw[4:].lower()
        if aid not in seen:
            seen.append(aid)
    return seen


def _severity(doc: Mapping) -> Optional[str]:
    specific = doc.get("database_specific")
    word = specific.get("severity") if isinstance(specific, Mapping) else None
    return word.upper() if isinstance(word, str) and word.upper() in ("LOW", "MODERATE", "MEDIUM", "HIGH", "CRITICAL") else None


def _hit(doc: Mapping, eco: str, package: str, servers: list, listed: set, how: str) -> dict:
    kind = VS.advisory_kind(doc)
    key = f"{eco}:{package}"
    return {"id": doc["id"], "aliases": sorted(a for a in doc.get("aliases") or [] if isinstance(a, str))[:6],
            "kind": "compromise_report" if kind == VS.MALICIOUS else "vulnerability",
            "severity": _severity(doc), "published": R._day(doc.get("published")),
            "modified": R._day(doc.get("modified")), "withdrawn": bool(doc.get("withdrawn")),
            "package": key, "server_ids": sorted(servers), "found_by": how,
            "already_in_versions_list": key in listed,
            "summary": (doc.get("summary") or "")[:200] if isinstance(doc.get("summary"), str) else ""}


def scan_export(source, eco: str, packages: Mapping, since: str, want_ids: Iterable[str] = (),
                first_seen: Iterable[str] = ()) -> tuple:
    """(records naming a register package and changed on or after `since`, {wanted id seen: the
    packages of this ecosystem its record names}).

    One pass over an OSV all.zip, members read one at a time and never unpacked. A record is parsed
    only when its `modified` day is recent, it carries a wanted id, or it spells a package in
    `first_seen`: a package the register has only just learned the name of has every record
    reported once, old ones too. A member that cannot be read stops the scan: an incomplete read
    must not pass for "nothing new"."""
    want = {i.upper() for i in want_ids}
    names = set(packages)
    fresh = {n for n in first_seen if n in names}
    fresh_bytes = [n.encode("utf-8") for n in sorted(fresh)]
    hits, seen_ids = [], {}
    with zipfile.ZipFile(source) as archive:
        for info in archive.infolist():
            if info.is_dir() or not info.filename.endswith(".json"):
                continue
            if info.file_size > R.MEMBER_LIMIT:
                raise ValueError(f"member too large to read: {info.filename[:80]!r}")
            raw = archive.read(info)
            m = _MODIFIED.search(raw)
            recent = bool(m) and m.group(1).decode("ascii") >= since
            wanted = bool(want) and any(i.encode("ascii") in raw.upper() for i in want)
            maybe_fresh = False
            if fresh_bytes:      # a cheap screen; the exact match is made on the parsed record below
                text = raw.lower().replace(b"_", b"-").replace(b".", b"-") if eco == "pypi" else raw
                maybe_fresh = any(n in text for n in fresh_bytes)
            if not (recent or wanted or maybe_fresh):
                continue
            doc = json.loads(raw)
            if not isinstance(doc, dict) or not isinstance(doc.get("id"), str):
                continue
            mine = {i.upper() for i in [doc["id"], *(doc.get("aliases") or [])] if isinstance(i, str)} & want
            for i in mine:
                seen_ids.setdefault(i, set()).update(R._names(doc, eco))
            day = R._day(doc.get("modified")) or ""
            for name in sorted(R._names(doc, eco) & names):
                if day >= since:
                    hits.append((doc, name, "changed_recently"))
                elif mine:
                    hits.append((doc, name, "asked_by_id"))
                elif name in fresh:
                    hits.append((doc, name, "package_first_seen"))
    return hits, seen_ids


def source_record_hits(aid: str, crosswalk: Mapping) -> tuple:
    """(doc or None, [(ecosystem, package)]) for a source-repository record: the register's
    packages its text names exactly and whose registry record declares the record's repository.
    Both are checked by version_ratings_refresh.source_range_advisory, package by package; the
    word list here only keeps the registry lookups to the few names the text could mean."""
    doc = R.fetch(R.OSV_SOURCE.format(id=aid))
    if not isinstance(doc, dict) or not R._answers_to(doc, aid):
        return None, []
    text = " ".join(t for t in (doc.get("summary"), doc.get("details")) if isinstance(t, str))
    words = set(re.findall(r"@?[a-z0-9][a-z0-9._~-]*(?:/[a-z0-9._~-]+)?", text.lower()))
    words = {w.rstrip("._~-") for w in words}
    words |= {pypi_name(w) for w in words}
    out = []
    for eco in _ECOS:
        maybe = sorted(n for n in crosswalk[eco] if n in words or n.rsplit("/", 1)[-1] in words)
        for name in maybe[:MAX_SOURCE_LOOKUPS]:
            try:
                R.source_range_advisory(eco, name, aid)
            except R.Skip:
                continue
            except Exception:  # noqa: BLE001 -- one unreadable registry page must not stop the run
                continue
            out.append((eco, name))
    return doc, out


def listed_keys(*files: Optional[Path]) -> set:
    try:
        return set(R.wanted(R.COMPROMISED, *[f for f in files if f is not None and f.exists()]))
    except Exception:  # noqa: BLE001
        return set()


def run(crosswalk: Mapping, since: str, extra_ids: Iterable[str] = (), *, listed: Optional[set] = None,
        made_at: Optional[str] = None, first_seen: Optional[Mapping] = None) -> dict:
    listed = listed_keys(R.PACKAGES) if listed is None else listed
    extra = [i for i in dict.fromkeys(extra_ids)]
    hits, failed, seen = [], {}, {}
    for eco in _ECOS:
        if not crosswalk[eco]:
            continue
        folder = R._scratch()
        try:
            path = folder / "all.zip"
            R.download(R.OSV_ALL.format(eco=VS.ECOSYSTEMS[eco]), path)
            found, seen_ids = scan_export(path, eco, crosswalk[eco], since, extra, (first_seen or {}).get(eco, ()))
            for i, named in seen_ids.items():
                seen.setdefault(i, set()).update(f"{eco}:{n}" for n in named)
            for doc, name, how in found:
                hits.append(_hit(doc, eco, name, crosswalk[eco][name], listed, how))
        except Exception as exc:  # noqa: BLE001 -- that ecosystem is reported as failed, not as quiet
            failed[eco] = type(exc).__name__
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    source_only, nowhere, unlisted = [], [], []
    for aid in extra:
        if aid.upper() in seen:
            # In a package export, so it is a real record; say so even when no package it names is
            # in the register, or the id would be in no list at all.
            if not any(f"{eco}:{n}" in seen[aid.upper()] for eco in _ECOS for n in crosswalk[eco]):
                unlisted.append({"id": aid, "packages": sorted(seen[aid.upper()])[:20]})
            continue
        try:
            doc, pairs = source_record_hits(aid, crosswalk)
        except Exception as exc:  # noqa: BLE001
            failed[f"id:{aid}"] = type(exc).__name__
            continue
        if doc is None:
            nowhere.append(aid)
            continue
        if not pairs:
            source_only.append({"id": aid, "summary": (doc.get("summary") or "")[:200]})
        for eco, name in pairs:
            hit = _hit(doc, eco, name, crosswalk[eco][name], listed, "source_repository_record")
            hit["source_record"] = True
            hits.append(hit)
    hits.sort(key=lambda h: (h["kind"] != "compromise_report", h["package"], h["id"]))
    proposed: dict = {}
    for h in hits:
        # A source-repository record is never proposed by this tool: carried over, it marks every
        # release as not settled, fixed ones too. It is shown to the judge, and a person adds it.
        if h["withdrawn"] or h["already_in_versions_list"] or h.get("source_record"):
            continue
        ids = proposed.setdefault(h["package"], [])
        if h["id"] not in ids:
            ids.append(h["id"])
    lines = [f"{key}={'+'.join(ids)}" for key, ids in sorted(proposed.items())]
    return {"schema": SCHEMA, "made_at": made_at or _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "since": since, "register_packages": {eco: len(crosswalk[eco]) for eco in _ECOS},
            "crosswalk_rows_left_out": crosswalk.get("left_out", 0),
            "export_failed": failed, "complete": not failed,
            "hits": hits, "asked_ids": extra, "asked_ids_not_in_the_export": nowhere,
            "asked_ids_naming_no_register_package": source_only,
            "asked_ids_in_a_package_export_naming_no_register_package": unlisted,
            "proposed_lines": lines[:MAX_PROPOSED], "proposed_lines_held_back": lines[MAX_PROPOSED:],
            "rating_note": ("Nothing here changes a rating. A vulnerability record never floors a listing; "
                            "a compromise report reaches the version floor only through version_floor_refresh.py.")}


def for_the_judge(report: Mapping) -> str:
    out = [f"# Advisory reader, {report['made_at']}", "",
           f"Public OSV records changed since {report['since']} that name a package the register lists. "
           "Report only: nothing here changed a rating, a page or a file.", ""]
    if not report["complete"]:
        out += [f"**Incomplete run.** Could not read: {', '.join(sorted(report['export_failed']))}. "
                "Treat silence about those as unknown, not as nothing new.", ""]
    mal = [h for h in report["hits"] if h["kind"] == "compromise_report" and not h["withdrawn"]]
    vul = [h for h in report["hits"] if h["kind"] == "vulnerability" and not h["withdrawn"]]
    out += [f"## Compromise reports ({len(mal)})", ""]
    out += [f"- {h['id']} names `{h['package']}` (listings: {', '.join(h['server_ids'][:4])}"
            f"{' and more' if len(h['server_ids']) > 4 else ''}). A version floor candidate: run version_floor_refresh.py."
            for h in mal] or ["- none"]
    out += ["", f"## Vulnerability records ({len(vul)})", ""]
    out += [f"- {h['id']}{' (' + h['severity'] + ')' if h['severity'] else ''} names `{h['package']}` "
            f"(listings: {', '.join(h['server_ids'][:4])}{' and more' if len(h['server_ids']) > 4 else ''})"
            f"{'; already in the Versions data' if h['already_in_versions_list'] else ''}"
            f"{'; a source-repository record, not proposed: carried over as it stands, every release would read not settled' if h.get('source_record') else ''}."
            for h in vul] or ["- none"]
    if report["asked_ids_not_in_the_export"]:
        out += ["", "## Asked for by id and in no public export", ""]
        out += [f"- {i}: nothing to cite yet." for i in report["asked_ids_not_in_the_export"]]
    if report["asked_ids_naming_no_register_package"]:
        out += ["", "## Asked for by id; a source-repository record that names no package we list", ""]
        out += [f"- {r['id']}: {r['summary']}" for r in report["asked_ids_naming_no_register_package"]]
    if report.get("asked_ids_in_a_package_export_naming_no_register_package"):
        out += ["", "## Asked for by id; a package record that names no package we list", ""]
        out += [f"- {r['id']}: names {', '.join('`' + p + '`' for p in r['packages']) or 'no npm or PyPI package'}."
                for r in report["asked_ids_in_a_package_export_naming_no_register_package"]]
    if report["proposed_lines_held_back"]:
        out += ["", f"{len(report['proposed_lines_held_back'])} more proposed lines were held back "
                    f"(limit {MAX_PROPOSED} a run): see report.json."]
    return "\n".join(out) + "\n"


def write_out(report: Mapping, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    (out / "proposed_lines.txt").write_text("".join(l + "\n" for l in report["proposed_lines"]), encoding="utf-8")
    (out / "for_the_judge.md").write_text(for_the_judge(report), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--crosswalk", type=Path, required=True, help="server_id, ecosystem, package per listing")
    ap.add_argument("--out", type=Path, required=True, help="folder for the three output files (outside the checkout)")
    ap.add_argument("--since-days", type=int, default=8)
    ap.add_argument("--ids", type=Path, help="a text file; every advisory id found in it is looked up by id too")
    ap.add_argument("--first-seen", type=Path,
                    help="crosswalk rows for packages learned since the last run: every record naming one is reported, old ones too")
    args = ap.parse_args(argv)
    if not switched_on():
        print("advisory reader is switched off (tools/evidence/advisory_reader.txt): nothing read, nothing written")
        return 0
    root = Path(R.ROOT).resolve()
    out = args.out.resolve()
    if out == root or root in out.parents:
        print("refusing to write inside the checkout: give --out a folder outside it", file=sys.stderr)
        return 2
    if not 1 <= args.since_days <= 400:
        print("--since-days must be between 1 and 400", file=sys.stderr)
        return 2
    since = (_dt.datetime.now(_dt.timezone.utc).date() - _dt.timedelta(days=args.since_days)).isoformat()
    extra = ids_in(args.ids.read_text(encoding="utf-8", errors="replace")) if args.ids else []
    learned = read_crosswalk(args.first_seen) if args.first_seen and args.first_seen.exists() else None
    report = run(read_crosswalk(args.crosswalk), since, extra,
                 first_seen={eco: set(learned[eco]) for eco in _ECOS} if learned else None)
    write_out(report, out)
    print(f"hits: {len(report['hits'])}  proposed lines: {len(report['proposed_lines'])}  "
          f"not in the export: {len(report['asked_ids_not_in_the_export'])}  complete: {report['complete']}")
    return 0 if report["complete"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
