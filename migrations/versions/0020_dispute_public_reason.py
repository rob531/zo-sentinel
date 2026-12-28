"""mcp_score_disputes.public_reason: the reason for a decision, written for publication

WHY
---
The public dispute routes (/disputes/log, /disputes/{id}) must not return admin_note, which is a
reviewer's private note. Without a public field a decided dispute carries no reason a reader can
see. This adds one nullable text column that the reviewer fills when deciding
(POST /api/admin/disputes/{id}, field public_reason).

Additive, EXPAND-ONLY: one nullable column on a table of a few rows. Nothing reads it for a score.
Rollback: ALTER TABLE mcp_score_disputes DROP COLUMN public_reason (after the app is rolled back).
"""
from alembic import op
import sqlalchemy as sa

revision = "0020_dispute_public_reason"
down_revision = "0019_auth_observations"
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("mcp_score_disputes"):
        return
    if "public_reason" not in {c["name"] for c in insp.get_columns("mcp_score_disputes")}:
        op.add_column("mcp_score_disputes", sa.Column("public_reason", sa.Text(), nullable=True))


def downgrade():
    insp = sa.inspect(op.get_bind())
    if insp.has_table("mcp_score_disputes") and "public_reason" in {
            c["name"] for c in insp.get_columns("mcp_score_disputes")}:
        op.drop_column("mcp_score_disputes", "public_reason")
