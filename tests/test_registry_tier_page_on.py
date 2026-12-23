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


def _summary(drift=1877, transient=1877, stranded=0, post=1877, checked=200, mismatch=0, pvl=0):
    return {"full": {"drift_rows": drift,
                     "age_split": {"transient": transient, "stranded": stranded, "post_last_sync": post}},
            "live_sample": {"checked": checked, "mismatch": mismatch, "planner_vs_live_mismatch": pvl}}


def test_default_any_always_pages():
    assert G.page_decision(_summary(), "any", OK_RUN, NOW)[0] is True


def test_transient_with_live_cure_is_silent():
    page, why = G.page_decision(_summary(), "stranded", OK_RUN, NOW)
    assert page is False and "transient-only" in why


@pytest.mark.parametrize("summary,run", [
    (_summary(stranded=1, transient=1876), OK_RUN),
    (_summary(transient=1000), OK_RUN),                        # split does not cover the drift
    (_summary(post=1876), OK_RUN),                             # a row predates the cure's last run
    (_summary(post=None), OK_RUN),
    (_summary(mismatch=1), OK_RUN),
    (_summary(pvl=1), OK_RUN),
    (_summary(checked=0), OK_RUN),
    (_summary(stranded="0"), OK_RUN),
    ({"full": {"drift_rows": 5}, "live_sample": {"checked": 200, "mismatch": 0,
                                                 "planner_vs_live_mismatch": 0}}, OK_RUN),
    (_summary(), None),
    (_summary(), {"at": OK_RUN["at"], "rc": 1}),
    (_summary(), {"at": OK_RUN["at"], "rc": False}),
    (_summary(), {"at": "2026-12-23T10:17:02Z", "rc": 0}),     # missed one tick
    (_summary(), {"at": "2026-12-23T12:30:00Z", "rc": 0}),     # future
    (_summary(), {"at": "2026-12-23T11:17:11", "rc": 0}),      # offset-less
    (_summary(), {"at": "not-a-time", "rc": 0}),
])
def test_every_fail_safe_branch_pages(summary, run):
    assert G.page_decision(summary, "stranded", run, NOW)[0] is True


def test_unknown_mode_pages():
    assert G.page_decision(_summary(), "Stranded", OK_RUN, NOW)[0] is True


class _Cur:
    def __init__(self, newest):
        self.newest, self.rows = newest, []

    def execute(self, _sql, params):
        self.rows = [(s, self.newest[s]) for s in params[0] if s in self.newest]

    def fetchall(self):
        return self.rows


def test_age_split_post_last_sync_counts_only_rows_after_the_cure():
    cur = _Cur({"a": dt.datetime(2026, 12, 23, 11, 30), "b": dt.datetime(2026, 12, 23, 11, 0)})
    out = G.age_split(cur, ["a", "b"], 3.0, 1.0, now=NOW, since=dt.datetime(2026, 12, 23, 11, 17, 11))
    assert out["transient"] == 2 and out["stranded"] == 0 and out["post_last_sync"] == 1


def test_age_split_without_since_has_no_new_key():
    cur = _Cur({"a": dt.datetime(2026, 12, 23, 11, 30)})
    assert "post_last_sync" not in G.age_split(cur, ["a"], 3.0, 1.0, now=NOW)


def test_read_last_sync_run(tmp_path):
    p = tmp_path / "runs.jsonl"
    assert G.read_last_sync_run(p) is None
    p.write_text(json.dumps({"at": "a", "rc": 1}) + "\n" + json.dumps(OK_RUN) + "\n\n", encoding="utf-8")
    assert G.read_last_sync_run(p) == OK_RUN
    p.write_text("{broken", encoding="utf-8")
    assert G.read_last_sync_run(p) is None


def test_self_test_passes():
    assert G._self_test() == 0
