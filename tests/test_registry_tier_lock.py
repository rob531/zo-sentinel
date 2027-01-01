"""The hourly sync, the weekly backfill and the drift guard never run their heavy pass at the same time.

On 2026-12-15 a guard run and the sync read the registry together while the live app's own counts held
the database IO-bound, and the site slowed down. One session-level advisory lock now covers them all.
No network, no database here: LockServer models PostgreSQL's per-session, stacking advisory locks."""
import json
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "tools", "rescore"))
import apply_risk_tier_backfill as B  # noqa: E402
import registry_tier_drift_guard as G  # noqa: E402


class LockServer:
    def __init__(self):
        self.owner, self.depth, self.keys, self.heavy = None, 0, set(), []

    def connect(self, **kw):
        return Conn(self, **kw)


class Conn:
    def __init__(self, srv, no_check_interval=False):
        self.srv, self.sql, self.closed = srv, [], False
        self.no_check_interval, self.commits, self.rollbacks = no_check_interval, 0, 0

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        s = self.srv
        self.sql.append(sql)
        if "client_connection_check_interval" in sql and self.no_check_interval:
            raise RuntimeError("unrecognized configuration parameter")
        if "pg_try_advisory_lock" in sql:
            s.keys.add(params[0])
            got = s.owner in (None, self)
            if got:
                s.owner, s.depth = self, s.depth + 1
            self.row = (got,)
        elif "pg_advisory_unlock" in sql:
            assert s.owner is self, "unlocked a lock it does not hold"
            s.depth -= 1
            if not s.depth:
                s.owner = None
        elif "FROM mcp_" in sql:
            s.heavy.append((self, s.owner is self))

    def fetchone(self):
        return self.row

    def fetchall(self):
        ids = self.sql[-1].startswith(("SELECT server_id FROM", "SELECT DISTINCT server_id"))
        return [(f"s{i:03d}",) for i in range(96)] if ids else []

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True
        if self.srv.owner is self:
            self.srv.owner, self.srv.depth = None, 0


@pytest.fixture
def srv(monkeypatch):
    s = LockServer()
    monkeypatch.setattr(B, "_connect", lambda a: s.connect())
    monkeypatch.setattr(G, "load_waiting", lambda origin: ({}, {}))     # no network, no git
    monkeypatch.setattr(G, "sample", lambda conn, n, origin, pool_n=0, waiting=None: {
        "checked": n, "errors": 0, "mismatch": 0, "planner_vs_live_mismatch": 0,
        "locked_during_sample": s.owner is not None})
    return s


def _busy(srv):
    other = srv.connect()
    B.take_tier_lock(other)
    return other


def test_hourly_sync_skips_with_a_log_line_and_exit_0(srv, capsys):
    _busy(srv)
    assert B.main(["--dsn-file", "x", "--since-hours", "3", "--apply", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["mode"] == "skipped" and str(B.TIER_LOCK_KEY) in out["reason"]
    assert srv.heavy == []


def test_full_backfill_that_never_ran_does_not_report_success(srv, capsys):
    _busy(srv)
    assert B.main(["--dsn-file", "x", "--apply", "--lock-wait-s", "0"]) == B.EXIT_LOCKED != 0
    assert json.loads(capsys.readouterr().out)["mode"] == "not-run"
    assert srv.heavy == []


def test_full_backfill_waits_by_default_and_the_hourly_sync_does_not(srv, monkeypatch, capsys):
    waits = []
    monkeypatch.setattr(B, "take_tier_lock", lambda conn, wait_s=0.0: waits.append(wait_s))
    B.main(["--dsn-file", "x"])
    B.main(["--dsn-file", "x", "--since-hours", "3"])
    assert waits == [B.FULL_LOCK_WAIT_S, 0.0]
    capsys.readouterr()


def test_sync_holds_the_lock_for_every_heavy_read_then_frees_it(srv, capsys):
    assert B.main(["--dsn-file", "x", "--since-hours", "3"]) == 0
    assert srv.heavy and all(held for _, held in srv.heavy)
    assert srv.owner is None
    capsys.readouterr()


def test_connection_is_closed_and_lock_freed_when_the_run_fails(srv, monkeypatch):
    conns = []
    monkeypatch.setattr(B, "_connect", lambda a: conns.append(srv.connect()) or conns[-1])
    monkeypatch.setattr(B, "plan", lambda batch, *_: (_ for _ in ()).throw(ValueError("boom")))
    with pytest.raises(ValueError):
        B.main(["--dsn-file", "x"])
    assert conns[0].closed and srv.owner is None


def test_guard_gives_up_as_unknown_never_ok(srv, capsys):
    _busy(srv)
    assert G.main(["--dsn-file", "x", "--lock-wait-s", "0"]) == 3
    out = json.loads(capsys.readouterr().out)
    assert out["verdict"].startswith("UNKNOWN") and "TierLockBusy" in out["error"]
    assert srv.heavy == []


def test_guard_holds_the_lock_for_the_full_pass_but_not_the_live_sample(srv, capsys):
    assert G.main(["--dsn-file", "x"]) == 0
    assert srv.heavy and all(held for _, held in srv.heavy)
    assert json.loads(capsys.readouterr().out)["live_sample"]["locked_during_sample"] is False
    assert srv.owner is None


def test_live_sample_only_guard_needs_no_lock(srv, capsys):
    _busy(srv)
    assert G.main(["--dsn-file", "x", "--skip-full"]) == 0
    capsys.readouterr()


def test_a_modified_guard_copy_cannot_bypass_the_lock(srv):
    """It knows nothing of the lock and just calls B.iter_rows, as the guard did before this change."""
    copy = srv.connect()
    assert len(list(B.iter_rows(copy, None))) == B.CHUNKS
    assert srv.keys == {B.TIER_LOCK_KEY} and srv.owner is None
    _busy(srv)
    srv.heavy.clear()
    with pytest.raises(B.TierLockBusy):
        list(B.iter_rows(copy, None))
    assert srv.heavy == []


def test_waiting_polls_until_the_holder_finishes(srv):
    other, mine, now, slept = _busy(srv), srv.connect(), [0.0], []

    def sleep(s):
        slept.append(s)
        now[0] += s
        if len(slept) == 2:
            other.close()
    B.take_tier_lock(mine, 100, sleep=sleep, clock=lambda: now[0])
    assert slept == [B.LOCK_POLL_S] * 2 and srv.owner is mine


def test_waiting_stops_at_the_deadline(srv):
    _busy(srv)
    now = [0.0]

    def sleep(s):
        now[0] += s
    with pytest.raises(B.TierLockBusy):
        B.take_tier_lock(srv.connect(), 20, sleep=sleep, clock=lambda: now[0])
    assert now[0] == 20


def test_server_side_limits_are_committed_before_anything_else():
    c = LockServer().connect()
    B.prepare_session(c, 600)
    assert c.sql == ["SET statement_timeout = 600000", "SET client_connection_check_interval = '10s'"]
    assert c.commits == 2 and c.rollbacks == 0


def test_an_older_server_keeps_the_statement_timeout():
    c = LockServer().connect(no_check_interval=True)
    B.prepare_session(c, 600)
    assert c.commits == 1 and c.rollbacks == 1      # the SET was committed first, so it survives


def test_the_key_is_not_one_in_use_elsewhere():
    assert B.TIER_LOCK_KEY not in {7_270_018, 743219865, 667001, 667002, 667003}


# ---------------------------------------------------------------- r12-178: a skip names its holder
class HolderConn(Conn):
    """A Conn whose server answers the pg_locks holder read with one row (or raises)."""
    holder_row, holder_raises = None, False

    def execute(self, sql, params=None):
        if "FROM pg_locks" in sql:
            self.sql.append(sql)
            if self.holder_raises:
                raise RuntimeError("permission denied for pg_stat_activity")
            self.holder_params, self.row = params, self.holder_row
            return
        super().execute(sql, params)


def _busy_with_holder(srv, monkeypatch, row=None, raises=False):
    _busy(srv)
    mine = HolderConn(srv)
    mine.holder_row, mine.holder_raises = row, raises
    monkeypatch.setattr(B, "_connect", lambda a: mine)
    return mine


_ROW = (4242, "", "127.0.0.1", "2027-01-01T08:16:40+00:00", "2027-01-01T08:16:41+00:00",
        "2027-01-01T08:16:41+00:00", "active",
        "SELECT reg.server_id FROM mcp_server_registry -- postgresql://u:PW@h:1/db")


def test_lock_skip_names_the_holder_in_the_log_row(srv, monkeypatch, tmp_path):
    mine = _busy_with_holder(srv, monkeypatch, row=_ROW)
    assert B.main(["--dsn-file", "x", "--since-hours", "3", "--apply", "--json", "--out", str(tmp_path)]) == 0
    (row,) = [json.loads(l) for l in (tmp_path / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    rep = row["report"]
    assert row["rc"] == 0 and rep["mode"] == "skipped" and str(B.TIER_LOCK_KEY) in rep["reason"]
    h = rep["holder"]
    assert h["pid"] == 4242 and h["state"] == "active" and h["query_start"].startswith("2027-01-01T08:16")
    assert "PW" not in h["query"] and "<redacted>" in h["query"]
    # bigint key split the way pg_locks shows it
    assert mine.holder_params == (B.TIER_LOCK_KEY >> 32, B.TIER_LOCK_KEY & 0xFFFFFFFF) == (0, 7270019)
    # still a clean lock-skip for the guard's last_cure_run (no error/written/changed at report level)
    assert not row.get("error") and not rep.get("error") and not rep.get("written") and not rep.get("changed")
    assert srv.heavy == []


def test_holder_read_failure_is_unknown_and_never_changes_the_skip(srv, monkeypatch, tmp_path):
    mine = _busy_with_holder(srv, monkeypatch, raises=True)
    assert B.main(["--dsn-file", "x", "--since-hours", "3", "--apply", "--json", "--out", str(tmp_path)]) == 0
    (row,) = [json.loads(l) for l in (tmp_path / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert row["rc"] == 0 and row["report"]["mode"] == "skipped"
    assert "permission denied" in row["report"]["holder"]["unknown"] and mine.rollbacks >= 1


def test_holder_gone_or_misshaped_is_unknown_not_invented():
    assert "released" in B.holder_from_row(None)["unknown"]
    assert "shape" in B.holder_from_row((False,))["unknown"]
    assert "shape" in B.holder_from_row("x")["unknown"]


def test_full_backfill_not_run_also_names_the_holder(srv, monkeypatch, capsys):
    _busy_with_holder(srv, monkeypatch, row=_ROW)
    assert B.main(["--dsn-file", "x", "--apply", "--lock-wait-s", "0"]) == B.EXIT_LOCKED
    out = json.loads(capsys.readouterr().out)
    assert out["mode"] == "not-run" and out["holder"]["pid"] == 4242


def test_holder_read_error_text_is_redacted(srv, monkeypatch):
    """Argon R1 A1: a driver error that echoes a DSN must not reach runs.jsonl via holder.unknown."""
    class Boom(HolderConn):
        def execute(self, sql, params=None):
            if "FROM pg_locks" in sql:
                raise RuntimeError("connect failed postgresql://u:SUPERSECRET@db:5432/prod password=TOPSECRET")
            super().execute(sql, params)
    h = B.lock_holder(Boom(srv))
    assert "SUPERSECRET" not in h["unknown"] and "TOPSECRET" not in h["unknown"] and "<redacted>" in h["unknown"]


def test_holder_sql_is_scoped_to_this_database():
    """Argon R1 A2: advisory locks are per database; another database's key 7270019 is not our holder."""
    assert "l.database = a.datid" in B._HOLDER_SQL and "current_database()" in B._HOLDER_SQL


def test_guard_records_the_lock_holder_and_stays_unknown(srv, monkeypatch, capsys):
    _busy_with_holder(srv, monkeypatch, row=_ROW)
    assert G.main(["--dsn-file", "x", "--lock-wait-s", "0"]) == 3
    out = json.loads(capsys.readouterr().out)
    assert out["verdict"].startswith("UNKNOWN") and out["lock_holder"]["pid"] == 4242
    assert "PW" not in out["lock_holder"]["query"]
