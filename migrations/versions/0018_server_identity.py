"""server_identity: one canonical identity per server, aliases for every other listing

WHY
---
The registry holds one row per directory LISTING. The same server listed by
GitHub, Glama, PulseMCP, the official MCP Registry and its npm/PyPI package was
counted, paged, badged and sitemapped once per listing, and the copies could
show different tiers. 0010_canonical_family added a column filled once by a
backfill script that nothing kept current and nothing on the serving path read.

This table is the identity map the serving path reads:
  server_id            every registry row (PK)
  base_key             normalised repo (+ monorepo dir) / package / endpoint
  identity_key         the server identity (base_key, split for multi-package
                       repos, distinct names and mirrors -- tools/canonical/identity_rules.py)
  identity_class       single | merged | multi_package | distinct_name | mirror
  canonical_server_id  the listing whose assessment every member serves
  rule                 rules version that wrote the row

Kept OUT of mcp_server_registry on purpose: the registry is the tier thread's
write target (risk_tier resync), and a separate table rolls back without a
registry rewrite: create the IDENTITY_SYNC_OFF kill file on the tower, then
DELETE FROM server_identity (every id resolves to itself); app switch
IDENTITY_RESOLVE=0.

Writers: tools/canonical/identity_sync.py (importer hook + hourly).
Readers: app/identity.py (pages, badges, /mcp, sitemap, counts), as mcplookup_app.

Additive and reversible: new table only, EXPAND-ONLY / GREEN.
"""
from alembic import op
import sqlalchemy as sa

revision = "0018_server_identity"
down_revision = "0017_registry_search_indexes"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("server_identity"):
        op.create_table(
            "server_identity",
            sa.Column("server_id", sa.String(128), primary_key=True),
            sa.Column("base_key", sa.String(700), nullable=False),
            sa.Column("identity_key", sa.String(900), nullable=False),
            sa.Column("identity_class", sa.String(32), nullable=False),
            sa.Column("canonical_server_id", sa.String(128), nullable=False),
            sa.Column("rule", sa.String(32), nullable=False),
            sa.Column("set_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
        )
        op.create_index("ix_server_identity_base_key", "server_identity", ["base_key"])
        op.create_index("ix_server_identity_identity_key", "server_identity", ["identity_key"])
        op.create_index("ix_server_identity_canonical", "server_identity", ["canonical_server_id"])
    if bind.dialect.name == "postgresql":
        # Same grants as freshness_stats (0015): the app reads; the tower sync may
        # connect with either the owner or the app DSN, so the app role may write.
        op.execute(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mcplookup_app') THEN "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON server_identity TO mcplookup_app; "
            "END IF; END $$;"
        )


def downgrade():
    op.drop_table("server_identity")
