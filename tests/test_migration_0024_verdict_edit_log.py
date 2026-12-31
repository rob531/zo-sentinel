"""Migration 0024: one new table, read + append only for the app role, and it matches the model."""
import importlib.util
import pathlib
import re

import pytest
import sqlalchemy as sa

ROOT = pathlib.Path(__file__).resolve().parents[1]
PATH = ROOT / "migrations" / "versions" / "0024_verdict_edit_log.py"
SRC = PATH.read_text(encoding="utf-8")
CODE = SRC.split('"""', 2)[2]
UP, DOWN = CODE.split("def downgrade", 1)
TABLE = "mcp_verdict_edit_log"

alembic = pytest.importorskip("alembic")
from alembic.migration import MigrationContext  # noqa: E402
from alembic.operations import Operations  # noqa: E402


def _mod():
    spec = importlib.util.spec_from_file_location("m0024", PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_follows_0023_and_is_the_only_child():
    assert 'down_revision = "0023_twin_source_insert_grant"' in SRC
    others = [p.name for p in PATH.parent.glob("*.py")
              if p != PATH and '"0023_twin_source_insert_grant"' in
              p.read_text(encoding="utf-8").split("down_revision", 1)[-1][:60]]
    assert others == []


def test_app_role_may_read_and_append_only():
    assert UP.count("GRANT") == 2
    assert "GRANT SELECT, INSERT ON %s TO mcplookup_app; " % TABLE in UP
    assert "GRANT USAGE, SELECT ON SEQUENCE %s_id_seq TO mcplookup_app; " % TABLE in UP
    assert re.findall(r"TO (\w+)", UP) == ["mcplookup_app"] * 2
    for word in ("UPDATE", "DELETE", "TRUNCATE", "ALL ", "add_column", "drop_column", "ALTER"):
        assert word not in CODE, word
    assert set(re.findall(r'create_table\(\s*"(\w+)"', UP)) == {TABLE}
    assert re.findall(r'drop_table\("(\w+)"\)', DOWN) == [TABLE]


def test_up_then_down_on_sqlite_and_shape_matches_model():
    from app.models import McpVerdictEditLog
    eng = sa.create_engine("sqlite://")
    m = _mod()
    with eng.begin() as conn:
        m.op = Operations(MigrationContext.configure(conn))
        m.upgrade()
        m.upgrade()                                   # idempotent
        cols = {c["name"] for c in sa.inspect(conn).get_columns(TABLE)}
        assert cols == {c.name for c in McpVerdictEditLog.__table__.columns}
        m.downgrade()
        assert not sa.inspect(conn).has_table(TABLE)
