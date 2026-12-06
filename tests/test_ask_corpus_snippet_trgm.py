"""0017_ask_corpus_snippet_trgm adds a pg_trgm GIN index on ask_corpus_index.snippet.

The index is postgres-only (gin_trgm_ops has no sqlite equivalent), so unlike the
btree facet indexes in 0016 it CANNOT be asserted via a sqlite build. This test
pins the two things that CAN be checked without a live postgres:

  1. BEHAVIOUR on the CI/dev dialect (sqlite): upgrade() is a clean no-op -- it
     creates no index on ask_corpus_index and does not raise (the dialect guard
     returns early), downgrade() is a clean no-op, and both are idempotent. A
     refactor that dropped the `dialect.name != "postgresql"` guard would try to
     run `USING gin (... gin_trgm_ops)` against sqlite and fail here, not in CI.

  2. CONTENT of the postgres path: the migration source declares the extension,
     the exact table/column/opclass, and the index name, downgrade drops that
     same index, and it chains onto 0016. A refactor that pointed the index at
     the wrong column or opclass, or broke the alembic chain, fails CI not prod.

Content correctness as an EXPAND-ONLY / GREEN additive migration is additionally
graded by _tools/migration_content_class.py (the prod_deploy_class_b peer-clear
gate); this test is the behavioural + DDL-shape half.
"""
from __future__ import annotations

import importlib.util
import os

from sqlalchemy import create_engine, inspect

from app.db import Base
from app import models  # noqa: F401  -- register mappers so create_all builds the table

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIGRATION = os.path.join(
    REPO_ROOT, "migrations", "versions", "0017_ask_corpus_snippet_trgm.py"
)
INDEX_NAME = "ix_ask_corpus_snippet_trgm"


def _load_migration():
    spec = importlib.util.spec_from_file_location("m0017", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _indexes_on_corpus(engine):
    insp = inspect(engine)
    return {ix["name"]: list(ix["column_names"])
            for ix in insp.get_indexes("ask_corpus_index")}


def _run(engine, fn):
    """Stand up an alembic MigrationContext + Operations proxy around a live
    transaction so op.get_bind()/op.execute resolve, mirroring 0016's harness."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            fn()


def test_upgrade_is_a_clean_noop_on_sqlite(tmp_path):
    """On the CI/dev sqlite dialect the postgres-only index is skipped: no index
    lands on ask_corpus_index, upgrade()/downgrade() do not raise, and a second
    upgrade() (idempotency) is still a no-op."""
    db_path = tmp_path / "t.db"
    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    mod = _load_migration()

    before = set(_indexes_on_corpus(engine))
    _run(engine, mod.upgrade)
    _run(engine, mod.upgrade)  # second pass must still be a no-op, not an error
    after = set(_indexes_on_corpus(engine))
    assert INDEX_NAME not in after, "trgm index must NOT be created on sqlite"
    assert after == before, "sqlite upgrade must add no index at all"

    _run(engine, mod.downgrade)  # downgrade no-op must not raise either


def test_migration_declares_the_trgm_index_on_the_right_column(tmp_path):
    """DDL shape guard: the source must create the pg_trgm extension and a GIN
    trigram index on ask_corpus_index(snippet), downgrade must drop that exact
    index, and the migration must chain onto 0016."""
    mod = _load_migration()
    assert mod.down_revision == "0016_registry_facet_indexes"
    assert mod.revision == "0017_ask_corpus_snippet_trgm"

    src = open(MIGRATION, encoding="utf-8").read()
    # upgrade half
    assert "CREATE EXTENSION IF NOT EXISTS pg_trgm" in src
    assert "ON ask_corpus_index USING gin (snippet gin_trgm_ops)" in src
    assert INDEX_NAME in src
    # ownership-safe checkfirst guard (0006/0016 idiom)
    assert "FROM pg_indexes WHERE indexname" in src
    # the index name is bound to the single _INDEX constant both halves use
    assert f'_INDEX = "{INDEX_NAME}"' in src
    # reversible: downgrade drops that same index (f-string over _INDEX)
    assert "DROP INDEX IF EXISTS {_INDEX}" in src
