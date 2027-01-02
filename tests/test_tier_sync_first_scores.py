"""The hourly registry tier sync logs first ratings by tier and raises an alarm file on a burst of
first Criticals (rating judge, 2027-01-01). An alarm, not a cap: the pass still stores them."""
import json
from types import SimpleNamespace as NS

from tools.rescore import apply_risk_tier_backfill as B


def test_first_scores_are_counted_by_new_tier():
    t = {"unassessed->CRITICAL": 101, "unassessed->HIGH": 3, "MEDIUM->HIGH": 9, "UNRATED->MEDIUM": 1}
    assert B.first_scores(t) == {"CRITICAL": 101, "HIGH": 3}
    assert B.first_scores({}) == {} and B.first_scores(None) == {}
    assert "first_scores" in B._REPORT_KEYS            # runs.jsonl keeps it


def test_a_burst_of_first_criticals_in_an_hourly_apply_writes_the_alarm(tmp_path):
    report = {"first_scores": {"CRITICAL": B.FIRST_CRITICAL_ALARM + 1, "HIGH": 3}}
    path = B.first_critical_alarm(NS(apply=True, since_hours=3.0, out=str(tmp_path / "h")), report)
    body = json.loads(open(path, encoding="utf-8").read())
    assert body["first_criticals"] == B.FIRST_CRITICAL_ALARM + 1 and body["threshold"] == B.FIRST_CRITICAL_ALARM


def test_no_alarm_for_a_dry_run_a_full_backfill_or_at_the_threshold(tmp_path):
    over = {"first_scores": {"CRITICAL": B.FIRST_CRITICAL_ALARM + 1}}
    at = {"first_scores": {"CRITICAL": B.FIRST_CRITICAL_ALARM}}
    assert B.first_critical_alarm(NS(apply=False, since_hours=3.0, out=str(tmp_path / "d")), over) is None
    assert B.first_critical_alarm(NS(apply=True, since_hours=None, out=str(tmp_path / "f")), over) is None
    assert B.first_critical_alarm(NS(apply=True, since_hours=3.0, out=str(tmp_path / "q")), at) is None
    assert not list(tmp_path.iterdir())


def test_a_failed_alarm_never_fails_the_sync():
    over = {"first_scores": {"CRITICAL": B.FIRST_CRITICAL_ALARM + 1}}
    assert B.first_critical_alarm(NS(apply=True, since_hours=3.0, out="\0bad"), over) is None
