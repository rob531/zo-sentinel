"""trust_synthesiser logging: size rotation + uncaught exceptions reach the log.

Context (2026-12-30): the daemon's stderr goes to /dev/null on Zo and its log
had grown to 241 MB unrotated. Runs the module in a subprocess with LOG_DIR
pointed at a temp dir so nothing touches /home/workspace.
"""
import pathlib
import subprocess
import sys
import textwrap

REPO = pathlib.Path(__file__).resolve().parents[1]


def _run(tmp_path, body):
    src = (REPO / "trust_synthesiser.py").read_text(encoding="utf-8")
    src = src.replace("LOG_DIR = '/home/workspace/zo_sentinel/logs'",
                      f"LOG_DIR = {str(tmp_path)!r}")
    src = src.replace("if __name__ == '__main__':\n    run()", textwrap.dedent(body))
    script = tmp_path / "ts_under_test.py"
    script.write_text(src, encoding="utf-8")
    return subprocess.run([sys.executable, str(script)], capture_output=True,
                          text=True, timeout=60)


def test_log_rotates_by_size(tmp_path):
    r = _run(tmp_path, """
        for h in logging.getLogger().handlers:
            if isinstance(h, logging.handlers.RotatingFileHandler):
                h.maxBytes = 2000
        for i in range(400):
            logger.info("line %d %s", i, "x" * 50)
    """)
    assert r.returncode == 0, r.stderr
    files = sorted(p.name for p in tmp_path.glob("trust_synthesiser.log*"))
    assert "trust_synthesiser.log" in files
    assert "trust_synthesiser.log.1" in files
    # never more than the live file + LOG_BACKUP_COUNT generations
    assert len(files) <= 6, files
    assert (tmp_path / "trust_synthesiser.log").stat().st_size <= 2000


def test_oversized_existing_log_is_rotated_not_lost(tmp_path):
    (tmp_path / "trust_synthesiser.log").write_text("old\n" * 1000)
    r = _run(tmp_path, """
        for h in logging.getLogger().handlers:
            if isinstance(h, logging.handlers.RotatingFileHandler):
                h.maxBytes = 2000
        logger.info("first line after deploy")
    """)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "trust_synthesiser.log.1").read_text().startswith("old\n")
    assert "first line after deploy" in (tmp_path / "trust_synthesiser.log").read_text()


def test_uncaught_exception_is_written_to_log(tmp_path):
    r = _run(tmp_path, """
        raise RuntimeError("boom-marker-7f3a")
    """)
    assert r.returncode != 0
    text = (tmp_path / "trust_synthesiser.log").read_text()
    assert "Uncaught exception" in text
    assert "boom-marker-7f3a" in text
    assert "Traceback" in text
