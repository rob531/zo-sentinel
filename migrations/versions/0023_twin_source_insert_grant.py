"""twin source tables: let the app role INSERT (the tower loader has no owner connection)

WHY
---
0022 created the four twin source tables and gave the app role SELECT only, on the stated
assumption that "the loader connects as the owner". Measured 2026-12-28 from the tower: the only
database credential the tower holds is the app role (mcplookup_app). The owner connection exists
only as a secret inside the app machine. So the loader (zo-fleet-tools twin_source_loader.py)
cannot write a row, and the four tables stay empty.

This grants INSERT, and nothing more, on those four tables to the app role: the same grant
0021 gives mcp_listing_history, whose feeder also runs from the tower as the app role. No UPDATE,
DELETE or TRUNCATE: rows can be added, never changed or removed, by that role. The loader only
ever runs INSERT ... ON CONFLICT DO NOTHING. Removing loaded rows stays an owner action.

No table, column, index or row is touched. No tier, score or public page reads these tables.
Rollback: `alembic downgrade 0022_twin_source_tables` (revokes the INSERT; rows already loaded stay).
"""
from alembic import op

revision = "0023_twin_source_insert_grant"
down_revision = "0022_twin_source_tables"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_bind().dialect.name == "postgresql":
        # ONE literal string (the 0021 / 0022 pattern), never built with % or a loop: the pre-fire
        # content grade can only read a literal.
        op.execute(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mcplookup_app') THEN "
            "GRANT INSERT ON mcp_tool_list_snapshots TO mcplookup_app; "
            "GRANT INSERT ON mcp_handshake_readings TO mcplookup_app; "
            "GRANT INSERT ON mcp_registry_events TO mcplookup_app; "
            "GRANT INSERT ON mcp_package_provenance TO mcplookup_app; "
            "GRANT USAGE, SELECT ON SEQUENCE mcp_tool_list_snapshots_id_seq TO mcplookup_app; "
            "GRANT USAGE, SELECT ON SEQUENCE mcp_handshake_readings_id_seq TO mcplookup_app; "
            "GRANT USAGE, SELECT ON SEQUENCE mcp_registry_events_id_seq TO mcplookup_app; "
            "GRANT USAGE, SELECT ON SEQUENCE mcp_package_provenance_id_seq TO mcplookup_app; "
            "END IF; END $$;"
        )


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mcplookup_app') THEN "
            "REVOKE INSERT ON mcp_tool_list_snapshots FROM mcplookup_app; "
            "REVOKE INSERT ON mcp_handshake_readings FROM mcplookup_app; "
            "REVOKE INSERT ON mcp_registry_events FROM mcplookup_app; "
            "REVOKE INSERT ON mcp_package_provenance FROM mcplookup_app; "
            "END IF; END $$;"
        )
