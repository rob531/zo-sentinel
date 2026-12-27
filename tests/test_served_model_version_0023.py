"""r11-255 (FU-2153): migration 0023 adds mcp_server_registry.served_model_version (nullable,
expand-only) and apply_risk_tier_backfill --served-model-version writes it from the same served
pick as the tier. Poles: a write of the wrong model, a non-idempotent plan, a changed 8-column read
or a migration that touches anything else must fail here. The real-PostgreSQL pole is
D:/zo/runs/r11_255/poles.py (origin/main RED, fix 8/8 GREEN)."""
import importlib.util
import os
import pathlib

import pytest
import sqlalchemy as sa

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIG = ROOT / "migrations" / "versions" / "0023_served_model_version.py"
_spec = importlib.util.spec_from_file_location(
    "rescore_tier_backfill_0023", ROOT / "tools" / "rescore" / "apply_risk_tier_backfill.py")
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)

alembic = pytest.importorskip("alembic")
from alembic.migration import MigrationContext  # noqa: E402
from alembic.operations import Operations  # noqa: E402


def _mig(conn, fn):
    spec = importlib.util.spec_from_file_location("m0023", MIG)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with Operations.context(MigrationContext.configure(conn)):
        getattr(mod, fn)()
    return mod


def test_follows_0022_and_is_the_only_child():
    src = MIG.read_text(encoding="utf-8")
    assert 'down_revision = "0022_twin_source_tables"' in src
    kids = [p.name for p in MIG.parent.glob("*.py") if p != MIG
            and 'down_revision = "0022_twin_source_tables"' in p.read_text(encoding="utf-8")]
    assert kids == []


def test_upgrade_adds_one_nullable_column_and_keeps_rows_then_downgrade_removes_it():
    eng = sa.create_engine("sqlite://")
    with eng.connect() as c:
        c.execute(sa.text("CREATE TABLE mcp_server_registry (server_id TEXT PRIMARY KEY, risk_tier TEXT)"))
        c.execute(sa.text("INSERT INTO mcp_server_registry VALUES ('s1','HIGH'),('s2','LOW')"))
        c.commit()
        _mig(c, "upgrade")
        cols = {x["name"]: x for x in sa.inspect(c).get_columns("mcp_server_registry")}
        assert set(cols) == {"server_id", "risk_tier", "served_model_version"}
        assert cols["served_model_version"]["nullable"] is True
        assert cols["served_model_version"]["default"] is None
        rows = c.execute(sa.text("SELECT server_id, risk_tier, served_model_version FROM mcp_server_registry ORDER BY 1")).fetchall()
        assert [tuple(r) for r in rows] == [("s1", "HIGH", None), ("s2", "LOW", None)]
        _mig(c, "downgrade")
        assert {x["name"] for x in sa.inspect(c).get_columns("mcp_server_registry")} == {"server_id", "risk_tier"}


def row9(sid, mv, stored):
    return (sid, "n", "d", "https://github.com/a/b", "HIGH", mv, "HIGH", None, stored)


def test_plan_served_mv_writes_only_differences_and_null_pick():
    rows = [row9("a", "v5", None), row9("b", "v3.4", "v3.4"), row9("c", "v3.4", "v3.0"), row9("d", None, "v3.0")]
    assert B.plan_served_mv(rows) == [("a", None, "v5"), ("c", "v3.0", "v3.4"), ("d", "v3.0", None)]
    applied = {s: new for s, _, new in B.plan_served_mv(rows)}
    assert B.plan_served_mv([r[:8] + (applied.get(r[0], r[8]),) for r in rows]) == []   # idempotent


def test_eight_column_read_is_unchanged_and_nine_column_read_adds_only_the_column():
    assert B._select_sql(False) is B._SELECT
    assert "served_model_version" not in B._SELECT
    nine = B._select_sql(True)
    assert nine.replace(", served_model_version", "", 1).replace(", reg.served_model_version", "", 1) == B._SELECT


def test_rollback_sql_for_the_column():
    sql = B.rollback_sql([("a'b", None, "v5")], "served_model_version")
    assert ("SET served_model_version = NULL WHERE server_id = 'a''b' AND served_model_version "
            "IS NOT DISTINCT FROM 'v5'") in sql
    with pytest.raises(AssertionError):
        B.rollback_sql([], "risk_tier; DROP TABLE x")


def test_flag_is_opt_in():
    assert B.parse_args(["--dsn-file", "x"]).served_model_version is False
    assert B.parse_args(["--dsn-file", "x", "--served-model-version"]).served_model_version is True
