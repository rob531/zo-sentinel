"""A rescore that gives no label for an axis keeps the previous label and records that it did.

The weekly importer replaces a server's rows. An axis the model abstained on (axis_pred_int -1) has
no new row, so its previous row stays whole and score_change_events gets one row saying so. The run
counts it as its own number, and delta_report does not read it as a flip.

Every case runs on in-process sqlite (a small dialect shim over the importer's own SQL) and, where
the PostgreSQL binaries and psycopg2 are installed, on a throwaway PostgreSQL with a private socket.
"""
from __future__ import annotations

import datetime as dt
import glob
import gzip
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import types
from pathlib import Path

import pytest

RESCORE = Path(__file__).resolve().parents[1] / "tools" / "rescore"
KEPT = "ABSTAINED_KEPT_PREVIOUS"
IDS = [f"s{i:03d}" for i in range(600)]          # the validity gate wants a cohort of 500+
OVERALL = ("LOW", "MEDIUM", "HIGH")

DDL = [
    "create table mcp_server_registry (server_id varchar(128) primary key, registry_source text, url text)",
    "create table mcp_llm_axis_scores (server_id varchar(128), axis_name varchar(64), label varchar(64), "
    "label_index integer, probs text, p_top float, p_critical float, p_danger float, escalated boolean, "
    "escalated_to varchar(32), decision_rule_version varchar(32), model_version varchar(64), "
    "adapter_sha256 varchar(80), scored_at {ts}, unique (server_id, axis_name, model_version))",
    "create table score_change_events (server_id varchar(128) not null, axis_name varchar(64) not null, "
    "model_version varchar(64) not null, run_id varchar(64), prev_label varchar(64), "
    "prev_label_index integer, prev_p_top float, prev_scored_at {ts}, new_label varchar(64), "
    "new_label_index integer, new_p_top float, event_ts {ts} default current_timestamp)",
    "create table score_change_runs (run_id varchar(64) not null, model_version varchar(64), "
    "axis_name varchar(64) not null, n_new integer, n_changed integer, n_unchanged integer, "
    "created_at {ts} default current_timestamp, "
    "constraint uq_scr_run_axis unique (run_id, axis_name))",
]


# ------------------------------------------------------------------ sqlite shim
class _LiteCursor:
    def __init__(self, con):
        self._cur = con.cursor()

    def execute(self, sql, args=()):
        if sql.lower().startswith("set "):
            return
        sql = sql.replace("(select * from unnest(%s::text[], %s::text[]))",
                          "(select a.value, b.value from json_each(%s) a join json_each(%s) b on a.key = b.key)")
        sql = sql.replace("=any(%s)", " in (select value from json_each(%s))")
        sql = sql.replace("on conflict on constraint uq_scr_run_axis", "on conflict (run_id, axis_name)")
        sql = re.sub(r"now\(\) - interval '(\d+) days'", r"datetime('now', '-\1 days')", sql)
        sql = sql.replace("array_agg(", "json_group_array(").replace("%s", "?")
        self._cur.execute(sql, [json.dumps(a) if isinstance(a, list) else a for a in args or ()])

    def fetchall(self):
        return [tuple(json.loads(v) if isinstance(v, str) and v.startswith("[") else v for v in r)
                for r in self._cur.fetchall()]

    def fetchone(self):
        return self._cur.fetchone()


class _LiteConn:
    def __init__(self, path):
        self._con = sqlite3.connect(path, detect_types=sqlite3.PARSE_DECLTYPES)

    def cursor(self):
        return _LiteCursor(self._con)

    def __getattr__(self, name):                 # commit, rollback, close
        return getattr(self._con, name)


def _lite_execute_values(cur, sql, rows):
    for r in rows:
        cur.execute(sql.replace("values %s", "values (" + ",".join(["%s"] * len(r)) + ")"), r)


# ------------------------------------------------------------------ backends
@pytest.fixture(scope="session")
def pg_dsn():
    pytest.importorskip("psycopg2")
    bins = sorted(glob.glob("/usr/lib/postgresql/*/bin/initdb"))
    initdb = shutil.which("initdb") or (bins[-1] if bins else None)
    if not initdb:
        pytest.skip("no PostgreSQL binaries installed")
    ctl = str(Path(initdb).with_name("pg_ctl"))
    d = tempfile.mkdtemp(prefix="pgabst")
    run_as = []
    if os.geteuid() == 0:                        # initdb refuses root
        if not shutil.which("runuser") or subprocess.run(["id", "postgres"], capture_output=True).returncode:
            pytest.skip("root without a postgres account")
        shutil.chown(d, "postgres")
        run_as = ["runuser", "-u", "postgres", "--"]
    try:
        subprocess.run([*run_as, initdb, "-D", f"{d}/data", "-A", "trust", "-U", "postgres", "-E", "UTF8",
                        "--locale=C"], check=True, capture_output=True, cwd=d)
        subprocess.run([*run_as, ctl, "-D", f"{d}/data", "-l", f"{d}/log", "-w", "-o",
                        f"-k {d} -c listen_addresses=''", "start"], check=True, cwd=d,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        yield f"host={d} user=postgres dbname=postgres"
    finally:
        subprocess.run([*run_as, ctl, "-D", f"{d}/data", "-m", "immediate", "stop"], cwd=d, capture_output=True)
        shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(params=["sqlite", "postgres"])
def connect(request, tmp_path, monkeypatch):
    if request.param == "postgres":
        dsn = request.getfixturevalue("pg_dsn")
        import psycopg2

        def make():
            return psycopg2.connect(dsn)
        con = make()
        con.cursor().execute("drop schema public cascade; create schema public")
        con.commit()
        ts = "timestamp"
    else:
        extras = types.ModuleType("psycopg2.extras")
        extras.execute_values = _lite_execute_values
        pkg = types.ModuleType("psycopg2")
        pkg.extras = extras
        monkeypatch.setitem(sys.modules, "psycopg2", pkg)
        monkeypatch.setitem(sys.modules, "psycopg2.extras", extras)
        monkeypatch.setitem(sqlite3.converters, "DATETIME", lambda b: dt.datetime.fromisoformat(b.decode()))
        monkeypatch.setitem(sqlite3.adapters, (dt.datetime, sqlite3.PrepareProtocol), lambda v: v.isoformat(" "))

        def make():
            return _LiteConn(str(tmp_path / "t.db"))
        con, ts = make(), "datetime"
    cur = con.cursor()
    for stmt in DDL:
        cur.execute(stmt.format(ts=ts))
    for s in IDS:
        cur.execute("insert into mcp_server_registry values (%s, %s, %s)", (s, "github", f"https://x.test/{s}"))
    con.commit()
    con.close()
    return make


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, RESCORE / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def wr(connect, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.delenv("RESCORE_CAPTURE_DELTAS", raising=False)
    mod = _load("weekly_rescore_abst", "weekly_rescore.py")
    monkeypatch.setattr(mod, "RUNS_ROOT", tmp_path)
    monkeypatch.setattr(mod, "LEDGER", tmp_path / "ledger.jsonl")
    monkeypatch.setattr(mod, "pg_conn", connect)
    return mod


# ------------------------------------------------------------------ helpers
def _q(connect, sql, args=()):
    con = connect()
    try:
        cur = con.cursor()
        cur.execute(sql, args)
        return cur.fetchall()
    finally:
        con.close()


def _wave(wr):
    from score_validity import AXIS_LABELS
    out = {}
    for i, s in enumerate(IDS):
        out[s] = {a: AXIS_LABELS[a][i % 3] for a in wr.AXES}
        out[s]["overall_risk"] = OVERALL[i % 3]
        out[s]["maintainer_trust"] = ("COMMUNITY", "UNKNOWN_AUTHOR", "SUSPICIOUS")[i % 3]
    out["s000"]["overall_risk"] = "CRITICAL"
    return out


def _import(wr, root, run_id, preds):
    """preds: {server_id: {axis: label, or None where the model abstained}}."""
    from score_validity import AXIS_LABELS
    d = root / run_id
    (d / "results").mkdir(parents=True)
    with gzip.open(d / "results" / "preds.jsonl.gz", "wt", encoding="utf-8") as fh:
        for sid, axes in preds.items():
            idx = {a: -1 if v is None else AXIS_LABELS[a].index(v) for a, v in axes.items()}
            on = {a: v for a, v in axes.items() if v is not None}
            fh.write(json.dumps({
                "server_id": sid, "status": "parsed", "axis_pred_label": on, "axis_pred_int": idx,
                "axis_max_prob": {a: 0.9 for a in on},
                "axis_probs": {a: [0.9 if i == idx[a] else 0.025 for i in range(len(AXIS_LABELS[a]))]
                               for a in on}}) + "\n")
    run = wr.Run(d)
    run.state.update(run_id=run_id, phases={})
    wr.ph_import(run, None)
    return run.state["delta_summary"]


def _row(connect, sid, axis):
    return _q(connect, "select label, label_index, p_top, scored_at from mcp_llm_axis_scores "
                       "where server_id=%s and axis_name=%s", (sid, axis))


def _events(connect, run_id):
    return _q(connect, "select server_id, axis_name, prev_label, prev_scored_at, new_label, new_label_index, "
                       "new_p_top from score_change_events where run_id=%s", (run_id,))


# ------------------------------------------------------------------ importer
@pytest.mark.parametrize("sid,axis", [("s000", "overall_risk"), ("s001", "auth_strength")])
def test_abstention_keeps_the_previous_label_and_writes_a_change_row(wr, connect, tmp_path, sid, axis):
    first = _wave(wr)
    _import(wr, tmp_path, "run1", first)
    before = _row(connect, sid, axis)
    assert before[0][0] == first[sid][axis]

    second = _wave(wr)
    second[sid][axis] = None
    summary = _import(wr, tmp_path, "run2", second)

    assert _row(connect, sid, axis) == before                     # label, certainty and date all stand
    assert _events(connect, "run2") == [(sid, axis, before[0][0], before[0][3], KEPT, None, None)]
    assert summary[axis] == {"new": 0, "changed": 0, "unchanged": 599,
                             "abstained_kept": 1, "abstained_no_prior": 0}
    assert _q(connect, "select n_new, n_changed, n_unchanged from score_change_runs "
                       "where run_id='run2' and axis_name=%s", (axis,)) == [(0, 0, 599)]
    # the server's other axes were rescored as usual
    other = "exploit_surface"
    assert _row(connect, sid, other)[0][3] > before[0][3]


def test_abstention_without_a_previous_label_adds_no_row_and_no_event(wr, connect, tmp_path):
    first = _wave(wr)
    first["s001"]["auth_strength"] = None
    summary = _import(wr, tmp_path, "run1", first)
    assert _row(connect, "s001", "auth_strength") == []
    assert _events(connect, "run1") == []
    assert summary["auth_strength"] == {"new": 599, "changed": 0, "unchanged": 0,
                                        "abstained_kept": 0, "abstained_no_prior": 1}


def test_previous_label_is_kept_when_change_capture_is_off(wr, connect, tmp_path, monkeypatch):
    _import(wr, tmp_path, "run1", _wave(wr))
    before = _row(connect, "s000", "overall_risk")
    monkeypatch.setenv("RESCORE_CAPTURE_DELTAS", "0")
    second = _wave(wr)
    second["s000"]["overall_risk"] = None
    _import(wr, tmp_path, "run2", second)
    assert _row(connect, "s000", "overall_risk") == before
    assert _events(connect, "run2") == []


def test_server_with_every_axis_abstained_in_the_last_batch_keeps_its_labels(wr, connect, tmp_path):
    """500 servers x 7 axes fill the first batch exactly; the last batch holds only abstentions."""
    assert len(wr.AXES) == 7
    _import(wr, tmp_path, "run1", _wave(wr))
    second = dict(list(_wave(wr).items())[:500])
    second["s599"] = {a: None for a in wr.AXES}
    _import(wr, tmp_path, "run2", second)
    assert _q(connect, "select count(*) from mcp_llm_axis_scores where server_id='s599'") == [(7,)]
    assert {(e[0], e[4]) for e in _events(connect, "run2")} == {("s599", KEPT)}
    assert len(_events(connect, "run2")) == 7


def test_ordinary_change_is_still_replaced_and_recorded(wr, connect, tmp_path):
    _import(wr, tmp_path, "run1", _wave(wr))
    second = _wave(wr)
    second["s000"]["overall_risk"] = "HIGH"
    summary = _import(wr, tmp_path, "run2", second)
    assert _row(connect, "s000", "overall_risk")[0][0] == "HIGH"
    assert [(e[0], e[2], e[4]) for e in _events(connect, "run2")] == [("s000", "CRITICAL", "HIGH")]
    assert summary["overall_risk"] == {"new": 0, "changed": 1, "unchanged": 599,
                                       "abstained_kept": 0, "abstained_no_prior": 0}
    assert _q(connect, "select count(*) from mcp_llm_axis_scores") == [(600 * len(wr.AXES),)]


# ------------------------------------------------------------------ reader
def test_delta_report_counts_abstentions_apart_from_flips(wr, connect, tmp_path, monkeypatch):
    _import(wr, tmp_path, "run1", _wave(wr))
    second = _wave(wr)
    second["s000"].update(overall_risk=None, auth_strength=None, exploit_surface=None)
    second["s002"].update(overall_risk="CRITICAL", auth_strength=second["s001"]["auth_strength"])
    _import(wr, tmp_path, "run2", second)

    report = _load("delta_report_abst", "delta_report.py")
    monkeypatch.setattr(report, "pg_conn", lambda *a, **k: connect())
    out = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["delta_report.py", "--dsn-file", "unused", "--out", str(out)])
    report.main()
    rpt = json.loads(out.read_text(encoding="utf-8"))

    overall = rpt["flip_rates"]["run2"]["overall_risk"]
    assert (overall["changed"], overall["unchanged"], overall["abstained"]) == (1, 598, 1)
    assert rpt["flip_rates"]["run2"]["network_egress"]["abstained"] == 0
    assert rpt["transitions"]["overall_risk"] == {"HIGH->CRITICAL": 1}
    assert rpt["co_flip"] == {"auth_strength|overall_risk": {"n": 1, "lift": 1.0}}
    assert [c["server_id"] for c in rpt["sft_candidates"]] == ["s002"]
    assert rpt["corpus_signals"] == [{"source": "github", "unstable_servers": 1, "events": 2}]
    assert rpt["abstentions"]["overall_risk"] == {"CRITICAL": 1}
    assert set(rpt["abstentions"]) == {"overall_risk", "auth_strength", "exploit_surface"}
