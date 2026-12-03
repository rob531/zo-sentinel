#!/usr/bin/env python3
"""promote_staged_to_active.py -- the staged -> active promotion gate.

SOA step 4 (design 2026-07-21). Operating model = a RECURSIVE self-building
loop: the review is the automated gate chain (liveness contract + route-collision +
model cross-review), NOT a human. observe->enforce is the loop's own confidence
ramp (auto-promote on green), not a human sign-off. This is the reachability decision AND the harness-engineering
correctness linter the whole line of work needs: the entire failure history is
gates that prove PRESENCE, never CORRECTNESS (reachability postmortem;
Harness-Engineering doctrine, GOOSE_WATCH). A folder move that only checked "does
a file exist" would rebuild the invisibility bug in SOA costume. So this gate
proves the service actually WORKS before it becomes reachable:

  1. service.toml present + valid (name + import_path)                [static]
  2. router.py exposes a router                                       [static]
  3. LIVENESS: `python -m services.staged.<name>.contract` exits 0    [SUBPROCESS]
       -- boots, mounts, serves 200, schema-valid body. FAIL LOUD: a contract
          that cannot even RUN is a HOLD, never a silent pass (the inverse of
          FU-031's 74% Tier-0 degradation).
  4. route collision: declared routes do not clash with an ACTIVE
     service's routes                                                 [static]
  5. near-dup: name not already active                                [static]
  6. auth floor: service.toml auth must be "public" (no per-user data) or
     "required" (auth dependency); missing/unknown posture is a HOLD  [static]
  7. soak: if _soak.json present, service must have soaked >= SOAK_DAYS in
     staged/ with zero 5xx errors recorded there                      [static]
  8. veto: if _veto.json present in the staged service dir, block     [static]

A service that fails any gate stays in staged/ -- visible, counted, un-live,
costing nothing: an explicit staging area with a defined exit, not an accident.

AUTO-DEMOTE (--check-active): scans each active service for a _error_rate.json
file; if the recorded 5xx_rate exceeds DEMOTE_THRESHOLD_5XX_RATE the service is
moved back to staged/ and a receipt is appended to _state/demotion_receipts.jsonl.

CANDIDATE ORDERING: scan() sorts by entry time (oldest _soak.json entered_staged
or dir mtime) so long-waiting services are not blocked by alphabetically-earlier
newcomers (the "alphabetical dam scar"; --only/--skip from PR#4835 work around it
at call time; this fixes the base ordering).

MODES (mirror the reachability ratchet: observe first, enforce later)
  observe (default): report each candidate's verdict; MOVE NOTHING.
  --enforce         : os.rename staged/<name> -> active/<name> for PROMOTE
                      verdicts, capped by --max-per-run (human-gated first cohort).
  --regenerate      : after an enforced promotion, run generate_spine --emit so
                      app/_spine_generated.py reflects the newly-active service.
  --check-active    : read _error_rate.json from each active service and demote
                      back to staged on 5xx-rate breach; writes demotion receipts.

    python tools/promote_staged_to_active.py                 # observe (report only)
    python tools/promote_staged_to_active.py --enforce --max-per-run 1 --regenerate
    python tools/promote_staged_to_active.py --check-active
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # tools/ -> linter importable
import model_import_linter as _linter  # noqa: E402  FU-031 harness linter
STAGED = os.path.join(ROOT, "services", "staged")
ACTIVE = os.path.join(ROOT, "services", "active")
ARTIFACT = os.path.join(ROOT, "artifacts", "staged_promotion_report.json")
DOCKERFILE = os.path.join(ROOT, "Dockerfile")
DEMOTION_RECEIPTS = os.path.join(ROOT, "_state", "demotion_receipts.jsonl")

# Minimum number of days a service must soak in staged/ before promotion.
# Only enforced when _soak.json is present (written by the publisher on staging).
SOAK_DAYS = 1

# Active services whose _error_rate.json reports a 5xx_rate above this are
# auto-demoted to staged/ when --check-active is passed.
DEMOTE_THRESHOLD_5XX_RATE = 0.05  # 5%

# Auth postures that satisfy the auth floor. "public" = explicitly public-read
# with no per-user data; "required" = service has an auth dependency.
_AUTH_FLOOR_ALLOWED = frozenset({"public", "required"})

# FU-607: the dated cohort baseline (cohort_<YYYYMMDD>.json) that the
# ENTERED/LEFT/STABLE comparison grades against. It had had no writer since
# 2026-10-02 -- cohort_honesty.py writes cohort_honesty.json, and nothing wrote
# the dated baseline -- so churn was being measured against a days-old file and
# a run's own promotions leaked in as "LEFT". The readers (autopoiesis-bar-
# tracker, cohort grading) EXPECT a flat sorted array of service names, which is
# the shape the pre-2026-10-02 baselines already carried; this writer matches it.
COHORT_STATE_DIR = os.path.join(os.path.dirname(ROOT), "zo_sentinel_state")


def write_cohort_baseline(verdicts, state_dir=COHORT_STATE_DIR, when=None):
    """Emit the day's PROMOTE-eligible cohort to cohort_<YYYYMMDD>.json and
    return the path written.

    The baseline is the sorted, de-duplicated set of service names whose verdict
    is PROMOTE -- exactly the population the report's promote_count counts.
    Idempotent within a UTC day: re-running overwrites the same dated file, so a
    promoter run that fires twice in a day leaves one baseline, not two. `when`
    (a time.struct_time) is injectable so the write is testable without clock
    dependence."""
    promote_set = sorted({v["service"] for v in verdicts
                          if v.get("verdict") == "PROMOTE"})
    stamp = time.strftime("%Y%m%d", when or time.gmtime())
    os.makedirs(state_dir, exist_ok=True)
    path = os.path.join(state_dir, "cohort_%s.json" % stamp)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(promote_set, fh, indent=1)
    return path

# FU-031 scar: this script is run as `python tools/promote_staged_to_active.py`,
# so sys.path[0] is tools/, NOT the repo root -- `import tools.x` fails there.
# Accept both invocation shapes rather than assuming one.
try:  # repo root on sys.path (pytest, `python -m tools....`)
    from tools.image_ship_check import would_be_shipped  # noqa: E402
except ImportError:  # script-dir sys.path[0]
    from image_ship_check import would_be_shipped  # noqa: E402

try:
    from tools.bounded import sample as _sample  # noqa: E402
except ImportError:
    from bounded import sample as _sample  # noqa: E402

# FU-236 seam 4 -- the SAME rule object the other three seams use. Imported from
# the package (not re-implemented) so a future change to the predicate cannot
# drift between the commit path and this, the file path.
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
try:
    from zo_sentinel.gates.hollow import hollow_service_member_scan  # noqa: E402
except ImportError:  # pragma: no cover -- gate must exist; fail loud, never silently pass
    raise

# FU-231 / FU-142 cure surface, wired here 2026-09-02 (improvement-loop cycle-0062).
# `tools/repair_staged_model_names.py` was built 2026-08-06 to repair the family that
# holds the MOST staged services -- `ImportError: cannot import name X from
# app.models|app.db` -- and then sat consulted by NOTHING for 27 days, mentioned only
# in prose. A cure nobody can reach from the surface that was bitten is not a cure
# (memory: "NO CURE REACHABLE FROM A PROMPT"). The promoter IS that surface: it is
# where a HOLD on this family is produced, so it is where the available cure has to
# be named.
#
# This is a REPORT field, not a gate. It changes no verdict, moves no file, and
# cannot turn a PROMOTE into a HOLD. R7: prefer RECOVERY over RESTRICTION.
# Both invocation shapes, for the FU-031 reason recorded ten lines up.
try:  # repo root on sys.path
    from tools import repair_staged_model_names as _repair  # noqa: E402
except ImportError:  # script-dir sys.path[0]
    try:
        import repair_staged_model_names as _repair  # noqa: E402
    except ImportError:  # pragma: no cover
        _repair = None


def model_name_repair_summary(repo=None):
    """DRY-RUN classification of the model-name-drift family across staged/.

    Returns the two populations `repair_staged_model_names` distinguishes:
      family A -- casing/plural/prefix drift onto a model that REALLY EXISTS.
                  Deterministically repairable: `--apply` fixes these.
      family B -- no referent at all. Needs a model + migration, or the service is
                  unbuildable as specified. No rename can fix these.

    R6 -- UNKNOWN IS NOT ZERO. If the repair module is absent or raises, this
    returns status "unavailable" WITH the detail, and emits NO counts at all.
    Emitting `family_a_repairable_sites: 0` for a module that never ran would read
    as "nothing to repair", which is the exact inversion this codebase keeps
    paying for; a reader must be able to tell a measured zero from an unmeasured
    one.

    NEVER mutates. `run(..., apply=False)` is the dry-run path by construction --
    `apply_file()` is only reached under `if apply and ...`. A tool that repairs in
    order to measure throws the repair away and lies about the state it measured;
    `tests/test_promoter_repair_wiring.py` asserts the tree is byte-identical
    across a call.
    """
    if _repair is None:
        return {"status": "unavailable",
                "detail": "tools/repair_staged_model_names.py not importable"}
    try:
        res = _repair.run(repo or ROOT, apply=False)
    except Exception as exc:  # pragma: no cover -- reported, never swallowed to 0
        return {"status": "unavailable", "detail": "%s: %s" % (type(exc).__name__, exc)}
    if res.get("error"):
        return {"status": "unavailable", "detail": res["error"]}
    if res.get("changed_files"):  # pragma: no cover -- dry run must change nothing
        return {"status": "unavailable",
                "detail": "dry run reported %d changed file(s); refusing to publish"
                          % len(res["changed_files"])}
    return {
        "status": "measured",
        "staged_services": res.get("staged_services"),
        "family_a_repairable_sites": res.get("family_a_repairable_sites"),
        "family_a_services": res.get("family_a_services"),
        "family_b_unmapped_sites": res.get("family_b_unmapped_sites"),
        "family_b_services": res.get("family_b_services"),
        "family_b_distinct": res.get("family_b_distinct"),
        "unparseable_files": res.get("unparseable_files"),
        "cure": "python tools/repair_staged_model_names.py --apply",
    }


def _dockerfile_text():
    try:
        with open(DOCKERFILE, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None

_APIROUTER_MARK = "API" + "Router("
_ROUTER_DECORATOR = "@" + "router."
ROUTE_DECOR = re.compile(re.escape(_ROUTER_DECORATOR) + r"(get|post|put|delete|patch)\(\s*[\"']([^\"']*)[\"']")
PREFIX_DECL = re.compile(re.escape(_APIROUTER_MARK) + r"[^)]*prefix\s*=\s*[\"']([^\"']+)[\"']", re.S)


def _read(p):
    try:
        return open(p, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""


def _routes_from_file(path):
    src = _read(path)
    if not src:
        return []
    pm = PREFIX_DECL.search(src)
    prefix = pm.group(1) if pm else ""
    return [prefix + m.group(2) for m in ROUTE_DECOR.finditer(src)]


def _load_toml(path):
    if tomllib is None or not os.path.isfile(path):
        return {}
    try:
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    except (OSError, ValueError):
        return {}


def _active_taken_routes():
    """Declared routes of every ACTIVE service, static (no app import)."""
    taken = {}
    if not os.path.isdir(ACTIVE):
        return taken
    for name in os.listdir(ACTIVE):
        toml_path = os.path.join(ACTIVE, name, "service.toml")
        meta = _load_toml(toml_path).get("service", {})
        ip = meta.get("import_path")
        if not ip:
            continue
        # resolve import_path -> file (dotted package or root module)
        f = os.path.join(ROOT, ip.replace(".", os.sep) + ".py")
        for r in _routes_from_file(f):
            taken[r] = name
    return taken


def _run_contract(name, timeout=120):
    """Run the staged service's own contract as a module. Return (ok, detail)."""
    mod = "services.staged.%s.contract" % name
    try:
        proc = subprocess.run(
            [sys.executable, "-m", mod],
            cwd=ROOT, capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "PYTHONPATH": ROOT + os.pathsep + os.environ.get("PYTHONPATH", "")},
        )
    except subprocess.TimeoutExpired:
        return False, "contract TIMEOUT (%ss)" % timeout
    except OSError as e:
        return False, "contract could not run: %r" % e
    tail = (proc.stdout or "")[-300:] + (proc.stderr or "")[-300:]
    return proc.returncode == 0, ("exit=%d %s" % (proc.returncode, tail.strip()))


def _import_check(module, timeout=90):
    """Attempt `importlib.import_module(module)` in a CLEAN interpreter.

    MERGE_AUDIT_2026-08-23 L1 / G5. Nothing between authoring and mounting ever
    attempted the import: the builder scaffolds into staged/, this script moves
    the directory, and the first thing that tries to import the module is the
    spine at mount time -- via the one gate that had a fail-open hole (G1). On
    2026-08-25 that gap held 66 unresolved import sites across 52 staged files.

    A subprocess, not an in-process import, for the same reason _run_contract is
    one: a clean sys.modules and no side effects leaking into this process.
    """
    code = "import importlib, sys; importlib.import_module(sys.argv[1])"
    try:
        proc = subprocess.run(
            [sys.executable, "-c", code, module],
            cwd=ROOT, capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "PYTHONPATH": ROOT + os.pathsep + os.environ.get("PYTHONPATH", "")},
        )
    except subprocess.TimeoutExpired:
        return False, "import TIMEOUT (%ss)" % timeout
    except OSError as e:
        return False, "import could not run: %r" % e
    if proc.returncode == 0:
        return True, "ok"
    err = (proc.stderr or proc.stdout or "").strip().splitlines()
    return False, (err[-1] if err else "exit=%d" % proc.returncode)[:300]


def _staged_equivalent(import_path, name):
    """service.toml names the POST-move path (services.active.<n>.router). The
    same module pre-move is the services.staged.<n>. equivalent."""
    if import_path and import_path.startswith("services.active."):
        return "services.staged." + import_path[len("services.active."):]
    return "services.staged.%s.router" % name


def _casing_drift(sdir):
    """Wrong-cased app.models refs in a staged service (FU-031). Named + autofixable."""
    norm_map = _linter.build_map(_linter.canonical_models())
    drift = {}
    for dp, _d, files in os.walk(sdir):
        if "__pycache__" in dp:
            continue
        for fn in files:
            if fn.endswith(".py"):
                drift.update(_linter.scan_text(_read(os.path.join(dp, fn)), norm_map))
    return drift


def evaluate(name, active_routes, *, soak_days=SOAK_DAYS):
    """Full gate for one staged service dir. Returns a verdict dict."""
    sdir = os.path.join(STAGED, name)
    reasons = []
    meta = _load_toml(os.path.join(sdir, "service.toml")).get("service", {})
    if not meta.get("name") or not meta.get("import_path"):
        reasons.append("service.toml missing/invalid (need name + import_path)")
    # IMAGE SHIPPABILITY (the FU-102 / prod-v64 class, in the ACTOR not the watcher).
    # This script MOVES the folder without rewriting import_path, and
    # generate_spine.py emits that import_path verbatim for import_module. If no
    # Dockerfile COPY carries the path it names, promotion is a guaranteed prod
    # ModuleNotFoundError -- exactly what left 7 services dead on v64. Checked
    # WITHOUT requiring the post-move file to exist yet; see tools/image_ship_check.py.
    _ip = meta.get("import_path")
    if _ip and not would_be_shipped(_ip, _dockerfile_text()):
        reasons.append(
            "import_path %r is carried by no Dockerfile COPY directive -- it would "
            "ModuleNotFoundError in prod on mount. Fix by pointing import_path at a "
            "shipped module, or by adding the tree to the Dockerfile COPY-list." % _ip
        )
    router_path = os.path.join(sdir, "router.py")
    router_src = _read(router_path)
    if not (( _APIROUTER_MARK[:-1] in router_src) or (_ROUTER_DECORATOR in router_src)):
        reasons.append("router.py exposes no router")
    # route collisions vs active
    cand_routes = _routes_from_file(router_path)
    collisions = {r: active_routes[r] for r in cand_routes if r in active_routes}
    if collisions:
        reasons.append("route collision with active: %s" % collisions)
    # near-dup by name
    if os.path.isdir(os.path.join(ACTIVE, name)):
        reasons.append("a service named '%s' is already active" % name)

    # AUTH FLOOR (G11): every service must declare its auth posture explicitly.
    # "public" = publicly readable, no per-user data; "required" = auth dependency.
    # A missing or unknown auth field is a HOLD: an undeclared auth posture leaks
    # either user data (if auth is assumed) or rejects users (if added later).
    auth_value = meta.get("auth", "")
    if auth_value not in _AUTH_FLOOR_ALLOWED:
        reasons.append(
            "auth floor: service.toml auth=%r -- must be 'public' (explicitly "
            "public-read, no per-user data) or 'required' (auth dependency); "
            "got %r" % (auth_value, auth_value))

    # SOAK (G11): if _soak.json is present (written by the publisher when it stages
    # a service), the service must have soaked at least soak_days in staged/ with
    # zero 5xx errors.  Absent _soak.json = not yet formally soak-tracked; skip.
    soak_path = os.path.join(sdir, "_soak.json")
    if soak_days > 0 and os.path.isfile(soak_path):
        try:
            soak = json.loads(_read(soak_path))
        except (ValueError, TypeError):
            soak = {}
        entered_str = soak.get("entered_staged", "")
        try:
            entered_ts = datetime.datetime.strptime(entered_str, "%Y-%m-%dT%H:%M:%SZ")
            age_days = (datetime.datetime.utcnow() - entered_ts).total_seconds() / 86400
        except (ValueError, TypeError):
            age_days = 0.0
        if age_days < soak_days:
            reasons.append(
                "soak: %.1fd in staged, need %d (entered_staged=%r)"
                % (age_days, soak_days, entered_str))
        fivexx = soak.get("5xx_count", 0)
        if isinstance(fivexx, int) and fivexx > 0:
            reasons.append(
                "soak: %d 5xx error(s) recorded in soak period (zero required)"
                % fivexx)

    # VETO (G11): if _veto.json is present, block promotion.  A veto is written by
    # an operator or an automated gate that detected a specific blocker (e.g. a
    # security hold, a data-schema conflict).
    veto_path = os.path.join(sdir, "_veto.json")
    if os.path.isfile(veto_path):
        try:
            veto = json.loads(_read(veto_path))
        except (ValueError, TypeError):
            veto = {}
        if veto:
            reasons.append(
                "veto: %s" % (veto.get("reason") or veto.get("by") or "see _veto.json"))

    # FU-031 harness repair -- AUTONOMOUS, no human-led review: wrong-cased
    # app.models refs would crash the liveness contract with a raw ImportError, so
    # the gate CORRECTS them in place (deterministic, false-positive-free) and
    # proceeds. The contract below is the real gate; casing is mechanical and never
    # a reason to hold for a human.
    casing_fixed = {}
    drift = _casing_drift(sdir)
    if drift:
        _nm = _linter.build_map(_linter.canonical_models())
        for _dp, _dd, _files in os.walk(sdir):
            if "__pycache__" in _dp:
                continue
            for _fn in _files:
                if _fn.endswith(".py"):
                    _res = _linter.lint_file(os.path.join(_dp, _fn), _nm, fix=True)
                    casing_fixed.update(_res.get("drift", {}))
    # FU-236 SEAM 4 -- THIS CONSUMER'S OWN ENUMERATION.
    # The hollow rule was armed on 2026-08-03 at goose_runner, at the publisher and
    # at tests/ci/no_hollow_scaffold.py. All three fire when a file becomes a
    # COMMIT. This script walks the WORKTREE (os.walk of services/staged), and on
    # 2026-08-04 that gap admitted 2 hollow members into the PROMOTE cohort: 7 of
    # the 12 hollow files on disk were UNTRACKED, had never been a PR, and so no
    # armed seam had ever looked at them. This is not a fourth GATE -- it is the
    # third seam's rule, imported, pointed at the enumeration this file actually
    # reads. It runs BEFORE liveness deliberately: a hollow contract's exit-0 is
    # what manufactured contract_ok=True, so it must never reach the subprocess.
    hollow_hits = []
    for _hdp, _hdd, _hfiles in os.walk(sdir):
        if "__pycache__" in _hdp:
            continue
        for _hfn in _hfiles:
            if not _hfn.endswith(".py"):
                continue
            _habs = os.path.join(_hdp, _hfn)
            _hrel = "services/staged/%s/%s" % (
                name, os.path.relpath(_habs, sdir).replace(os.sep, "/"))
            _hwhy = hollow_service_member_scan(_hrel, _read(_habs))
            if _hwhy:
                hollow_hits.append("%s -- %s" % (_hrel, _hwhy))
    if hollow_hits:
        reasons.append("hollow member(s): " + "; ".join(sorted(hollow_hits)))

    # IMPORT (subprocess) -- L1/G5. The cheapest correctness proof there is: one
    # import, once per promotion, not once per PR. Runs BEFORE the liveness
    # contract because an unimportable router cannot possibly serve a request,
    # and a module that cannot be imported must never reach the spine.
    import_ok, import_detail = (None, "skipped (static gate failed)")
    if not reasons:
        import_ok, import_detail = _import_check(_staged_equivalent(_ip, name))
        if not import_ok:
            reasons.append(
                "IMPORT FAILED (would ModuleNotFoundError at spine mount): %s"
                % import_detail)

    # LIVENESS (subprocess) -- the correctness proof; only if static gates pass
    contract_ok, contract_detail = (None, "skipped (static gate failed)")
    if not reasons:
        contract_ok, contract_detail = _run_contract(name)
        if not contract_ok:
            reasons.append("contract FAILED: %s" % contract_detail)
    return {
        "service": name,
        "verdict": "PROMOTE" if not reasons else "HOLD",
        "routes": cand_routes,
        "import_path": _ip,
        "auth": meta.get("auth", ""),
        "import_ok": import_ok,
        "import_detail": import_detail,
        "contract_ok": contract_ok,
        "contract_detail": contract_detail,
        "casing_autofixed": casing_fixed,
        "reasons": reasons,
    }


def _soak_entry_time(name):
    """Return the datetime a service entered staged/, from _soak.json or dir mtime."""
    sdir = os.path.join(STAGED, name)
    soak_path = os.path.join(sdir, "_soak.json")
    if os.path.isfile(soak_path):
        try:
            entered = json.loads(_read(soak_path)).get("entered_staged", "")
            if entered:
                return datetime.datetime.strptime(entered, "%Y-%m-%dT%H:%M:%SZ")
        except (ValueError, TypeError, OSError):
            pass
    return datetime.datetime.utcfromtimestamp(os.path.getmtime(sdir))


def scan():
    if not os.path.isdir(STAGED):
        return []
    names = [n for n in os.listdir(STAGED)
             if os.path.isdir(os.path.join(STAGED, n)) and not n.startswith((".", "_"))]
    # Sort by entry time (oldest first) so long-waiting services are not blocked by
    # alphabetically-earlier newcomers (the "alphabetical dam scar"). PR#4835 added
    # --only/--skip to work around it at call time; this fixes the base ordering.
    return sorted(names, key=_soak_entry_time)


def _check_and_demote_active(error_rate_threshold=DEMOTE_THRESHOLD_5XX_RATE,
                              receipts_path=DEMOTION_RECEIPTS):
    """Read _error_rate.json from each active service; demote on breach.

    Returns the list of service names that were demoted. Writes one JSON line per
    demotion to `receipts_path` (_state/demotion_receipts.jsonl by default).

    _error_rate.json format: {"5xx_rate": float, "window_hours": int,
                              "checked_at": "ISO-UTC"}
    """
    if not os.path.isdir(ACTIVE):
        return []
    demoted = []
    for name in sorted(os.listdir(ACTIVE)):
        adir = os.path.join(ACTIVE, name)
        if not os.path.isdir(adir) or name.startswith((".", "_")):
            continue
        err_path = os.path.join(adir, "_error_rate.json")
        if not os.path.isfile(err_path):
            continue
        try:
            err = json.loads(_read(err_path))
        except (ValueError, TypeError):
            continue
        rate = err.get("5xx_rate")
        if not isinstance(rate, (int, float)):
            continue
        if rate <= error_rate_threshold:
            continue
        # Breach: move active -> staged
        src = os.path.join(ACTIVE, name)
        dst = os.path.join(STAGED, name)
        if os.path.isdir(dst):
            continue  # already staged (concurrent run)
        os.rename(src, dst)
        receipt = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "service": name,
            "action": "auto_demoted",
            "5xx_rate": rate,
            "threshold": error_rate_threshold,
            "source": err_path,
        }
        os.makedirs(os.path.dirname(receipts_path), exist_ok=True)
        with open(receipts_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(receipt) + "\n")
        demoted.append(name)
    return demoted


def main(argv=None):
    ap = argparse.ArgumentParser(description="Promote staged services to active, gated on liveness.")
    ap.add_argument("--enforce", action="store_true", help="actually move PROMOTE verdicts (else observe)")
    ap.add_argument("--max-per-run", type=int, default=1, help="cap promotions per run (human-gated cohort)")
    ap.add_argument("--regenerate", action="store_true", help="run generate_spine --emit after a promotion")
    ap.add_argument("--only", action="append", default=[], metavar="NAME",
                    help="promote ONLY these staged services (repeatable). scan() is "
                         "ordered by entry time (oldest first), so --max-per-run picks "
                         "the longest-waiting PROMOTE verdict; --only lets a caller "
                         "take a specific service by name.")
    ap.add_argument("--skip", action="append", default=[], metavar="NAME",
                    help="never promote these staged services (repeatable)")
    ap.add_argument("--soak-days", type=int, default=SOAK_DAYS,
                    help="minimum days in staged/ before promotion (0 = skip soak check; "
                         "only fires when _soak.json is present)")
    ap.add_argument("--check-active", action="store_true",
                    help="read _error_rate.json from each active service and auto-demote "
                         "back to staged/ on 5xx-rate breach; writes demotion receipts")
    ap.add_argument("--error-rate-threshold", type=float, default=DEMOTE_THRESHOLD_5XX_RATE,
                    help="5xx-rate ceiling for --check-active (default %.2f)" % DEMOTE_THRESHOLD_5XX_RATE)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    # Auto-demote active services that have breached the error-rate threshold.
    if args.check_active:
        demoted = _check_and_demote_active(error_rate_threshold=args.error_rate_threshold)
        if not args.quiet:
            if demoted:
                print("  --check-active: auto-demoted %d service(s): %s"
                      % (len(demoted), _sample(demoted)))
            else:
                print("  --check-active: no active services exceeded the "
                      "error-rate threshold (%.2f)" % args.error_rate_threshold)

    active_routes = _active_taken_routes()
    candidates = scan()
    verdicts = [evaluate(n, active_routes, soak_days=args.soak_days) for n in candidates]

    promoted = []
    if args.enforce:
        only = set(args.only)
        skip = set(args.skip)
        unknown = (only | skip) - {v["service"] for v in verdicts}
        if unknown:
            print("  ERROR: --only/--skip name(s) not in staged/: %s"
                  % ", ".join(sorted(unknown)))
            return 2
        for v in verdicts:
            if v["verdict"] != "PROMOTE":
                continue
            if only and v["service"] not in only:
                v["verdict"] = "HOLD"
                v["reasons"].append("deselected: --only did not name it")
                continue
            if v["service"] in skip:
                v["verdict"] = "HOLD"
                v["reasons"].append("deselected: named in --skip")
                continue
            if len(promoted) >= args.max_per_run:
                v["verdict"] = "HOLD"
                v["reasons"].append("deferred: per-run cap (%d) reached" % args.max_per_run)
                continue
            src_dir = os.path.join(STAGED, v["service"])
            dst_dir = os.path.join(ACTIVE, v["service"])
            os.rename(src_dir, dst_dir)
            # POST-MOVE import, at the import_path the spine will actually use.
            # The pre-move probe in evaluate() cannot see path-dependent breakage:
            # a module that self-references `services.staged.<n>.<mod>` absolutely
            # imports fine in staged/ and ModuleNotFoundErrors the instant it is
            # active. If it fails, ROLL THE MOVE BACK -- a service that cannot be
            # imported must never be left mounted-but-broken.
            post_ok, post_detail = _import_check(v["import_path"])
            v["post_move_import_ok"] = post_ok
            v["post_move_import_detail"] = post_detail
            if not post_ok:
                os.rename(dst_dir, src_dir)
                v["verdict"] = "HOLD"
                v["reasons"].append(
                    "POST-MOVE IMPORT FAILED, promotion rolled back: %s" % post_detail)
                continue
            promoted.append(v["service"])
        if promoted and args.regenerate:
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "generate_spine.py"),
                            "--emit", "."], cwd=ROOT)

    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mode": "enforce" if args.enforce else "observe",
        "candidate_count": len(candidates),
        "promote_count": sum(1 for v in verdicts if v["verdict"] == "PROMOTE"),
        "hold_count": sum(1 for v in verdicts if v["verdict"] == "HOLD"),
        "promoted": promoted,
        "verdicts": verdicts,
        # cycle-0062. Attached to EVERY run, observe and enforce alike: the
        # question "how many of these HOLDs are one mechanical rename away from
        # promotable" had an answer on disk since 2026-08-06 and no reader.
        "model_name_repair": model_name_repair_summary(),
    }
    os.makedirs(os.path.dirname(ARTIFACT), exist_ok=True)
    with open(ARTIFACT, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    # FU-607: refresh the dated cohort baseline on EVERY run, observe and
    # enforce alike -- the comparison is only honest against a <36h baseline.
    cohort_path = write_cohort_baseline(verdicts)

    if not args.quiet:
        print("=== staged->active promotion (%s) ===" % report["mode"])
        print("  candidates: %d  promote-eligible: %d  hold: %d  moved: %d"
              % (report["candidate_count"], report["promote_count"],
                 report["hold_count"], len(promoted)))
        for v in verdicts:
            print("  [%s] %s%s" % (v["verdict"], v["service"],
                                   "" if not v["reasons"] else "  -- " + "; ".join(v["reasons"])))
        mr = report["model_name_repair"]
        if mr["status"] == "measured":
            print("  model-name drift: %d repairable site(s) across %d service(s) "
                  "-- cure: %s" % (mr["family_a_repairable_sites"],
                                   mr["family_a_services"], mr["cure"]))
            print("                    %d site(s) across %d service(s) have NO referent "
                  "(%d distinct) -- these need a model + migration, not a rename"
                  % (mr["family_b_unmapped_sites"], mr["family_b_services"],
                     mr["family_b_distinct"]))
        else:
            # R6: say UNKNOWN out loud rather than printing a zero nobody measured.
            print("  model-name drift: UNKNOWN (%s)" % mr["detail"])
        if not args.enforce and report["promote_count"]:
            print("  observe mode: nothing moved. Re-run with --enforce --max-per-run N to promote.")
        print("  cohort baseline: %d PROMOTE member(s) -> %s (FU-607)"
              % (report["promote_count"], cohort_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
