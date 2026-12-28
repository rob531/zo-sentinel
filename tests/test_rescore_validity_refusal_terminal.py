"""A validity-gate REFUSAL at import must be recorded as the run's terminal verdict.

2026-12-24 (score-import-shepherd). Run 20261223-134154 scored 21,839 servers, was
collected and destroyed (state result='ok'), then the import validity gate refused it
(maintainer_trust DEGENERATE: 99.3% UNKNOWN_AUTHOR, above the 0.99 declared bound) and
the process exited. state.json stayed result='ok' with no import phase.
_terminally_finished() treats 'ok' as resumable, so open_run() would resume that run on
every following --run, hit the same deterministic refusal, and never open a new wave:
one refused wave dams every later week (the FU-321 shape).

POLE A (origin/main): after the refusal the run is still resumable -> open_run picks it.
POLE B (fix): result='aborted_validity_degenerate', terminal, open_run skips it.
"""
from __future__ import annotations

import gzip
import importlib.util
import json
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "rescore" / "weekly_rescore.py"

pytest.importorskip("psycopg2")


@pytest.fixture()
def wr(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("weekly_rescore_vrt", MODULE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "RUNS_ROOT", tmp_path)
    monkeypatch.setattr(mod, "LEDGER", tmp_path / "ledger.jsonl")
    return mod


HEALTHY = {
    "auth_strength": ["UNKNOWN", "WEAK", "MODERATE"],
    "capability_breadth": ["MODERATE", "BROAD", "NARROW"],
    "data_sensitivity": ["SENSITIVE", "INTERNAL", "PUBLIC"],
    "exploit_surface": ["MODERATE", "BROAD", "LIMITED"],
    "network_egress": ["EXTERNAL", "ARBITRARY", "UNKNOWN"],
    "overall_risk": ["MEDIUM", "HIGH", "CRITICAL"],
}


def _run_dir(root: Path, rid: str, mt_on_ladder: int, n: int = 3000,
             destroyed: bool = True) -> Path:
    d = root / rid
    (d / "results").mkdir(parents=True)
    with gzip.open(d / "results" / "preds.jsonl.gz", "wt", encoding="utf-8") as fh:
        for i in range(n):
            lab = {ax: v[i % 3] for ax, v in HEALTHY.items()}
            lab["maintainer_trust"] = "ESTABLISHED" if i < mt_on_ladder else "UNKNOWN_AUTHOR"
            fh.write(json.dumps({"server_id": f"s{i}", "status": "parsed",
                                 "axis_pred_label": lab}) + "\n")
    phases = {p: "done" for p in ("preflight", "export", "bundle", "fire", "watch",
                                  "collect", "destroy")}
    (d / "state.json").write_text(json.dumps({
        "run_id": rid, "phases": phases, "result": "ok", "destroyed": destroyed,
        "instance_id": 1, "mode": "delta"}), encoding="utf-8")
    return d


def _import_refused(wr, d: Path) -> None:
    run = wr.Run(d)
    with pytest.raises(SystemExit) as ei:
        wr.ph_import(run, None)
    assert "Refusing to write garbage" in str(ei.value)


def test_refused_wave_becomes_terminal_and_is_not_resumed(wr, tmp_path):
    d = _run_dir(tmp_path, "20261223-134154", mt_on_ladder=5)   # 99.8% UNKNOWN_AUTHOR
    _import_refused(wr, d)
    st = json.loads((d / "state.json").read_text(encoding="utf-8"))
    assert st["result"] == "aborted_validity_degenerate"
    assert "maintainer_trust" in st["abort_note"]
    assert "import" not in st["phases"]            # nothing was written to the moat
    assert wr._terminally_finished(st) is True
    # the next weekly --run must OPEN A NEW wave, not resume the refused one
    nxt = wr.open_run("delta")
    assert nxt.state["run_id"] != "20261223-134154"
    events = [json.loads(x)["event"] for x in
              (tmp_path / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    assert "import_refused_validity" in events and "run_skipped_terminal" in events


def test_refusal_while_instance_still_held_stays_resumable(wr, tmp_path):
    d = _run_dir(tmp_path, "20261223-134154", mt_on_ladder=5, destroyed=False)
    _import_refused(wr, d)
    st = json.loads((d / "state.json").read_text(encoding="utf-8"))
    assert st["result"] == "ok"                     # unreleased spend: keep alarming
    assert wr.open_run("delta").state["run_id"] == "20261223-134154"


def test_result_names_the_gate_verdict(wr):
    f = wr._validity_refusal_result
    assert f("ABORT import: scores are not valid classifier output [DEGENERATE] -- x") \
        == "aborted_validity_degenerate"
    assert f("ABORT import: RANDOM-HEAD SIGNATURE -- 5 axes") == "aborted_validity_random_head"
    assert f("ABORT import: labels outside the contract. x") == "aborted_validity_schema_violation"
    assert f("something else") == "aborted_validity_refused"
    for r in ("aborted_validity_degenerate", "aborted_validity_refused"):
        assert r.startswith(wr._ABANDON_RESULT_PREFIXES)
