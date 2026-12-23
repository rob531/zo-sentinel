"""--page-on stranded: silent only for proven transient drift with a live hourly cure (Q0181)."""
import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "rescore"))
_spec = importlib.util.spec_from_file_location(
    "registry_tier_drift_guard", ROOT / "tools" / "rescore" / "registry_tier_drift_guard.py")
G = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(G)

NOW = dt.datetime(2026, 12, 23, 11, 50)
OK_RUN = {"at": "2026-12-23T11:17:11Z", "rc": 0}


def _summary(transient=1877, stranded=0, mismatch=0, pvl=0):
    return {"full": {"age_split": {"transient": transient, "stranded": stranded}},
            "live_sample": {"mismatch": mismatch, "planner_vs_live_mismatch": pvl}}


def test_default_any_always_pages():
    assert G.page_decision(_summary(), "any", OK_RUN, NOW)[0] is True


def test_transient_with_live_cure_is_silent():
    page, why = G.page_decision(_summary(), "stranded", OK_RUN, NOW)
    assert page is False and "transient-only" in why


@pytest.mark.parametrize("summary,run", [
    (_summary(stranded=1), OK_RUN),
    (_summary(mismatch=1), OK_RUN),
    (_summary(pvl=1), OK_RUN),
    ({"full": {}, "live_sample": {}}, OK_RUN),
    (_summary(), None),
    (_summary(), {"at": OK_RUN["at"], "rc": 1}),
    (_summary(), {"at": "2026-12-23T08:24:26Z", "rc": 0}),
    (_summary(), {"at": "not-a-time", "rc": 0}),
])
def test_every_fail_safe_branch_pages(summary, run):
    assert G.page_decision(summary, "stranded", run, NOW)[0] is True


def test_read_last_sync_run(tmp_path):
    p = tmp_path / "runs.jsonl"
    assert G.read_last_sync_run(p) is None
    p.write_text(json.dumps({"at": "a", "rc": 1}) + "\n" + json.dumps(OK_RUN) + "\n\n", encoding="utf-8")
    assert G.read_last_sync_run(p) == OK_RUN
    p.write_text("{broken", encoding="utf-8")
    assert G.read_last_sync_run(p) is None


def test_self_test_passes():
    assert G._self_test() == 0
