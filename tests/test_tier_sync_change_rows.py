"""tier_sync_change_rows: the registry tier sync (apply_risk_tier_backfill --apply) leaves a
score_change_events row for every mcp_server_registry.risk_tier it really moves, in the SAME transaction.

Before this, a tier move left only rollback_<utc>.sql on the tower and nothing in the change history that
tools/rescore/delta_report.py reads. Runs against a real throwaway PostgreSQL (pgserver, local, no
network, never the live database); skipped when pgserver is not installed.

Drives the real `_run()` apply path, so it is red on code that still uses the bare UPDATE and green
on the fixed code."""
import sys
import tempfile
from pathlib import Path

import pytest

pgserver = pytest.importorskip("pgserver")
psycopg2 = pytest.importorskip("psycopg2")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "rescore"))
sys.path.insert(0, str(ROOT))

import apply_risk_tier_backfill as B  # noqa: E402

# migrations/versions/0009_score_change_events.py, column for column
DDL_EVENTS = """
CREATE TABLE score_change_events (
  id BIGSERIAL PRIMARY KEY, server_id VARCHAR(128) NOT NULL, axis_name VARCHAR(64) NOT NULL,
  model_version VARCHAR(64) NOT NULL, run_id VARCHAR(64), prev_label VARCHAR(64), prev_label_index INTEGER,
  prev_p_top DOUBLE PRECISION, prev_scored_at TIMESTAMP, new_label VARCHAR(64), new_label_index INTEGER,
  new_p_top DOUBLE PRECISION, event_ts TIMESTAMP DEFAULT now())"""


@pytest.fixture(scope="module")
def server():
    d = tempfile.mkdtemp(prefix="tier_sync_pg_")
    s = pgserver.get_server(d, cleanup_mode="delete")
    yield s
    s.cleanup()


@pytest.fixture()
def conn(server):
    c = psycopg2.connect(server.get_uri())
    cur = c.cursor()
    cur.execute("DROP TABLE IF EXISTS score_change_events; DROP TABLE IF EXISTS mcp_server_registry")
    cur.execute("CREATE TABLE mcp_server_registry (server_id TEXT PRIMARY KEY, risk_tier TEXT)")
    cur.execute(DDL_EVENTS)
    cur.executemany("INSERT INTO mcp_server_registry VALUES (%s,%s)",
                    [("s1", "LOW"), ("s2", "high"), ("s3", "HIGH"), ("s4", None), ("s5", "MEDIUM")])
    c.commit()
    yield c
    c.close()


def _row(sid, tier, overall="HIGH", maintainer=None):
    return (sid, "n", "d", "http://x", tier, "v3.4", overall, maintainer)


def _args(tmp_path):
    return B.parse_args(["--dsn-file", "x", "--apply", "--out", str(tmp_path), "--json"])


def _go(conn, tmp_path, monkeypatch, rows):
    monkeypatch.setattr(B, "prepare_session", lambda c, t: None)
    monkeypatch.setattr(B, "take_tier_lock", lambda c, w=0.0: None)
    monkeypatch.setattr(B, "iter_rows", lambda cur, since: iter([rows]))
    monkeypatch.setattr(B, "withheld", lambda cur, batch, *a, **k: frozenset())
    monkeypatch.setattr(B, "_allowlist", lambda: None)
    monkeypatch.setattr(B, "_version_order", lambda: None)
    return B._run(_args(tmp_path), conn)


def _q(conn, sql):
    cur = conn.cursor()
    cur.execute(sql)
    return cur.fetchall()


ROWS = [_row("s1", "LOW"), _row("s2", "high"), _row("s3", "HIGH"), _row("s4", None, "CRITICAL", "LOW")]


def test_every_updated_row_gets_a_change_row(conn, tmp_path, monkeypatch):
    rep = _go(conn, tmp_path, monkeypatch, ROWS)
    assert rep["written"] == 3                                  # s3 already HIGH: untouched
    ev = _q(conn, "SELECT server_id, axis_name, model_version, prev_label, prev_label_index, new_label, "
                  "new_label_index, run_id FROM score_change_events ORDER BY server_id")
    assert [e[0] for e in ev] == ["s1", "s2", "s4"]
    assert len(ev) == rep["written"] == rep["change_rows"]      # one change row per written row
    assert ev[0][1:7] == ("registry_tier", "registry_tier_sync", "LOW", 0, "HIGH", 2)
    assert ev[1][3:7] == ("high", None, "HIGH", 2)               # case rewrite is a real stored-value move
    assert ev[2][3:7] == (None, None, "CRITICAL", 3)
    assert all(e[7].startswith("tier_sync_") for e in ev)
    assert dict(_q(conn, "SELECT server_id, risk_tier FROM mcp_server_registry"))["s1"] == "HIGH"


def test_second_run_writes_nothing_and_adds_no_events(conn, tmp_path, monkeypatch):
    _go(conn, tmp_path, monkeypatch, ROWS)
    after = [_row("s1", "HIGH"), _row("s2", "HIGH"), _row("s3", "HIGH"), _row("s4", "CRITICAL", "CRITICAL", "LOW")]
    rep = _go(conn, tmp_path, monkeypatch, after)
    assert rep.get("written", 0) == 0
    assert _q(conn, "SELECT count(*) FROM score_change_events")[0][0] == 3


def test_row_lost_to_another_writer_gets_no_change_row(conn, tmp_path, monkeypatch):
    c2 = psycopg2.connect(conn.dsn)                              # a concurrent writer moves s1 first
    c2.cursor().execute("UPDATE mcp_server_registry SET risk_tier='CRITICAL' WHERE server_id='s1'")
    c2.commit(); c2.close()
    rep = _go(conn, tmp_path, monkeypatch, ROWS)                 # plan still believes s1 is LOW
    assert rep["written"] == 2 and rep["change_rows"] == 2
    assert [r[0] for r in _q(conn, "SELECT server_id FROM score_change_events ORDER BY 1")] == ["s2", "s4"]
    assert dict(_q(conn, "SELECT server_id, risk_tier FROM mcp_server_registry"))["s1"] == "CRITICAL"


def test_history_failure_never_blocks_the_tier_fix(conn, tmp_path, monkeypatch, capsys):
    conn.cursor().execute("DROP TABLE score_change_events"); conn.commit()
    rep = _go(conn, tmp_path, monkeypatch, ROWS)
    assert rep["written"] == 3 and rep["change_rows"] == 0
    assert "score_change_events" in rep["change_rows_error"]
    assert "WITHOUT change rows" in capsys.readouterr().err
    assert dict(_q(conn, "SELECT server_id, risk_tier FROM mcp_server_registry"))["s1"] == "HIGH"


def test_reader_query_sees_the_moves(conn, tmp_path, monkeypatch):
    """delta_report.py's transitions query (axis, prev_label, new_label, count) reads these rows."""
    _go(conn, tmp_path, monkeypatch, ROWS)
    got = {(a, p, n): c for a, p, n, c in _q(
        conn, "select axis_name, prev_label, new_label, count(*) from score_change_events "
              "group by 1,2,3")}
    assert got[("registry_tier", "LOW", "HIGH")] == 1
