"""org_api_key_age_audit_report.py -- age + rotation audit for org API keys.

Reads the REAL app data layer (app.db SQLAlchemy session + app.models.ApiKey /
Org) and reports every API key's age, bucketed by age band, flagging keys older
than a configurable rotation window.

Read-only: the module writes NOTHING to the database, never mutates or deletes
api key rows, makes no network calls, and imports no third-party package beyond
what the passed-in session already provides. Age bands are computed in Python so
the SQL stays Postgres-portable.
"""
# deps: fastapi, sqlalchemy
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org

router = APIRouter(prefix="/api", tags=["api-key-age-audit"])

DEFAULT_ROTATION_DAYS = 90

# (min_age_days, max_age_days_or_None, band label) -- every key lands in exactly one band.
AGE_BANDS: Tuple[Tuple[int, Optional[int], str], ...] = (
    (0, 30, "0-30d"),
    (31, 90, "31-90d"),
    (91, 180, "91-180d"),
    (181, 365, "181-365d"),
    (366, None, "365+d"),
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: Any) -> Optional[datetime]:
    """created_at may be a datetime or an ISO-8601 string; None/unparsable -> None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _age_days(created_at: Any, reference: datetime) -> int:
    dt = _as_utc(created_at)
    if dt is None:
        return 0
    delta = (reference - dt).total_seconds()
    if delta <= 0:
        return 0
    return int(delta // 86400)


def _band_for_age(age_days: int) -> str:
    for lo, hi, label in AGE_BANDS:
        if age_days >= lo and (hi is None or age_days <= hi):
            return label
    return AGE_BANDS[-1][2]


def build_org_api_key_age_audit_report(conn, rotation_days: int = DEFAULT_ROTATION_DAYS) -> dict:
    """Audit the age of every org API key.

    conn: an active session bound to the app database (app.db SessionLocal).
    rotation_days: positive rotation-window threshold in days.

    Returns a JSON-serialisable dict; nothing is written to the database.
    """
    if not isinstance(rotation_days, int) or isinstance(rotation_days, bool):
        raise ValueError("rotation_days must be an int")
    if rotation_days <= 0:
        raise ValueError("rotation_days must be a positive number of days")

    reference = _now()
    rows = conn.execute(
        select(ApiKey.id, ApiKey.org_id, ApiKey.label, ApiKey.created_at)
    ).all()

    band_counts: Dict[str, int] = {label: 0 for _lo, _hi, label in AGE_BANDS}
    per_org_keys: Dict[str, int] = defaultdict(int)
    per_org_stale: Dict[str, int] = defaultdict(int)
    per_org_oldest: Dict[str, int] = defaultdict(int)
    overdue: List[dict] = []
    total = 0
    stale = 0

    for key_id, org_id, label, created_at in rows:
        age = _age_days(created_at, reference)
        org_key = "" if org_id is None else str(org_id)
        total += 1
        band_counts[_band_for_age(age)] += 1
        per_org_keys[org_key] += 1
        if age > per_org_oldest[org_key]:
            per_org_oldest[org_key] = age
        if age >= rotation_days:
            stale += 1
            per_org_stale[org_key] += 1
            overdue.append({
                "id": "" if key_id is None else str(key_id),
                "org_id": org_key,
                "label": "" if label is None else str(label),
                "age_days": age,
            })

    overdue.sort(key=lambda k: (-k["age_days"], k["id"]))

    by_org = [
        {
            "org_id": org_id,
            "key_count": per_org_keys[org_id],
            "oldest_days": per_org_oldest[org_id],
            "stale_count": per_org_stale[org_id],
        }
        for org_id in sorted(per_org_keys)
    ]

    stale_pct = round((stale / total) * 100.0, 2) if total else 0.0

    return {
        "generated_at": reference.isoformat(),
        "rotation_days": rotation_days,
        "total_keys": total,
        "stale_keys": stale,
        "stale_pct": stale_pct,
        "buckets": [{"band": label, "count": band_counts[label]} for _lo, _hi, label in AGE_BANDS],
        "by_org": by_org,
        "overdue_labels": overdue,
    }


@router.get("/org-api-key-age-audit")
def org_api_key_age_audit(
    rotation_days: int = Query(DEFAULT_ROTATION_DAYS, ge=1, le=3650),
    db: Session = Depends(get_session),
) -> dict:
    """Report API-key ages per org, bucketed by age band, for the rotation window."""
    try:
        return build_org_api_key_age_audit_report(db, rotation_days=rotation_days)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


if __name__ == "__main__":  # CI-safe self-test: real models, SQLite via dependency override
    from datetime import timedelta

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
    now = datetime.now(timezone.utc)
    s.add(Org(id="org_a", name="Alpha"))
    s.add(Org(id="org_b", name="Beta"))
    s.add(ApiKey(id="k_new", org_id="org_a", key_hash="hash_new", label="fresh",
                 created_at=now - timedelta(days=5)))
    s.add(ApiKey(id="k_mid", org_id="org_a", key_hash="hash_mid", label="mid",
                 created_at=now - timedelta(days=40)))
    s.add(ApiKey(id="k_old1", org_id="org_a", key_hash="hash_old1", label="old-1",
                 created_at=now - timedelta(days=200)))
    s.add(ApiKey(id="k_old2", org_id="org_b", key_hash="hash_old2", label="old-2",
                 created_at=now - timedelta(days=200)))
    s.commit()

    # 1) direct call on the real session
    report = build_org_api_key_age_audit_report(s, rotation_days=90)
    assert report["total_keys"] == 4, report
    assert report["stale_keys"] == 2, report
    assert report["rotation_days"] == 90, report
    assert report["stale_pct"] == 50.0, report
    assert sum(b["count"] for b in report["buckets"]) == report["total_keys"], report
    assert len(report["by_org"]) == 2, report
    assert {o["org_id"] for o in report["by_org"]} == {"org_a", "org_b"}, report
    org_a = next(o for o in report["by_org"] if o["org_id"] == "org_a")
    assert org_a["key_count"] == 3 and org_a["stale_count"] == 1, report
    assert 199 <= org_a["oldest_days"] <= 201, report
    assert len(report["overdue_labels"]) == 2, report
    assert {k["id"] for k in report["overdue_labels"]} == {"k_old1", "k_old2"}, report

    # 2) through the router, over the app.db session dependency
    app = FastAPI()
    app.include_router(router)

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session
    c = TestClient(app)
    r = c.get("/api/org-api-key-age-audit", params={"rotation_days": 90})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["total_keys"] == 4, j
    assert j["stale_keys"] == 2, j
    assert sum(b["count"] for b in j["buckets"]) == 4, j
    assert len(j["by_org"]) == 2, j

    # 3) edge case: a tighter rotation window flags every key; invalid window is rejected
    j30 = c.get("/api/org-api-key-age-audit", params={"rotation_days": 30}).json()
    assert j30["stale_keys"] == 3, j30
    assert c.get("/api/org-api-key-age-audit", params={"rotation_days": 0}).status_code == 422
    try:
        build_org_api_key_age_audit_report(s, rotation_days=0)
        raise AssertionError("expected ValueError for rotation_days <= 0")
    except ValueError:
        pass

    # 4) empty store -> well-formed empty report (separate engine: StaticPool shares one db)
    empty_eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                              poolclass=StaticPool)
    Base.metadata.create_all(empty_eng)
    empty_ts = sessionmaker(bind=empty_eng, autoflush=False, autocommit=False)
    empty_s = empty_ts()
    empty = build_org_api_key_age_audit_report(empty_s, rotation_days=90)
    empty_s.close()
    assert empty["total_keys"] == 0 and empty["stale_keys"] == 0, empty
    assert empty["by_org"] == [] and empty["overdue_labels"] == [], empty
    assert sum(b["count"] for b in empty["buckets"]) == 0, empty

    s.close()
    print("PASS")
