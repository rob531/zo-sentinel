"""mcp_listing_history: a later harvest saw a server's listing differ from its registry row

WHY
---
A rating is read from a server's public listing (name, source, link, description). The importer
inserts a listing once and never updates it (ON CONFLICT DO NOTHING), so when a listing changes
nothing records it and the page cannot say the rating is out of date. This table holds each changed
state a harvest sees, so the page can say "the listing has changed since this was rated".

  server_id        registry server_id
  listing_sha256   SHA-256 of the changed listing (app/rating_explain.listing_fingerprint)
  name, registry_source, url, description   the changed listing as harvested
  changed_fields   which of name, url, description differ from the registry row
  lane             harvest lane that saw it
  observed_at      when it was seen

Writer: harvest/sprint_import.py. Reader: app/public_pages.load_public_view. Display only: no tier
or score reads it. Additive, EXPAND-ONLY, starts empty.
Rollback: DROP TABLE mcp_listing_history (after the app is rolled back).
"""
from alembic import op
import sqlalchemy as sa

revision = "0021_listing_history"
down_revision = "0020_dispute_public_reason"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("mcp_listing_history"):
        _create()
    if bind.dialect.name == "postgresql":
        # Same pattern as server_identity (0018): the app reads; the tower importer may connect
        # with either the owner or the app DSN, so the app role may append. No UPDATE or DELETE.
        op.execute(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mcplookup_app') THEN "
            "GRANT SELECT, INSERT ON mcp_listing_history TO mcplookup_app; "
            "GRANT USAGE, SELECT ON SEQUENCE mcp_listing_history_id_seq TO mcplookup_app; "
            "END IF; END $$;"
        )


def _create():
    op.create_table(
        "mcp_listing_history",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("server_id", sa.String(128), nullable=False),
        sa.Column("listing_sha256", sa.String(64), nullable=False),
        sa.Column("name", sa.String(512), nullable=True),
        sa.Column("registry_source", sa.String(64), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("changed_fields", sa.String(64), nullable=True),
        sa.Column("lane", sa.String(32), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("server_id", "listing_sha256", name="uq_listing_history_state"),
    )
    op.create_index("ix_mcp_listing_history_server_id", "mcp_listing_history", ["server_id"])


def downgrade():
    insp = sa.inspect(op.get_bind())
    if insp.has_table("mcp_listing_history"):
        op.drop_table("mcp_listing_history")
