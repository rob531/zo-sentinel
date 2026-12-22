"""r11-42: every --apply run of apply_risk_tier_backfill leaves one line in <out>/runs.jsonl.

The hourly task's stdout/stderr are discarded (hidden_run, no redirect), so a crash read as
LastTaskResult=1 with no cause on disk. These tests pin: success, lock-skip and crash each append a
row with the right rc; the crash still raises; dry runs write nothing; a DSN in an error is redacted;
a failing log write never changes the outcome."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "rescore"))
sys.path.insert(0, str(ROOT))

import apply_risk_tier_backfill as B  # noqa: E402


def _rows(out):
    f = Path(out) / "runs.jsonl"
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def _argv(out, apply=True):
    a = ["--dsn-file", "x", "--since-hours", "3", "--json", "--out", str(out)]
    return a + (["--apply"] if apply else [])


def test_success_appends_rc0_report(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "run", lambda a: {"mode": "apply", "since_hours": 3.0, "rows_seen": 9,
                                             "changed": 2, "written": 2, "allowlist": ["v"]})
    assert B.main(_argv(tmp_path)) == 0
    (r,) = _rows(tmp_path)
    assert r["rc"] == 0 and r["report"]["written"] == 2 and "allowlist" not in r["report"]


def test_crash_appends_rc1_error_and_still_raises(tmp_path, monkeypatch):
    def boom(a):
        raise RuntimeError("could not connect postgresql://u:SECRETPW@h:1/db")
    monkeypatch.setattr(B, "run", boom)
    with pytest.raises(RuntimeError):
        B.main(_argv(tmp_path))
    (r,) = _rows(tmp_path)
    assert r["rc"] == 1 and "RuntimeError" in r["error"]
    assert "SECRETPW" not in r["error"] and "<redacted>" in r["error"]


def test_systemexit_code_recorded(tmp_path, monkeypatch):
    def fatal(a):
        raise SystemExit("FATAL: unparseable DSN")
    monkeypatch.setattr(B, "run", fatal)
    with pytest.raises(SystemExit):
        B.main(_argv(tmp_path))
    (r,) = _rows(tmp_path)
    assert r["rc"] == 1 and "unparseable" in r["error"]


def test_lock_skip_appends_rc0_skipped(tmp_path, monkeypatch):
    def busy(a):
        raise B.TierLockBusy("held")
    monkeypatch.setattr(B, "run", busy)
    assert B.main(_argv(tmp_path)) == 0
    (r,) = _rows(tmp_path)
    assert r["rc"] == 0 and r["report"]["mode"] == "skipped"


def test_dry_run_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "run", lambda a: {"mode": "dry-run"})
    assert B.main(_argv(tmp_path, apply=False)) == 0
    assert _rows(tmp_path) == []


def test_unwritable_log_does_not_change_outcome(tmp_path, monkeypatch):
    out = tmp_path / "f"
    out.write_text("not a dir")            # mkdir/open under a file fails
    monkeypatch.setattr(B, "run", lambda a: {"mode": "apply", "written": 0})
    assert B.main(_argv(out)) == 0


@pytest.mark.parametrize("secret", ["POSTGRESQL://u:SECRETPW@h:1/db", "postgresql+psycopg2://u:SECRETPW@h/db",
                                    "password=SECRETPW host=h", "Authorization: Bearer fo1_SECRETPW"])
def test_redaction_variants(tmp_path, monkeypatch, secret):
    def boom(a):
        raise RuntimeError("fail " + secret)
    monkeypatch.setattr(B, "run", boom)
    with pytest.raises(RuntimeError):
        B.main(_argv(tmp_path))
    (r,) = _rows(tmp_path)
    assert "SECRETPW" not in r["error"]


def test_long_error_keeps_cause(tmp_path, monkeypatch):
    def boom(a):
        raise RuntimeError("ROOTCAUSE " + "x" * 5000)
    monkeypatch.setattr(B, "run", boom)
    with pytest.raises(RuntimeError):
        B.main(_argv(tmp_path))
    (r,) = _rows(tmp_path)
    assert r["error"].startswith("RuntimeError: ROOTCAUSE")


def test_systemexit_bool_is_int(tmp_path, monkeypatch):
    def fatal(a):
        raise SystemExit(True)
    monkeypatch.setattr(B, "run", fatal)
    with pytest.raises(SystemExit):
        B.main(_argv(tmp_path))
    (r,) = _rows(tmp_path)
    assert r["rc"] == 1 and type(r["rc"]) is int


def test_record_survives_dead_stdout(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "run", lambda a: {"mode": "apply", "written": 3})
    def dead(*a, **k):
        raise BrokenPipeError
    monkeypatch.setattr("builtins.print", dead)
    with pytest.raises(BrokenPipeError):
        B.main(_argv(tmp_path))
    (r,) = _rows(tmp_path)
    assert r["rc"] == 0 and r["report"]["written"] == 3
