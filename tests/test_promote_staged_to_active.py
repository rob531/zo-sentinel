#!/usr/bin/env python3
"""Tests for the staged->active promotion gate (tools/promote_staged_to_active.py).

Focus on the HOLD paths -- the correctness branches that make the gate more than
a folder move: a missing contract, a route collision, and (the FU-031-defeating
one) a contract that RUNS AND FAILS must all keep the service in staged/. A good
service promotes. Creates throwaway services under services/staged/zztest_*/ and
removes them; runs in OBSERVE semantics (evaluate() never moves anything).

G11 additions: auth floor, soak, veto gates + auto-demote two-pole tests.
"""
from __future__ import annotations

import datetime
import json
import os
import shutil
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tools import promote_staged_to_active as P  # noqa: E402

STAGED = os.path.join(REPO_ROOT, "services", "staged")
ACTIVE = os.path.join(REPO_ROOT, "services", "active")

_GOOD_TOML = ('[service]\nname = "%s"\n'
              'import_path = "services.active.%s.router"\n'
              'prefix = "%s"\ntag = "t"\norigin = "service"\nauth = "public"\n'
              'needs_data_layer = false\n')

_BAD_AUTH_TOML = ('[service]\nname = "%s"\n'
                  'import_path = "services.active.%s.router"\n'
                  'prefix = "%s"\ntag = "t"\norigin = "service"\n'
                  'needs_data_layer = false\n')  # auth field absent

_ROUTER = ('from fastapi import APIRouter\n'
           'router = APIRouter(prefix="%s", tags=["t"])\n'
           '@router.get("/ping")\ndef ping():\n    return {"ok": True}\n')

_CONTRACT_PASS = ('import sys\n'
                  'if __name__ == "__main__":\n'
                  '    print("PASS"); sys.exit(0)\n')
_CONTRACT_FAIL = ('import sys\n'
                  'if __name__ == "__main__":\n'
                  '    print("FAIL: boom"); sys.exit(1)\n')

_OLD_ENTERED = "2026-01-01T00:00:00Z"   # well past SOAK_DAYS
_NEW_ENTERED = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")  # just now


def _mk(name, *, toml=True, router=True, prefix="/api/zztest", contract=_CONTRACT_PASS,
        auth_field="public", soak_json=None, veto_json=None):
    """Create a throwaway staged service.

    auth_field: value for the toml `auth =` key (None = omit auth entirely)
    soak_json:  dict to write as _soak.json, or None to omit
    veto_json:  dict to write as _veto.json, or None to omit
    """
    d = os.path.join(STAGED, name)
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "__init__.py"), "w").write("\n")
    if toml:
        if auth_field is None:
            open(os.path.join(d, "service.toml"), "w").write(
                _BAD_AUTH_TOML % (name, name, prefix))
        else:
            toml_text = ('[service]\nname = "%s"\n'
                         'import_path = "services.active.%s.router"\n'
                         'prefix = "%s"\ntag = "t"\norigin = "service"\n'
                         'auth = "%s"\n'
                         'needs_data_layer = false\n') % (name, name, prefix, auth_field)
            open(os.path.join(d, "service.toml"), "w").write(toml_text)
    if router:
        open(os.path.join(d, "router.py"), "w").write(_ROUTER % prefix)
    if contract is not None:
        open(os.path.join(d, "contract.py"), "w").write(contract)
    if soak_json is not None:
        open(os.path.join(d, "_soak.json"), "w").write(json.dumps(soak_json))
    if veto_json is not None:
        open(os.path.join(d, "_veto.json"), "w").write(json.dumps(veto_json))
    return d


class PromotionGateTests(unittest.TestCase):
    created: list[str] = []

    def tearDown(self):
        for name in self.created:
            shutil.rmtree(os.path.join(STAGED, name), ignore_errors=True)
            shutil.rmtree(os.path.join(ACTIVE, name), ignore_errors=True)
        self.created = []

    def _eval(self, name, eval_kw=None, **mk_kw):
        self.created.append(name)
        _mk(name, **mk_kw)
        return P.evaluate(name, P._active_taken_routes(), **(eval_kw or {}))

    def test_missing_toml_holds(self):
        v = self._eval("zztest_notoml", toml=False)
        self.assertEqual(v["verdict"], "HOLD")
        self.assertTrue(any("service.toml" in r for r in v["reasons"]))

    def test_no_router_holds(self):
        v = self._eval("zztest_norouter", router=False)
        self.assertEqual(v["verdict"], "HOLD")
        self.assertTrue(any("no router" in r for r in v["reasons"]))

    def test_route_collision_holds(self):
        # /api + /verdict/{server_id} collides with the live verdict_breakdown_api
        d = os.path.join(STAGED, "zztest_collision")
        self.created.append("zztest_collision")
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "__init__.py"), "w").write("\n")
        open(os.path.join(d, "service.toml"), "w").write(
            _GOOD_TOML % ("zztest_collision", "zztest_collision", "/api"))
        open(os.path.join(d, "router.py"), "w").write(
            'from fastapi import APIRouter\nrouter = APIRouter(prefix="/api", tags=["t"])\n'
            '@router.get("/verdict/{server_id}")\ndef v(server_id: str):\n    return {}\n')
        open(os.path.join(d, "contract.py"), "w").write(_CONTRACT_PASS)
        v = P.evaluate("zztest_collision", P._active_taken_routes())
        self.assertEqual(v["verdict"], "HOLD")
        self.assertTrue(any("collision" in r for r in v["reasons"]), v["reasons"])

    def test_failing_contract_holds(self):
        # the FU-031-defeating case: static gates pass, but the contract RUNS AND FAILS
        v = self._eval("zztest_broken", contract=_CONTRACT_FAIL)
        self.assertEqual(v["verdict"], "HOLD")
        self.assertTrue(any("contract FAILED" in r for r in v["reasons"]), v["reasons"])
        self.assertFalse(v["contract_ok"])

    def test_good_service_promotes(self):
        v = self._eval("zztest_good")
        self.assertEqual(v["verdict"], "PROMOTE", v["reasons"])
        self.assertTrue(v["contract_ok"])

    # ---- G11: auth floor gate (two poles) ------------------------------------

    def test_auth_floor_holds_on_missing_auth(self):
        # RED pole: missing auth field -> HOLD
        v = self._eval("zztest_noauth", auth_field=None)
        self.assertEqual(v["verdict"], "HOLD")
        self.assertTrue(any("auth floor" in r for r in v["reasons"]), v["reasons"])

    def test_auth_floor_holds_on_unknown_auth(self):
        # RED pole: auth = "token_required" (unknown posture) -> HOLD
        v = self._eval("zztest_badauth", auth_field="token_required")
        self.assertEqual(v["verdict"], "HOLD")
        self.assertTrue(any("auth floor" in r for r in v["reasons"]), v["reasons"])

    def test_auth_floor_passes_public(self):
        # GREEN pole: auth = "public" (explicitly public-read) -> passes auth gate
        v = self._eval("zztest_pubauth", auth_field="public")
        self.assertNotIn("auth floor", " ".join(v["reasons"]))

    def test_auth_floor_passes_required(self):
        # GREEN pole: auth = "required" (auth dependency) -> passes auth gate
        v = self._eval("zztest_reqauth", auth_field="required")
        self.assertNotIn("auth floor", " ".join(v["reasons"]))

    # ---- G11: soak gate (two poles) ------------------------------------------

    def test_soak_holds_when_too_young(self):
        # RED pole: _soak.json with fresh entered_staged -> HOLD
        v = self._eval("zztest_tooyoung",
                       soak_json={"entered_staged": _NEW_ENTERED, "5xx_count": 0},
                       eval_kw={"soak_days": 1})
        self.assertEqual(v["verdict"], "HOLD")
        self.assertTrue(any("soak" in r for r in v["reasons"]), v["reasons"])

    def test_soak_holds_on_5xx_errors(self):
        # RED pole: _soak.json with 5xx_count > 0 -> HOLD even if old enough
        v = self._eval("zztest_5xx",
                       soak_json={"entered_staged": _OLD_ENTERED, "5xx_count": 3},
                       eval_kw={"soak_days": 1})
        self.assertEqual(v["verdict"], "HOLD")
        self.assertTrue(any("5xx" in r for r in v["reasons"]), v["reasons"])

    def test_soak_passes_when_absent(self):
        # GREEN pole: no _soak.json -> soak gate does not fire
        v = self._eval("zztest_nosoak", eval_kw={"soak_days": 1})
        self.assertFalse(any("soak" in r for r in v["reasons"]), v["reasons"])

    def test_soak_passes_when_old_enough(self):
        # GREEN pole: _soak.json with old entered_staged + zero 5xx -> passes
        v = self._eval("zztest_soaked",
                       soak_json={"entered_staged": _OLD_ENTERED, "5xx_count": 0},
                       eval_kw={"soak_days": 1})
        self.assertFalse(any("soak" in r for r in v["reasons"]), v["reasons"])

    # ---- G11: veto gate (two poles) ------------------------------------------

    def test_veto_holds_when_present(self):
        # RED pole: _veto.json with a reason -> HOLD
        v = self._eval("zztest_vetoed",
                       veto_json={"reason": "security hold: open CVE"})
        self.assertEqual(v["verdict"], "HOLD")
        self.assertTrue(any("veto" in r for r in v["reasons"]), v["reasons"])

    def test_veto_passes_when_absent(self):
        # GREEN pole: no _veto.json -> veto gate does not fire
        v = self._eval("zztest_noveto")
        self.assertFalse(any("veto" in r for r in v["reasons"]), v["reasons"])

    # ---- G11: auto-demote on error-rate breach (two poles) -------------------

    def test_check_active_demotes_on_breach(self):
        # RED pole: active service with 5xx_rate > threshold is demoted to staged
        name = "zztest_demote_breach"
        self.created.append(name)
        adir = os.path.join(ACTIVE, name)
        os.makedirs(adir, exist_ok=True)
        open(os.path.join(adir, "service.toml"), "w").write(
            _GOOD_TOML % (name, name, "/api/zztest_demote"))
        open(os.path.join(adir, "_error_rate.json"), "w").write(
            json.dumps({"5xx_rate": 0.20, "window_hours": 1,
                        "checked_at": _NEW_ENTERED}))
        with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as fh:
            receipts_path = fh.name
        try:
            demoted = P._check_and_demote_active(
                error_rate_threshold=0.05, receipts_path=receipts_path)
            self.assertIn(name, demoted)
            self.assertTrue(os.path.isdir(os.path.join(STAGED, name)),
                            "service not moved back to staged")
            self.assertFalse(os.path.isdir(os.path.join(ACTIVE, name)),
                             "service still in active after demote")
            with open(receipts_path) as fh:
                receipts = [json.loads(line) for line in fh if line.strip()]
            self.assertTrue(any(r["service"] == name for r in receipts), receipts)
            self.assertEqual(receipts[0]["action"], "auto_demoted")
        finally:
            os.unlink(receipts_path)

    def test_check_active_skips_below_threshold(self):
        # GREEN pole: active service with 5xx_rate <= threshold is NOT demoted
        name = "zztest_demote_ok"
        self.created.append(name)
        adir = os.path.join(ACTIVE, name)
        os.makedirs(adir, exist_ok=True)
        open(os.path.join(adir, "service.toml"), "w").write(
            _GOOD_TOML % (name, name, "/api/zztest_demoteok"))
        open(os.path.join(adir, "_error_rate.json"), "w").write(
            json.dumps({"5xx_rate": 0.01, "window_hours": 1,
                        "checked_at": _NEW_ENTERED}))
        with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as fh:
            receipts_path = fh.name
        try:
            demoted = P._check_and_demote_active(
                error_rate_threshold=0.05, receipts_path=receipts_path)
            self.assertNotIn(name, demoted)
            self.assertTrue(os.path.isdir(os.path.join(ACTIVE, name)),
                            "service was wrongly demoted")
        finally:
            os.unlink(receipts_path)

    # ---- G11: candidate ordering (oldest-first, not alphabetical) -----------

    def test_scan_ordered_by_mtime(self):
        # Create two services; set an old mtime on the second so it sorts first
        a_name = "zztest_scan_alpha"
        z_name = "zztest_scan_zz"
        self.created.extend([a_name, z_name])
        da = _mk(a_name)
        dz = _mk(z_name)
        # Back-date z_name so it appears as the older entry
        old_ts = 1000000.0  # Unix epoch 1970-01-12 -- well before a_name
        os.utime(dz, (old_ts, old_ts))
        names = P.scan()
        # z_name should sort before a_name (older mtime)
        idx_z = next((i for i, n in enumerate(names) if n == z_name), None)
        idx_a = next((i for i, n in enumerate(names) if n == a_name), None)
        if idx_z is not None and idx_a is not None:
            self.assertLess(idx_z, idx_a,
                            "scan() should return oldest-mtime service first")


if __name__ == "__main__":
    unittest.main()
