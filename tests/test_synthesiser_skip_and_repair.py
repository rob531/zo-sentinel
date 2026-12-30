"""Off switch for trust_synthesiser low-input verdicts + the one-shot repair.

Context (2026-12-30): with 4 of its 6 inputs unwritten since June, the
synthesiser stamped INSUFFICIENT over signal_analyser's verdicts.
"""
import ast
import importlib.util
import json
import pathlib
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]


def _load_synth(tmp_path):
    src = (REPO / "trust_synthesiser.py").read_text(encoding="utf-8")
    src = src.replace("LOG_DIR = '/home/workspace/zo_sentinel/logs'", f"LOG_DIR = {str(tmp_path)!r}")
    src = src.replace("DATA_DIR = '/home/workspace/zo_sentinel/data'", f"DATA_DIR = {str(tmp_path)!r}")
    path = tmp_path / "ts_mod.py"
    path.write_text(src, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(f"ts_mod_{tmp_path.name}", path)
    mod = importlib.util.module_from_spec(spec)
    hook, thook = sys.excepthook, __import__("threading").excepthook
    try:
        spec.loader.exec_module(mod)
    finally:  # do not leak the daemon's excepthooks into the test runner
        sys.excepthook = hook
        __import__("threading").excepthook = thook
    return mod


ROWS = [
    # two inputs only (today's normal case): 4 missing
    {"tool_name": "low/inputs", "domain_trust": 90, "supply_chain": 65},
    # four inputs: 2 missing, a real verdict
    {"tool_name": "ok/inputs", "domain_trust": 90, "supply_chain": 65,
     "tool_description_safety": 80, "permission_scope": 80},
    # nothing at all
    {"tool_name": "none/inputs"},
]


def _cycle(mod, monkeypatch):
    written = []
    monkeypatch.setattr(mod, "query_signal_scores", lambda: [dict(r) for r in ROWS])
    monkeypatch.setattr(mod, "send_heartbeat", lambda *_a, **_k: None)
    monkeypatch.setattr(mod, "write_verdict_to_registry",
                        lambda name, score, verdict, *_a: written.append((name, score, verdict)) or True)
    n = mod.run_cycle()
    return n, written


def test_switch_off_is_unchanged_behaviour(tmp_path, monkeypatch):
    mod = _load_synth(tmp_path)
    n, written = _cycle(mod, monkeypatch)
    assert n == 3
    assert ("low/inputs", 27.75, "INSUFFICIENT") in written
    assert {w[0] for w in written} == {"low/inputs", "ok/inputs", "none/inputs"}


def test_switch_on_skips_low_input_rows_only(tmp_path, monkeypatch):
    mod = _load_synth(tmp_path)
    pathlib.Path(mod.SKIP_LOW_INPUT_FLAG).touch()
    n, written = _cycle(mod, monkeypatch)
    assert n == 1
    assert [w[0] for w in written] == ["ok/inputs"]
    assert written[0][2] != "INSUFFICIENT"


def test_switch_is_read_each_cycle(tmp_path, monkeypatch):
    mod = _load_synth(tmp_path)
    flag = pathlib.Path(mod.SKIP_LOW_INPUT_FLAG)
    flag.touch()
    assert _cycle(mod, monkeypatch)[0] == 1
    flag.unlink()
    assert _cycle(mod, monkeypatch)[0] == 3


# ---------------------------------------------------------------- repair ---

def _load_repair():
    spec = importlib.util.spec_from_file_location(
        "repair_mod", REPO / "tools" / "repair_synthesiser_overwrites.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeWS:
    """Tiny stand-in for write_service over two tables."""

    def __init__(self):
        self.registry = {
            "a": dict(server_id="a", trust_score=27.75, verdict="INSUFFICIENT",
                      verdict_reasoning="Insufficient signal data", confidence=0.37,
                      last_assessed="2026-12-30T01:07:11+00:00"),
            "b": dict(server_id="b", trust_score=31.5, verdict="INSUFFICIENT",
                      verdict_reasoning="Insufficient signal data", confidence=0.34,
                      last_assessed="2026-12-30T01:07:11+00:00"),
            "c": dict(server_id="c", trust_score=80.0, verdict="TRUSTED_RESEARCH",
                      verdict_reasoning=None, confidence=None, last_assessed="x"),
            "o'd": dict(server_id="o'd", trust_score=19.0, verdict="INSUFFICIENT",
                        verdict_reasoning="r", confidence=0.4, last_assessed="y"),
        }
        self.composite = {"a": 78.75, "b": 88.0, "c": 80.0}  # "o'd" has none
        self.executed = []

    def query(self, sql):
        s = " ".join(sql.split())
        if "FROM mcp_server_registry" in s:
            assert "LIMIT" in s, "registry read must carry an explicit LIMIT"
            off = int(s.rsplit("OFFSET", 1)[1])
            rows = sorted((r for r in self.registry.values() if r["verdict"] == "INSUFFICIENT"),
                          key=lambda r: r["server_id"])
            return [dict(r) for r in rows[off:off + 500]]
        sid = s.split("server_id = '", 1)[1].split("' AND", 1)[0].replace("''", "'")
        return [{"score": self.composite[sid]}] if sid in self.composite else []

    def execute(self, sql):
        s = " ".join(sql.split())
        self.executed.append(s)
        sid = s.split("WHERE server_id = '", 1)[1]
        sid = sid.split("' AND verdict")[0] if "' AND verdict" in sid else sid.rsplit("'", 1)[0]
        sid = sid.replace("''", "'")
        row = self.registry[sid]
        if "AND verdict = 'INSUFFICIENT'" in s and row["verdict"] != "INSUFFICIENT":
            return
        sets = s.split("SET ", 1)[1].split(" WHERE", 1)[0]
        for part in sets.split(", "):
            k, v = [x.strip() for x in part.split("=", 1)]
            row[k] = None if v == "NULL" else ast.literal_eval(v.replace("''", "\\'"))


@pytest.fixture
def repair(tmp_path, monkeypatch):
    mod = _load_repair()
    ws = FakeWS()
    monkeypatch.setattr(mod, "ws_query", ws.query)
    monkeypatch.setattr(mod, "ws_execute", ws.execute)
    monkeypatch.setattr(mod, "BACKUP_DIR", str(tmp_path))
    monkeypatch.setattr(mod, "SKIP_FLAG", str(tmp_path / "skip.on"))
    return mod, ws, tmp_path


def test_dry_run_writes_nothing(repair, capsys):
    mod, ws, _ = repair
    assert mod.main([]) == 0
    assert ws.executed == []
    out = capsys.readouterr().out
    assert "composite: 2" in out and "DRY RUN" in out


def test_apply_refused_while_switch_off(repair):
    mod, ws, _ = repair
    assert mod.main(["--apply"]) == 3
    assert ws.executed == []


def test_apply_then_undo_round_trips(repair, capsys):
    mod, ws, tmp = repair
    before = json.loads(json.dumps(ws.registry))
    (tmp / "skip.on").touch()
    assert mod.main(["--apply"]) == 0
    assert ws.registry["a"]["verdict"] == "TRUSTED_RESEARCH" and ws.registry["a"]["trust_score"] == 78.75
    assert ws.registry["b"]["verdict"] == "TRUSTED" and ws.registry["b"]["verdict_reasoning"] is None
    assert ws.registry["c"] == before["c"]           # not INSUFFICIENT: untouched
    assert ws.registry["o'd"] == before["o'd"]       # no composite: untouched
    backups = list(tmp.glob("synthesiser_overwrite_repair.bak.*.jsonl"))
    assert len(backups) == 1
    assert mod.main(["--undo", str(backups[0])]) == 0
    assert ws.registry == before


def test_verdict_mapping_matches_signal_analyser():
    mod = _load_repair()
    tree = ast.parse((REPO / "signal_analyser.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "score_to_verdict")
    ns = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "sa", "exec"), ns)
    for score in (0, 29.9, 30, 49.9, 50, 69.9, 70, 84.9, 85, 100):
        assert mod.score_to_verdict(score) == ns["score_to_verdict"](score), score
