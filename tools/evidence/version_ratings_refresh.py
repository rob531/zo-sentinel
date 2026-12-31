"""Rebuild app/version_ratings.json: what public advisories say about each release of a package.

    python tools/evidence/version_ratings_refresh.py                    # dry run, prints a summary
    python tools/evidence/version_ratings_refresh.py --write            # rewrite the file
    python tools/evidence/version_ratings_refresh.py --write --no-scan  # quick: advisories by id only
    python tools/evidence/version_ratings_refresh.py --packages more.txt --write

Packages come from app/compromised_versions.json (each entry's `advisory` and `other_advisories`),
from tools/evidence/version_ratings_packages.txt, and from --packages: one
`ecosystem:package=ID[+ID...]` per line (a trailing `@server_id[,server_id]` is ignored, `#` starts
a comment).

Advisories are found two ways. The ids given by hand are a floor: each must be found, must carry
the id asked for, and must name exactly that package, or the package is skipped. Then the public
OSV export of each ecosystem (one zip of every advisory, read from a temporary folder outside the
checkout and deleted afterwards) is scanned for every wanted package name, so an advisory nobody
fed in by hand is still read. --no-scan leaves that step out: it reads the ids given by hand and
the ids already held for the package in the file, by id.

Sources: the public OSV export and the npm / PyPI registry record of each package. Read-only apart
from --write: no database, nothing scheduled. The rules that turn a release and the advisories
into a standing live in version_ratings.py and version_status.py, not here.

A package that cannot be read in full (registry or advisory fetch failed, an advisory that is not
about the package, a record that fails the shape check) is skipped and reported. Its previous
entry is kept as it was, with the date it was last read: a partial record never replaces a good
one. Each record carries `checked`, the day that package was last read in full; the top-level
`checked` is the day of the run. Nothing is written when every package was skipped, or when the
run would drop a package the file holds (unless --allow-drop). The exit code is 1 when anything
was skipped or the write was refused, so a scheduled run does not pass in silence.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path
from typing import Iterable, Mapping, Optional

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import version_ratings as VR  # noqa: E402
import version_status as VS  # noqa: E402
import version_status_report as VSR  # noqa: E402

OUT = ROOT / "app" / "version_ratings.json"
COMPROMISED = ROOT / "app" / "compromised_versions.json"
PACKAGES = Path(__file__).resolve().with_name("version_ratings_packages.txt")
SCHEMA = "version_ratings/1"
SOURCE = "OSV advisories (including OpenSSF package reports), npm, PyPI"
OSV_ALL = "https://osv-vulnerabilities.storage.googleapis.com/{eco}/all.zip"
KEY = re.compile(r"^(npm|pypi):((?:@[a-z0-9._~-]+/)?[a-z0-9._~-]+)$")
ADVISORY_ID = re.compile(r"^[A-Za-z0-9-]{4,40}$")
# An id written `git:<ID>` in the package list is a record that names a source repository and a
# fixing commit, not package versions (OSV keeps these under "GIT"). See source_range_advisory().
SOURCE_PREFIX = "git:"
OSV_SOURCE = "https://osv-vulnerabilities.storage.googleapis.com/GIT/{id}.json"
_REPO = re.compile(r"github\.com[/:]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MEMBER_LIMIT = 64 * 1024 * 1024                   # no single advisory record is anywhere near this
_NPM_TIME_META = ("created", "modified", "unpublished")
WATCH = ("reported_compromised", "unclear")       # a current release with one of these is called out


class Skip(Exception):
    """This package cannot be rebuilt on this run; the message says why."""


def fetch(url: str):
    """Parsed JSON at `url`, None for a 404. One retry on any other fault. Tests replace this."""
    try:
        return VSR._get(url)
    except Exception:  # noqa: BLE001 -- a second failure is raised to the caller
        time.sleep(2)
        return VSR._get(url)


def download(url: str, dest: Path) -> None:
    """Save `url` to `dest`, streamed. Tests replace this."""
    req = urllib.request.Request(url, headers=VSR.UA)
    with urllib.request.urlopen(req, timeout=120) as resp, dest.open("wb") as out:  # noqa: S310
        shutil.copyfileobj(resp, out, 1024 * 1024)


def norm_key(key: str) -> Optional[str]:
    """'npm:<name>' / 'pypi:<pep503 name>' as app.compromised_versions.package_key spells it, or None."""
    eco, _, name = key.strip().lower().partition(":")
    out = f"{eco}:{re.sub(r'[-_.]+', '-', name) if eco == 'pypi' else name}"
    return out if KEY.match(out) else None


def parse_line(line: str) -> Optional[tuple]:
    """(key, [advisory ids]) from one `ecosystem:package=ID[+ID...][@servers]` line, or None.
    An id may be written `git:<ID>`: see source_range_advisory()."""
    text = line.split("#", 1)[0].strip()
    if not text:
        return None
    spec, _, rest = text.partition("=")
    key = norm_key(spec)
    if key is None:
        raise ValueError(f"not a package key: {spec!r}")
    ids = [i.strip() for i in re.split(r"[+,]", rest.split("@", 1)[0]) if i.strip()]
    bad = [i for i in ids if not ADVISORY_ID.match(i[len(SOURCE_PREFIX):] if i.startswith(SOURCE_PREFIX) else i)]
    if bad:
        raise ValueError(f"not an advisory id: {bad[0]!r}")
    return key, ids


def wanted(compromised: Optional[Path] = COMPROMISED, *package_files: Optional[Path]) -> dict:
    """{key: [advisory ids]} from the compromised-versions file and the package list files."""
    out: dict = {}

    def add(key: str, ids: Iterable[str]) -> None:
        have = out.setdefault(key, [])
        have.extend(i for i in ids if i not in have)

    if compromised is not None and compromised.exists():
        for key, entry in json.loads(compromised.read_text(encoding="utf-8"))["packages"].items():
            norm = norm_key(key)
            if norm is None:
                raise ValueError(f"not a package key: {key!r}")
            add(norm, [entry["advisory"], *(entry.get("other_advisories") or [])])
    for path in package_files:
        if path is None:
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            parsed = parse_line(line)
            if parsed:
                add(*parsed)
    return out


def _day(stamp) -> Optional[str]:
    text = stamp[:10] if isinstance(stamp, str) else ""
    return text if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else None


def npm_history(package: str) -> dict:
    """{current, registry_removed, releases} for an npm package.

    `time` remembers every version ever published, also the removed ones; a version can be installed
    only while it is in `versions`. Releases npm itself published to hold a removed name are not
    releases of the package."""
    doc = fetch("https://registry.npmjs.org/" + urllib.parse.quote(package, safe="@"))
    if not isinstance(doc, dict):
        raise Skip("npm has no record of this package")
    versions = doc.get("versions") or {}
    times = doc.get("time") or {}
    holders = {v for v, meta in versions.items() if VSR._npm_holder(v, meta or {})}
    if holders:        # a holding release npm has since replaced leaves only its date behind
        holders |= {v for v in times if v not in versions and VSR._HOLDER_VERSION.match(v)}
    names = [v for v in times if v not in _NPM_TIME_META and v not in holders]
    names += [v for v in versions if v not in times and v not in holders]
    latest = (doc.get("dist-tags") or {}).get("latest")
    return {"current": latest if latest in versions and latest not in holders else None,
            "registry_removed": bool(holders) and len(holders & set(versions)) == len(versions),
            "releases": [{"version": v, "published": _day(times.get(v)), "installable": v in versions}
                         for v in names]}


def pypi_history(package: str) -> dict:
    """{current, registry_removed, releases} for a PyPI project.

    A deleted release is gone from the record altogether. A yanked release still installs when it
    is pinned, so it counts as installable. A version left with no files cannot be installed."""
    doc = fetch(f"https://pypi.org/pypi/{urllib.parse.quote(package)}/json")
    if not isinstance(doc, dict):
        raise Skip("PyPI has no record of this project")
    files = doc.get("releases") or {}
    releases = []
    for version, uploaded in files.items():
        days = sorted(d for d in (_day(f.get("upload_time")) for f in uploaded or []) if d)
        releases.append({"version": version, "published": days[0] if days else None,
                         "installable": bool(uploaded)})
    latest = (doc.get("info") or {}).get("version")
    return {"current": latest if files.get(latest) else None, "registry_removed": False,
            "releases": releases}


def history(ecosystem: str, package: str) -> dict:
    return npm_history(package) if ecosystem == "npm" else pypi_history(package)


def _names(advisory: Mapping, ecosystem: str) -> set:
    """Every package of this ecosystem the advisory has an `affected` entry for, as key names."""
    out = set()
    for affected in advisory.get("affected") or []:
        pkg = affected.get("package") if isinstance(affected, Mapping) else None
        if not isinstance(pkg, Mapping) or pkg.get("ecosystem") != VS.ECOSYSTEMS[ecosystem]:
            continue
        name = pkg.get("name")
        if isinstance(name, str) and name:
            out.add(re.sub(r"[-_.]+", "-", name).lower() if ecosystem == "pypi" else name)
    return out


def _answers_to(advisory: Mapping, asked: str) -> bool:
    """The record carries the id asked for, as its own id or as an alias."""
    ids = [advisory.get("id"), *(advisory.get("aliases") or [])]
    return any(isinstance(i, str) and i.upper() == asked.upper() for i in ids)


def _name_pattern(ecosystem: str, names: Iterable[str]):
    """A cheap test on a record's raw bytes: could it mention one of these names at all?"""
    parts = []
    for name in sorted(set(names)):
        if ecosystem == "pypi":
            parts.append("[-_.]+".join(re.escape(p) for p in name.split("-")))
        else:
            parts.append(re.escape(name).replace("/", r"\\?/"))
    return re.compile(("(?:" + "|".join(parts) + ")").encode("ascii"), re.IGNORECASE)


def scan_zip(source, ecosystem: str, names: Iterable[str]) -> dict:
    """{package name: [OSV records]} for every wanted name, read from one OSV all.zip.

    `source` is a path or a binary file object. Members are read one at a time and never unpacked
    to disk. A record counts for a package when one of its `affected` entries names that package
    in this ecosystem (PyPI names compared as PEP 503 spells them). A member that cannot be read
    stops the scan: an incomplete read must not pass for "no advisory"."""
    names = set(names)
    found: dict = {name: [] for name in names}
    if not names:
        return found
    maybe = _name_pattern(ecosystem, names)
    with zipfile.ZipFile(source) as archive:
        for info in archive.infolist():
            if info.is_dir() or not info.filename.endswith(".json"):
                continue
            if info.file_size > MEMBER_LIMIT:
                raise ValueError(f"member too large to read: {info.filename[:80]!r}")
            raw = archive.read(info)
            if not maybe.search(raw):
                continue
            doc = json.loads(raw)
            if not isinstance(doc, dict) or not isinstance(doc.get("id"), str):
                continue
            for name in sorted(_names(doc, ecosystem) & names):
                found[name].append(doc)
    for docs in found.values():
        docs.sort(key=lambda d: d["id"])
    return found


def _scratch() -> Path:
    """A new temporary folder, never inside the checkout."""
    folder = Path(tempfile.mkdtemp(prefix="osv-export-")).resolve()
    if folder == ROOT or ROOT in folder.parents:
        shutil.rmtree(folder, ignore_errors=True)
        raise RuntimeError("the temporary folder is inside the checkout; set TMPDIR elsewhere")
    return folder


def scan(keys: Iterable[str]) -> tuple:
    """({key: [OSV records]}, {ecosystem: why it could not be scanned}) for the wanted packages.

    One download per ecosystem, into a temporary folder that is removed whatever happens."""
    by_eco: dict = {}
    for key in keys:
        ecosystem, name = key.split(":", 1)
        by_eco.setdefault(ecosystem, set()).add(name)
    found, failed = {}, {}
    for ecosystem in sorted(by_eco):
        folder = _scratch()
        try:
            path = folder / "all.zip"
            download(OSV_ALL.format(eco=VS.ECOSYSTEMS[ecosystem]), path)
            for name, docs in scan_zip(path, ecosystem, by_eco[ecosystem]).items():
                found[f"{ecosystem}:{name}"] = docs
        except Exception as exc:  # noqa: BLE001 -- the packages of this ecosystem are skipped, not the run
            failed[ecosystem] = type(exc).__name__
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    return found, failed


def _repo_key(url) -> Optional[str]:
    """'owner/repo' (lowercase) of a GitHub address in any of the spellings registries use, or None."""
    m = _REPO.search(url.strip()) if isinstance(url, str) else None
    return f"{m.group(1)}/{m.group(2)}".lower() if m else None


def registry_repository(ecosystem: str, package: str) -> Optional[str]:
    """The source repository the registry's own record of the package declares, as 'owner/repo'."""
    if ecosystem == "pypi":
        doc = fetch("https://pypi.org/pypi/" + urllib.parse.quote(package) + "/json")
        info = doc.get("info") if isinstance(doc, dict) else None
        urls = info.get("project_urls") if isinstance(info, Mapping) else None
        # PyPI has no single field for it: take a link labelled as the source, else the home page.
        labelled = {str(k).strip().lower(): v for k, v in (urls.items() if isinstance(urls, Mapping) else [])}
        for label in ("repository", "source", "source code", "homepage", "home"):
            key = _repo_key(labelled.get(label))
            if key:
                return key
        return _repo_key(info.get("home_page")) if isinstance(info, Mapping) else None
    if ecosystem != "npm":
        return None
    doc = fetch("https://registry.npmjs.org/" + urllib.parse.quote(package, safe="@"))
    repo = doc.get("repository") if isinstance(doc, dict) else None
    return _repo_key(repo.get("url") if isinstance(repo, Mapping) else repo)


def _named_in_text(advisory: Mapping, package: str) -> bool:
    """The record's own summary or details spell this exact package name: not as the tail of a
    scoped name (`@scope/<name>`), and not as part of a longer name."""
    text = " ".join(t for t in (advisory.get("summary"), advisory.get("details")) if isinstance(t, str))
    return re.search(r"(?<![A-Za-z0-9@/._-])" + re.escape(package) + r"(?![A-Za-z0-9/_-]|\.[A-Za-z0-9])", text) is not None


def source_range_advisory(ecosystem: str, package: str, aid: str) -> dict:
    """A record that gives a source repository and a fixing commit, read as a record about a package.

    Such a record names no package version, so by itself it would say nothing about any release.
    It is carried over to a package only when all three hold, each checked here: the record gives a
    commit range for a repository; the registry's own record of the package declares that same
    repository; and the record's text spells the exact package name. What comes back names the
    package and keeps only the commit range, which no release can be placed in: every release then
    reads "a public advisory may concern this version; it could not be settled", with no rating.
    It never says a release is affected and never says one is fixed."""
    doc = fetch(OSV_SOURCE.format(id=urllib.parse.quote(aid)))
    if not isinstance(doc, dict):
        raise Skip(f"advisory {aid} is not in the OSV source-repository export")
    if not _answers_to(doc, aid):
        raise Skip(f"advisory {aid}: the record read carries another id")
    declared = registry_repository(ecosystem, package)
    if declared is None:
        raise Skip(f"advisory {aid}: the registry record of this package declares no source repository")
    ranges = [r for affected in doc.get("affected") or [] if isinstance(affected, Mapping)
              for r in affected.get("ranges") or []
              if isinstance(r, Mapping) and r.get("type") == "GIT" and _repo_key(r.get("repo")) == declared]
    if not ranges:
        raise Skip(f"advisory {aid} gives no commit range for the repository this package declares")
    if not _named_in_text(doc, package):
        raise Skip(f"advisory {aid} does not name this package in its text")
    out = {k: doc[k] for k in ("id", "aliases", "published", "modified", "withdrawn", "summary") if k in doc}
    out["affected"] = [{"package": {"ecosystem": VS.ECOSYSTEMS[ecosystem], "name": package},
                        "ranges": [{"type": "GIT", "repo": r.get("repo"), "events": r.get("events") or []}
                                   for r in ranges]}]
    return out


def advisories_for(ecosystem: str, package: str, ids: Iterable[str], found: Iterable[Mapping] = ()) -> list:
    """The OSV records for the ids given by hand, each checked against the package.

    A record the scan already read is used as it is; any other is read by id. An id the export
    does not hold, a record that answers to another id, or one with no `affected` entry for exactly
    this ecosystem and package stops the package: an advisory about something else is not evidence
    about this."""
    found = list(found)
    out = []
    ids = list(ids)
    by_source = {i[len(SOURCE_PREFIX):].upper() for i in ids if i.startswith(SOURCE_PREFIX)}
    for aid in ids:
        if aid.startswith(SOURCE_PREFIX):
            out.append(source_range_advisory(ecosystem, package, aid[len(SOURCE_PREFIX):]))
            continue
        if aid.upper() in by_source:
            continue        # the same id a previous entry holds: read once, by its source record
        doc = next((d for d in found if _answers_to(d, aid)), None)
        if doc is None:
            doc = fetch(VSR.OSV_EXPORT.format(eco=VS.ECOSYSTEMS[ecosystem], id=urllib.parse.quote(aid)))
        if not isinstance(doc, dict):
            raise Skip(f"advisory {aid} is not in the OSV export")
        if not _answers_to(doc, aid):
            raise Skip(f"advisory {aid}: the record read carries another id")
        if package not in _names(doc, ecosystem):
            raise Skip(f"advisory {aid} does not name this package")
        out.append(doc)
    return out


def unmatched_versions(ecosystem: str, package: str, advisories: Iterable[Mapping], releases: Iterable[Mapping]) -> list:
    """(advisory id, version) for each version a live advisory spells out for this package that
    matches no release the registry ever published."""
    ever = [r["version"] for r in releases]
    out = []
    for adv in advisories:
        if adv.get("withdrawn"):
            continue
        for affected in adv.get("affected") or []:
            if not isinstance(affected, Mapping) or package not in _names({"affected": [affected]}, ecosystem):
                continue
            for v in affected.get("versions") or []:
                if isinstance(v, str) and not any(VS.same_version(ecosystem, v, known) or v.strip() == known
                                                  for known in ever):
                    out.append((str(adv.get("id")), v.strip()[:60]))
    return sorted(set(out))


def unsound_versions(record: Mapping) -> list:
    """The versions whose entries make a record fail the shape check, as they are spelled."""
    versions = record.get("versions") if isinstance(record, Mapping) else None
    if not isinstance(versions, list):
        return []
    base = {k: v for k, v in record.items() if k not in ("versions", "current")}
    bad = [e for e in versions if not VR.sound({**base, "current": None, "versions": [e]})]
    out = [repr(e.get("version"))[:100] if isinstance(e, Mapping) else repr(e)[:100] for e in bad]
    seen = [e.get("version") for e in versions if isinstance(e, Mapping)]
    out += [f"{v!r} (twice)"[:60] for v in sorted({v for v in seen if isinstance(v, str) and seen.count(v) > 1})]
    return out


def build(key: str, ids: Iterable[str], *, found: Optional[Iterable[Mapping]] = None,
          checked: Optional[str] = None, notes: Optional[list] = None) -> dict:
    """One package record, or Skip with the reason.

    `found` is what the export scan read for this package (None when the scan did not run): with
    a scan a package needs no id given by hand. `checked` is stamped on the record. Things a
    person should know that do not stop the record are appended to `notes`."""
    ecosystem, package = key.split(":", 1)
    ids = list(ids)
    if not ids and found is None:
        raise Skip("no advisory id given")
    try:
        advisories = advisories_for(ecosystem, package, ids, found or ())
        held = {a["id"] for a in advisories}
        advisories += [d for d in (found or ()) if d["id"] not in held]
        hist = history(ecosystem, package)
    except Skip:
        raise
    except Exception as exc:  # noqa: BLE001 -- one unreadable package must not stop the run
        raise Skip(f"fetch failed: {type(exc).__name__}") from exc
    if not hist["releases"]:
        raise Skip("the registry lists no release")
    record = VR.package_record(ecosystem, package, current=hist["current"],
                               registry_removed=hist["registry_removed"],
                               releases=hist["releases"], advisories=advisories)
    left_out = record.pop("left_out", None) or []
    if checked is not None:
        record["checked"] = checked
    if not VR.sound(record):
        bad = unsound_versions(record)
        raise Skip("the record built does not pass the shape check"
                   + (f": version {', '.join(bad[:8])}" if bad else ""))
    if notes is not None:
        if left_out:
            notes.append("left out, not a version string we can show: "
                         + ", ".join(repr(v)[:60] for v in left_out[:8])
                         + (f" and {len(left_out) - 8} more" if len(left_out) > 8 else ""))
        for aid, version in unmatched_versions(ecosystem, package, advisories, hist["releases"]):
            notes.append(f"{aid} names version {version!r}, which the registry never listed")
    return record


def _held_ids(entry) -> list:
    """The advisory ids a previous entry carries, for a run without the export scan."""
    try:
        return sorted({ref["id"] for v in entry["versions"] for ref in v["advisories"]
                       if ADVISORY_ID.match(ref["id"])})
    except (KeyError, TypeError):
        return []


def refresh(want: dict, previous: dict, *, checked: Optional[str] = None, found: Optional[dict] = None,
            failed: Optional[Mapping] = None, notes: Optional[dict] = None) -> tuple:
    """(packages, skipped): every package rebuilt, or its previous entry when it could not be.

    `found` is the scan's {key: [records]} (None: no scan, then the ids a previous entry already
    holds are read again by id beside the ones given by hand). `failed` names the ecosystems whose
    scan failed: their packages are skipped. A kept entry keeps its own `checked`."""
    packages, skipped = {}, {}
    for key in sorted(want):
        said: list = []
        try:
            ecosystem = key.split(":", 1)[0]
            if failed and ecosystem in failed:
                raise Skip(f"the advisory export could not be scanned: {failed[ecosystem]}")
            ids = list(want[key])
            if found is None:
                ids += [i for i in _held_ids(previous.get(key)) if i not in ids]
            packages[key] = build(key, ids, found=None if found is None else found.get(key, []),
                                  checked=checked, notes=said)
            if notes is not None and said:
                notes[key] = said
        except Skip as why:
            skipped[key] = str(why)
            if isinstance(previous.get(key), dict) and VR.sound(previous[key]):
                packages[key] = previous[key]
    return packages, skipped


def read_previous(path: Path = OUT) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return dict(d["packages"]) if d.get("schema") == SCHEMA else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def render(packages: dict, checked: str) -> str:
    """The file's text: sorted keys, one-space indent, trailing newline."""
    doc = {"schema": SCHEMA, "checked": checked, "source": SOURCE, "packages": packages}
    return json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=True) + "\n"


def _body(record) -> dict:
    return {k: v for k, v in record.items() if k != "checked"} if isinstance(record, dict) else {}


def summary(packages: dict, skipped: dict, previous: dict, notes: Optional[dict] = None) -> dict:
    """Counts for the printed report, and the current releases a person should look at."""
    totals: Counter = Counter()
    rows, watch = [], []
    for key in sorted(packages):
        rec = packages[key]
        counts = Counter(v["standing"] for v in rec["versions"])
        totals.update(counts)
        state = ("kept" if key in skipped else "new" if key not in previous
                 else "same" if _body(previous[key]) == _body(rec) else "changed")
        rows.append({"key": key, "current": rec["current"], "registry_removed": rec["registry_removed"],
                     "versions": len(rec["versions"]), "standings": dict(counts), "state": state,
                     "checked": rec.get("checked")})
        cur = next((v for v in rec["versions"] if v["version"] == rec["current"]), None)
        if cur is not None and cur["standing"] in WATCH:
            watch.append({"key": key, "version": cur["version"], "standing": cur["standing"],
                          "reason": cur.get("reason")})
    return {"rows": rows, "totals": {s: totals.get(s, 0) for s in VR.STANDINGS}, "watch": watch,
            "skipped": dict(skipped), "dropped": sorted(set(previous) - set(packages)),
            "notes": {k: list(v) for k, v in sorted((notes or {}).items())}}


def print_summary(s: dict, size: int, out=None) -> None:
    out = out or sys.stdout
    for row in s["rows"]:
        counts = " ".join(f"{k}={row['standings'][k]}" for k in VR.STANDINGS if row["standings"].get(k))
        gone = " registry_removed" if row["registry_removed"] else ""
        print(f"{row['state']:<8}{row['key']}  current={row['current'] or '-'}{gone}  "
              f"versions={row['versions']}  {counts}  checked={row.get('checked') or '-'}", file=out)
    print(f"packages: {len(s['rows'])}  versions: {sum(s['totals'].values())}  "
          + "  ".join(f"{k}={v}" for k, v in s["totals"].items()) + f"  bytes: {size}", file=out)
    for item in s["watch"]:
        why = f" ({item['reason']})" if item["reason"] else ""
        print(f"LOOK    {item['key']}: the current release {item['version']} reads {item['standing']}{why}",
              file=out)
    for key, said in s.get("notes", {}).items():
        for line in said:
            print(f"NOTE    {key}: {line}", file=out)
    for key, why in sorted(s["skipped"].items()):
        kept = "previous entry kept" if any(r["key"] == key for r in s["rows"]) else "no entry"
        print(f"SKIPPED {key}: {why} ({kept})", file=out)
    for key in s["dropped"]:
        print(f"DROPPED {key}: the file holds it and this run does not", file=out)


def write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--packages", type=Path, help="more packages: ecosystem:package=ID[+ID...] per line")
    ap.add_argument("--write", action="store_true", help="rewrite the data file (default: dry run)")
    ap.add_argument("--no-scan", action="store_true",
                    help="do not scan the OSV export by package name; read advisories by id only")
    ap.add_argument("--allow-drop", action="store_true",
                    help="write even when a package the file holds would be dropped")
    ap.add_argument("--out", type=Path, default=OUT, help=argparse.SUPPRESS)
    ap.add_argument("--compromised", type=Path, default=COMPROMISED, help=argparse.SUPPRESS)
    ap.add_argument("--list", type=Path, default=PACKAGES, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    want = wanted(args.compromised, args.list if args.list.exists() else None, args.packages)
    previous = read_previous(args.out)
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    found, failed = (None, {}) if args.no_scan else scan(want)
    notes: dict = {}
    packages, skipped = refresh(want, previous, checked=today, found=found, failed=failed, notes=notes)
    text = render(packages, today)
    report = summary(packages, skipped, previous, notes)
    print_summary(report, len(text.encode("utf-8")))
    refused = False
    if not args.write:
        print("dry run: nothing written (pass --write)")
    elif not want or len(skipped) == len(want):
        refused = True
        print("no package could be read: the file is left as it was")
    elif report["dropped"] and not args.allow_drop:
        refused = True
        print(f"refusing to write: {len(report['dropped'])} package(s) the file holds would be dropped "
              "(pass --allow-drop if that is meant)")
    else:
        write(args.out, text)
        print(f"wrote {args.out}")
    return 1 if skipped or refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
