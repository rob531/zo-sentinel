"""indexes for the public /mcp search_servers lookup on mcp_server_registry

ROOT CAUSE (measured read-only on prod 2026-12-07)
--------------------------------------------------
search_servers runs
    SELECT server_id, name, registry_source, url FROM mcp_server_registry
    WHERE url = :u OR name ILIKE :l ESCAPE '\' LIMIT :n
`url` has no index and a leading-wildcard ILIKE cannot use ix_mcp_registry_name
(a plain btree), so the planner seq-scans the 637k-row / 753 MB table. A query
that matches nothing reads every row: ~1.4 s warm and over 8 s cold, cut by the
3 s statement timeout while holding a pooled connection.

THE FIX (additive, non-destructive)
-----------------------------------
  * ix_registry_name_trgm  GIN (name gin_trgm_ops) -> ILIKE '%q%' becomes a
      bitmap index scan (pg_trgm 1.6 is already installed on prod).
  * ix_registry_url        btree (url)             -> the exact-URL arm.
Both arms indexed lets the planner use a BitmapOr instead of a seq scan.
Postgres only: SQLite (CI/dev) has no gin_trgm_ops, and its tables are tiny.

Ops note (same as 0006/0014/0016): the table is owned by mcplookup, not the app
role, and CONCURRENTLY cannot run inside alembic's transaction. On PROD each
index is PRE-CREATED by the table owner via `fly proxy` BEFORE the deploy:
  CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_registry_name_trgm
    ON mcp_server_registry USING gin (name gin_trgm_ops);
  CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_registry_url
    ON mcp_server_registry (url);
so the guarded path below is a no-op on prod and never takes a blocking lock.
If a CONCURRENTLY build fails it leaves an INVALID index: DROP INDEX
CONCURRENTLY it and re-run.

Additive and reversible: no column change, EXPAND-ONLY / GREEN.
"""
from alembic import op

revision = "0017_registry_search_indexes"
down_revision = "0016_registry_facet_indexes"
branch_labels = None
depends_on = None

_INDEXES = (
    ("ix_registry_name_trgm", "mcp_server_registry USING gin (name gin_trgm_ops)"),
    ("ix_registry_url", "mcp_server_registry (url)"),
)


def upgrade():
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        return
    for name, spec in _INDEXES:
        exists = conn.exec_driver_sql(
            "SELECT 1 FROM pg_indexes WHERE indexname = %s", (name,)
        ).first()
        if exists:
            continue
        if name == "ix_registry_name_trgm":
            op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {spec}")


def downgrade():
    if op.get_bind().dialect.name != "postgresql":
        return
    for name, _spec in _INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {name}")
