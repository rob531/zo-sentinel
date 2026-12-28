"""Migration 0022 (twin source tables): additive, idempotent, reversible, and it leaves every
other table alone. Both poles: a migration that touched a serving table or shipped a writer grant
must fail these checks."""
import importlib.util
import pathlib

import pytest
import sqlalchemy as sa

ROOT = pathlib.Path(__file__).resolve().parents[1]
PATH = ROOT / "migrations" / "versions" / "0022_twin_source_tables.py"
SRC = PATH.read_text(encoding="utf-8")
NEW = ("mcp_tool_list_snapshots", "mcp_handshake_readings", "mcp_registry_events",
       "mcp_package_provenance")

alembic = pytest.importorskip("alembic")
from alembic.migration import MigrationContext  # noqa: E402
from alembic.operations import Operations  # noqa: E402


def _run(conn, fn_name):
    spec = importlib.util.spec_from_file_location("m0022", PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ctx = MigrationContext.configure(conn)
    with Operations.context(ctx):
        getattr(mod, fn_name)()
    return mod


@pytest.fixture()
def conn():
    eng = sa.create_engine("sqlite://")
    with eng.connect() as c:
        c.execute(sa.text("CREATE TABLE mcp_server_registry (server_id TEXT PRIMARY KEY, risk_tier TEXT)"))
        c.execute(sa.text("INSERT INTO mcp_server_registry VALUES ('s1', 'GREEN'), ('s2', 'RED')"))
        c.commit()
        yield c


def _snapshot(c):
    insp = sa.inspect(c)
    return {t: ([col["name"] for col in insp.get_columns(t)],
                sorted(i["name"] for i in insp.get_indexes(t)),
                c.execute(sa.text("SELECT * FROM %s ORDER BY 1" % t)).fetchall())
            for t in insp.get_table_names() if t not in NEW}


def test_follows_0021_and_is_the_only_child():
    assert 'down_revision = "0021_listing_history"' in SRC
    others = [p.name for p in PATH.parent.glob("*.py")
              if p != PATH and '"0021_listing_history"' in p.read_text(encoding="utf-8").split("down_revision", 1)[-1][:60]]
    assert others == []


def test_upgrade_creates_exactly_the_four_tables_empty(conn):
    before = _snapshot(conn)
    _run(conn, "upgrade")
    names = set(sa.inspect(conn).get_table_names())
    assert names == set(before) | set(NEW)
    for t in NEW:
        assert conn.execute(sa.text("SELECT count(*) FROM %s" % t)).scalar() == 0
    assert _snapshot(conn) == before          # the serving table: same columns, indexes, rows


def test_upgrade_twice_is_a_no_op(conn):
    _run(conn, "upgrade")
    conn.execute(sa.text("INSERT INTO mcp_handshake_readings (server_id, read_date) VALUES ('s1', '2026-12-23')"))
    _run(conn, "upgrade")                       # must not raise, must not recreate
    assert conn.execute(sa.text("SELECT count(*) FROM mcp_handshake_readings")).scalar() == 1


def test_partial_state_is_completed_not_rejected(conn):
    conn.execute(sa.text("CREATE TABLE mcp_registry_events (id INTEGER PRIMARY KEY, registry_name TEXT)"))
    _run(conn, "upgrade")
    assert set(NEW) <= set(sa.inspect(conn).get_table_names())


def test_downgrade_drops_only_the_four(conn):
    before = _snapshot(conn)
    _run(conn, "upgrade")
    _run(conn, "downgrade")
    assert set(sa.inspect(conn).get_table_names()) == set(before)
    assert _snapshot(conn) == before
    _run(conn, "downgrade")                     # second downgrade is also a no-op


def test_unique_keys_reject_a_duplicate_reading(conn):
    _run(conn, "upgrade")
    ins = "INSERT INTO mcp_tool_list_snapshots (server_id, read_date, tool_name) VALUES ('s1', '2026-12-22', 't')"
    conn.execute(sa.text(ins))
    with pytest.raises(sa.exc.IntegrityError):
        conn.execute(sa.text(ins))


def test_columns_match_the_models(conn):
    import ast
    _run(conn, "upgrade")
    tree = ast.parse((ROOT / "app" / "models.py").read_text(encoding="utf-8"))
    model_cols = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        tn = [n.value.value for n in node.body if isinstance(n, ast.Assign)
              and getattr(n.targets[0], "id", "") == "__tablename__"]
        if tn and tn[0] in NEW:
            model_cols[tn[0]] = [n.target.id for n in node.body if isinstance(n, ast.AnnAssign)]
    assert set(model_cols) == set(NEW)
    insp = sa.inspect(conn)
    for t in NEW:
        assert [c["name"] for c in insp.get_columns(t)] == model_cols[t], t


def test_source_touches_no_existing_table_and_grants_read_only():
    body = SRC.split("def _id", 1)[1]
    for word in ("mcp_server_registry", "mcp_llm_axis_scores", "alter_column", "add_column",
                 "drop_column", "drop_index", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "CONCURRENTLY"):
        assert word not in body, word
    assert SRC.count("op.create_table(") == 4
    assert body.count("GRANT") == 4
    for t in NEW:
        assert body.count("GRANT SELECT ON %s TO mcplookup_app; " % t) == 1, t
    assert body.count("op.drop_table(") == 1 and "has_table(name)" in body.split("def downgrade")[1]


def test_every_execute_is_one_literal_string():
    """The pre-fire content grade can only read a literal op.execute() argument; a string built
    with % / f-string / a variable grades UNKNOWN and holds the deploy carrying this revision."""
    import ast
    calls = [n for n in ast.walk(ast.parse(SRC)) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute) and n.func.attr == "execute"]
    assert calls, "expected the GRANT op.execute()"
    for c in calls:
        assert len(c.args) == 1 and isinstance(c.args[0], ast.Constant) and isinstance(c.args[0].value, str), \
            "op.execute() at line %d is not one literal string" % c.lineno
