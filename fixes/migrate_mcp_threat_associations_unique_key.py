#!/usr/bin/env python3
"""Give mcp_threat_associations its key: PRIMARY KEY (id), a `source` column and
UNIQUE (server_id, threat_type, source).

Replaces fix_mcp_threat_associations_conflict_2026-12-25.py, whose rebuild step
renamed the live table. DuckDB refuses to rename a table that has indexes
("Cannot alter entry ... because there are entries that depend on it"), and the
live table has idx_threats_server and idx_threats_severity, so that script could
only roll back. This one copies the rows to an archive table, drops the old
table with its indexes, and builds the new one in a single transaction.

Modes (the default changes nothing):
    (no flag)   read-only report through write_service (:8772)
    --apply     offline rebuild; write_service must be stopped
    --revert    offline; put the newest archive table back as the live table

Both offline modes refuse to run while anything listens on :8772, and --apply
copies the database file first unless --no-file-backup is given.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PROD_DB = Path("/home/workspace/Datasets/zo-mesh/data.duckdb")
DB_PATH = Path(os.environ.get("ZO_DB_PATH", str(PROD_DB)))
QUERY_URL = "http://127.0.0.1:8772/query"
PORT = 8772
TABLE = "mcp_threat_associations"
OLD_COLUMNS = {"id", "server_id", "threat_type", "evidence", "severity", "reported_at"}
NEW_COLUMNS = OLD_COLUMNS | {"source"}

NEW_DDL = f"""CREATE TABLE {TABLE} (
    id BIGINT PRIMARY KEY DEFAULT nextval('seq_threat_id'),
    server_id VARCHAR NOT NULL,
    threat_type VARCHAR NOT NULL,
    severity VARCHAR,
    evidence TEXT,
    source VARCHAR NOT NULL DEFAULT 'unknown',
    reported_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (server_id, threat_type, source)
)"""

# The table as it was before this migration, for --revert.
OLD_DDL = f"""CREATE TABLE {TABLE} (
    id BIGINT,
    server_id VARCHAR NOT NULL,
    threat_type VARCHAR,
    evidence TEXT,
    severity VARCHAR,
    reported_at TIMESTAMPTZ DEFAULT now()
)"""

# Rows written before `source` existed: the OSV ingestor is the only writer that
# uses the 'osv:<advisory>' threat_type form.
SOURCE_EXPR = "CASE WHEN lower(threat_type) LIKE 'osv:%' THEN 'osv' ELSE 'unknown' END"


def _duckdb():
    # pandas is installed on Zo but broken; DuckDB retries the import per bound value.
    sys.modules.setdefault("pandas", None)
    import duckdb
    return duckdb


def listening() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def query_service(sql: str):
    req = urllib.request.Request(
        QUERY_URL, data=json.dumps({"sql": sql}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")
    except Exception as e:  # service down
        return 0, repr(e)


def report() -> None:
    for name, sql in {
        "rows": f"SELECT COUNT(*) n, COUNT(DISTINCT server_id || '|' || COALESCE(threat_type,'')) pairs, MAX(id) max_id FROM {TABLE}",
        "columns": f"SELECT column_name, data_type, is_nullable, column_default FROM information_schema.columns WHERE table_name='{TABLE}' ORDER BY ordinal_position",
        "constraints": f"SELECT constraint_type, constraint_text FROM duckdb_constraints() WHERE table_name='{TABLE}'",
        "indexes": f"SELECT index_name FROM duckdb_indexes() WHERE table_name='{TABLE}'",
        "sequence": "SELECT sequence_name, last_value FROM duckdb_sequences() WHERE sequence_name='seq_threat_id'",
        "archives": f"SELECT table_name FROM information_schema.tables WHERE table_name LIKE '{TABLE}_archive_%' ORDER BY 1",
    }.items():
        status, result = query_service(sql)
        print(f"[{name}] HTTP {status}: {result}")


def _offline_guard() -> None:
    if DB_PATH == PROD_DB or os.environ.get("ZO_MIGRATION_SKIP_PORT_CHECK") != "1":
        if listening():
            raise SystemExit(f"ABORT: something is listening on :{PORT}. Stop write_service first.")
    if not DB_PATH.exists():
        raise SystemExit(f"ABORT: no database at {DB_PATH}")


def _columns(con, table: str) -> set:
    return {r[1] for r in con.execute(f"PRAGMA table_info('{table}')").fetchall()}


def _indexes(con, table: str) -> list:
    return con.execute(
        "SELECT index_name, sql FROM duckdb_indexes() WHERE table_name = ?", [table]).fetchall()


def apply(file_backup: bool) -> None:
    _offline_guard()
    duckdb = _duckdb()
    con = duckdb.connect(str(DB_PATH))
    try:
        cols = _columns(con, TABLE)
        if cols == NEW_COLUMNS and con.execute(
                "SELECT count(*) FROM duckdb_constraints() WHERE table_name=? "
                "AND constraint_type IN ('PRIMARY KEY','UNIQUE')", [TABLE]).fetchone()[0] >= 2:
            print("Already migrated: nothing to do.")
            return
        if cols != OLD_COLUMNS:
            raise SystemExit(f"ABORT: unexpected columns {sorted(cols)}")
        n, ids, distinct_ids, max_id, bad = con.execute(
            f"SELECT COUNT(*), COUNT(id), COUNT(DISTINCT id), COALESCE(MAX(id),0), "
            f"COUNT(*) FILTER (WHERE server_id IS NULL OR threat_type IS NULL) FROM {TABLE}").fetchone()
        if n != ids or n != distinct_ids or bad:
            raise SystemExit("ABORT: null or duplicate ids, or null keys. Needs a person.")
        seq = con.execute(
            "SELECT last_value FROM duckdb_sequences() WHERE sequence_name='seq_threat_id'").fetchone()
        if not seq or seq[0] is None or seq[0] < max_id:
            raise SystemExit("ABORT: seq_threat_id is missing or behind MAX(id).")
        keys = con.execute(
            f"SELECT COUNT(*) FROM (SELECT DISTINCT server_id, threat_type, {SOURCE_EXPR} FROM {TABLE})"
        ).fetchone()[0]
        old_indexes = _indexes(con, TABLE)
        con.execute("CHECKPOINT")
    finally:
        con.close()

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archive = f"{TABLE}_archive_{stamp}"
    if file_backup:
        backup = DB_PATH.with_name(f"{DB_PATH.name}.bak_threat_assoc_{stamp}")
        shutil.copy2(DB_PATH, backup)
        print(f"Database file backup: {backup}")

    con = duckdb.connect(str(DB_PATH))
    try:
        con.execute("BEGIN TRANSACTION")
        con.execute(f"CREATE TABLE {archive} AS SELECT * FROM {TABLE}")
        for name, _sql in old_indexes:
            con.execute(f'DROP INDEX "{name}"')
        con.execute(f"DROP TABLE {TABLE}")
        con.execute(NEW_DDL)
        con.execute(f"""INSERT INTO {TABLE} (id, server_id, threat_type, severity, evidence, source, reported_at)
            SELECT id, server_id, threat_type, severity, evidence, src, reported_at FROM (
                SELECT *, {SOURCE_EXPR} AS src, ROW_NUMBER() OVER (
                    PARTITION BY server_id, threat_type, {SOURCE_EXPR}
                    ORDER BY reported_at DESC NULLS LAST, id DESC) AS rn
                FROM {archive}) WHERE rn = 1""")
        con.execute(f"CREATE INDEX idx_threats_server ON {TABLE}(server_id)")
        con.execute(f"CREATE INDEX idx_threats_severity ON {TABLE}(severity)")
        copied = con.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
        archived = con.execute(f"SELECT COUNT(*) FROM {archive}").fetchone()[0]
        if archived != n or copied != keys:
            raise RuntimeError(f"validation failed: archived={archived}/{n} copied={copied}/{keys}")
        con.execute("COMMIT")
        con.execute("CHECKPOINT")
        print(f"Migrated: {n} rows kept in {archive}; {copied} keyed rows in {TABLE}.")
    except Exception:
        try:
            con.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        con.close()


def revert() -> None:
    _offline_guard()
    duckdb = _duckdb()
    con = duckdb.connect(str(DB_PATH))
    try:
        row = con.execute(
            "SELECT table_name FROM information_schema.tables "
            f"WHERE table_name LIKE '{TABLE}_archive_%' ORDER BY table_name DESC LIMIT 1").fetchone()
        if not row:
            raise SystemExit("ABORT: no archive table to revert to.")
        archive = row[0]
        if _columns(con, TABLE) != NEW_COLUMNS:
            raise SystemExit("ABORT: live table is not the migrated shape.")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        keep = f"{TABLE}_reverted_{stamp}"
        con.execute("BEGIN TRANSACTION")
        # Rows written after the migration are kept aside, not thrown away.
        con.execute(f"CREATE TABLE {keep} AS SELECT * FROM {TABLE}")
        for name, _sql in _indexes(con, TABLE):
            con.execute(f'DROP INDEX "{name}"')
        con.execute(f"DROP TABLE {TABLE}")
        con.execute(OLD_DDL)
        con.execute(f"INSERT INTO {TABLE} (id, server_id, threat_type, evidence, severity, reported_at) "
                    f"SELECT id, server_id, threat_type, evidence, severity, reported_at FROM {archive}")
        con.execute(f"CREATE INDEX idx_threats_server ON {TABLE}(server_id)")
        con.execute(f"CREATE INDEX idx_threats_severity ON {TABLE}(severity)")
        con.execute("COMMIT")
        con.execute("CHECKPOINT")
        n = con.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
        print(f"Reverted: {TABLE} rebuilt from {archive} ({n} rows); migrated rows kept in {keep}.")
    except Exception:
        try:
            con.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        con.close()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--apply", action="store_true")
    g.add_argument("--revert", action="store_true")
    p.add_argument("--no-file-backup", action="store_true")
    a = p.parse_args()
    if a.apply:
        apply(file_backup=not a.no_file_backup)
    elif a.revert:
        revert()
    else:
        report()


if __name__ == "__main__":
    main()
