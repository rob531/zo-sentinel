"""The boot scripts must not delete DuckDB's .wal: after a crash it holds committed
writes that have not been checkpointed into the database file yet."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("script", ["ops/host/go.sh", "tower/go.sh"])
def test_boot_never_removes_the_wal(script):
    lines = (ROOT / script).read_text(encoding="utf-8").splitlines()
    code = [ln for ln in lines if not ln.lstrip().startswith("#")]
    assert any('rm -f "${DB_PATH}.lock"' in ln for ln in code)
    assert not [ln for ln in code if ".wal" in ln]
