"""server_registry_url_shape_report.py -- read-only URL shape profile of the MCP
server registry.

Profiles the shape of the `url` values held in `mcp_server_registry`: how many
entries carry no URL at all, how many use http vs https, and which entries use a
non-standard scheme (ftp, ws, file, ...). Read-only: SELECTs only, no writes, no
network, no import-time side effects.

Real data layer: reads the app table `mcp_server_registry` through the app's own
SQLAlchemy session (`from app.db import get_session`) and model
(`from app.models import McpServerRegistry`). Risk tiers surfaced to analysts are
passed through the repo's trust-gating override so official publishers are not
shown as false HIGH/CRITICAL.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry
from trust_gating_override import trust_gate

# Standard web schemes. Anything else (ftp, ws, wss, file, git+https, ...) is
# reported as a non-standard scheme.
STANDARD_SCHEMES = ("http", "https")

SELECT_SQL = (
    "SELECT server_id, name, url, registry_source, risk_tier, verdict, last_seen "
    "FROM mcp_server_registry"
)

router = APIRouter(prefix="/api/registry", tags=["registry"])


# ---------------------------------------------------------------- helpers


def _scheme_of(url: Any) -> str:
    """Lower-cased URL scheme, or "" when the URL is absent/empty/scheme-less.

    Tolerant by design: None, non-strings and malformed values never raise.
    """
    if url is None:
        return ""
    try:
        raw = str(url).strip()
    except Exception:
        return ""
    if not raw:
        return ""
    try:
        scheme = urlsplit(raw).scheme or ""
    except ValueError:
        scheme = ""
    return scheme.lower()


def _published_tier(url: Any, name: Any, tier: Any) -> str:
    """Risk tier as published to analysts (trust-gated)."""
    if not tier:
        return "unknown"
    raw = str(tier)
    try:
        gate = trust_gate(url if isinstance(url, str) else None,
                          name if isinstance(name, str) else None,
                          {"overall_risk": raw})
        published = gate.get("published_overall_risk")
    except Exception:
        return raw
    if not published or published == "UNKNOWN":
        return raw
    return str(published)


def _fetch_rows(conn: Any) -> List[Dict[str, Any]]:
    """Read the registry rows from a SQLAlchemy Session or a DB-API connection."""
    if isinstance(conn, Session) or (hasattr(conn, "execute") and not hasattr(conn, "cursor")):
        rows = conn.execute(text(SELECT_SQL)).mappings().all()
        return [dict(r) for r in rows]
    cursor = conn.execute(SELECT_SQL)
    cols = [d[0] for d in cursor.description]
    return [dict(zip(cols, row)) for row in cursor.fetchall()]


# ---------------------------------------------------------------- report


def build_url_shape_report(conn: Any) -> Dict[str, Any]:
    """Profile the URL shape of the MCP server registry.

    conn: a SQLAlchemy Session (the app's `get_session()`) or a DB-API
    connection (e.g. sqlite3) exposing `mcp_server_registry`.
    """
    rows = _fetch_rows(conn)

    scheme_counts: Counter = Counter()
    by_source: Dict[str, Dict[str, int]] = defaultdict(lambda: {"total": 0, "missing_url": 0})
    tier_by_scheme: Dict[str, Counter] = defaultdict(Counter)
    non_standard: List[Dict[str, str]] = []
    missing_url = 0
    total = 0

    for row in rows:
        total += 1
        url = row.get("url")
        server_id = row.get("server_id")
        name = row.get("name")
        source = row.get("registry_source") or ""
        tier = row.get("risk_tier")
        scheme = _scheme_of(url)

        is_missing = not isinstance(url, str) or not url.strip()
        if is_missing:
            missing_url += 1
            scheme = ""

        scheme_counts[scheme] += 1

        src = by_source[source]
        src["total"] += 1
        if is_missing:
            src["missing_url"] += 1

        tier_by_scheme[scheme][_published_tier(url, name, tier)] += 1

        if scheme and scheme not in STANDARD_SCHEMES:
            non_standard.append({
                "server_id": str(server_id or ""),
                "scheme": scheme,
                "url": str(url or ""),
            })

    return {
        "total_servers": total,
        "missing_url": missing_url,
        "scheme_counts": {k: int(v) for k, v in sorted(scheme_counts.items())},
        "non_standard_scheme_servers": non_standard,
        "by_registry_source": {k: {"total": int(v["total"]), "missing_url": int(v["missing_url"])}
                               for k, v in sorted(by_source.items())},
        "risk_tier_by_scheme": {scheme: dict(sorted(counter.items()))
                                for scheme, counter in sorted(tier_by_scheme.items())},
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def summarize(report: Dict[str, Any]) -> List[str]:
    """Human-readable lines describing a URL shape report."""
    lines: List[str] = []
    total = int(report.get("total_servers") or 0)
    missing = int(report.get("missing_url") or 0)
    lines.append(f"total servers: {total}")
    lines.append(f"servers with no URL: {missing}")

    scheme_counts = report.get("scheme_counts") or {}
    for scheme, count in sorted(scheme_counts.items()):
        label = scheme or "(none)"
        lines.append(f"scheme {label}: {int(count)}")

    non_standard = report.get("non_standard_scheme_servers") or []
    lines.append(f"non-standard scheme entries: {len(non_standard)}")
    for entry in non_standard:
        lines.append(f"  - {entry.get('server_id', '')} [{entry.get('scheme', '')}] "
                     f"{entry.get('url', '')}")

    by_source = report.get("by_registry_source") or {}
    for source, stats in sorted(by_source.items()):
        lines.append(f"source {source or '(none)':}: total={int(stats.get('total', 0))} "
                     f"missing_url={int(stats.get('missing_url', 0))}")

    tier_by_scheme = report.get("risk_tier_by_scheme") or {}
    for scheme, tiers in sorted(tier_by_scheme.items()):
        rendered = ", ".join(f"{tier}={int(count)}" for tier, count in sorted(tiers.items()))
        lines.append(f"risk tiers for scheme {scheme or '(none)'}: {rendered}")

    lines.append(f"generated_at: {report.get('generated_at', '')}")
    return lines


# ---------------------------------------------------------------- api


class NonStandardSchemeServer(BaseModel):
    server_id: str
    scheme: str
    url: str


class UrlShapeReport(BaseModel):
    total_servers: int
    missing_url: int
    scheme_counts: Dict[str, int]
    non_standard_scheme_servers: List[NonStandardSchemeServer]
    by_registry_source: Dict[str, Dict[str, int]]
    risk_tier_by_scheme: Dict[str, Dict[str, int]]
    generated_at: str


@router.get("/url-shape", response_model=UrlShapeReport)
def get_url_shape_report(db: Session = Depends(get_session)) -> UrlShapeReport:
    """URL shape profile of mcp_server_registry (read-only)."""
    report = build_url_shape_report(db)
    return UrlShapeReport(**report)


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite via dependency override
    import sqlite3

    # --- 1. DB-API path (sqlite3 in-memory), per the acceptance criteria ---
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE mcp_server_registry ("
        "server_id TEXT PRIMARY KEY, name TEXT, url TEXT, registry_source TEXT, "
        "risk_tier TEXT, verdict TEXT, last_seen TEXT)"
    )
    conn.executemany(
        "INSERT INTO mcp_server_registry "
        "(server_id, name, url, registry_source, risk_tier, verdict, last_seen) "
        "VALUES (?,?,?,?,?,?,?)",
        [
            ("srv_null", "No URL MCP", None, "github", "MEDIUM", "scored", None),
            ("srv_a", "A MCP", "https://a.example", "github", "LOW", "scored", None),
            ("srv_b", "B MCP", "http://b.example", "github", "LOW", "scored", None),
            ("srv_c", "C MCP", "ftp://c.example", "github", "LOW", "scored", None),
            ("srv_d", "D MCP", "https://d.example", "github", "HIGH", "scored", None),
        ],
    )
    report = build_url_shape_report(conn)
    assert report["total_servers"] == 5, report
    assert report["missing_url"] == 1, report
    assert report["scheme_counts"]["https"] == 2, report
    assert report["scheme_counts"]["http"] == 1, report
    assert len(report["non_standard_scheme_servers"]) == 1, report
    assert report["non_standard_scheme_servers"][0]["scheme"] == "ftp", report
    assert report["by_registry_source"]["github"]["total"] == 5, report
    assert report["by_registry_source"]["github"]["missing_url"] == 1, report
    assert report["risk_tier_by_scheme"]["https"]["HIGH"] == 1, report
    assert isinstance(report["generated_at"], str) and report["generated_at"], report
    lines = summarize(report)
    assert isinstance(lines, list) and lines and all(isinstance(x, str) for x in lines), lines

    # --- 2. edge case: empty registry + malformed URL ---
    empty_conn = sqlite3.connect(":memory:")
    empty_conn.execute(
        "CREATE TABLE mcp_server_registry ("
        "server_id TEXT PRIMARY KEY, name TEXT, url TEXT, registry_source TEXT, "
        "risk_tier TEXT, verdict TEXT, last_seen TEXT)"
    )
    empty_report = build_url_shape_report(empty_conn)
    assert empty_report["total_servers"] == 0, empty_report
    assert empty_report["missing_url"] == 0, empty_report
    assert empty_report["scheme_counts"] == {}, empty_report
    assert summarize(empty_report)

    bad_conn = sqlite3.connect(":memory:")
    bad_conn.execute(
        "CREATE TABLE mcp_server_registry ("
        "server_id TEXT PRIMARY KEY, name TEXT, url TEXT, registry_source TEXT, "
        "risk_tier TEXT, verdict TEXT, last_seen TEXT)"
    )
    bad_conn.execute(
        "INSERT INTO mcp_server_registry (server_id, name, url) VALUES ('x', 'X', 'http://[bad')"
    )
    bad_report = build_url_shape_report(bad_conn)
    assert bad_report["total_servers"] == 1, bad_report
    assert bad_report["missing_url"] == 0, bad_report
    conn.close()
    empty_conn.close()
    bad_conn.close()

    # --- 3. FastAPI path over the real app session (dependency override) ---
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpServerRegistry(server_id="srv_api_null", name="No URL MCP", url=None,
                            registry_source="github", risk_tier="MEDIUM"))
    s.add(McpServerRegistry(server_id="srv_api_a", name="A MCP",
                            url="https://a.example", registry_source="github",
                            risk_tier="LOW"))
    s.commit()
    s.close()

    app = FastAPI()
    app.include_router(router)

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session
    client = TestClient(app)
    resp = client.get("/api/registry/url-shape")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total_servers"] == 2, body
    assert body["missing_url"] == 1, body
    assert body["scheme_counts"]["https"] == 1, body
    assert body["non_standard_scheme_servers"] == [], body
    assert body["by_registry_source"]["github"]["total"] == 2, body
    assert summarize(body)

    print("PASS")
