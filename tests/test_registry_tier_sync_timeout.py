"""The tier sync gives its session the same statement_timeout as the drift guard (600s).

On 2026-12-15 a 24h-window dry run was cancelled at the old 120s bound while the live app's own scans
held the database IO-bound. No network, no database here."""
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "tools", "rescore"))
import apply_risk_tier_backfill as B  # noqa: E402
import registry_tier_drift_guard as G  # noqa: E402


class Conn:
    """Records every statement; the registry is empty."""

    def __init__(self):
        self.sql = []

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        self.sql.append(sql)

    def fetchall(self):
        return []

    def fetchone(self):
        return (True,)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def _run(monkeypatch, *extra):
    conn = Conn()
    monkeypatch.setattr(B, "_connect", lambda a: conn)
    B.run(B.parse_args(["--dsn-file", "x", "--since-hours", "3", *extra]))
    return conn.sql


@pytest.mark.parametrize("extra", [(), ("--apply",)])
def test_default_is_600s_and_is_set_before_any_query(monkeypatch, extra):
    sql = _run(monkeypatch, *extra)
    assert sql[0] == "SET statement_timeout = 600000"
    assert len(sql) > 1
    assert [s for s in sql if "statement_timeout" in s] == sql[:1]


def test_flag_overrides_the_default(monkeypatch):
    assert _run(monkeypatch, "--statement-timeout-s", "90")[0] == "SET statement_timeout = 90000"


@pytest.mark.parametrize("bad", ["0", "-5", "0.0001", "nan", "inf", "soon"])
def test_a_value_that_would_remove_the_limit_is_refused(bad):
    with pytest.raises(SystemExit):
        B.parse_args(["--dsn-file", "x", f"--statement-timeout-s={bad}"])


def test_sync_and_guard_share_the_same_default(monkeypatch, capsys):
    conn = Conn()
    monkeypatch.setattr(G.B, "_connect", lambda a: conn)
    G.main(["--dsn-file", "x", "--skip-full"])
    capsys.readouterr()
    assert conn.sql[0] == f"SET statement_timeout = {int(B.STATEMENT_TIMEOUT_S * 1000)}"
