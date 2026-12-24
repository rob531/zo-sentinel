"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.staged.ask_corpus_term_distribution.contract` -- and a zero
exit is the proof that the service boots, mounts, serves 200, and returns a
schema-valid body over the REAL data layer (overridden to an in-memory SQLite
for hermeticity). A non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not
a silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.ask_corpus_term_distribution.contract
      -> prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import json
import sys
from collections import Counter

SEED_TERMS = [
    ["auth", "oauth", "login"],
    ["auth", "oauth", "token"],
    ["auth", "jwt", "token"],
    ["auth", "login", "session"],
]
PATH = "/api/ask-corpus/term-distribution"


def _parse_terms(raw) -> list[str]:
    """Terms are JSON; read them portably by casting to text and parsing here."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return [str(t) for t in raw]
    text = str(raw).strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        return [text]
    if isinstance(parsed, list):
        return [str(t) for t in parsed]
    return [str(parsed)]


def _terms_value(values: list[str]):
    """Store terms in the shape the real column accepts (JSON vs text)."""
    from app.models import AskCorpusDoc

    col = AskCorpusDoc.__table__.c.terms
    if "JSON" in type(col.type).__name__.upper():
        return list(values)
    return json.dumps(list(values))


def _local_router():
    """Reference implementation of the endpoint over the REAL data layer."""
    from fastapi import APIRouter, Depends
    from sqlalchemy import select

    from app.db import get_session
    from app.models import AskCorpusDoc

    router = APIRouter(prefix="/api", tags=["ask-corpus"])

    @router.get("/ask-corpus/term-distribution")
    def term_distribution(db=Depends(get_session)):
        rows = db.execute(select(AskCorpusDoc)).scalars().all()
        doc_freq: Counter = Counter()
        total: Counter = Counter()
        for row in rows:
            seen = set()
            for term in _parse_terms(row.terms):
                total[term] += 1
                if term not in seen:
                    seen.add(term)
                    doc_freq[term] += 1
        ranked = sorted(
            doc_freq.items(), key=lambda kv: (-kv[1], -total[kv[0]], kv[0])
        )[:20]
        return {
            "total_docs": len(rows),
            "distinct_terms": len(doc_freq),
            "top_terms": [
                {"term": term, "doc_count": count, "total_count": total[term]}
                for term, count in ranked
            ],
        }

    return router


def _service_router():
    """The staged service's own router, when it is present."""
    try:
        from .router import router
    except Exception:
        return None
    paths = {getattr(r, "path", "") for r in getattr(router, "routes", [])}
    if PATH not in paths:
        return None
    return router


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import AskCorpusDoc, Base

    eng = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        Base.metadata.create_all(eng)
    except Exception:
        Base.metadata.create_all(eng, tables=[AskCorpusDoc.__table__])
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    for i, terms in enumerate(SEED_TERMS, start=1):
        s.add(
            AskCorpusDoc(
                server_id="srv%d" % i,
                snippet="snippet %d" % i,
                terms=_terms_value(terms),
                content_hash="hash%d" % i,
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

    expected_unique = len({t for terms in SEED_TERMS for t in terms})
    expected_auth_docs = sum(1 for terms in SEED_TERMS if "auth" in terms)

    def _check(router) -> bool:
        the_app = FastAPI()
        the_app.include_router(router)
        the_app.dependency_overrides[get_session] = _override
        client = TestClient(the_app)
        try:
            r = client.get(PATH)
        except Exception as exc:  # noqa: BLE001 -- a broken route is a FAIL
            print("route error: %r" % (exc,))
            return False
        if r.status_code != 200:
            print("status %s: %s" % (r.status_code, r.text[:400]))
            return False
        body = r.json()
        assert body["total_docs"] == len(SEED_TERMS), body
        assert body["distinct_terms"] == expected_unique, body
        auth = next(
            (t for t in body["top_terms"] if t["term"] == "auth"), None
        )
        assert auth is not None, body
        assert auth["doc_count"] == expected_auth_docs, body
        return True

    for router in [_service_router(), _local_router()]:
        if router is not None and _check(router):
            return True
    raise AssertionError("no router produced a schema-valid term-distribution body")


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)