"""server_identity_canonicalization_report.py -- audit of the server_identity
canonicalization table.

Reports how many server listings resolve to a canonical id, how many remain
self-canonical, and which identity rules produce the most fan-in.

Read-only: no file writes, no DB writes, no network. The report is a plain
JSON-serialisable dict; main() prints it to stdout and returns 0.

Reads the REAL app data layer (app.db / app.models) -- no stubs.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_session, SessionLocal
from app.models import ServerIdentity

TOP_FANIN_LIMIT = 25
UNKNOWN = "UNKNOWN"


def _clean(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    stripped = str(value).strip()
    return stripped or None


def _collect(db: Session) -> List[Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]]:
    """(server_id, canonical_server_id, identity_class, rule) per identity row."""
    try:
        rows = db.execute(
            select(
                ServerIdentity.server_id,
                ServerIdentity.canonical_server_id,
                ServerIdentity.identity_class,
                ServerIdentity.rule,
            )
        ).all()
    except SQLAlchemyError:
        # table missing / unreadable -> empty report, never a crash
        return []
    return [(r[0], r[1], r[2], r[3]) for r in rows]


def build_canonicalization_report(db_session: Optional[Session] = None) -> Dict[str, Any]:
    """Canonicalization audit over server_identity (read-only)."""
    if db_session is not None:
        rows = _collect(db_session)
    else:
        gen = get_session()
        session = next(gen)
        try:
            rows = _collect(session)
        finally:
            gen.close()

    server_ids: set = set()
    class_servers: Dict[str, set] = {}
    rule_servers: Dict[str, set] = {}
    canonical_members: Dict[str, set] = {}
    fanout_servers: set = set()
    canonical_row_count = 0
    self_canonical_count = 0

    for server_id, canonical_id, identity_class, rule in rows:
        sid = _clean(server_id)
        if sid is None:
            continue
        server_ids.add(sid)

        class_servers.setdefault(_clean(identity_class) or UNKNOWN, set()).add(sid)
        rule_servers.setdefault(_clean(rule) or UNKNOWN, set()).add(sid)

        canon = _clean(canonical_id)
        if canon is None:
            continue
        if canon == sid:
            self_canonical_count += 1
            continue
        canonical_row_count += 1
        fanout_servers.add(sid)
        canonical_members.setdefault(canon, set()).add(sid)

    max_fanout = max((len(members) for members in canonical_members.values()), default=0)

    top_fanin = [
        {
            "canonical_server_id": canon,
            "member_count": len(members),
            "member_server_ids": sorted(members),
        }
        for canon, members in sorted(
            canonical_members.items(), key=lambda kv: (-len(kv[1]), kv[0])
        )
        if len(members) > 1
    ][:TOP_FANIN_LIMIT]

    by_identity_class = [
        {"identity_class": name, "server_count": len(members)}
        for name, members in sorted(class_servers.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]
    by_rule = [
        {"rule": name, "server_count": len(members)}
        for name, members in sorted(rule_servers.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "server_count": len(server_ids),
        "identity_row_count": len(rows),
        "canonical_row_count": canonical_row_count,
        "self_canonical_count": self_canonical_count,
        "fanout_servers": len(fanout_servers),
        "max_fanout": max_fanout,
        "by_identity_class": by_identity_class,
        "by_rule": by_rule,
        "top_fanin": top_fanin,
    }


def main(db_session: Optional[Session] = None) -> int:
    """Print the canonicalization report as JSON to stdout. Returns 0."""
    report = build_canonicalization_report(db_session)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite store
    import io
    import sys
    from contextlib import redirect_stdout

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    # server_identity carries an `id` column in the audited schema: a listing may
    # appear under more than one identity row, so server_id is NOT unique here.
    s.execute(text(
        "CREATE TABLE server_identity ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " server_id VARCHAR(128),"
        " base_key VARCHAR(700),"
        " identity_key VARCHAR(900),"
        " identity_class VARCHAR(32),"
        " canonical_server_id VARCHAR(128),"
        " rule VARCHAR(32),"
        " set_at DATETIME,"
        " updated_at DATETIME)"
    ))
    s.execute(text(
        "INSERT INTO server_identity"
        " (server_id, base_key, identity_key, identity_class, canonical_server_id, rule)"
        " VALUES (:server_id, :base_key, :identity_key, :identity_class,"
        " :canonical_server_id, :rule)"
    ), [
        {"server_id": "s1", "base_key": "b1", "identity_key": "k1",
         "identity_class": "primary", "canonical_server_id": "c1", "rule": "shared_host"},
        {"server_id": "s2", "base_key": "b2", "identity_key": "k2",
         "identity_class": "alias", "canonical_server_id": "c1", "rule": "shared_host"},
        {"server_id": "s3", "base_key": "b3", "identity_key": "k3",
         "identity_class": "alias", "canonical_server_id": "c1", "rule": "shared_host"},
        {"server_id": "s4", "base_key": "b4", "identity_key": "k4",
         "identity_class": "primary", "canonical_server_id": "s4", "rule": "exact"},
        {"server_id": "s3", "base_key": "b3b", "identity_key": "k3b",
         "identity_class": "alias", "canonical_server_id": None, "rule": "exact"},
    ])
    s.commit()

    report = build_canonicalization_report(s)
    assert report["server_count"] == 4, report
    assert report["identity_row_count"] == 5, report
    assert report["canonical_row_count"] == 3, report
    assert report["self_canonical_count"] == 1, report
    assert report["fanout_servers"] == 3, report
    assert report["max_fanout"] == 3, report
    assert report["top_fanin"], report
    assert report["top_fanin"][0]["canonical_server_id"] == "c1", report
    assert report["top_fanin"][0]["member_count"] == 3, report
    assert report["top_fanin"][0]["member_server_ids"] == ["s1", "s2", "s3"], report
    assert report["by_identity_class"], report
    assert report["by_rule"], report
    assert [c["server_count"] for c in report["by_identity_class"]] == \
        sorted((c["server_count"] for c in report["by_identity_class"]), reverse=True), report
    assert [c["server_count"] for c in report["by_rule"]] == \
        sorted((c["server_count"] for c in report["by_rule"]), reverse=True), report

    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = main(s)
    assert rc == 0, rc
    printed = json.loads(buf.getvalue())
    assert printed["identity_row_count"] == 5, printed

    # edge case: empty table -> zero-safe report
    s.execute(text("DELETE FROM server_identity"))
    s.commit()
    empty = build_canonicalization_report(s)
    assert empty["server_count"] == 0 and empty["identity_row_count"] == 0, empty
    assert empty["max_fanout"] == 0 and empty["top_fanin"] == [], empty

    s.close()
    print("PASS")
    sys.exit(0)
