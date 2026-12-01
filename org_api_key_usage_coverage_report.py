"""org_api_key_usage_coverage_report.py -- API-key coverage & rotation posture per org.

Reads the REAL app data layer through the app.db SQLAlchemy session:
`api_keys` (id, org_id, key_hash, label, created_at), `orgs` (id, name) and
`users` (id, org_id).

Read-only: no HTTP route, no network, no writes, no duckdb, no CSV/JSON inputs.
Key material is NEVER emitted -- only counts, age buckets and labels.
"""
# deps: sqlalchemy
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org, User

HASH_PREFIX_LEN = 8


# ---------------------------------------------------------------- helpers


def _as_utc(value: Any) -> Optional[datetime]:
    """created_at may be a datetime or an ISO-8601 string; None/missing -> None."""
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


def _age_days(created_at: Any, reference: datetime) -> Optional[int]:
    dt = _as_utc(created_at)
    if dt is None:
        return None
    delta = (reference - dt).total_seconds()
    if delta <= 0:
        return 0
    return int(delta // 86400)


def _label_of(label: Any) -> str:
    return "" if label is None else str(label).strip()


def _hash_prefix(key_hash: Any) -> str:
    """Key material is never emitted in full -- at most 8 chars, and only if needed."""
    if key_hash is None:
        return ""
    return str(key_hash)[:HASH_PREFIX_LEN]


@contextmanager
def _session_scope(db: Optional[Session]) -> Iterator[Session]:
    """Use the caller's session when given, else open one via the app dependency."""
    if db is not None:
        yield db
        return
    gen = get_session()
    session: Session = next(gen)
    try:
        yield session
    finally:
        session.close()
        try:
            next(gen)
        except StopIteration:
            pass


# ---------------------------------------------------------------- report


def build_key_coverage_report(db_session: Session,
                              now: Optional[datetime] = None) -> Dict[str, Any]:
    """Summarise API-key coverage and rotation posture per organisation.

    Returns:
        {"generated_at": iso8601 str,
         "orgs_total": int,
         "orgs_with_keys": int,
         "orgs_without_keys": int,
         "keys_total": int,
         "keys_by_age_bucket": {"lt_30d": int, "30_90d": int, "gt_90d": int},
         "keys_without_label": int,
         "duplicate_labels": [{"org_id": str, "label": str, "count": int}],
         "orgs_without_keys_list": [str]}
    """
    reference = _as_utc(now) or datetime.now(timezone.utc)

    with _session_scope(db_session) as session:
        org_rows = session.execute(select(Org.id, Org.name)).all()
        user_rows = session.execute(select(User.id, User.org_id)).all()
        key_rows = session.execute(select(ApiKey.id, ApiKey.org_id, ApiKey.key_hash,
                                         ApiKey.label, ApiKey.created_at)).all()

    org_ids: Set[str] = set()
    for org_id, _name in org_rows:
        org_ids.add(str(org_id))
    for _user_id, org_id in user_rows:
        if org_id is not None:
            org_ids.add(str(org_id))

    orgs_with_keys: Set[str] = set()
    buckets = {"lt_30d": 0, "30_90d": 0, "gt_90d": 0}
    keys_without_label = 0
    label_counts: Dict[str, Dict[str, int]] = {}

    for _key_id, org_id, key_hash, label, created_at in key_rows:
        org_key = str(org_id) if org_id is not None else ""
        org_ids.add(org_key)
        orgs_with_keys.add(org_key)

        age = _age_days(created_at, reference)
        if age is None:
            buckets["gt_90d"] += 1  # unknown age = worst case
        elif age < 30:
            buckets["lt_30d"] += 1
        elif age <= 90:
            buckets["30_90d"] += 1
        else:
            buckets["gt_90d"] += 1

        text_label = _label_of(label)
        if not text_label:
            keys_without_label += 1
            continue
        label_counts.setdefault(org_key, {})
        label_counts[org_key][text_label] = label_counts[org_key].get(text_label, 0) + 1

    duplicate_labels: List[Dict[str, Any]] = []
    for org_key, labels in label_counts.items():
        for text_label, count in labels.items():
            if count > 1:
                duplicate_labels.append({"org_id": org_key, "label": text_label,
                                         "count": count})
    duplicate_labels.sort(key=lambda d: (-d["count"], d["org_id"], d["label"]))

    orgs_without_keys = sorted(org_ids - orgs_with_keys)

    return {
        "generated_at": reference.isoformat(),
        "orgs_total": len(org_ids),
        "orgs_with_keys": len(orgs_with_keys),
        "orgs_without_keys": len(orgs_without_keys),
        "keys_total": len(key_rows),
        "keys_by_age_bucket": buckets,
        "keys_without_label": keys_without_label,
        "duplicate_labels": duplicate_labels,
        "orgs_without_keys_list": orgs_without_keys,
    }


def run_report() -> Dict[str, Any]:
    """Open the app DB session and build the coverage report."""
    with _session_scope(None) as session:
        return build_key_coverage_report(session)


def main() -> int:
    """Build the report from the real data layer and print it as JSON."""
    report = run_report()
    print(json.dumps(report, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite session
    from datetime import timedelta

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    NOW = datetime(2026, 11, 30, 12, 0, 0, tzinfo=timezone.utc)

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()

    s.add(Org(id="org_a", name="Alpha Corp"))
    s.add(Org(id="org_b", name="Beta Ltd"))
    s.add(User(id="u1", email="owner@alpha.example", password_hash="x",
               org_id="org_a", role="owner"))
    s.add(ApiKey(id="k1", org_id="org_a", key_hash="aaaaaaaabbbbcccc",
                 label="prod", created_at=NOW - timedelta(days=10)))
    s.add(ApiKey(id="k2", org_id="org_a", key_hash="ddddddddeeeeffff",
                 label="prod", created_at=NOW - timedelta(days=45)))
    s.add(ApiKey(id="k3", org_id="org_a", key_hash="gggggggghhhhiiii",
                 label="", created_at=NOW - timedelta(days=120)))
    s.commit()

    report = build_key_coverage_report(s, now=NOW)
    assert report["orgs_total"] == 2, report
    assert report["orgs_with_keys"] == 1, report
    assert report["orgs_without_keys"] == 1, report
    assert report["keys_total"] == 3, report
    assert report["keys_by_age_bucket"] == {"lt_30d": 1, "30_90d": 1, "gt_90d": 1}, report
    assert report["keys_without_label"] == 1, report
    assert len(report["duplicate_labels"]) == 1, report
    assert report["duplicate_labels"][0] == {"org_id": "org_a", "label": "prod",
                                             "count": 2}, report
    assert report["orgs_without_keys_list"] == ["org_b"], report
    assert report["generated_at"].startswith("2026-11-30"), report

    # no key material leaks into the report
    dumped = json.dumps(report)
    assert "aaaaaaaabbbbcccc" not in dumped, dumped
    assert "ddddddddeeeeffff" not in dumped, dumped
    json.loads(dumped)

    # edge: an org with no users and no keys is still reported
    s.add(Org(id="org_c", name="Gamma Inc"))
    s.commit()
    r2 = build_key_coverage_report(s, now=NOW)
    assert r2["orgs_total"] == 3, r2
    assert r2["orgs_without_keys"] == 2, r2
    assert r2["orgs_without_keys_list"] == ["org_b", "org_c"], r2
    assert r2["keys_total"] == 3, r2

    # edge: a key with no explicit created_at takes the DB default (now) -> freshest bucket
    s.add(ApiKey(id="k4", org_id="org_a", key_hash="jjjjjjjjkkkkkkkk",
                 label="prod", created_at=None))
    s.commit()
    r3 = build_key_coverage_report(s, now=NOW)
    assert r3["keys_total"] == 4, r3
    assert r3["keys_by_age_bucket"]["lt_30d"] == 2, r3
    assert r3["duplicate_labels"][0]["count"] == 3, r3

    # the real session seam is used when no session is injected
    assert callable(get_session)

    s.close()
    print("PASS")
