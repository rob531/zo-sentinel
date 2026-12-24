"""GET /scoring/waves/summary reported zeros that no data supports (r11-109).

The route (root scoring_wave_summary_api.py) totals cadence_job_runs rows whose
job is `score_wave*` or `scoring_batch`. No shipped code writes a row with
either name. The only writer of cadence_job_runs, cadence_admin_api.py, writes
ask_corpus_drift, perspective_snapshots and the drift job. So on prod the route
answered `total_waves 0, servers_scored 0` on every call, while /freshness
reported 449413 scored rows. That is a control-(a) false zero: an unreadable
source served as a measured nothing.

Fix: unregister it from the spine and veto its staged twin (the #17750 / #17907
/ #17914 shape). These tests are a static census, so they do not depend on CI
mounting the spine.

Two poles: on origin/main the unregister and veto test fails (the spine mounts
`scoring_wave_summary_api` and no veto exists). The writer census passes on
both. It records why the route cannot be re-mounted as it stands: if a real
writer of these job names lands, it fails and asks for a re-review.
"""
import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
READER_JOBS = ("score_wave", "scoring_batch")
SKIP_DIRS = {"tests", "services/staged", ".git", ".venv", "ci-venv", ".ci-venv",
             "node_modules", "orphanage", "chairman", "_archive"}


def _shipped_py_files():
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT).as_posix()
        if any(rel == d or rel.startswith(d + "/") for d in SKIP_DIRS):
            continue
        if rel.startswith("wt-") or "/wt-" in rel:
            continue
        yield p, rel


def _main_guard_lines(tree):
    """Line ranges inside `if __name__ == "__main__":` blocks (self-tests)."""
    spans = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
                and isinstance(node.test.left, ast.Name) and node.test.left.id == "__name__"):
            spans.append((node.lineno, node.end_lineno))
    return spans


def _writes_reader_job(path):
    """CadenceJobRun(job=<literal naming a reader job>) outside a __main__ block."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    guards = _main_guard_lines(tree)
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", None)
        if name != "CadenceJobRun":
            continue
        for kw in node.keywords:
            if (kw.arg == "job" and isinstance(kw.value, ast.Constant)
                    and isinstance(kw.value.value, str)
                    and kw.value.value.startswith(READER_JOBS)
                    and not any(a <= node.lineno <= b for a, b in guards)):
                hits.append(node.lineno)
    return hits


def test_census_shape_self_check(tmp_path):
    """The census finds a planted writer and ignores one in a __main__ block."""
    planted = tmp_path / "w.py"
    planted.write_text(
        "from app.models import CadenceJobRun\n"
        "r = CadenceJobRun(job='score_wave_7', status='ok')\n"
        "if __name__ == '__main__':\n"
        "    CadenceJobRun(job='scoring_batch', status='ok')\n",
        encoding="utf-8")
    assert _writes_reader_job(planted) == [2]


def test_no_shipped_writer_of_the_reader_job_names():
    hits = {rel: lines for p, rel in _shipped_py_files() if (lines := _writes_reader_job(p))}
    assert not hits, (
        f"a shipped writer of {READER_JOBS} exists now: {hits}. Re-review r11-109: "
        "/scoring/waves/summary may be re-mountable once it answers UNKNOWN on no runs.")


def test_waves_summary_unregistered_and_twin_vetoed():
    from app import _spine_generated
    mounts = _spine_generated.SPINE_MOUNTS
    assert all(m["name"] != "scoring_wave_summary_api" for m in mounts)
    assert all(m["import_path"] != "scoring_wave_summary_api" for m in mounts)
    assert not (ROOT / "services/active/scoring_wave_summary_api/service.toml").exists()
    veto = ROOT / "services/staged/scoring_wave_summary/_veto.json"
    assert veto.exists()
    v = json.loads(veto.read_text(encoding="utf-8"))
    assert v.get("by") and "r11-109" in v["by"] and v.get("reason")
