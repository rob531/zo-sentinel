"""twin source tables: tool lists, handshakes, registry events, package provenance

WHY
---
The twin prototypes (services drafted under factory intake twin_prototypes_20261224) answer
questions such as "what changed in this server's tools since it was approved" from probe files
that live only on the tower. The served database has no home for that data, so no builder
directive for those services can pass the "real tables only" rule. This adds the four homes.

  mcp_tool_list_snapshots   one row per (server_id, read_date, tool_name): the tool as read
  mcp_handshake_readings    one row per (server_id, read_date): initialize + tools/list answer
  mcp_registry_events       one row per (registry_name, version): a publish seen in a registry
  mcp_package_provenance    one row per (server_id, ecosystem, package): listing -> repo -> package

Additive, EXPAND-ONLY, all four start EMPTY. No existing table, column or index is touched. No
tier, score or public page reads these. No writer ships with this revision: the loader is a
separate change and connects as the owner, so the app role gets SELECT only.
Indexes are plain CREATE INDEX: the tables are created empty in the same transaction, so there is
nothing to lock and CONCURRENTLY (which cannot run inside this transaction) is not needed.
Rollback: `alembic downgrade 0021_listing_history`, or DROP TABLE on the four names.
"""
from alembic import op
import sqlalchemy as sa

revision = "0022_twin_source_tables"
down_revision = "0021_listing_history"
branch_labels = None
depends_on = None

TABLES = ("mcp_tool_list_snapshots", "mcp_handshake_readings", "mcp_registry_events",
          "mcp_package_provenance")


def _id():
    return sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True,
                     autoincrement=True)


def _seen(name="observed_at"):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def _create_tool_list_snapshots():
    op.create_table(
        "mcp_tool_list_snapshots", _id(),
        sa.Column("server_id", sa.String(128), nullable=False),
        sa.Column("read_date", sa.String(10), nullable=False),      # YYYY-MM-DD of the read
        sa.Column("tool_name", sa.String(256), nullable=False),
        sa.Column("title", sa.String(512), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("param_names", sa.JSON(), nullable=True),         # list of inputSchema property names
        sa.Column("annotations", sa.JSON(), nullable=True),         # readOnlyHint, destructiveHint, ...
        sa.Column("tool_sha256", sa.String(64), nullable=True),     # hash of the tool as read
        sa.Column("source", sa.String(64), nullable=True),          # which sweep produced the row
        _seen(),
        sa.UniqueConstraint("server_id", "read_date", "tool_name", name="uq_tool_list_snapshot"),
    )
    op.create_index("ix_mcp_tool_list_snapshots_server_id", "mcp_tool_list_snapshots", ["server_id"])
    op.create_index("ix_mcp_tool_list_snapshots_read_date", "mcp_tool_list_snapshots", ["read_date"])


def _create_handshake_readings():
    op.create_table(
        "mcp_handshake_readings", _id(),
        sa.Column("server_id", sa.String(128), nullable=False),
        sa.Column("read_date", sa.String(10), nullable=False),
        sa.Column("init_status", sa.Integer(), nullable=True),      # HTTP status of initialize
        sa.Column("tools_status", sa.Integer(), nullable=True),     # HTTP status of tools/list
        sa.Column("protocol_version", sa.String(32), nullable=True),
        sa.Column("server_name", sa.String(256), nullable=True),
        sa.Column("server_version", sa.String(128), nullable=True),
        sa.Column("instructions", sa.Text(), nullable=True),
        sa.Column("capabilities", sa.JSON(), nullable=True),
        sa.Column("www_auth", sa.Text(), nullable=True),            # WWW-Authenticate as answered
        sa.Column("tool_count", sa.Integer(), nullable=True),
        sa.Column("tools_sha256", sa.String(64), nullable=True),    # hash of the whole tool list
        sa.Column("source", sa.String(64), nullable=True),
        _seen(),
        sa.UniqueConstraint("server_id", "read_date", name="uq_handshake_reading"),
    )
    op.create_index("ix_mcp_handshake_readings_server_id", "mcp_handshake_readings", ["server_id"])
    op.create_index("ix_mcp_handshake_readings_read_date", "mcp_handshake_readings", ["read_date"])


def _create_registry_events():
    op.create_table(
        "mcp_registry_events", _id(),
        sa.Column("registry_name", sa.String(512), nullable=False),
        sa.Column("version", sa.String(128), nullable=False, server_default=""),
        sa.Column("server_id", sa.String(128), nullable=True),      # registry row, when matched
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("remote_host", sa.String(255), nullable=True),
        sa.Column("remote_path", sa.Text(), nullable=True),
        sa.Column("registry_type", sa.String(32), nullable=True),
        sa.Column("ecosystem", sa.String(32), nullable=True),
        sa.Column("package", sa.String(512), nullable=True),
        sa.Column("source", sa.String(64), nullable=True),
        _seen(),
        sa.UniqueConstraint("registry_name", "version", name="uq_registry_event"),
    )
    op.create_index("ix_mcp_registry_events_server_id", "mcp_registry_events", ["server_id"])
    op.create_index("ix_mcp_registry_events_remote_host", "mcp_registry_events", ["remote_host"])
    op.create_index("ix_mcp_registry_events_published_at", "mcp_registry_events", ["published_at"])


def _create_package_provenance():
    op.create_table(
        "mcp_package_provenance", _id(),
        sa.Column("server_id", sa.String(128), nullable=False),
        sa.Column("ecosystem", sa.String(32), nullable=False, server_default=""),
        sa.Column("package", sa.String(512), nullable=False, server_default=""),
        sa.Column("package_version", sa.String(128), nullable=True),
        sa.Column("listing_url", sa.Text(), nullable=True),
        sa.Column("repo_url", sa.Text(), nullable=True),
        sa.Column("attestation", sa.String(32), nullable=True),     # present / absent / unknown
        sa.Column("trail", sa.JSON(), nullable=True),               # the steps as followed
        sa.Column("source", sa.String(64), nullable=True),
        _seen("checked_at"),
        sa.UniqueConstraint("server_id", "ecosystem", "package", name="uq_package_provenance"),
    )
    op.create_index("ix_mcp_package_provenance_server_id", "mcp_package_provenance", ["server_id"])


_CREATE = {
    "mcp_tool_list_snapshots": _create_tool_list_snapshots,
    "mcp_handshake_readings": _create_handshake_readings,
    "mcp_registry_events": _create_registry_events,
    "mcp_package_provenance": _create_package_provenance,
}


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    for name in TABLES:
        if not insp.has_table(name):
            _CREATE[name]()
    if bind.dialect.name == "postgresql":
        # Read-only for the app. The loader connects as the owner.
        # ONE literal string (the 0021 pattern), never built with % or a loop: the pre-fire
        # content grade (_tools/migration_content_class.py) can only read a literal, and grades a
        # built string UNKNOWN, which holds the Class-B deploy that would carry this revision.
        op.execute(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mcplookup_app') THEN "
            "GRANT SELECT ON mcp_tool_list_snapshots TO mcplookup_app; "
            "GRANT SELECT ON mcp_handshake_readings TO mcplookup_app; "
            "GRANT SELECT ON mcp_registry_events TO mcplookup_app; "
            "GRANT SELECT ON mcp_package_provenance TO mcplookup_app; "
            "END IF; END $$;"
        )


def downgrade():
    insp = sa.inspect(op.get_bind())
    for name in reversed(TABLES):
        if insp.has_table(name):
            op.drop_table(name)
