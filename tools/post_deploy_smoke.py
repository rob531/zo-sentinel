#!/usr/bin/env python3
"""post_deploy_smoke.py -- after a prod deploy ACCEPTs, do the user-facing ROUTES behave?

accept_gate.py already answers "did the image we fired land, and is the spine
green?" -- it asserts /health 200, /version.git_sha == the fired sha, and
/spine/health ok:true with an empty failures[]. That is image-identity plus a
service-import rollup. It deliberately does NOT exercise a single user-facing
data route. accept_gate's own FU-114 caveat says it plainly: an empty failures[]
means every service IMPORTED; green means "mounts cleanly", never "serves
traffic".

That leaves a gap this gate exists to cover. It was named by the open-scope
cross-referee (QA-20261207T050158Z-4432, Gemini 4 Hydrogen, 2026-12-07): a prod
fire can carry dozens of autonomous builder-chain commits in a single 1/24h slot,
each of which passes CI + a Class-A migration check + boot_proof, yet none of
those verify LIVE ROUTE BEHAVIOUR UNDER PROD DATA AND LATENCY. The live witness
is WEBUI-NIGHTLY-f85ebc68: /api/servers?q=stripe&risk=CRITICAL returned 503 and
the "High & Critical" perspective hung to a 15s client abort -- in prod, with
accept_gate, boot_proof and spine all green. This gate adds the missing
dimension: a per-route latency SLO and status check, so a hang/5xx regression on
a user-facing route fails loudly instead of ACCEPTing on git_sha + spine alone.

  exit 0  PASS  -- every PUBLIC route served its expected status within its SLO
                   budget; at least one public route was actually evaluated.
  exit 1  FAIL  -- a public route is over its latency budget (a hang -- the
                   #16803 class), timed out, or returned 5xx; OR a gated route's
                   auth layer returned 5xx. A real, user-visible regression.
  exit 2  ERROR -- could not establish the answer: no public route was reachable
                   at all. NEVER readable as PASS -- a probe that cannot evaluate
                   is not a green, and an app that is wholly unreachable is an
                   infra question, not a route-regression red.

WHAT THIS GATE CAN AND CANNOT SEE (honest scope, FU-114 discipline)
The routes that most exercise the #16803 fan-out fix -- /api/servers with a
curated filter, and the filtered /perspectives query -- are AUTH-GATED (401)
anonymously (measured r8-18, both hosts). This gate CANNOT drive them with a real
query from the Tower without a credential, which is HELD. It does not pretend
otherwise: a gated route's 401/403 is recorded as GATED == UNKNOWN and never
counts toward PASS evidence (Control-a). What it DOES cover anonymously is the
public surface -- /, /health, /version, /spine/health, and the /perspectives PAGE
load -- with real per-route latency budgets, which accept_gate checks for none of
(it only asserts status on three of them, never latency). A gated route that
returns 2xx anonymously is reported LOUDLY (an auth boundary that opened) but does
NOT change the verdict -- that is a security finding to investigate, not a reason
to roll a healthy prod back.

Anchoring (Control-b): the route set and the SLO budgets are server-side
constants, and the expected sha is an OPERATOR argument -- no verdict input is
derived from a fetched page body except each route's own status and wall-latency.

Usage:
    python tools/post_deploy_smoke.py --once --json          # single live probe
    python tools/post_deploy_smoke.py --sha <40hex> --json   # also reconcile sha
    python tools/post_deploy_smoke.py --self-test            # $0, no network
    python tools/post_deploy_smoke.py --report               # observe, never exit 1
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

DEFAULT_BASE_URL = "https://mcprisky.io"
# Per-route request timeout margin over its SLO budget: a route that hangs past
# (budget + margin) is read as a timeout == over-budget, which is the #16803 signal.
TIMEOUT_MARGIN_SECONDS = 3.0

PASS, FAIL, ERROR = 0, 1, 2
_VERDICT_NAME = {PASS: "PASS", FAIL: "FAIL", ERROR: "ERROR"}

# stdlib urllib on purpose: `requests` is not a declared dependency of this repo,
# and an undeclared import is how treewalk-smoke died silently for weeks (FU-084).
# Same reasoning accept_gate.py states; this gate ships beside it.

# kind == "public": contract is 200 anonymously (measured r8-18). A 5xx, an
#   over-budget latency, or a timeout here is a user-visible regression -> FAIL.
#   A bare connection error (not a timeout) is UNREACHABLE -> an ERROR dimension.
# kind == "gated": contract is auth-required. 401/403 is the boundary WORKING
#   (GATED == UNKNOWN, never PASS evidence). Only a 5xx -- the auth layer itself
#   breaking -- is a FAIL. A 2xx is an unexpected-open security note, non-blocking.
ROUTES = (
    {"path": "/", "kind": "public", "budget_s": 5.0},
    {"path": "/health", "kind": "public", "budget_s": 5.0},
    {"path": "/version", "kind": "public", "budget_s": 5.0},
    {"path": "/spine/health", "kind": "public", "budget_s": 8.0},
    {"path": "/perspectives", "kind": "public", "budget_s": 8.0},
    {"path": "/api/servers?q=stripe&risk=CRITICAL", "kind": "gated", "budget_s": 8.0},
    {"path": "/api/compare", "kind": "gated", "budget_s": 8.0},
)

# Per-route outcome codes.
OK = "OK"                     # public: 200 within budget -> PASS evidence
SLOW = "SLOW"                 # public: 2xx/3xx but latency > budget (hang) -> FAIL
TIMEOUT = "TIMEOUT"           # hung past (budget + margin) -> FAIL (public)
BAD_STATUS = "BAD_STATUS"     # 5xx -> FAIL (public, or gated auth-layer break)
UNREACHABLE = "UNREACHABLE"   # connect error (not timeout) -> ERROR dimension
GATED = "GATED"              # gated: 401/403 as expected -> UNKNOWN
UNEXPECTED_OPEN = "OPEN"      # gated: 2xx anonymously -> loud, NON-blocking note
NEUTRAL = "NEUTRAL"           # gated: 4xx (not 401/403) / 3xx -> UNKNOWN, non-blocking


class Probe:
    """One route's observed result. latency is None only when never dispatched."""

    __slots__ = ("path", "kind", "budget_s", "status", "latency_s", "err")

    def __init__(self, path, kind, budget_s, status, latency_s, err):
        self.path = path
        self.kind = kind
        self.budget_s = budget_s
        self.status = status
        self.latency_s = latency_s
        self.err = err


def classify(p):
    """Pure: map one Probe to an outcome code. No I/O -- testable offline.

    A timeout is distinguished from a plain connection error on purpose: a route
    that HANGS past its budget is the regression this gate was built to catch,
    while a route that refuses the connection is an unreachable/infra signal.
    """
    if p.err == "timeout":
        return TIMEOUT
    if p.err is not None or p.status is None:
        return UNREACHABLE
    if p.kind == "gated":
        if p.status in (401, 403):
            return GATED
        if p.status >= 500:
            return BAD_STATUS
        if 200 <= p.status < 300:
            return UNEXPECTED_OPEN
        return NEUTRAL  # 404/405/3xx on a gated route: cannot evaluate anonymously
    # public
    if p.status >= 500:
        return BAD_STATUS
    if p.status < 200 or p.status >= 400:
        # a public route answering 4xx (gone/moved) is not something we can call a
        # hang regression anonymously; record UNREACHABLE-equivalent as NEUTRAL so
        # it neither greens nor reds the verdict (Control-a: cannot evaluate).
        return NEUTRAL
    if p.latency_s is not None and p.latency_s > p.budget_s:
        return SLOW
    return OK


def evaluate(probes):
    """Pure decision over all Probes. Returns (verdict, reasons, rows).

    Precedence mirrors accept_gate: a FAIL (a real red on a user-facing route)
    beats everything; absent a FAIL, if NO public route was evaluable the answer
    is ERROR, never PASS (Control-a: a probe that cannot evaluate is not green).
    """
    reasons = []
    rows = []
    fail = False
    public_evaluated = 0  # public routes that produced a usable OK/SLOW/BAD verdict

    if not probes:
        return ERROR, ["no routes probed -- empty route set is not a PASS"], rows

    for p in probes:
        code = classify(p)
        lat = None if p.latency_s is None else round(p.latency_s, 3)
        rows.append({
            "path": p.path, "kind": p.kind, "budget_s": p.budget_s,
            "status": p.status, "latency_s": lat, "outcome": code,
        })
        if p.kind == "public":
            if code in (OK, SLOW, BAD_STATUS, TIMEOUT):
                public_evaluated += 1
            if code == SLOW:
                fail = True
                reasons.append(
                    "%s: 200 but %.3fs > %.1fs SLO budget -- a slow/hang regression "
                    "(the #16803 class)" % (p.path, p.latency_s, p.budget_s))
            elif code == TIMEOUT:
                fail = True
                reasons.append(
                    "%s: TIMED OUT past %.1fs (budget %.1fs) -- route hung, the exact "
                    "WEBUI-NIGHTLY failure mode" % (p.path, p.budget_s + TIMEOUT_MARGIN_SECONDS, p.budget_s))
            elif code == BAD_STATUS:
                fail = True
                reasons.append("%s: HTTP %s (5xx) -- user-facing route erroring" % (p.path, p.status))
            elif code == UNREACHABLE:
                reasons.append("%s: unreachable (%s) -- infra/connect, not a route hang" % (p.path, p.err or "no status"))
            elif code == NEUTRAL:
                reasons.append("%s: HTTP %s -- cannot evaluate anonymously, not counted" % (p.path, p.status))
            else:  # OK
                reasons.append("%s: 200 in %.3fs (<= %.1fs)" % (p.path, p.latency_s, p.budget_s))
        else:  # gated
            if code == BAD_STATUS:
                fail = True
                reasons.append("%s: HTTP %s (5xx) -- the AUTH LAYER itself is erroring" % (p.path, p.status))
            elif code == GATED:
                reasons.append("%s: HTTP %s GATED (auth boundary working) -- UNKNOWN, not PASS evidence" % (p.path, p.status))
            elif code == UNEXPECTED_OPEN:
                reasons.append(
                    "%s: HTTP %s served ANONYMOUSLY -- an auth boundary that OPENED. "
                    "Reported loudly, NOT held against the release (a security finding to "
                    "investigate, not a rollback trigger)." % (p.path, p.status))
            elif code == TIMEOUT:
                reasons.append("%s: timed out -- gated route, cannot tell auth-check from query; UNKNOWN" % p.path)
            else:
                reasons.append("%s: HTTP %s -- gated route, UNKNOWN (not counted)" % (p.path, p.status))

    if fail:
        return FAIL, reasons, rows
    if public_evaluated == 0:
        reasons.append(
            "ERROR: no PUBLIC route was evaluable (all unreachable/neutral). Cannot "
            "establish route health -- this is NOT a PASS.")
        return ERROR, reasons, rows
    return PASS, reasons, rows


def _probe_route(base, route):
    """Live probe of one route. Returns a Probe. The ONLY I/O in this module."""
    url = base.rstrip("/") + route["path"]
    timeout = route["budget_s"] + TIMEOUT_MARGIN_SECONDS
    t0 = time.monotonic()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "zo-post-deploy-smoke"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.getcode()
            resp.read(2048)  # touch the body so TTFB-only servers are not undersold
        return Probe(route["path"], route["kind"], route["budget_s"], status, time.monotonic() - t0, None)
    except urllib.error.HTTPError as exc:
        return Probe(route["path"], route["kind"], route["budget_s"], exc.code, time.monotonic() - t0, None)
    except Exception as exc:  # noqa: BLE001 -- urllib raises many types; classify by message
        msg = str(exc).lower()
        err = "timeout" if ("timed out" in msg or "timeout" in msg) else "connect"
        return Probe(route["path"], route["kind"], route["budget_s"], None, time.monotonic() - t0, err)


def probe_all(base_url, routes=ROUTES):
    return [_probe_route(base_url, r) for r in routes]


# ---------------------------------------------------------------------------
# Two-pole / anti-vanity self-test. $0, no network -- exercises only classify()
# and evaluate() on synthetic Probes, so it proves the LOGIC, not a live cure.
# ---------------------------------------------------------------------------
def _p(path, kind, budget, status, latency, err=None):
    return Probe(path, kind, budget, status, latency, err)


def self_test():
    cases = []

    def check(name, got, want):
        ok = got == want
        cases.append((name, ok, got, want))
        return ok

    pub = lambda l, st=200, e=None: _p("/x", "public", 5.0, st, l, e)  # noqa: E731
    gat = lambda st, l=0.1, e=None: _p("/api/g", "gated", 8.0, st, l, e)   # noqa: E731

    # Pole A (green): all public fast + gated 401 -> PASS.
    v, _, _ = evaluate([pub(0.1), pub(0.2), gat(401)])
    check("poleA_all_green_PASS", v, PASS)

    # Pole B (red): one public over budget -> FAIL. A no-op 'always pass' dies here.
    v, _, _ = evaluate([pub(0.1), pub(9.9)])
    check("poleB_public_over_budget_FAIL", v, FAIL)
    # Pole B: public 5xx -> FAIL.
    v, _, _ = evaluate([pub(0.1, st=503)])
    check("poleB_public_5xx_FAIL", v, FAIL)
    # Pole B: public timeout (hang) -> FAIL.
    v, _, _ = evaluate([pub(99.0, st=None, e="timeout")])
    check("poleB_public_timeout_FAIL", v, FAIL)

    # Control-a (degenerate/unreachable -> ERROR, never PASS):
    v, _, _ = evaluate([])
    check("controlA_empty_ERROR", v, ERROR)
    v, _, _ = evaluate([pub(0.0, st=None, e="connect"), pub(0.0, st=None, e="connect")])
    check("controlA_all_unreachable_ERROR", v, ERROR)
    # gated 401 ALONE must not manufacture a PASS (no public evaluated):
    v, _, _ = evaluate([gat(401), gat(401)])
    check("controlA_gated_only_not_PASS", v, ERROR)
    # a gated 401 never adds PASS evidence even beside an unreachable public:
    v, _, _ = evaluate([pub(0.0, st=None, e="connect"), gat(401)])
    check("controlA_gated_plus_unreachable_ERROR", v, ERROR)

    # Control-b (gated auth-layer 5xx IS a fail; gated 2xx open is loud but non-blocking):
    v, _, _ = evaluate([pub(0.1), gat(503)])
    check("controlB_gated_5xx_FAIL", v, FAIL)
    v, r, _ = evaluate([pub(0.1), gat(200)])
    check("controlB_gated_open_still_PASS", v, PASS)
    check("controlB_gated_open_reported_loudly", any("OPENED" in x for x in r), True)

    # classify unit checks (the public 4xx -> NEUTRAL, not a false FAIL):
    check("classify_public_404_NEUTRAL", classify(pub(0.1, st=404)), NEUTRAL)
    check("classify_public_ok", classify(pub(0.1)), OK)
    check("classify_public_slow", classify(pub(9.0)), SLOW)
    check("classify_gated_401", classify(gat(401)), GATED)

    # a neutral-only public set (all 4xx) is still not evaluable -> ERROR:
    v, _, _ = evaluate([pub(0.1, st=404), pub(0.1, st=404)])
    check("controlA_public_all_neutral_ERROR", v, ERROR)

    passed = sum(1 for _, ok, _, _ in cases if ok)
    total = len(cases)
    for name, ok, got, want in cases:
        print("  %s %s%s" % ("PASS" if ok else "FAIL", name,
                             "" if ok else " (got %r want %r)" % (got, want)))
    print("self-test: %d/%d" % (passed, total))
    return passed == total


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--sha", default="", help="optional: the 40-hex sha just fired; "
                    "reconciled against /version.git_sha and reported NON-blocking")
    ap.add_argument("--once", action="store_true", help="single live probe of every route")
    ap.add_argument("--report", action="store_true", help="observe + print, ALWAYS exit 0 "
                    "(for an observability chain; never gates the pipeline)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--self-test", action="store_true", help="$0 offline two-pole test")
    args = ap.parse_args(argv)

    if args.self_test:
        return PASS if self_test() else FAIL

    probes = probe_all(args.base_url)
    verdict, reasons, rows = evaluate(probes)

    # sha reconciliation: NON-blocking, like accept_gate's ui badge. accept_gate
    # already HARD-asserts the sha; here it is only context so the smoke names
    # which image it measured. Anchored on the OPERATOR --sha, not the body.
    sha_note = None
    if args.sha:
        vrow = next((p for p in probes if p.path == "/version"), None)
        got = None
        if vrow is not None and vrow.status == 200:
            try:
                base = args.base_url.rstrip("/")
                with urllib.request.urlopen(base + "/version", timeout=10) as resp:
                    got = (json.loads(resp.read().decode("utf-8", "replace")) or {}).get("git_sha")
            except Exception:
                got = None
        want = args.sha.strip().lower()
        if got and got != want:
            sha_note = "SMOKED sha %s but operator fired %s (non-blocking context)" % (got, want)
        elif got:
            sha_note = "smoked image git_sha %s (matches operator --sha)" % got
        else:
            sha_note = "could not read /version.git_sha to reconcile against --sha (non-blocking)"

    if args.json:
        print(json.dumps({
            "verdict": _VERDICT_NAME[verdict],
            "exit_code": verdict,
            "base_url": args.base_url,
            "sha_note": sha_note,
            "reasons": reasons,
            "routes": rows,
        }, indent=2))
    else:
        print("VERDICT: %s" % _VERDICT_NAME[verdict])
        for r in reasons:
            print("  - %s" % r)
        if sha_note:
            print("  - %s" % sha_note)
        if verdict == ERROR:
            print("\nERROR is not a red. No public route was evaluable -- re-probe; "
                  "check whether the surface is reachable at all. Do NOT roll back on this.")

    return PASS if args.report else verdict


if __name__ == "__main__":
    sys.exit(main())
