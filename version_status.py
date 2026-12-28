"""version_status.py -- what public advisories say about ONE version of a package, and about the
release a listing points at today.

A rating is for a listing as a whole. An advisory is about versions. This module joins the two
without mixing them up: it answers "is this version named by an advisory?" and "is the release
people get today named by one?", and leaves the rating alone unless a rule that needs its own
approval is switched on.

What "version" means, by kind of listing:

  package   a release on npm or PyPI. The current release is the registry's "latest". Checkable.
  repo      a source repository. Its releases are the packages it publishes, so it is checked
            through those packages, and only when package and repository each name the other: a
            package can claim any repository it likes. A repository that publishes none: UNKNOWN.
  hosted    a running endpoint. Nobody can pin a version of it. What can be recorded is what it
            answered on a date (the server name and version it reports, and its tool list). No
            advisory range applies: UNKNOWN here, and the page should say "as observed on <date>".

States (STATES) for a listing's current release:

  NONE_KNOWN        no advisory names the package
  PAST_ONLY         one or more versions are named, the current release is not
  CURRENT_AFFECTED  the current release is named
  WITHDRAWN         nothing can be installed today, and an advisory names the package
  UNKNOWN           it cannot be told; `reason` says why, and a person should look

Advisories come in two kinds, told apart by the advisory itself and never guessed:

  malicious       the version was built or altered to do harm (OpenSSF malicious-packages, MAL- ids)
  vulnerability   a flaw in honest code (CVE, GHSA)

Where a literal reading of the feed would be wrong, the answer is UNKNOWN, never a verdict:

  * Blanket ranges. Some sources file malware as "every version, from 0". For a package that was
    born malicious that is right. For a hijacked vendor it is not, and the merged record then
    carries the blanket beside the exact versions other sources named. So a MALICIOUS hit that
    rests only on a blanket range is a whole-package claim: UNKNOWN while anything can still be
    installed. (For a vulnerability, "from 0, no fix" means what it says and is taken as a hit.)
    A source may also narrow its own claim later, from "every version" to exact versions, while
    the merged record keeps the old blanket. The record lists what each source last said; when no
    source still says "every version", the stale blanket is not read and the exact versions are.
  * A new release after a bad first release. When the first version ever published is named, the
    publisher is the suspect, and a later release that no advisory names is not shown as clean.
  * Removal. The registry replacing a package with its security holding package confirms an advisory.
    A package that has simply vanished does not: its own publisher may have retired it.

Rule for ratings (tier_floor), OFF unless VERSION_AWARE_RATING=1 and not wired to any page yet:

  * A named PAST version never raises a rating. It is shown as a dated, attributed fact.
  * Only a MALICIOUS advisory on the CURRENT release, or a package WITHDRAWN and confirmed
    malicious, sets a floor of CRITICAL.
  * The floor ends only after COOL_OFF_DAYS of clean reads of the same release, counted from the
    day we first read it clean (never from the release's own date, which a publisher can choose by
    pointing "latest" at an old release), and never while a named version can still be installed.
    UNKNOWN (a failed fetch, an unreadable record) never ends a floor and never starts one.
  * A vulnerability never sets a floor. It is a dated fact with the fixed version, if there is one.
  * NONE_KNOWN is never shown as reassurance.

Pure functions, no network, no DB, no app import. The collector is tools/evidence/version_status_report.py.
"""
from __future__ import annotations

import functools
import os
import re
from typing import Any, Iterable, Mapping, Optional, Sequence

ENV_SWITCH = "VERSION_AWARE_RATING"

NONE_KNOWN = "NONE_KNOWN"
PAST_ONLY = "PAST_ONLY"
CURRENT_AFFECTED = "CURRENT_AFFECTED"
WITHDRAWN = "WITHDRAWN"
UNKNOWN = "UNKNOWN"
STATES = (NONE_KNOWN, PAST_ONLY, CURRENT_AFFECTED, WITHDRAWN, UNKNOWN)

MALICIOUS = "malicious"
VULNERABILITY = "vulnerability"
WHOLE_PACKAGE = "whole_package"

FLOOR_TIER = "CRITICAL"
COOL_OFF_DAYS = 14
ECOSYSTEMS = {"npm": "npm", "pypi": "PyPI"}


def enabled() -> bool:
    return os.getenv(ENV_SWITCH, "0").strip() == "1"


# ---------------------------------------------------------------------------------------------
# Version order: semver 2.0.0 for npm, PEP 440 (the `packaging` library) for PyPI. A string that
# is not a version in its ecosystem's own rules has no order, and the answer is "cannot tell".
# ---------------------------------------------------------------------------------------------
_SEMVER = re.compile(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")
_NPM_LEAD = re.compile(r"^[=v]+")
_NPM_BUILD = re.compile(r"\+[0-9A-Za-z.-]+$")


def _eco(ecosystem: Any) -> str:
    return str(ecosystem or "").split(":", 1)[0].strip().lower()


def canonical(ecosystem: str, text: str) -> str:
    """A version as its registry spells it. npm ignores a leading "v" or "=" and build metadata
    ("v1.0.0" and "1.0.0+build.5" are the release 1.0.0). A PyPI version is only trimmed."""
    s = text.strip()
    if _eco(ecosystem) == "npm":
        s = _NPM_BUILD.sub("", _NPM_LEAD.sub("", s).strip())
    return s


def parse_version(ecosystem: str, text: Any):
    """An orderable key for a version of this ecosystem, or None."""
    if not isinstance(text, str) or not text.strip():
        return None
    s = canonical(ecosystem, text)
    if _eco(ecosystem) == "pypi":
        try:
            from packaging.version import InvalidVersion, Version
        except ImportError:                 # no library, no order: never a home-made guess
            return None
        try:
            return Version(s)
        except InvalidVersion:
            return None
    m = _SEMVER.match(s)
    if not m:
        return None
    pre = m.group(4)
    if pre is None:
        tail: tuple = (1,)                                   # a release sorts after its pre-releases
    else:
        ids = pre.split(".")
        if any(not i or (i.isdigit() and len(i) > 1 and i[0] == "0") for i in ids):
            return None
        tail = (0, tuple((0, int(i), "") if i.isdigit() else (1, 0, i) for i in ids))
    return (int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0)) + tail


def _cmp(ecosystem: str, a: Any, b: Any) -> Optional[int]:
    ka, kb = parse_version(ecosystem, a), parse_version(ecosystem, b)
    if ka is None or kb is None:
        return None
    return (ka > kb) - (ka < kb)


def version_key(ecosystem: str, text: Any):
    """A hashable identity for a version: two strings are the same release exactly when their keys
    are equal. None for what is not a string."""
    if not isinstance(text, str):
        return None
    if _eco(ecosystem) == "pypi":
        parsed = parse_version(ecosystem, text)
        return text.strip() if parsed is None else parsed
    return canonical(ecosystem, text)


def same_version(ecosystem: str, a: Any, b: Any) -> bool:
    """npm versions are the same only when spelled the same, a leading "v" or "=" and build
    metadata aside. PyPI versions also when PEP 440 says so."""
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    return version_key(ecosystem, a) == version_key(ecosystem, b)


def _sorted(ecosystem: str, versions: Iterable[str]) -> list:
    """Orderable versions in order, then the rest as spelled."""
    versions = list(dict.fromkeys(versions))
    known = [v for v in versions if parse_version(ecosystem, v) is not None]
    ordered = sorted(known, key=functools.cmp_to_key(lambda a, b: _cmp(ecosystem, a, b) or 0))
    return ordered + sorted(v for v in versions if v not in known)


# ---------------------------------------------------------------------------------------------
# Advisories (OSV schema: https://ossf.github.io/osv-schema/)
# ---------------------------------------------------------------------------------------------
def advisory_kind(advisory: Mapping) -> str:
    """malicious for an OpenSSF malicious-packages record (its own id, or an alias), else vulnerability."""
    ids = [advisory.get("id")] + list(advisory.get("aliases") or [])
    return MALICIOUS if any(isinstance(i, str) and i.upper().startswith("MAL-") for i in ids) else VULNERABILITY


def _same_package(affected: Mapping, ecosystem: str, package: str) -> bool:
    pkg = affected.get("package") or {}
    eco, name = _eco(pkg.get("ecosystem")), str(pkg.get("name") or "")
    if eco != _eco(ecosystem):
        return False
    if eco == "pypi":                                       # PEP 503: case, "-", "_" and "." are one
        return re.sub(r"[-_.]+", "-", name).lower() == re.sub(r"[-_.]+", "-", package).lower()
    return name == package                                  # npm names are exact, and lower case


def _entries(advisory: Mapping, ecosystem: str, package: str) -> list:
    return [a for a in advisory.get("affected") or [] if _same_package(a, ecosystem, package)]


def _versioned(rng: Mapping) -> bool:
    return str(rng.get("type") or "").upper() in ("SEMVER", "ECOSYSTEM")


def _zero(value: Any) -> bool:
    """ "0", "0.0.0" and "0.0.0-0" (the lowest version semver can spell) all say "from the start"."""
    return isinstance(value, str) and re.fullmatch(r"0(\.0)*(-0)?", value.strip()) is not None


def _blanket(rng: Mapping) -> bool:
    """A range that says only "from 0": every version, with no boundary anyone chose."""
    events = rng.get("events") or []
    return _versioned(rng) and bool(events) and all(_zero(e.get("introduced")) for e in events)


_ORIGINS = "malicious-packages-origins"
_STAMP = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?Z")


def _sources_narrowed(advisory: Mapping) -> bool:
    """The record lists what each of its sources said (database_specific, per source and id, with
    the time it said it), and the newest word of every one of them names exact versions: none
    still says "from 0". False when the list is absent or any part of it cannot be read."""
    specific = advisory.get("database_specific")
    origins = specific.get(_ORIGINS) if isinstance(specific, Mapping) else None
    if not isinstance(origins, list) or not origins:
        return False
    newest: dict = {}
    for origin in origins:
        if not isinstance(origin, Mapping):
            return False
        source, oid, when = origin.get("source"), origin.get("id"), origin.get("modified_time")
        ranges, versions = origin.get("ranges"), origin.get("versions")
        stamp = _STAMP.fullmatch(when) if isinstance(when, str) else None
        if not (isinstance(source, str) and source.strip()) or not (oid is None or isinstance(oid, str)) or not stamp:
            return False
        if not (ranges is None or (isinstance(ranges, list) and all(
                isinstance(r, Mapping) and isinstance(r.get("events"), list)
                and all(isinstance(e, Mapping) for e in r["events"]) for r in ranges))):
            return False
        if not (versions is None or (isinstance(versions, list) and all(isinstance(v, str) for v in versions))):
            return False
        if not ranges and not versions:
            return False
        whole = any(_zero(e.get("introduced")) for r in ranges or [] for e in r["events"])
        at = (stamp.group(1), (stamp.group(2) or "").ljust(9, "0"))
        seen = newest.get((source, oid))
        if seen is None or at > seen[0]:
            newest[(source, oid)] = (at, whole)
        elif at == seen[0]:
            newest[(source, oid)] = (at, seen[1] or whole)     # same instant: the wider word stands
    return not any(whole for _, whole in newest.values())


def _stale_blanket(advisory: Mapping, ecosystem: str, package: str) -> bool:
    """A malicious record's "from 0" range is left unread when every source has since narrowed its
    claim and the record still names something exact to read in its place."""
    if not _sources_narrowed(advisory):
        return False
    for affected in _entries(advisory, ecosystem, package):
        if any(isinstance(v, str) and v.strip() for v in affected.get("versions") or []):
            return True
        if any(_versioned(r) and (r.get("events") or []) and not _blanket(r) for r in affected.get("ranges") or []):
            return True
    return False


def _range_affects(ecosystem: str, rng: Mapping, version: str) -> Optional[bool]:
    """One OSV range against one version. None when it cannot be evaluated for a version."""
    if not _versioned(rng):
        return None                                         # GIT ranges are commits, not versions
    events = []
    for event in rng.get("events") or []:
        for rank, kind in enumerate(("introduced", "fixed", "limit", "last_affected")):
            if kind in event:
                value = event[kind]
                if not (kind == "introduced" and _zero(value)) and parse_version(ecosystem, value) is None:
                    return None
                events.append((value, kind, rank))
    if parse_version(ecosystem, version) is None:
        return None

    def order(x, y):                                        # the schema does not promise sorted events
        x0, y0 = x[1] == "introduced" and _zero(x[0]), y[1] == "introduced" and _zero(y[0])
        if x0 or y0:
            return y0 - x0
        return _cmp(ecosystem, x[0], y[0]) or (x[2] - y[2])

    inside = False
    for value, kind, _ in sorted(events, key=functools.cmp_to_key(order)):
        at = 1 if (kind == "introduced" and _zero(value)) else _cmp(ecosystem, version, value)
        if kind == "introduced" and at >= 0:
            inside = True
        elif kind in ("fixed", "limit") and at >= 0:
            inside = False
        elif kind == "last_affected" and at > 0:
            inside = False
    return inside


def affects(advisory: Mapping, ecosystem: str, package: str, version: str):
    """True: the advisory names this version, by an exact version or a range with a chosen boundary
    (for a vulnerability, a blanket range too). WHOLE_PACKAGE: a malicious record covers it only
    through a blanket range. False: not named. None: cannot be told. A withdrawn advisory names
    nothing. WHOLE_PACKAGE is truthy: test `is True` for a firm hit."""
    if advisory.get("withdrawn"):
        return False
    malicious = advisory_kind(advisory) == MALICIOUS
    stale = malicious and _stale_blanket(advisory, ecosystem, package)
    unsure = blanket = False
    for affected in _entries(advisory, ecosystem, package):
        if any(same_version(ecosystem, version, v) for v in affected.get("versions") or []):
            return True
        for rng in affected.get("ranges") or []:
            if malicious and _blanket(rng):
                blanket = not stale                         # covers any string, orderable or not
                continue
            hit = _range_affects(ecosystem, rng, version)
            if hit:
                return True
            unsure = unsure or hit is None
    if blanket:
        return WHOLE_PACKAGE
    return None if unsure else False


def _shape(advisory: Mapping, ecosystem: str, package: str) -> dict:
    explicit, fixed, blanket, open_ended = [], [], False, False
    stale = advisory_kind(advisory) == MALICIOUS and _stale_blanket(advisory, ecosystem, package)
    for affected in _entries(advisory, ecosystem, package):
        explicit += [v for v in affected.get("versions") or [] if isinstance(v, str)]
        for rng in affected.get("ranges") or []:
            events = rng.get("events") or []
            fixed += [e["fixed"] for e in events if "fixed" in e]
            if _blanket(rng):
                blanket = blanket or not stale
            elif (_versioned(rng) and any("introduced" in e for e in events)
                  and not any(k in e for e in events for k in ("fixed", "limit", "last_affected"))):
                open_ended = True                           # "from 1.0.16 on": a boundary someone chose
    return {"explicit": explicit, "fixed": fixed, "blanket": blanket, "open_ended": open_ended}


def open_range_only(advisory: Mapping, ecosystem: str, package: str, version: str) -> bool:
    """True when the advisory names this version only through the open tail of a range ("from
    1.0.16 on", nothing after it), and neither spells the version out nor closes a range above it.
    Such a record was written before any later release existed. A "from 0" range is not a tail."""
    if advisory.get("withdrawn"):
        return False
    tail = False
    for affected in _entries(advisory, ecosystem, package):
        if any(same_version(ecosystem, version, v) for v in affected.get("versions") or []):
            return False
        for rng in affected.get("ranges") or []:
            if _blanket(rng) or not _range_affects(ecosystem, rng, version):
                continue
            for event in rng.get("events") or []:
                for kind in ("fixed", "limit", "last_affected"):
                    above = _cmp(ecosystem, event[kind], version) if kind in event else None
                    if above is not None and above >= (0 if kind == "last_affected" else 1):
                        return False                        # a boundary someone chose lies above it
            tail = True
    return tail


def _best(hits: Iterable) -> Any:
    """Across advisories a firm hit wins, then a whole-package claim, then doubt, then a clean read."""
    hits = list(hits)
    if any(h is True for h in hits):
        return True
    if any(h == WHOLE_PACKAGE for h in hits):
        return WHOLE_PACKAGE
    return None if any(h is None for h in hits) else False


# ---------------------------------------------------------------------------------------------
# The two questions
# ---------------------------------------------------------------------------------------------
def clean_query(ecosystem: str, version: Any) -> Optional[str]:
    """The version a person typed, as the registry spells it, or None when it is not one version
    (a range, a tag, a typo). npm reads "v2.4.11" and "=2.4.11" as 2.4.11."""
    if not isinstance(version, str):
        return None
    v = version.strip()
    if _eco(ecosystem) == "npm":
        v = re.sub(r"^[=v]+", "", v)
    return v if parse_version(ecosystem, v) is not None else None


def package_facts(ecosystem: str, package: str, ever_published: Optional[Iterable[str]],
                  advisories: Sequence[Mapping]) -> dict:
    """What check_version needs to know about a package as a whole, worked out once. Pass it as
    `facts` when asking about many versions of one package, with the same other arguments."""
    ever = list(ever_published) if ever_published is not None else None
    return {"ever": None if ever is None else {version_key(ecosystem, v) for v in ever if isinstance(v, str)},
            "first_release": [_ref(a) for a in _first_release_namers(ecosystem, package, ever or [], advisories)]}


def _ref(advisory: Mapping) -> dict:
    return {"id": advisory.get("id"), "kind": advisory_kind(advisory),
            "published": (advisory.get("published") or "")[:10] or None}


def check_version(ecosystem: str, package: str, version: str, advisories: Sequence[Mapping],
                  ever_published: Optional[Iterable[str]] = None, *, facts: Optional[Mapping] = None) -> dict:
    """What the advisories say about one pinned version. For a lookup that names a version.

    answer is one of
      named                a record names it, exactly or by a range with a chosen boundary
      whole_package_claim  a malicious record covers the package without naming this version
      cannot_tell          a record could not be evaluated, or the package's first release is named
                           and this later one is not (the publisher is the suspect)
      not_named            the registry records this version and no record names it. Not a finding.
      no_such_version      ever_published was given and does not hold it
      not_a_version        a range, a tag or a typo
    ever_published (every version the registry remembers) is what makes not_named safe to show:
    without it a version that never existed reads not_named too, so pass it for anything public.
    first_release_advisories holds the records behind the reason first_release_named.
    facts is package_facts() for these same arguments, for a caller that asks about many versions."""
    base = {"ecosystem": ecosystem, "package": package, "version": version, "advisories": [],
            "whole_package_advisories": [], "could_not_evaluate": [], "malicious": False,
            "first_release_advisories": [],
            "withdrawn_advisories": [a.get("id") for a in advisories
                                     if a.get("withdrawn") and _entries(a, ecosystem, package)]}
    asked = clean_query(ecosystem, version)
    if asked is None:
        return {**base, "answer": "not_a_version"}
    if facts is None:
        ever = list(ever_published) if ever_published is not None else None
        known = None if ever is None else {version_key(ecosystem, v) for v in ever if isinstance(v, str)}
    else:
        ever, known = None, facts["ever"]
    named, whole, unsure = [], [], []
    for adv in advisories:
        hit = affects(adv, ecosystem, package, asked)
        rec = _ref(adv)
        if hit is True:
            named.append(rec)
        elif hit == WHOLE_PACKAGE:
            whole.append(rec)
        elif hit is None:
            unsure.append(adv.get("id"))
    base.update(version=asked, advisories=named, whole_package_advisories=whole, could_not_evaluate=unsure,
                malicious=any(a["kind"] == MALICIOUS for a in named))
    if named:
        answer = "named"            # a record's word stands even for a version the registry has forgotten
    elif known is not None and version_key(ecosystem, asked) not in known:
        answer = "no_such_version"
    elif whole:
        answer = "whole_package_claim"
    elif unsure:
        answer = "cannot_tell"
    else:
        first = (facts["first_release"] if facts is not None
                 else [_ref(a) for a in _first_release_namers(ecosystem, package, ever or [], advisories)])
        if first:
            answer = "cannot_tell"
            base["reason"] = "first_release_named"
            base["first_release_advisories"] = [dict(r) for r in first]
        else:
            answer = "not_named"
    return {**base, "answer": answer}


def _first_release_namers(ecosystem: str, package: str, ever: Iterable[str], advisories: Sequence[Mapping]) -> list:
    """The malicious records that name the earliest version anyone knows of, from the registry or
    from a record. A record's own versions count: PyPI forgets a release once it is deleted."""
    mal = [a for a in advisories if not a.get("withdrawn") and advisory_kind(a) == MALICIOUS
           and _entries(a, ecosystem, package)]
    ever = list(ever)
    if not ever or not mal:
        return []                                           # no registry history: nothing to place it in
    known = ever + [v for a in mal for v in _shape(a, ecosystem, package)["explicit"]]
    keyed = [(key, v) for key, v in ((parse_version(ecosystem, v), v) for v in dict.fromkeys(known))
             if key is not None]
    if not keyed:
        return []
    first = min(keyed, key=lambda pair: pair[0])[1]         # the first of equals, as a stable sort gives
    return [a for a in mal if affects(a, ecosystem, package, first) is True]


def _first_release_named(ecosystem: str, package: str, ever: Iterable[str], advisories: Sequence[Mapping]) -> bool:
    return bool(_first_release_namers(ecosystem, package, ever, advisories))


def listing_status(ecosystem: str, package: str, latest: Optional[str],
                   installable: Optional[Iterable[str]], ever_published: Optional[Iterable[str]],
                   advisories: Sequence[Mapping], observed_at: Optional[str] = None, *,
                   also_current: Optional[Iterable[str]] = None, registry_removed: bool = False) -> dict:
    """The state of the release a listing points at today.

    latest            the registry's current release (npm dist-tags.latest, PyPI info.version)
    installable       versions that can be installed today (the registry's holding package is not one)
    ever_published    every version the registry remembers publishing, removed ones included
    also_current      other versions people are handed today (other dist-tags)
    registry_removed  the registry itself replaced the package with its security holding package
    """
    installable = list(installable or [])
    ever = list(dict.fromkeys(list(ever_published or []) + installable))
    live = [a for a in advisories if not a.get("withdrawn") and _entries(a, ecosystem, package)]
    current = [v for v in [latest, *(also_current or [])] if v] if installable else []

    records = []
    for adv in live:
        shape = _shape(adv, ecosystem, package)
        named = [v for v in dict.fromkeys(ever + shape["explicit"])
                 if affects(adv, ecosystem, package, v) is True]
        records.append({
            "id": adv.get("id"), "kind": advisory_kind(adv),
            "published": (adv.get("published") or "")[:10] or None,
            "named_versions": _sorted(ecosystem, named),
            "still_installable": _sorted(ecosystem, (v for v in named if v in installable)),
            "open_ended": shape["open_ended"],
            "whole_package_claim": shape["blanket"] and advisory_kind(adv) == MALICIOUS,
            "fixed_in": _sorted(ecosystem, shape["fixed"]),
            "current": _best(affects(adv, ecosystem, package, v) for v in current) if current else None,
        })

    out: dict = {"ecosystem": ecosystem, "package": package, "current_release": latest if installable else None,
                 "observed_at": observed_at, "advisories": records, "malicious": False,
                 "registry_removed": bool(registry_removed)}
    if not live:
        out["state"] = NONE_KNOWN if (installable and latest) else UNKNOWN
        if out["state"] == UNKNOWN:
            out["reason"] = "nothing_to_read"
        return out
    mal = [(a, _shape(a, ecosystem, package)) for a in live if advisory_kind(a) == MALICIOUS]

    if not installable:
        out["state"] = WITHDRAWN
        ordered = [v for v in _sorted(ecosystem, ever) if parse_version(ecosystem, v) is not None]
        last = ordered[-1] if ordered else None
        confirmed = bool(mal) and (
            registry_removed                                                   # the registry agreed
            or any(s["blanket"] and not s["explicit"] for _, s in mal)         # filed as born malicious
            or any(s["open_ended"] and last and affects(a, ecosystem, package, last) is True for a, s in mal)
            or (bool(ever) and all(any(affects(a, ecosystem, package, v) is True for a, _ in mal) for v in ever)))
        out["malicious"] = confirmed
        if mal and not confirmed:
            out["reason"] = "removal_not_confirmed"          # the publisher may simply have retired it
        return out

    if not latest:
        out["state"], out["reason"] = UNKNOWN, "current_release_not_read"
        return out
    hit = _best(r["current"] for r in records)
    if hit is True:
        out["state"] = CURRENT_AFFECTED
        out["malicious"] = any(r["current"] is True and r["kind"] == MALICIOUS for r in records)
    elif hit == WHOLE_PACKAGE:
        out["state"], out["reason"] = UNKNOWN, "whole_package_claim"
    elif hit is None:
        out["state"], out["reason"] = UNKNOWN, "could_not_evaluate"
    else:
        if _first_release_named(ecosystem, package, ever, live):
            out["state"], out["reason"] = UNKNOWN, "first_release_named"
        else:
            out["state"] = PAST_ONLY
    return out


def tier_floor(status: Mapping, previous: Optional[str] = None, clean_days: Optional[int] = None) -> Optional[str]:
    """The lowest tier this status allows, or None. Always None while the switch is off.

    previous    the floor in force before this read (the caller stores it)
    clean_days  days for which the caller has read this same current release as clean
    A floor starts only on a confirmed malicious current release. It ends only on a positive
    clean read that has stood for COOL_OFF_DAYS with no named version left installable, or when
    the advisory itself is withdrawn."""
    if not enabled():
        return None
    state = status.get("state")
    if state in (CURRENT_AFFECTED, WITHDRAWN) and status.get("malicious"):
        return FLOOR_TIER
    if state == NONE_KNOWN:
        return None
    left = any(r.get("still_installable") for r in status.get("advisories") or [] if r.get("kind") == MALICIOUS)
    if state == PAST_ONLY and not left and clean_days is not None and clean_days >= COOL_OFF_DAYS:
        return None
    return previous


def _list(versions: Sequence[str]) -> str:
    return ", ".join(versions[:8]) + (f" and {len(versions) - 8} more" if len(versions) > 8 else "")


def page_note(status: Mapping) -> Optional[str]:
    """Dated, attributed sentences for beside the rating, or None when there is nothing to state.
    Each sentence speaks for one advisory and repeats only what that advisory says. NONE_KNOWN
    returns None on purpose: "no advisory found" must never read as reassurance."""
    recs, pkg, state = status.get("advisories") or [], status.get("package"), status.get("state")
    if state == NONE_KNOWN or not recs:
        return None
    cur, out = status.get("current_release"), []
    for r in sorted(recs, key=lambda r: (r["kind"] != MALICIOUS, r.get("id") or "")):
        when = f", published {r['published']}," if r.get("published") else ""
        vs = r["named_versions"]
        if r["kind"] == MALICIOUS:
            lead = f"OpenSSF malicious-packages record {r['id']}{when}"
            if vs:
                s = f"{lead} lists version{'s' if len(vs) != 1 else ''} {_list(vs)} of {pkg} as compromised."
            else:
                s = f"{lead} lists {pkg} as compromised, without naming versions."
            if cur and r["current"] is True:
                s += f" The current release, {cur}, is among them."
            elif cur and r["current"] == WHOLE_PACKAGE:
                s += (f" One of its sources lists every version of the package, so we could not confirm "
                      f"the current release, {cur}.")
            elif cur and r["current"] is False and state == PAST_ONLY:
                left = r["still_installable"]
                s += (f" {len(left)} of them can still be installed." if left
                      else " None of them can be installed today.")
                s += f" The current release, {cur}, is not listed."
        else:
            s = f"Advisory {r['id']}{when} reports a vulnerability in {pkg}."
            fix = f" It lists a fix in {r['fixed_in'][-1]}." if r["fixed_in"] else " It lists no fixed version."
            if cur and r["current"] is True:
                s += f" It covers the current release, {cur}.{fix}"
            elif cur and r["current"] is False:
                s += f" It does not cover the current release, {cur}."
        out.append(s)
    if state == WITHDRAWN:
        out.append(f"{pkg} was replaced by the registry's security holding package." if status.get("registry_removed")
                   else f"{pkg} can no longer be installed.")
    elif state == UNKNOWN and status.get("reason") == "first_release_named":
        out.append(f"The first release of {pkg} is among those listed, so we do not treat a later release as checked.")
    elif state == UNKNOWN and status.get("reason") == "could_not_evaluate":
        out.append("We could not tell whether the current release is covered.")
    out.append(f"Checked {status.get('observed_at') or 'on the date shown'}.")
    return " ".join(out)
