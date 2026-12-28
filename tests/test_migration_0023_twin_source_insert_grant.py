"""Migration 0023: INSERT only, on the four twin source tables only, for the app role only.
Both poles: a revision that also granted UPDATE/DELETE, touched another table, or changed any
table shape must fail these checks."""
import importlib.util
import pathlib
import re

import pytest
import sqlalchemy as sa

ROOT = pathlib.Path(__file__).resolve().parents[1]
PATH = ROOT / "migrations" / "versions" / "0023_twin_source_insert_grant.py"
SRC = PATH.read_text(encoding="utf-8")
CODE = SRC.split('"""', 2)[2]
UP, DOWN = CODE.split("def downgrade", 1)
NEW = ("mcp_tool_list_snapshots", "mcp_handshake_readings", "mcp_registry_events",
       "mcp_package_provenance")

alembic = pytest.importorskip("alembic")
from alembic.migration import MigrationContext  # noqa: E402
from alembic.operations import Operations  # noqa: E402


def test_follows_0022_and_is_the_only_child():
    assert 'down_revision = "0022_twin_source_tables"' in SRC
    others = [p.name for p in PATH.parent.glob("*.py")
              if p != PATH and '"0022_twin_source_tables"' in
              p.read_text(encoding="utf-8").split("down_revision", 1)[-1][:60]]
    assert others == []


def test_grants_insert_on_the_four_and_nothing_else():
    for t in NEW:
        assert UP.count("GRANT INSERT ON %s TO mcplookup_app; " % t) == 1, t
        assert UP.count("GRANT USAGE, SELECT ON SEQUENCE %s_id_seq TO mcplookup_app; " % t) == 1, t
    assert UP.count("GRANT") == 8
    targets = set(re.findall(r"GRANT INSERT ON (\w+)", UP))
    assert targets == set(NEW)
    for word in ("UPDATE", "DELETE", "TRUNCATE", "ALL", "create_table", "drop_table", "add_column",
                 "drop_column", "create_index", "drop_index", "ALTER"):
        assert word not in CODE, word
    assert re.findall(r"TO (\w+)", UP) == ["mcplookup_app"] * 8


def test_downgrade_revokes_exactly_what_upgrade_granted():
    for t in NEW:
        assert DOWN.count("REVOKE INSERT ON %s FROM mcplookup_app; " % t) == 1, t
    assert DOWN.count("REVOKE") == 4
    assert "GRANT" not in DOWN


def test_every_execute_is_one_literal_string():
    import ast
    calls = [n for n in ast.walk(ast.parse(SRC))
             if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "execute"]
    assert len(calls) == 2
    for c in calls:
        assert len(c.args) == 1 and isinstance(c.args[0], ast.Constant) and isinstance(c.args[0].value, str)


def test_no_op_off_postgres_and_changes_no_table():
    eng = sa.create_engine("sqlite://")
    with eng.connect() as c:
        c.execute(sa.text("CREATE TABLE mcp_handshake_readings (id INTEGER PRIMARY KEY, server_id TEXT)"))
        c.execute(sa.text("INSERT INTO mcp_handshake_readings VALUES (1, 's1')"))
        spec = importlib.util.spec_from_file_location("m0023", PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with Operations.context(MigrationContext.configure(c)):
            mod.upgrade()
            mod.downgrade()
        assert sa.inspect(c).get_table_names() == ["mcp_handshake_readings"]
        assert c.execute(sa.text("SELECT * FROM mcp_handshake_readings")).fetchall() == [(1, "s1")]
