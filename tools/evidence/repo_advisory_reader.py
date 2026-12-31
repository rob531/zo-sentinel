#!/usr/bin/env python3
"""Read what the package-name pass of advisory_reader.py cannot see, repository by repository.

Report-only, and behind the same switch (tools/evidence/advisory_reader.txt). Two gaps are closed:

  1. An advisory a maintainer published on the repository itself, which reached no package
     database. Read from GitHub: GET /repos/{owner}/{repo}/security-advisories (published only).
  2. A package whose name differs from its repository's name. The name is read from the manifest
     at the repository's root (package.json, pyproject.toml, Cargo.toml) and kept only when the
     registry's own record of that package declares this repository. The kept rows are written as
     extra crosswalk rows, so the package-name pass looks those packages up too.

The register is far larger than one day's allowance of GitHub calls, so each run reads --budget
repositories: first the ones in --first that were never read (if given), then on from where the
last run stopped, lowest `rank` first when the repository list gives one. The place is kept in
--state, with the advisories already seen, so a later run reports only what is new or changed.
The state is saved every hundred repositories, so a stopped run loses nothing, and the run ends
by itself when the login's call allowance falls to --floor: the login is shared.

It changes no rating, no page and no file in the checkout. An advisory never floors a rating.
Text fetched from a repository is data: names and ids are taken from it, nothing in it is run.

  --repos FILE   JSON lines or tab-separated with a header: server_id, repo (owner/name), and
                 optionally rank (a whole number; lower is read earlier in each round)
  --state DIR    cursor.json, seen.json, derived_crosswalk.jsonl (outside the checkout)
  --out DIR      repo_report.json, repo_advisories.md, new_package_rows.jsonl (outside the checkout)
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Iterable, Mapping, Optional

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import advisory_reader as A  # noqa: E402

R = A.R
SCHEMA = "repo-advisory-reader/1"
REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
GHSA = re.compile(r"^GHSA(?:-[23456789cfghjmpqrvwx]{4}){3}$")
MANIFESTS = (("npm", "package.json"), ("pypi", "pyproject.toml"), ("crates.io", "Cargo.toml"))
RAW = "https://raw.githubusercontent.com/{repo}/HEAD/{name}"
MANIFEST_LIMIT = 512 * 1024
NOTE_LINES = 200             # more than this in one run stays in report.json only
_SEVERITY = ("low", "medium", "moderate", "high", "critical")


CALLS = {"left": None}       # the login's allowance as the last answer's headers gave it
CHECKPOINT = 100             # repositories between saves of the state


def calls_left() -> Optional[int]:
    """What GitHub last said is left of the allowance, or None when it did not say. Tests replace this."""
    return CALLS["left"]


class OutOfCalls(Exception):
    """GitHub refused for rate. The run stops where it is and says so; the cursor is kept."""


def gh_get(path: str):
    """Parsed JSON from the GitHub API through the machine's own `gh` login, None for 404.
    No token is read or stored here. Tests replace this."""
    done = subprocess.run(["gh", "api", "-i", "-H", "Accept: application/vnd.github+json", path],  # noqa: S603,S607
                          capture_output=True, text=True, timeout=60)
    head, _, body = (done.stdout or "").replace("\r\n", "\n").partition("\n\n")
    left = re.search(r"(?im)^x-ratelimit-remaining:\s*(\d+)\s*$", head)
    CALLS["left"] = int(left.group(1)) if left else None
    if done.returncode == 0:
        return json.loads(body)
    err = (done.stderr or "") + (done.stdout or "")
    if "HTTP 404" in err or "Not Found" in err:
        return None
    if "rate limit" in err.lower() or "HTTP 429" in err:
        raise OutOfCalls(err.strip()[:200])
    raise RuntimeError(err.strip()[:200] or "gh api failed")


def raw_get(url: str) -> Optional[str]:
    """The text at `url`, None for 404 or a file over the limit. Tests replace this."""
    req = urllib.request.Request(url, headers=R.VSR.UA)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            body = resp.read(MANIFEST_LIMIT + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    return None if len(body) > MANIFEST_LIMIT else body.decode("utf-8", "replace")


RANKS: dict = {}


def _place(repo: str) -> str:
    return f"{RANKS.get(repo, 50):02d}:{repo}"


def read_repos(path: Path) -> dict:
    """{owner/name (lower case): [server ids]}; a row that is not a GitHub owner/name is left out.
    The lowest `rank` any row gives a repository is kept in RANKS for the reading order."""
    text = path.read_text(encoding="utf-8-sig")
    lines = [l for l in text.splitlines() if l.strip()]
    if lines and lines[0].lstrip().startswith("{"):
        rows: Iterable[Mapping] = (json.loads(l) for l in lines)
    else:
        head = [h.strip() for h in (lines[0].split("\t") if lines else [])]
        rows = (dict(zip(head, l.split("\t"))) for l in lines[1:])
    out: dict = {}
    for row in rows:
        repo = str(row.get("repo") or "").strip().lower()
        repo = repo[:-4] if repo.endswith(".git") else repo
        sid = str(row.get("server_id") or "").strip()
        if not REPO.match(repo) or not re.fullmatch(r"[^\s\x00-\x1f]{1,120}", sid):
            continue
        try:
            rank = max(0, min(99, int(row.get("rank"))))
        except (TypeError, ValueError):
            rank = 50
        RANKS[repo] = min(rank, RANKS.get(repo, 99))
        ids = out.setdefault(repo, [])
        if sid not in ids:
            ids.append(sid)
    return out


def todays_repos(repos: Mapping, cursor: Optional[str], budget: int, first: Iterable[str] = (),
                 seen: Optional[Mapping] = None) -> tuple:
    """(the repositories to read now, the cursor after them). Priority names never read before
    come first, then the register in rank order from just after `cursor`, wrapping round; no name
    twice. The cursor is a place in that order ("<rank>:<owner/name>")."""
    order = sorted(repos, key=_place)
    never = seen if seen is not None else {}
    picked = [r for r in dict.fromkeys(f.strip().lower() for f in first) if r in repos and r not in never][:budget]
    taken = set(picked)
    start = next((i for i, r in enumerate(order) if cursor is not None and _place(r) > cursor), 0)
    last = cursor
    for step in range(len(order)):
        if len(picked) >= budget:
            break
        name = order[(start + step) % len(order)]
        last = _place(name)
        if name not in taken:
            picked.append(name)
            taken.add(name)
    return picked, last


def _clean(text, limit: int) -> str:
    flat = re.sub(r"\s+", " ", str(text or ""))
    return "".join(c for c in flat if c.isprintable()).strip()[:limit]


def advisory_rows(repo: str, listing) -> list:
    """The published advisories in GitHub's answer, cut down to what the report needs."""
    out = []
    for item in listing if isinstance(listing, list) else []:
        if not isinstance(item, Mapping) or not GHSA.match(str(item.get("ghsa_id") or "")):
            continue
        if item.get("state") not in (None, "published"):
            continue
        severity = str(item.get("severity") or "").lower()
        packages = []
        for v in item.get("vulnerabilities") or []:
            pkg = v.get("package") if isinstance(v, Mapping) else None
            if isinstance(pkg, Mapping) and pkg.get("name"):
                packages.append({"ecosystem": _clean(pkg.get("ecosystem"), 20).lower(), "name": _clean(pkg.get("name"), 120),
                                 "vulnerable": _clean(v.get("vulnerable_version_range"), 80),
                                 "patched": _clean(v.get("patched_versions"), 80)})
        cve = str(item.get("cve_id") or "")
        out.append({"repo": repo, "id": item["ghsa_id"], "cve": cve if A.ID.fullmatch(cve) else None,
                    "severity": severity if severity in _SEVERITY else None,
                    "published": R._day(item.get("published_at")), "updated": R._day(item.get("updated_at")),
                    "withdrawn": bool(item.get("withdrawn_at")), "summary": _clean(item.get("summary"), 160),
                    "packages": packages[:10]})
    return out


def _toml_name(text: str, tables: Iterable[str]) -> Optional[str]:
    """`name = "..."` in the first of `tables` that has one. A small reader on purpose: it needs
    no TOML library, and it reads only a plain quoted name."""
    table = None
    found: dict = {}
    for line in text.splitlines():
        line = line.strip()
        head = re.fullmatch(r"\[([A-Za-z0-9_.\-]+)\]", line)
        if head:
            table = head.group(1)
            continue
        m = re.fullmatch(r"name\s*=\s*([\"'])([^\"']{1,214})\1\s*(?:#.*)?", line)
        if m and table is not None and table not in found:
            found[table] = m.group(2)
    return next((found[t] for t in tables if t in found), None)


def manifest_names(repo: str) -> list:
    """[(ecosystem, name)] the root manifests declare. Root only: a package kept in a sub-folder
    is not found here."""
    out = []
    for eco, name in MANIFESTS:
        text = raw_get(RAW.format(repo=repo, name=name))
        if not text:
            continue
        declared = None
        if eco == "npm":
            try:
                doc = json.loads(text)
            except ValueError:
                continue
            if isinstance(doc, dict) and doc.get("private") is not True and isinstance(doc.get("name"), str):
                declared = doc["name"]
        elif eco == "pypi":
            declared = _toml_name(text, ("project", "tool.poetry"))
        else:
            declared = _toml_name(text, ("package",))
        if declared:
            out.append((eco, declared.strip()))
    return out


def derived_rows(repo: str, servers: list, names: Iterable[tuple]) -> tuple:
    """(crosswalk rows the registry confirms, names seen and not kept). A name is kept only when
    the registry's own record of that package declares this repository: a manifest can claim any
    name, the registry says who publishes under it."""
    rows, left = [], []
    for eco, name in names:
        key = R.norm_key(f"{eco}:{name}") if eco in A._ECOS else None
        if key is None:
            left.append({"repo": repo, "ecosystem": eco, "name": _clean(name, 120),
                         "why": "ecosystem_not_read" if eco not in A._ECOS else "not_a_package_name"})
            continue
        package = key.split(":", 1)[1]
        try:
            declared = R.registry_repository(eco, package)
        except Exception:  # noqa: BLE001 -- one unreadable registry page must not stop the run
            left.append({"repo": repo, "ecosystem": eco, "name": package, "why": "registry_unreadable"})
            continue
        if declared != repo:
            left.append({"repo": repo, "ecosystem": eco, "name": package,
                         "why": "not_published" if declared is None else "registry_names_another_repository"})
            continue
        rows += [{"server_id": sid, "ecosystem": eco, "package": package, "repo": repo, "how": "manifest"} for sid in servers]
    return rows, left


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _merge_derived(state: Path, rows: list, read_now: Iterable[str]) -> list:
    """Write the kept rows into the state's crosswalk; rows of a repository read now are replaced.
    Returns the rows that were not there before."""
    path = state / "derived_crosswalk.jsonl"
    old = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()] if path.exists() else []
    had = {(o["server_id"], o["ecosystem"], o["package"]) for o in old}
    read_now = set(read_now)
    merged = {(r["server_id"], r["ecosystem"], r["package"]): r
              for r in [o for o in old if o.get("repo") not in read_now] + rows}
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for _, r in sorted(merged.items())), encoding="utf-8")
    return [r for k, r in sorted(merged.items()) if k not in had]


def _checkpoint(state: Path, seen: Mapping, cursor: Optional[str], made_at: str, fresh: list,
                rows: list, read_now: Iterable[str], new_rows: list) -> None:
    """Everything a stopped run would otherwise lose. Advisories found and not yet reported are
    kept in unreported.jsonl, so marking them seen never hides them."""
    state.mkdir(parents=True, exist_ok=True)
    (state / "unreported.jsonl").write_text("".join(json.dumps(a, sort_keys=True) + "\n" for a in fresh), encoding="utf-8")
    new_rows += _merge_derived(state, rows, read_now)
    (state / "new_rows_unreported.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in new_rows), encoding="utf-8")
    (state / "seen.json").write_text(json.dumps(seen, sort_keys=True) + "\n", encoding="utf-8")
    (state / "cursor.json").write_text(json.dumps({"after": cursor, "at": made_at}) + "\n", encoding="utf-8")


def _lines(path: Path) -> list:
    try:
        return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    except (OSError, ValueError):
        return []


def run(repos: Mapping, state: Path, budget: int, first: Iterable[str] = (), *, floor: int = 0,
        made_at: Optional[str] = None) -> dict:
    made_at = made_at or _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cursor = _load(state / "cursor.json", {}).get("after")
    seen = _load(state / "seen.json", {})
    todo, _planned_cursor = todays_repos(repos, cursor, budget, first, seen)
    fresh = _lines(state / "unreported.jsonl")            # found by a run that was stopped before its report
    new_rows = _lines(state / "new_rows_unreported.jsonl")
    read, gone, failed, rows, left, read_now = 0, [], {}, [], [], []
    stopped = None
    priority = {f.strip().lower() for f in first} - set(seen)     # read out of turn: they do not move the cursor
    reached = cursor
    for i, repo in enumerate(todo):
        if i and i % CHECKPOINT == 0:
            _checkpoint(state, seen, reached, made_at, fresh, rows, read_now, new_rows)
            rows, read_now = [], []
        allowance = calls_left()
        if allowance is not None and allowance <= floor:
            stopped = {"at": repo, "why": f"allowance at {allowance}, floor {floor}", "unread": len(todo) - i}
            break
        try:
            listing = gh_get(f"repos/{repo}/security-advisories?per_page=100&state=published")
        except OutOfCalls as exc:
            stopped = {"at": repo, "why": str(exc)[:120], "unread": len(todo) - i}
            break
        except Exception as exc:  # noqa: BLE001 -- that repository is reported as failed, not as quiet
            failed[repo] = type(exc).__name__
            reached = reached if repo in priority else _place(repo)
            continue
        # the rotation resumes after the last repository it did read, not after the planned last one
        reached = reached if repo in priority else _place(repo)
        if listing is None:
            gone.append(repo)
            seen.setdefault(repo, {})
            continue
        read += 1
        first_read = repo not in seen
        known = seen.setdefault(repo, {})
        for row in advisory_rows(repo, listing):
            if known.get(row["id"]) == (row["updated"] or ""):
                continue
            row["server_ids"] = sorted(repos[repo])
            row["new"] = row["id"] not in known
            row["first_read_of_repository"] = first_read
            known[row["id"]] = row["updated"] or ""
            fresh.append(row)
        try:
            kept, not_kept = derived_rows(repo, repos[repo], manifest_names(repo))
        except Exception as exc:  # noqa: BLE001
            failed[f"manifest:{repo}"] = type(exc).__name__
            continue
        read_now.append(repo)
        rows += kept
        left += not_kept
    _checkpoint(state, seen, reached, made_at, fresh, rows, read_now, new_rows)
    live = [a for a in fresh if not a["withdrawn"]]
    by_severity: dict = {}
    for a in live:
        by_severity[a["severity"] or "none"] = by_severity.get(a["severity"] or "none", 0) + 1
    why: dict = {}
    for l in left:
        why[l["why"]] = why.get(l["why"], 0) + 1
    return {"schema": SCHEMA, "made_at": made_at,
            "register_repositories": len(repos), "repositories_read_so_far": len(seen),
            "planned": len(todo), "read": read,
            "not_found": len(gone), "failed": failed, "stopped_early": stopped,
            "cursor_after": reached, "allowance_left": calls_left(),
            "advisories": fresh, "advisories_by_severity": by_severity,
            "repositories_with_an_advisory": len({a["repo"] for a in live}),
            "new_package_rows": new_rows, "manifest_names_not_kept_by_reason": why,
            "manifest_names_not_kept": left[:500],
            "rating_note": "Nothing here changes a rating. An advisory never floors a listing."}


def for_the_judge(report: Mapping) -> str:
    live = [a for a in report["advisories"] if not a["withdrawn"]]
    order = {"critical": 0, "high": 1, "medium": 2, "moderate": 2, "low": 3, None: 4}
    live.sort(key=lambda a: (order.get(a["severity"], 4), a["repo"], a["id"]))
    out = [f"# Repository advisories, {report['made_at']}", "",
           f"Advisories published on the repository itself. Read this run: {report['read']} repositories; read so far: "
           f"{report['repositories_read_so_far']} of {report['register_repositories']} in the register (the reader works "
           "round it a part at a time, so a first reading lists every advisory a repository has, old ones too). "
           "Report only: nothing here changed a rating, a page or a file.", ""]
    if report["stopped_early"]:
        out += [f"**Stopped early** to leave GitHub call allowance for other work, with {report['stopped_early']['unread']} "
                "repositories unread. They are read first next run.", ""]
    out += [f"## New or changed ({len(live)})", ""]
    for a in live[:NOTE_LINES]:
        pk = "; ".join(f"`{p['ecosystem']}:{p['name']}` {p['vulnerable']}" + (f", fixed in {p['patched']}" if p["patched"] else "")
                       for p in a["packages"][:3])
        out.append(f"- {a['id']}{' / ' + a['cve'] if a['cve'] else ''} ({a['severity'] or 'no severity given'}) on "
                   f"`{a['repo']}` (listings: {', '.join(a['server_ids'][:4])}{' and more' if len(a['server_ids']) > 4 else ''})"
                   f"{': ' + pk if pk else ''}.")
    if not live:
        out.append("- none")
    if len(live) > NOTE_LINES:
        out += ["", f"{len(live) - NOTE_LINES} more are in report.json."]
    rows = report["new_package_rows"]
    out += ["", f"## New package names read from manifests ({len({(r['ecosystem'], r['package']) for r in rows})})", "",
            "Each is confirmed by the registry's own record naming the repository, and is now looked up by the package-name pass."]
    return "\n".join(out) + "\n"


def save(report: dict, state: Path, out: Path) -> None:
    """The report, then the two files that held what was not yet reported."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "repo_report.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    (out / "repo_advisories.md").write_text(for_the_judge(report), encoding="utf-8")
    (out / "new_package_rows.jsonl").write_text(
        "".join(json.dumps(r, sort_keys=True) + "\n" for r in report["new_package_rows"]), encoding="utf-8")
    for name in ("unreported.jsonl", "new_rows_unreported.jsonl"):
        (state / name).write_text("", encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repos", type=Path, required=True)
    ap.add_argument("--state", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--budget", type=int, default=2000, help="repositories to read this run")
    ap.add_argument("--first", type=Path, help="a text file of owner/name lines; those never read go before the rotation")
    ap.add_argument("--floor", type=int, default=1500,
                    help="stop when the login's hourly allowance is down to this many calls")
    args = ap.parse_args(argv)
    if not A.switched_on():
        print("advisory reader is switched off (tools/evidence/advisory_reader.txt); nothing read, nothing written")
        return 0
    for folder in (args.state, args.out):
        if R.ROOT in folder.resolve().parents or folder.resolve() == R.ROOT:
            print(f"refusing to write inside the checkout: {folder}", file=sys.stderr)
            return 2
    repos = read_repos(args.repos)
    first = args.first.read_text(encoding="utf-8").split() if args.first and args.first.exists() else []
    report = run(repos, args.state, max(0, args.budget), first, floor=max(0, args.floor))
    save(report, args.state, args.out)
    print(f"repositories read: {report['read']} of {report['planned']} planned  not found: {report['not_found']}  "
          f"failed: {len(report['failed'])}  new or changed advisories: {len(report['advisories'])}  "
          f"new package rows from manifests: {len(report['new_package_rows'])}  "
          f"stopped early: {bool(report['stopped_early'])}")
    return 3 if report["failed"] and not report["read"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
