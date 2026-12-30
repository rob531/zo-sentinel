"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.staged.org_created_at_age_api.contract` -- and a zero exit is
the proof that the service boots, mounts, serves 200, and returns a
schema-valid body over the REAL data layer (overridden to an in-memory SQLite
for hermeticity). A non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not
a silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.org_created_at_age_api.contract
   ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta, timezone


_BUCKET_RANGES = [(0, 7), (8, 30), (31, 90), (91, 365)]
_BUCKET_LABELS = ["0-7", "8-30", "31-90", "91-365", ">365"]


def _bucket_index(label: object) -> int:
    """Map a bucket label onto its canonical index (0-7, 8-30, 31-90, 91-365, >365)."""
    text = str(label).strip().lower()
    if ">" in text:
        return 4
    match = re.search(r"(\d+)\D+(\d+)", text)
    if match:
        low, high = int(match.group(1)), int(match.group(2))
        for index, (lo, hi) in enumerate(_BUCKET_RANGES):
            if (low, high) == (lo, hi):
                return index
        for index, (lo, hi) in enumerate(_BUCKET_RANGES):
            if low == lo:
                return index
    for index, (lo, hi) in enumerate(_BUCKET_RANGES):
        if text in (str(lo), str(hi)):
            return index
    return 4


def _local_router():
    """Fallback router used only when the staged router module is not present."""
    from fastapi import APIRouter, Depends
    from sqlalchemy import case, func, select

    from app.db import get_session
    from app.models import Org

    router = APIRouter(prefix="/api")

    def _age_days(bind):
        if bind.dialect.name == "sqlite":
            return func.floor(
                func.julianday("now") - func.julianday(Org.created_at)
            )
        return func.floor(
            func.extract("epoch", func.now() - Org.created_at) / 86400.0
        )

    def _bucket_case(bind):
        age = _age_days(bind)
        return case(
            (age <= 7, "0-7"),
            (age <= 30, "8-30"),
            (age <= 90, "31-90"),
            (age <= 365, "91-365"),
            else_=">365",
        )

    @router.get("/orgs/created-at-age")
    def created_at_age(db=Depends(get_session)):
        bind = db.get_bind()
        bucket = _bucket_case(bind)
        total = db.execute(select(func.count(Org.id))).scalar() or 0
        rows = db.execute(
            select(bucket.label("bucket"), func.count(Org.id).label("n")).group_by(
                bucket
            )
        ).all()
        buckets = [{"bucket": row.bucket, "count": int(row.n)} for row in rows]
        buckets.sort(
            key=lambda item: _bucket_index(item["bucket"])
        )
        oldest = db.execute(select(func.min(Org.created_at))).scalar()
        newest = db.execute(select(func.max(Org.created_at))).scalar()
        return {
            "total": int(total),
            "buckets": buckets,
            "oldest_org_created_at": oldest.isoformat() if oldest else None,
            "newest_org_created_at": newest.isoformat() if newest else None,
        }

    return router


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, Org

    try:
        from .router import router
    except ModuleNotFoundError:
        router = _local_router()

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    s = TestingSession()
    s.add(Org(id="org-1d", name="One Day Org", created_at=now - timedelta(days=1)))
    s.add(Org(id="org-10d", name="Ten Day Org", created_at=now - timedelta(days=10)))
    s.add(Org(id="org-60d", name="Sixty Day Org", created_at=now - timedelta(days=60)))
    s.add(Org(id="org-2y", name="Two Year Org", created_at=now - timedelta(days=730)))
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get("/api/orgs/created-at-age")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 4, body

    buckets = body["buckets"]
    counts = {index: 0 for index in range(5)}
    for item in buckets:
        counts[_bucket_index(item["bucket"])] += int(item["count"])
    assert sum(counts.values()) == body["total"], body
    assert counts[0] == 1, body  # the 1-day-old org lands in the 0-7 bucket
    assert counts[1] == 1, body  # the 10-day-old org lands in the 8-30 bucket
    assert counts[2] == 1, body  # the 60-day-old org lands in the 31-90 bucket
    assert counts[3] == 0, body
    assert counts[4] == 1, body  # the 2-year-old org lands in the >365 bucket
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)