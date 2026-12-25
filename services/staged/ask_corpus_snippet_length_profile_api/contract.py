"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.ask_corpus_snippet_length_profile_api.contract
-> prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import json
import sys


def _bucket_count(buckets: dict, label: str) -> int:
    if not isinstance(buckets, dict):
        raise AssertionError("length_buckets is not an object: %r" % (buckets,))
    if label in buckets:
        return int(buckets[label])

    def norm(value: str) -> str:
        return "".join(ch for ch in str(value).lower() if ch.isalnum())

    want = norm(label)
    for key, count in buckets.items():
        got = norm(key)
        if got == want or got.startswith(want) or want.startswith(got):
            return int(count)
    raise AssertionError("missing bucket %r in %r" % (label, buckets))


def run() -> bool:
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import AskCorpusDoc, Base

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc).replace(tzinfo=None)

    terms_type = str(AskCorpusDoc.__table__.c.terms.type).upper()
    json_col = "JSON" in terms_type

    def terms_value(items):
        return list(items) if json_col else json.dumps(list(items))

    rows = [
        ("srv-alpha", "a" * 100, ["alpha", "beta"], now),
        ("srv-bravo", "b" * 500, [], now - timedelta(days=3)),
        ("srv-charlie", "c" * 1500, ["charlie"], now - timedelta(days=10)),
        ("srv-delta", "d" * 2500, ["delta", "echo", "foxtrot"], now - timedelta(days=1)),
    ]

    s = TestingSession()
    for server_id, snippet, terms, indexed_at in rows:
        s.add(
            AskCorpusDoc(
                server_id=server_id,
                snippet=snippet,
                terms=terms_value(terms),
                content_hash="hash-%s" % server_id,
                indexed_at=indexed_at,
            )
        )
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
    r = c.get("/api/profile/ask-corpus-snippets")
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["total"] == 4, body

    buckets = body["length_buckets"]
    assert _bucket_count(buckets, "0-200") == 1, buckets
    assert _bucket_count(buckets, "201-800") == 1, buckets
    assert _bucket_count(buckets, "801-2000") == 1, buckets
    assert _bucket_count(buckets, "2001+") == 1, buckets
    assert sum(int(v) for v in buckets.values()) == 4, buckets

    assert body["empty_terms_docs"] == 1, body

    avg = float(body["avg_terms_per_doc"])
    assert abs(avg - 1.5) < 1e-6, body

    assert float(body["median_snippet_chars"]) == 1000.0, body
    assert int(body["indexed_last_7d"]) == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)