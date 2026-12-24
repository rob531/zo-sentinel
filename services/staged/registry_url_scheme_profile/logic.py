"""logic.py -- registry URL scheme profiling over the real application registry."""

from __future__ import annotations

from collections import Counter
from typing import Dict, List
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


class SchemeBucket(BaseModel):
    scheme: str
    count: int
    fraction: float


class RegistrySourceCount(BaseModel):
    registry_source: str
    count: int


class RegistryUrlSchemeProfile(BaseModel):
    total: int
    buckets: List[SchemeBucket]
    unparsable: int
    by_source: List[RegistrySourceCount]


SCHEME_ORDER = ("https", "http", "ws", "wss", "other", "missing")


def profile_registry_url_schemes(db: Session) -> RegistryUrlSchemeProfile:
    """Profile URL schemes for every row in the application registry."""
    rows = db.execute(
        select(
            McpServerRegistry.url,
            McpServerRegistry.registry_source,
        )
    ).all()

    counts: Counter[str] = Counter()
    source_counts: Counter[str] = Counter()
    unparsable = 0

    for url, registry_source in rows:
        source_counts[registry_source or "unknown"] += 1

        if url is None or not url.strip():
            counts["missing"] += 1
            continue

        try:
            parsed = urlsplit(url)
        except ValueError:
            unparsable += 1
            continue

        scheme = parsed.scheme.lower()
        if not scheme:
            counts["missing"] += 1
        elif scheme in {"https", "http", "ws", "wss"}:
            counts[scheme] += 1
        else:
            counts["other"] += 1

    total = len(rows)
    buckets = [
        SchemeBucket(
            scheme=scheme,
            count=int(counts.get(scheme, 0)),
            fraction=(counts.get(scheme, 0) / total) if total else 0.0,
        )
        for scheme in SCHEME_ORDER
    ]

    by_source = [
        RegistrySourceCount(registry_source=source, count=int(count))
        for source, count in sorted(source_counts.items())
    ]

    return RegistryUrlSchemeProfile(
        total=total,
        buckets=buckets,
        unparsable=unparsable,
        by_source=by_source,
    )


router = APIRouter(prefix="/api")


@router.get(
    "/profile/registry-url-schemes",
    response_model=RegistryUrlSchemeProfile,
)
def registry_url_scheme_profile(
    db: Session = Depends(get_session),
) -> RegistryUrlSchemeProfile:
    return profile_registry_url_schemes(db)


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    session = SessionLocal()
    session.add_all(
        [
            McpServerRegistry(
                server_id="selftest-https-1",
                url="https://example.com/mcp",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="selftest-https-2",
                url="https://example.org/mcp",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="selftest-http",
                url="http://example.net/mcp",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="selftest-missing",
                url="",
                registry_source="test",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        with SessionLocal() as db:
            yield db

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_session

    response = TestClient(that_app).get("/api/profile/registry-url-schemes")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert next(
        bucket["count"]
        for bucket in payload["buckets"]
        if bucket["scheme"] == "https"
    ) == 2
    assert payload["unparsable"] == 0
    assert next(
        bucket["count"]
        for bucket in payload["buckets"]
        if bucket["scheme"] == "missing"
    ) == 1
    print("PASS")