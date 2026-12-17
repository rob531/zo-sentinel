"""mcp_auth_observations: what a remote MCP endpoint did on an unauthenticated handshake

WHY
---
The axis model never sees how a server handles sign-in, and listing claims are wrong more often
than right (docs/prereg/AUTH_OBSERVED_LABELS_20261217.md). This table holds the observed outcome
per endpoint from the passive sweep, so the public page can fill an UNKNOWN Access control label
from evidence (app/axis_evidence.py). Display only: tiers never read it.

  endpoint     normalised endpoint URL (scheme://host/path, no trailing slash, lowercase host) PK
  server_id    registry server_id the sweep probed for this endpoint
  outcome      open | oauth | static | unclear
  pkce_s256    authorization server advertises PKCE S256 (oauth only)
  observed_at  sweep time
  sweep        sweep id

Writer: tools/auth_obs/load_auth_observations.py. Reader: app/public_pages.load_public_view.
Rollback: DELETE FROM mcp_auth_observations, or AXIS_EVIDENCE_OVERLAY unset. Additive, EXPAND-ONLY.
"""
from alembic import op
import sqlalchemy as sa

revision = "0019_auth_observations"
down_revision = "0018_server_identity"
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("mcp_auth_observations"):
        op.create_table(
            "mcp_auth_observations",
            sa.Column("endpoint", sa.String(700), primary_key=True),
            sa.Column("server_id", sa.String(128), nullable=True),
            sa.Column("outcome", sa.String(16), nullable=False),
            sa.Column("pkce_s256", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("sweep", sa.String(64), nullable=False),
        )
        op.create_index("ix_mcp_auth_observations_server_id", "mcp_auth_observations", ["server_id"])


def downgrade():
    op.drop_table("mcp_auth_observations")
