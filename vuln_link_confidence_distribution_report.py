"""vuln_link_confidence_distribution_report.py -- distribution profile for vuln_links.

Standalone operator report (NO HTTP route). Profiles how advisory->server
linkages distribute across match-confidence buckets and match bases, so an
analyst can tell whether the linkage pipeline produces confident or
speculative matches.

Standalone report generator:
    build_confidence_distribution(buckets=None, db=None) -> dict
    by_match_basis(db=None) -> list[dict]
    render_text(result, basis_rows=None) -> str

Data access is READ-ONLY through the app SQLAlchemy session (app.db.get_session
+ app.models.VulnLink / VulnAdvisory). No writes, no network, no DELETE/DROP.
"""
from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink

DEFAULT_BUCKETS: Tuple[Tuple[float, float], ...] = (
    (0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01),
)

UNKNOWN_BASIS = "unknown"


def _row_get(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def _open_session() -> Tuple[Optional[Session], Any]:
    """Open a session from the app session factory (None if unavailable)."""
    try:
        gen = get_session()
        return next(gen), gen
    except Exception:
        return None, None


def _close_session(session: Optional[Session], gen: Any) -> None:
    if session is None:
        return
    try:
        session.close()
    except Exception:
        pass
    try:
        if gen is not None:
            gen.close()
    except Exception:
        pass


def fetch_rows(db: Session) -> List[Dict[str, Any]]:
    """Read vuln_links (LEFT JOIN vuln_advisories) into plain dicts. Read-only."""
    stmt = (
        select(
            VulnLink.id,
            VulnLink.advisory_id,
            VulnLink.server_id,
            VulnLink.match_basis,
            VulnLink.match_value,
            VulnLink.match_confidence,
            VulnLink.linked_at,
            VulnAdvisory.severity,
            VulnAdvisory.ecosystem,
            VulnAdvisory.published_at,
        )
        .select_from(VulnLink.__table__.outerjoin(
            VulnAdvisory.__table__, VulnLink.advisory_id == VulnAdvisory.id))
        .order_by(VulnLink.id)
    )
    rows = db.execute(stmt).mappings().all()
    out: List[Dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        conf = d.get("match_confidence")
        try:
            d["match_confidence"] = float(conf) if conf is not None else 0.0
        except (TypeError, ValueError):
            d["match_confidence"] = 0.0
        basis = d.get("match_basis")
        d["match_basis"] = str(basis) if basis else UNKNOWN_BASIS
        out.append(d)
    return out


def _count_unlinked_advisories(db: Session) -> int:
    """Advisories with no linkage at all."""
    stmt = (
        select(func.count())
        .select_from(VulnAdvisory.__table__.outerjoin(
            VulnLink.__table__, VulnLink.advisory_id == VulnAdvisory.id))
        .where(VulnLink.id.is_(None))
    )
    return int(db.execute(stmt).scalar() or 0)


def _normalize_buckets(buckets: Optional[Iterable[Sequence[float]]]) -> List[Tuple[float, float]]:
    if not buckets:
        return list(DEFAULT_BUCKETS)
    out: List[Tuple[float, float]] = []
    for b in buckets:
        try:
            lo = float(b[0])
            hi = float(b[1])
        except (TypeError, ValueError, IndexError):
            continue
        if hi < lo:
            lo, hi = hi, lo
        out.append((lo, hi))
    return out or list(DEFAULT_BUCKETS)


def _bucket_index(buckets: Sequence[Tuple[float, float]], value: float) -> int:
    for i, (lo, hi) in enumerate(buckets):
        if lo <= value < hi:
            return i
    if value < buckets[0][0]:
        return 0
    return len(buckets) - 1


def build_confidence_distribution(
    buckets: Optional[Iterable[Sequence[float]]] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """Bucket every link by match confidence.

    Returns {"buckets": [{"lower","upper","links","distinct_servers",
    "distinct_advisories"}], "total_links", "unlinked_advisories",
    "generated_at"}.
    """
    spec = _normalize_buckets(buckets)
    owned = db is None
    session = db
    gen = None
    if owned:
        session, gen = _open_session()
    try:
        if session is None:
            rows: List[Dict[str, Any]] = []
            unlinked = 0
        else:
            rows = fetch_rows(session)
            unlinked = _count_unlinked_advisories(session)
    finally:
        if owned:
            _close_session(session, gen)

    counts = [0] * len(spec)
    servers: List[set] = [set() for _ in spec]
    advisories: List[set] = [set() for _ in spec]
    for row in rows:
        conf = float(_row_get(row, "match_confidence", 0.0) or 0.0)
        idx = _bucket_index(spec, conf)
        counts[idx] += 1
        sid = _row_get(row, "server_id")
        aid = _row_get(row, "advisory_id")
        if sid:
            servers[idx].add(str(sid))
        if aid:
            advisories[idx].add(str(aid))

    out_buckets: List[Dict[str, Any]] = []
    for i, (lo, hi) in enumerate(spec):
        out_buckets.append({
            "lower": lo,
            "upper": hi,
            "links": counts[i],
            "distinct_servers": len(servers[i]),
            "distinct_advisories": len(advisories[i]),
        })

    return {
        "buckets": out_buckets,
        "total_links": len(rows),
        "unlinked_advisories": unlinked,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def by_match_basis(db: Optional[Session] = None) -> List[Dict[str, Any]]:
    """One row per distinct match basis: links, avg confidence, distinct servers."""
    owned = db is None
    session = db
    gen = None
    if owned:
        session, gen = _open_session()
    try:
        rows: List[Dict[str, Any]] = []
        if session is not None:
            rows = fetch_rows(session)
    finally:
        if owned:
            _close_session(session, gen)

    links: Counter = Counter()
    conf_sum: Dict[str, float] = defaultdict(float)
    servers: Dict[str, set] = defaultdict(set)
    for row in rows:
        basis = str(_row_get(row, "match_basis") or UNKNOWN_BASIS)
        conf = float(_row_get(row, "match_confidence", 0.0) or 0.0)
        links[basis] += 1
        conf_sum[basis] += conf
        sid = _row_get(row, "server_id")
        if sid:
            servers[basis].add(str(sid))

    out: List[Dict[str, Any]] = []
    for basis in sorted(links):
        n = links[basis]
        out.append({
            "match_basis": basis,
            "links": n,
            "avg_confidence": round(conf_sum[basis] / n, 4) if n else 0.0,
            "distinct_servers": len(servers[basis]),
        })
    return out


def render_text(result: Dict[str, Any],
                basis_rows: Optional[List[Dict[str, Any]]] = None) -> str:
    """Deterministic, sorted, ASCII-only report text."""
    result = result or {}
    buckets = list(result.get("buckets") or [])
    buckets.sort(key=lambda b: (float(b.get("lower", 0.0)), float(b.get("upper", 0.0))))

    lines: List[str] = []
    lines.append("Vuln Link Confidence Distribution")
    lines.append("")
    lines.append("Generated at: " + str(result.get("generated_at") or ""))
    lines.append("")
    lines.append("Total links: " + str(int(result.get("total_links") or 0)))
    lines.append("Unlinked advisories: " + str(int(result.get("unlinked_advisories") or 0)))
    lines.append("")
    lines.append("Confidence buckets")
    lines.append("")
    lines.append("lower | upper | links | servers | advisories")
    for b in buckets:
        lines.append("{lower} | {upper} | {links} | {servers} | {advisories}".format(
            lower=b.get("lower"), upper=b.get("upper"), links=b.get("links", 0),
            servers=b.get("distinct_servers", 0), advisories=b.get("distinct_advisories", 0)))
    if basis_rows:
        rows = sorted(basis_rows, key=lambda r: str(r.get("match_basis")))
        lines.append("")
        lines.append("Match basis")
        lines.append("")
        lines.append("match_basis | links | avg_confidence | servers")
        for r in rows:
            lines.append("{basis} | {links} | {avg} | {servers}".format(
                basis=r.get("match_basis"), links=r.get("links", 0),
                avg=r.get("avg_confidence", 0.0), servers=r.get("distinct_servers", 0)))
    return "\n".join(lines) + "\n"


def _self_test() -> None:
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import StaticPool

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE vuln_advisories (id VARCHAR(64) PRIMARY KEY, feed VARCHAR(16), "
            "summary TEXT, severity VARCHAR(16), ecosystem VARCHAR(32), package VARCHAR(256), "
            "affected_ranges JSON, aliases JSON, source_url TEXT, published_at DATETIME, "
            "fetched_at DATETIME, identities JSON, content_hash VARCHAR(32))"))
        conn.execute(text(
            "CREATE TABLE vuln_links (id INTEGER PRIMARY KEY, advisory_id VARCHAR(64), "
            "server_id VARCHAR(128), match_basis VARCHAR(32), match_value VARCHAR(256), "
            "match_confidence FLOAT, linked_at DATETIME)"))
        conn.execute(text(
            "INSERT INTO vuln_advisories (id, feed, source_url, severity, ecosystem) "
            "VALUES ('CVE-2026-0001','osv','https://osv.dev/CVE-2026-0001','HIGH','npm'),"
            "('CVE-2026-0002','ghsa','https://github.com/advisories/GHSA-0002','MEDIUM','npm'),"
            "('CVE-2026-0003','nvd','https://nvd.nist.gov/vuln/detail/CVE-2026-0003','LOW','PyPI'),"
            "('CVE-2026-0004','osv','https://osv.dev/CVE-2026-0004','LOW','npm')"))
        conn.execute(text(
            "INSERT INTO vuln_links (id, advisory_id, server_id, match_basis, match_value, "
            "match_confidence, linked_at) VALUES "
            "(1,'CVE-2026-0001','srv_a','repo_exact','a/repo',0.1,'2026-01-01 00:00:00'),"
            "(2,'CVE-2026-0001','srv_b','package_exact','pkg-a',0.3,'2026-01-02 00:00:00'),"
            "(3,'CVE-2026-0002','srv_a','repo_exact','b/repo',0.55,'2026-01-03 00:00:00'),"
            "(4,'CVE-2026-0003','srv_c','package_exact','pkg-c',0.9,'2026-01-04 00:00:00'),"
            "(5,'CVE-2026-0003','srv_d','repo_exact','d/repo',0.95,'2026-01-05 00:00:00'),"
            "(6,'CVE-2026-0002','srv_e',NULL,NULL,0.7,'2026-01-06 00:00:00')"))

    from sqlalchemy.orm import sessionmaker
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    try:
        result = build_confidence_distribution(db=s)
        assert result["total_links"] == 6, result
        assert result["unlinked_advisories"] == 1, result
        top = [b for b in result["buckets"] if float(b["lower"]) <= 0.9 < float(b["upper"])]
        assert len(top) == 1, result
        assert top[0]["links"] == 2, result
        assert sum(b["links"] for b in result["buckets"]) == 6, result

        basis_rows = by_match_basis(db=s)
        assert len(basis_rows) == len({r["match_basis"] for r in basis_rows}), basis_rows
        assert len(basis_rows) == 3, basis_rows
        assert sum(r["links"] for r in basis_rows) == 6, basis_rows
        unknown = [r for r in basis_rows if r["match_basis"] == "unknown"]
        assert unknown and unknown[0]["links"] == 1, basis_rows

        text_out = render_text(result, basis_rows)
        assert text_out, "render_text must not be empty"
        assert "confidence" in text_out.lower(), text_out
        assert text_out.encode("ascii", "ignore").decode("ascii") == text_out, "non-ascii output"
        assert text_out == render_text(result, basis_rows), "render_text must be deterministic"

        empty_eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                                poolclass=StaticPool)
        with empty_eng.begin() as conn:
            conn.execute(text(
                "CREATE TABLE vuln_advisories (id VARCHAR(64) PRIMARY KEY, feed VARCHAR(16), "
                "summary TEXT, severity VARCHAR(16), ecosystem VARCHAR(32), package VARCHAR(256), "
                "affected_ranges JSON, aliases JSON, source_url TEXT, published_at DATETIME, "
                "fetched_at DATETIME, identities JSON, content_hash VARCHAR(32))"))
            conn.execute(text(
                "CREATE TABLE vuln_links (id INTEGER PRIMARY KEY, advisory_id VARCHAR(64), "
                "server_id VARCHAR(128), match_basis VARCHAR(32), match_value VARCHAR(256), "
                "match_confidence FLOAT, linked_at DATETIME)"))
        empty_s = sessionmaker(bind=empty_eng, autoflush=False, autocommit=False)()
        try:
            empty = build_confidence_distribution(db=empty_s)
            assert empty["total_links"] == 0, empty
            assert empty["unlinked_advisories"] == 0, empty
            assert empty["buckets"], empty
        finally:
            empty_s.close()
    finally:
        s.close()

    print(render_text(result, basis_rows))
    print(json.dumps(result, indent=2, sort_keys=True))
    print("PASS")


if __name__ == "__main__":
    _self_test()
