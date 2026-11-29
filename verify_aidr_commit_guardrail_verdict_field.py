"""D1-149 two-pole test for evaluate_commit_guardrails (aidr_commit_gateway_wiring).

Loads the REAL function from the module path in argv[1] (default: sibling file), with
heavy service deps (fastapi/pydantic/uvicorn/requests) stubbed so only the pure guardrail
logic is exercised. Parity-exact: it runs the actual shipped function, not a reimplementation.

Pole B (origin/main, unfixed): the documented invariant fails OPEN -- a HIGH_RISK_ISOLATED
  verdict is APPROVED without override. Run against the origin blob -> this script exits 1.
Pole A (fixed): the invariant is enforced + Control-(a) degenerate-verdict fail-closed.
  Run against the fixed file -> all checks pass, exit 0.
"""
import sys, types, importlib.util, pathlib

# --- stub heavy deps so `import module` doesn't need the real packages / a running service ---
def _stub(name, **attrs):
    m = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(m, k, v)
    sys.modules[name] = m
    return m

class _FastAPI:
    def __init__(self, *a, **k): pass
    def post(self, *a, **k):
        return lambda fn: fn
    def get(self, *a, **k):
        return lambda fn: fn
class _BaseModel:  # pydantic shim
    pass
_stub("fastapi", FastAPI=_FastAPI, HTTPException=Exception, Header=lambda *a, **k: None)
_stub("pydantic", BaseModel=_BaseModel)
_stub("uvicorn", run=lambda *a, **k: None)
_stub("requests", post=lambda *a, **k: None, get=lambda *a, **k: None)

MOD_PATH = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else
                        pathlib.Path(__file__).with_name("aidr_commit_gateway_wiring.py"))

spec = importlib.util.spec_from_file_location("acgw_under_test", MOD_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
ev = mod.evaluate_commit_guardrails

# (verdict, risk_tier, injection_score, override_flag, expect_approved, label)
CASES = [
    # --- the documented invariant: block these verdicts without override (was fail-open) ---
    ("HIGH_RISK_ISOLATED", "CRITICAL", 0.9, False, False, "HIGH_RISK_ISOLATED verdict blocked w/o override"),
    ("CAUTION_LIMITED",    "LOW",      0.9, False, False, "CAUTION_LIMITED verdict blocked w/o override"),
    # --- override is the explicit escape hatch (stays approved) ---
    ("HIGH_RISK_ISOLATED", "CRITICAL", 0.9, True,  True,  "HIGH_RISK_ISOLATED + override -> approved"),
    # --- Control-(a): degenerate / unknown verdict fails closed ---
    ("unknown",            "UNKNOWN",  0.9, False, False, "lowercase 'unknown' verdict blocked (Control-a)"),
    ("UNKNOWN",            "LOW",      0.9, False, False, "UNKNOWN verdict blocked (Control-a)"),
    ("",                   "LOW",      0.9, False, False, "empty verdict blocked (Control-a)"),
    ("INSUFFICIENT",       "LOW",      0.9, False, False, "INSUFFICIENT verdict blocked (Control-a)"),
    # --- legitimate clean verdict still auto-commits ---
    ("TRUSTED_RESEARCH",   "LOW",      0.9, False, True,  "TRUSTED_RESEARCH verdict approved"),
    # --- pre-existing guardrails preserved ---
    ("MALICIOUS",          "LOW",      0.9, False, False, "MALICIOUS verdict still blocked"),
    ("TRUSTED_RESEARCH",   "LOW",      0.1, False, False, "low injection_score still blocked"),
]

failures = []
for verdict, tier, inj, override, expect_approved, label in CASES:
    approved, reason = ev(verdict, tier, inj, override)
    ok = (approved == expect_approved)
    print(f"  [{'OK ' if ok else 'XX '}] {label}: approved={approved} (expected {expect_approved}) -- {reason}")
    if not ok:
        failures.append(label)

print(f"\nmodule: {MOD_PATH}")
if failures:
    print(f"RESULT: RED -- {len(failures)} failing: {failures}")
    sys.exit(1)
print(f"RESULT: GREEN -- {len(CASES)}/{len(CASES)} passed")
sys.exit(0)
