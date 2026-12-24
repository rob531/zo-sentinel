#!/usr/bin/env python3
"""app_surface_scoring_contract_test_suite.py -- contract test suite for the
3-tier app surface scoring contract.

Verifies the SHAPE contract of an ``mcp_llm_axis_scores`` row (the per-axis
SFT scores that feed the 3-tier risk surface) WITHOUT any network call and
WITHOUT touching a database.

Interface:
    ALLOWED_AXES : tuple[str, ...]                 -- the 7 axis names
    test_axis_score_row_shape(row: dict) -> list[str]
                 -- human-readable contract violations for ONE row ([] == ok)
    run_all() -> dict
                 -- {'passed': int, 'failed': int, 'cases': [str]}

`failed` counts rows that VIOLATE the contract (so a deliberately malformed
fixture is expected to land in `failed`); `passed` counts rows that satisfy it.

Stdlib only at import time. The real data layer (``app.db`` / ``app.models``)
is imported lazily inside a check so the suite stays runnable on a bare tree.
"""
from __future__ import annotations

import math
import unittest

# The 7 axes a scored server carries (matches app.models.McpLlmAxisScore).
ALLOWED_AXES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)

# Nullable probability columns on mcp_llm_axis_scores that must be in [0, 1].
PROB_FIELDS = ("p_top", "p_critical", "p_danger")

# Columns the contract reads (kept in one place so the fixtures stay honest).
REQUIRED_FIELDS = ("axis_name",) + PROB_FIELDS + ("escalated", "escalated_to",
                                                   "decision_rule_version")


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def test_axis_score_row_shape(row: dict) -> list[str]:
    """Return a list of contract violations for one mcp_llm_axis_scores row.

    An empty list means the row satisfies the contract.
    """
    violations: list[str] = []
    if not isinstance(row, dict):
        return ["row is not a dict"]

    axis_name = row.get("axis_name")
    if not isinstance(axis_name, str) or not axis_name.strip():
        violations.append("axis_name is missing or not a string")
    elif axis_name not in ALLOWED_AXES:
        violations.append(
            f"axis_name {axis_name!r} is outside the 7 allowed axes")

    for field in PROB_FIELDS:
        value = row.get(field)
        if value is None:
            continue  # nullable column
        if not _is_number(value):
            violations.append(f"{field} is not numeric: {value!r}")
            continue
        if math.isnan(float(value)) or math.isinf(float(value)):
            violations.append(f"{field} is not finite: {value!r}")
            continue
        if not 0.0 <= float(value) <= 1.0:
            violations.append(f"{field}={value!r} is outside [0, 1]")

    escalated = row.get("escalated")
    if escalated is not None and not isinstance(escalated, bool):
        violations.append(f"escalated is not a boolean: {escalated!r}")
    elif escalated is True:
        target = row.get("escalated_to")
        if target is None or (isinstance(target, str) and not target.strip()):
            violations.append("escalated=True requires a non-empty escalated_to")

    rule_version = row.get("decision_rule_version")
    if rule_version is not None and not isinstance(rule_version, str):
        violations.append(
            f"decision_rule_version is not a string: {rule_version!r}")

    return violations


# --------------------------------------------------------------------------
# Fixtures: known-good rows and deliberately malformed rows.
# --------------------------------------------------------------------------
GOOD_FIXTURES: tuple[tuple[str, dict], ...] = (
    ("good_overall_risk", {
        "axis_name": "overall_risk",
        "p_top": 0.91,
        "p_critical": 0.12,
        "p_danger": 0.44,
        "escalated": False,
        "escalated_to": None,
        "decision_rule_version": "v3.0_40974559",
    }),
    ("good_escalated_auth_strength", {
        "axis_name": "auth_strength",
        "p_top": 0.55,
        "p_critical": 0.0,
        "p_danger": 0.31,
        "escalated": True,
        "escalated_to": "network_egress",
        "decision_rule_version": "v3.0_40974559",
    }),
    ("good_minimal_network_egress", {
        "axis_name": "network_egress",
        "p_top": 0.0,
        "p_critical": 0.0,
        "p_danger": 0.0,
        "escalated": False,
        "escalated_to": None,
        "decision_rule_version": "v3.0_40974559",
    }),
    ("good_null_probabilities", {
        "axis_name": "maintainer_trust",
        "p_top": None,
        "p_critical": None,
        "p_danger": None,
        "escalated": None,
        "escalated_to": None,
        "decision_rule_version": None,
    }),
)

BAD_FIXTURES: tuple[tuple[str, dict], ...] = (
    ("bad_axis_name", {
        "axis_name": "quantum_entanglement",
        "p_top": 0.4,
        "p_critical": 0.1,
        "p_danger": 0.2,
        "escalated": False,
        "escalated_to": None,
        "decision_rule_version": "v3.0_40974559",
    }),
    ("bad_p_top_out_of_range", {
        "axis_name": "overall_risk",
        "p_top": 1.5,
        "p_critical": 0.2,
        "p_danger": 0.3,
        "escalated": False,
        "escalated_to": None,
        "decision_rule_version": "v3.0_40974559",
    }),
    ("bad_escalation_without_target", {
        "axis_name": "exploit_surface",
        "p_top": 0.7,
        "p_critical": 0.6,
        "p_danger": 0.5,
        "escalated": True,
        "escalated_to": "",
        "decision_rule_version": "v3.0_40974559",
    }),
    ("bad_p_critical_out_of_range", {
        "axis_name": "data_sensitivity",
        "p_top": 0.3,
        "p_critical": -0.2,
        "p_danger": 0.1,
        "escalated": False,
        "escalated_to": None,
        "decision_rule_version": "v3.0_40974559",
    }),
)


class TestAxisScoreRowShape(unittest.TestCase):
    """unittest-style mirror of the fixture expectations."""

    def test_known_good_rows_have_no_violations(self):
        for name, row in GOOD_FIXTURES:
            with self.subTest(fixture=name):
                self.assertEqual(test_axis_score_row_shape(row), [])

    def test_malformed_rows_are_detected(self):
        for name, row in BAD_FIXTURES:
            with self.subTest(fixture=name):
                self.assertTrue(test_axis_score_row_shape(row),
                                f"{name} was expected to violate the contract")

    def test_violations_are_human_readable(self):
        violations = test_axis_score_row_shape(BAD_FIXTURES[1][1])
        self.assertTrue(violations)
        for violation in violations:
            self.assertIsInstance(violation, str)
            self.assertTrue(violation.strip())

    def test_empty_row_is_reported(self):
        self.assertTrue(test_axis_score_row_shape({}))


def _check_real_data_layer() -> str:
    """Confirm the contract maps onto the REAL app tables.

    Imported lazily so the module stays importable on a bare tree.
    """
    try:
        from app.db import get_session
        from app.models import McpLlmAxisScore
    except Exception as exc:  # noqa: BLE001 - unavailable layer is a legal state
        return f"skipped: real data layer not importable ({type(exc).__name__})"
    if not callable(get_session):
        return "fail: app.db.get_session is not callable"
    columns = set(McpLlmAxisScore.__table__.columns.keys())
    missing = [c for c in REQUIRED_FIELDS if c not in columns]
    if missing:
        return f"fail: mcp_llm_axis_scores is missing column(s) {missing}"
    if McpLlmAxisScore.__tablename__ != "mcp_llm_axis_scores":
        return "fail: unexpected table name for McpLlmAxisScore"
    return "ok: real data layer exposes the contract columns"


def run_all() -> dict:
    """Run every fixture through the contract.

    Returns {'passed': int, 'failed': int, 'cases': [str]}.
    `passed` counts rows that satisfy the contract, `failed` counts rows that
    violate it.
    """
    passed = 0
    failed = 0
    cases: list[str] = []

    for name, row in GOOD_FIXTURES:
        violations = test_axis_score_row_shape(row)
        if violations:
            failed += 1
            cases.append(f"violation: {name} -- " + "; ".join(violations))
        else:
            passed += 1
            cases.append(f"ok: {name} -- 0 violations")

    for name, row in BAD_FIXTURES:
        violations = test_axis_score_row_shape(row)
        if violations:
            failed += 1
            cases.append(f"violation: {name} -- " + "; ".join(violations))
        else:
            passed += 1
            cases.append(f"ok: {name} -- malformed row NOT detected")

    layer = _check_real_data_layer()
    cases.append(f"data layer: {layer}")
    if layer.startswith("ok:"):
        passed += 1
    elif layer.startswith("fail:"):
        failed += 1

    return {"passed": passed, "failed": failed, "cases": cases}


def _selftest() -> int:
    summary = run_all()
    for case in summary["cases"]:
        print(case)
    print(f"passed={summary['passed']} failed={summary['failed']}")

    suite = unittest.TestLoader().loadTestsFromTestCase(TestAxisScoreRowShape)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful():
        print("FAIL: unittest suite failed")
        return 1

    assert summary["failed"] >= 2, f"expected >=2 contract violations, got {summary['failed']}"
    assert summary["passed"] >= 3, f"expected >=3 clean rows, got {summary['passed']}"
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(_selftest())
