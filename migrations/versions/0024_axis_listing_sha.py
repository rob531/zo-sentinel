"""mcp_llm_axis_scores.listing_sha256: the fingerprint of the listing the scorer read

WHY
---
A server page showed a fingerprint computed when the page was built, so a reader could not tell
which version of the listing a rating belongs to (app/rating_explain.py: "NOT stored at scoring
time yet"). The rescore import now stores, on each score row, the SHA-256 of the four listing
fields the scorer was given at export (tools/rescore/listing_fingerprint.py).

Additive, EXPAND-ONLY: one nullable column, no default, no backfill (a nullable add is a
catalog-only change in PostgreSQL, no table rewrite). Existing rows stay NULL = "not recorded".
Nothing reads it for a score or a tier; the page only displays it.
Rollback: ALTER TABLE mcp_llm_axis_scores DROP COLUMN listing_sha256 (after the app is rolled back).
"""
from alembic import op
import sqlalchemy as sa

revision = "0024_axis_listing_sha"
down_revision = "0023_twin_source_insert_grant"
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("mcp_llm_axis_scores"):
        return
    if "listing_sha256" not in {c["name"] for c in insp.get_columns("mcp_llm_axis_scores")}:
        op.add_column("mcp_llm_axis_scores", sa.Column("listing_sha256", sa.String(64), nullable=True))


def downgrade():
    insp = sa.inspect(op.get_bind())
    if insp.has_table("mcp_llm_axis_scores") and "listing_sha256" in {
            c["name"] for c in insp.get_columns("mcp_llm_axis_scores")}:
        op.drop_column("mcp_llm_axis_scores", "listing_sha256")
