"""identity_sync.load_incremental: the scored-member re-pick query runs on a hash plan.

Prod 2026-12-21: with default selectivity on upper(coalesce(risk_tier,'')) the planner chose a
nested loop for this query, which ran past the 900s statement_timeout and turned the hourly
ZoIdentitySync red. The fix turns nested loops off for exactly that one statement. This guard
fails if the SET goes away, if it leaks to other statements, or if RESET is dropped.
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "canonical"))

import identity_sync as S  # noqa: E402

REPICK_MARK = "upper(coalesce(mr.risk_tier,'')) IN"


class _Cur:
    def __init__(self, log):
        self.log, self.itersize = log, 0

    def execute(self, sql, params=None):
        self.log.append(" ".join(sql.split()))

    def fetchmany(self, size):
        return []

    def fetchall(self):
        return []

    def close(self):
        pass


class _Con:
    def __init__(self):
        self.log = []

    def cursor(self, name=None):
        return _Cur(self.log)


def test_repick_query_is_the_only_statement_without_nested_loops():
    con = _Con()
    new, keys = S.load_incremental(con)
    assert new == [] and keys == set()
    log = con.log
    repick = [i for i, q in enumerate(log) if REPICK_MARK in q]
    assert len(repick) == 1, log
    i = repick[0]
    assert log[i - 1] == "SET enable_nestloop = off", log
    assert log[i + 1] == "RESET enable_nestloop", log
    # nowhere else: one SET, one RESET, wrapped tightly around the re-pick query
    assert sum("enable_nestloop" in q for q in log) == 2, log


def test_repick_query_text_unchanged():
    # the fix changes the plan, never the answer: the WHERE clause is the same as before
    con = _Con()
    S.load_incremental(con)
    q = next(q for q in con.log if REPICK_MARK in q)
    assert "upper(coalesce(c.risk_tier,'')) NOT IN ('LOW','MEDIUM','HIGH','CRITICAL')" in q
    assert "m.identity_key = si.identity_key" in q
