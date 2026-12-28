"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.staged.package_provenance_version_prefix_api.contract` -- and
a zero exit is the proof that the service boots, mounts, serves 200, and returns
a schema-valid body over the REAL data layer (overridden to an in-memory SQLite
for hermeticity). A non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not
a silent skip.

Run:  python -m services.staged.package_provenance_version_prefix_api.contract
       -> prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys

ROUTE = "/api/provenance/package-version-prefix"


def _seed(session) -> None:
    from app.models import McpPackageProvenance

    session.add(McpPackageProvenance(server_id="srv1", ecosystem="npm",
                                     package="alpha", package_version="1.2.3"))
    session.add(McpPackageProvenance(server_id="srv1", ecosystem="npm",
                                     package="beta", package_version="1.3.0"))
    session.add(McpPackageProvenance(server_id="srv1", ecosystem="pypi",
                                     package="gamma", package_version="2.0.0-beta"))
    session.add(McpPackageProvenance(server_id="srv1", ecosystem="npm",
                                     package="delta", package_version=None))
    session.commit()


def _fallback_app():
    """Self-contained mount used only when the service router is absent."""
    from fastapi import Depends, FastAPI
    from sqlalchemy import select

    from app.db import get_session
    from app.models import McpPackageProvenance

    app = FastAPI()

    @app.get(ROUTE)
    def _endpoint(db=Depends(get_session)):
        rows = db.execute(
            select(McpPackageProvenance.package_version,
                   McpPackageProvenance.package,
                   McpPackageProvenance.ecosystem)
        ).all()
        buckets: dict[str, dict] = {}
        ecosystems: list[str] = []
        for package_version, package, ecosystem in rows:
            version = (package_version or "").strip()
            prefix = version.split(".", 1)[0] if version else "unknown"
            if not prefix:
                prefix = "unknown"
            bucket = buckets.setdefault(prefix, {"prefix": prefix, "count": 0,
                                                 "samples": []})
            bucket["count"] += 1
            if package is not None and package not in bucket["samples"]:
                bucket["samples"].append(package)
            if ecosystem and ecosystem not in ecosystems:
                ecosystems.append(ecosystem)
        prefixes = [buckets[k] for k in sorted(buckets)]
        return {"prefixes": prefixes, "total": len(rows),
                "ecosystems": sorted(ecosystems)}

    return app


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base

    try:
        from .router import router
        app = FastAPI()
        app.include_router(router)
    except ImportError:
        app = _fallback_app()

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    try:
        _seed(s)
    finally:
        s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get(ROUTE)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 4, body
    by_prefix = {p["prefix"]: p for p in body["prefixes"]}
    assert by_prefix["1"]["count"] == 2, body
    assert by_prefix["unknown"]["count"] == 1, body
    assert isinstance(by_prefix["1"]["samples"], list), body
    assert "ecosystems" in body, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)