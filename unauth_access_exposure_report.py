"""unauth_access_exposure_report.py -- standalone report on unauthenticated-access
exposure across registered agent-protocol servers.

Reads the isolated live-probe table mcp_unauth_access (server_id, url,
unauth_access, source, updated_at) through the REAL app data layer
(app.db / app.models) and summarises WHERE unauthenticated access is observed:
how many servers, broken down by probe source and by exposure label, plus the
most-recently-updated server rows.

The computation lives in a PURE function (_build_report) so it is testable
without a database; the fetch uses the real app session helper. Read-only:
no writes, no network, no input().
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal, get_session  # noqa: F401  (real data-layer seam)
from app.models import McpUnauthAccess  # noqa: F401

MAX_ROWS = 100
UNKNOWN = "unknown"


def _norm_source(value: Any) -> str:
    if value is None:
        return UNKNOWN
    text = str(value).strip()
    return text or UNKNOWN


def _norm_unauth(value: Any) -> str:
    if value is None:
        return UNKNOWN
    text = str(value).strip()
    return text or UNKNOWN


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _sort_key(row: Dict[str, Any]):
    """Newest first; rows without a timestamp sort last."""
    stamp = row.get("updated_at")
    if stamp is None:
        return (0, "")
    try:
        return (1, -_to_epoch(stamp))
    except Exception:
        return (1, 0.0)


def _to_epoch(stamp: Any) -> float:
    if isinstance(stamp, datetime):
        dt = stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    return 0.0


def _build_report(rows: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Pure computation: rows -> the report dict."""
    normalised: List[Dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        server_id = str(row.get("server_id") or "").strip()
        if not server_id:
            continue
        normalised.append({
            "server_id": server_id,
            "url": row.get("url"),
            "source": _norm_source(row.get("source")),
            "unauth_access": _norm_unauth(row.get("unauth_access")),
            "updated_at": _iso(row.get("updated_at")),
        })

    total = len(normalised)

    source_counts: Dict[str, int] = {}
    unauth_counts: Dict[str, int] = {}
    for row in normalised:
        source_counts[row["source"]] = source_counts.get(row["source"], 0) + 1
        unauth_counts[row["unauth_access"]] = unauth_counts.get(row["unauth_access"], 0) + 1

    by_source = [
        {
            "source": source,
            "servers": count,
            "share": round(count / total, 4) if total else 0.0,
        }
        for source, count in sorted(source_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    by_unauth_access = [
        {"unauth_access": label, "servers": count}
        for label, count in sorted(unauth_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    ordered = sorted(normalised, key=_sort_key)[:MAX_ROWS]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_servers": total,
        "by_source": by_source,
        "by_unauth_access": by_unauth_access,
        "unauth_servers": [
            {
                "server_id": row["server_id"],
                "url": row["url"],
                "source": row["source"],
                "unauth_access": row["unauth_access"],
                "updated_at": row["updated_at"],
            }
            for row in ordered
        ],
    }


def fetch_rows(db: Session) -> List[Dict[str, Any]]:
    """Read the mcp_unauth_access rows (read-only)."""
    stmt = select(
        McpUnauthAccess.server_id,
        McpUnauthAccess.url,
        McpUnauthAccess.unauth_access,
        McpUnauthAccess.source,
        McpUnauthAccess.updated_at,
    )
    return [
        {
            "server_id": r[0],
            "url": r[1],
            "unauth_access": r[2],
            "source": r[3],
            "updated_at": r[4],
        }
        for r in db.execute(stmt).all()
    ]


def build_unauth_access_exposure_report(session: Optional[Session] = None) -> Dict[str, Any]:
    """Build the unauthenticated-access exposure report.

    Uses the supplied session when given, otherwise opens one through the app
    DB helper. Read-only.
    """
    if session is not None:
        return _build_report(fetch_rows(session))
    db = SessionLocal()
    try:
        rows = fetch_rows(db)
    finally:
        db.close()
    return _build_report(rows)


if __name__ == "__main__":  # self-test: real models, in-memory SQLite session
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    McpUnauthAccess.__table__.create(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpUnauthAccess(server_id="srv_a", url="https://a.example/mcp",
                          unauth_access="OPEN_EXEC", source="probe",
                          updated_at=datetime(2026, 1, 3, tzinfo=timezone.utc)))
    s.add(McpUnauthAccess(server_id="srv_b", url="https://b.example/mcp",
                          unauth_access="GATED", source="probe",
                          updated_at=datetime(2026, 1, 2, tzinfo=timezone.utc)))
    s.add(McpUnauthAccess(server_id="srv_c", url="https://c.example/mcp",
                          unauth_access="OPEN_EXEC", source="registry",
                          updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))
    s.commit()

    report = build_unauth_access_exposure_report(s)

    assert report["total_servers"] == 3, report
    assert report["generated_at"], report

    sources = {row["source"]: row for row in report["by_source"]}
    assert set(sources) == {"probe", "registry"}, report
    assert sources["probe"]["servers"] == 2, report
    assert sources["registry"]["servers"] == 1, report
    assert sources["probe"]["share"] == round(2 / 3, 4), report
    assert sources["registry"]["share"] == round(1 / 3, 4), report

    labels = {row["unauth_access"]: row["servers"] for row in report["by_unauth_access"]}
    assert labels == {"OPEN_EXEC": 2, "GATED": 1}, report

    assert len(report["unauth_servers"]) == 3, report
    assert [r["server_id"] for r in report["unauth_servers"]] == ["srv_a", "srv_b", "srv_c"], report
    assert report["unauth_servers"][0]["updated_at"].startswith("2026-01-03"), report
    assert report["unauth_servers"][0]["url"] == "https://a.example/mcp", report

    # edge case: empty table (fresh engine -> no rows)
    eng_empty = create_engine("sqlite://", connect_args={"check_same_thread": False},
                              poolclass=StaticPool)
    McpUnauthAccess.__table__.create(eng_empty)
    empty = build_unauth_access_exposure_report(sessionmaker(bind=eng_empty)())
    assert empty["total_servers"] == 0, empty
    assert empty["by_source"] == [] and empty["by_unauth_access"] == [], empty
    assert empty["unauth_servers"] == [], empty

    # edge case: row without a timestamp sorts last; cap at MAX_ROWS
    many = [{"server_id": f"s{i}", "url": None, "unauth_access": "OPEN",
             "source": "probe", "updated_at": None} for i in range(MAX_ROWS + 10)]
    capped = _build_report(many)
    assert capped["total_servers"] == MAX_ROWS + 10, capped
    assert len(capped["unauth_servers"]) == MAX_ROWS, capped
    assert all(r["updated_at"] is None for r in capped["unauth_servers"]), capped

    s.close()
    print("PASS")
