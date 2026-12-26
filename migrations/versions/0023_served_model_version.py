"""registry served_model_version: the model whose axis rows each server is served at

WHY
---
Axis-filtered perspectives and facets resolve every `axis:` predicate at ONE global newest-row
model (v3.4 since 12-23), while each server is served at its own newest allowlisted model
(prod RO 2026-12-26: v5 223,943 / v3.0 156,624 / v3.4 81,305 / v6c 3,246). overall_risk=CRITICAL
lists 17,036 servers, 13,334 of them served at another model, against 23,297 served-CRITICAL.
A per-row correlated "newest model" subquery costs 35s+ for one count (no (server_id, scored_at)
index), so the reader needs the served model stored on the registry row (r11-231, FU-2153).

Additive, EXPAND-ONLY: one nullable column, no default, no backfill in this revision, no index.
NULL = "not yet written". The writer is tools/rescore/apply_risk_tier_backfill.py
--served-model-version (opt-in); nothing reads the column in this revision.
lock_timeout 10s (PostgreSQL only): a held table fails the release instead of stalling reads.
Rollback: `alembic downgrade 0022_twin_source_tables` (drops the column).
"""
from alembic import op
import sqlalchemy as sa

revision = "0023_served_model_version"
down_revision = "0022_twin_source_tables"
branch_labels = None
depends_on = None


def upgrade():
    # ADD COLUMN NULL (no default) is metadata-only, but it still needs a brief ACCESS EXCLUSIVE lock.
    # Fail the release fast instead of queueing every registry read behind a long-held reader.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '10s'")
    op.add_column("mcp_server_registry",
                  sa.Column("served_model_version", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("mcp_server_registry", "served_model_version")
