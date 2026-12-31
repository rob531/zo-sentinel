"""pg_trgm GIN index on ask_corpus_index.snippet -- accelerate the Ask-retrieval ILIKE scan.

ROOT CAUSE (the retrieval service already names this exact fix)
--------------------------------------------------------------
`ask_retrieval_service.retrieve()` selects candidate corpus rows with

    snippet ILIKE %needle%          -- OR-ed over the query needles
    ORDER BY match_count DESC, server_id
    LIMIT CAP

over the ~626k-row `ask_corpus_index`. A double-sided-wildcard ILIKE on an
UNINDEXED Text column is a full sequential scan on every /api/ask request
(~69s cold for a common needle, measured live 2026-12-02). The service's own
comment already names the cure:

    "A pg_trgm/tsvector index on snippet is the eventual throughput fix;
     this ordering is the correct one."

Those seq scans also pin a pooled connection for the whole scan and drive the
io-wait the prod DB VM (mcplookup-db) was thrashing on (vm health-check
CRITICAL, io-wait 5.73s/10s, 2026-12-03) -- so the index relieves BOTH the
/api/ask latency and the connection-pool / io pressure.

THE FIX (additive, non-destructive, EXPAND-ONLY / GREEN)
-------------------------------------------------------
A GIN trigram index on snippet:

    CREATE EXTENSION IF NOT EXISTS pg_trgm;
    CREATE INDEX ix_ask_corpus_snippet_trgm
        ON ask_corpus_index USING gin (snippet gin_trgm_ops);

Postgres can then satisfy `snippet ILIKE %needle%` from the trigram index
instead of a 626k-row seq scan. Additive: no column change, no data rewrite,
no lock on the hot path once pre-created CONCURRENTLY (below).

Ops note (council ruling 2026-07-03, see 0006_axis_score_indexes / 0014 / 0016)
-------------------------------------------------------------------------------
CREATE INDEX CONCURRENTLY cannot run inside alembic's transaction, and a hung
migration in Fly's release_command blocks the whole deploy. On PROD the
extension + index are therefore PRE-CREATED manually via `fly proxy` BEFORE the
deploy (one session):

    CREATE EXTENSION IF NOT EXISTS pg_trgm;
    CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_ask_corpus_snippet_trgm
        ON ask_corpus_index USING gin (snippet gin_trgm_ops);

so the in-transaction `CREATE INDEX IF NOT EXISTS` below is a no-op on prod (the
index already exists) and never takes a blocking lock. Postgres checks table
OWNERSHIP before the IF NOT EXISTS short-circuit (RangeVarCallbackOwnsRelation
runs at table lookup), so the app-role migration user fails on
CREATE INDEX IF NOT EXISTS even when the index already exists -- guard with an
explicit pg_indexes check, exactly as 0006/0016 do.

This index is postgres-only (gin_trgm_ops has no sqlite equivalent): on sqlite
(the CI/dev dialect, app/db.py) the whole upgrade is a no-op -- the ILIKE still
works unindexed at CI scale, so correctness does not depend on it.

Authority note (authority.json, 2026-09-01): prod_deploy_class_b is
PEER-CLEARABLE via _tools/peer_review.py when _tools/migration_content_class.py
reports GREEN (additive indexes only; RED or UNKNOWN migrations remain
FOREVER_HELD).

Additive and reversible -- no column change, EXPAND-ONLY / GREEN.
"""
from alembic import op

revision = "0017_ask_corpus_snippet_trgm"
down_revision = "0016_registry_facet_indexes"
branch_labels = None
depends_on = None

_INDEX = "ix_ask_corpus_snippet_trgm"


def upgrade():
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        # gin_trgm_ops is postgres-only; sqlite (CI/dev) runs the ILIKE
        # unindexed, which is correct (just slower) at CI scale.
        return
    # pg_trgm is a trusted extension (PG13+); IF NOT EXISTS is a no-op when the
    # fly-proxy pre-create already added it.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    # Ownership-safe checkfirst guard (0006/0016 idiom): the app-role migration
    # user cannot run CREATE INDEX IF NOT EXISTS against a table it does not own
    # even when the index already exists, so skip when pg_indexes already has it.
    exists = conn.exec_driver_sql(
        "SELECT 1 FROM pg_indexes WHERE indexname = %s", (_INDEX,)
    ).first()
    if exists:
        return
    op.execute(
        f"CREATE INDEX IF NOT EXISTS {_INDEX} "
        "ON ask_corpus_index USING gin (snippet gin_trgm_ops)"
    )


def downgrade():
    op.execute(f"DROP INDEX IF EXISTS {_INDEX}")
