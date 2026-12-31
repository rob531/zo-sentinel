"""mcp_verdict_edit_log: a record of each change made through the verdict update route

WHY
---
PUT /servers/{id}/verdict changes a registry row in place and left nothing behind to say who made
the change, when, or what the row said before. This table holds one row per change:

  server_id    registry server_id
  user_id      the signed-in user who made the change
  org_id       that user's organisation at the time
  old_values   verdict, verdict_reasoning, confidence, risk_tier, trust_score before
  new_values   the same fields after
  edited_at    when

Writer: server_verdict_router, in the same transaction as the change. No page, tier or score reads
it. Additive, EXPAND-ONLY, starts empty. The app role may read and append, never update or delete.
Rollback: DROP TABLE mcp_verdict_edit_log (after the app is rolled back).
"""
from alembic import op
import sqlalchemy as sa

revision = "0024_verdict_edit_log"
down_revision = "0023_twin_source_insert_grant"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("mcp_verdict_edit_log"):
        op.create_table(
            "mcp_verdict_edit_log",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column("server_id", sa.String(128), nullable=False),
            sa.Column("user_id", sa.String(64), nullable=False),
            sa.Column("org_id", sa.String(64), nullable=True),
            sa.Column("old_values", sa.JSON(), nullable=True),
            sa.Column("new_values", sa.JSON(), nullable=True),
            sa.Column("edited_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index("ix_mcp_verdict_edit_log_server_id", "mcp_verdict_edit_log", ["server_id"])
        op.create_index("ix_mcp_verdict_edit_log_user_id", "mcp_verdict_edit_log", ["user_id"])
    if bind.dialect.name == "postgresql":
        # ONE literal string (the 0021 / 0023 pattern).
        op.execute(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mcplookup_app') THEN "
            "GRANT SELECT, INSERT ON mcp_verdict_edit_log TO mcplookup_app; "
            "GRANT USAGE, SELECT ON SEQUENCE mcp_verdict_edit_log_id_seq TO mcplookup_app; "
            "END IF; END $$;"
        )


def downgrade():
    insp = sa.inspect(op.get_bind())
    if insp.has_table("mcp_verdict_edit_log"):
        op.drop_table("mcp_verdict_edit_log")
