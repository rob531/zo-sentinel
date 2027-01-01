"""HTTP surface for listing lineage queries."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance, VulnAdvisory, VulnLink

from .logic import get_listing_lineage

router = APIRouter(prefix="/api/lineage", tags=["lineage"])


@router.get("/{server_id:path}")
def read_listing_lineage(
    server_id: str,
    db: Session = Depends(get_session),
) -> dict[str, object]:
    return get_listing_lineage(db, server_id)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    that_app = FastAPI()
    that_app.include_router(router)

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    for model in (McpPackageProvenance, VulnAdvisory, VulnLink):
        model.__table__.create(engine, checkfirst=True)

    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    with session_factory() as session:
        session.add(
            McpPackageProvenance(
                server_id="self-test-server",
                ecosystem="npm",
                package="self-test-package",
                package_version="1.0.0",
                listing_url="https://example.test/self-test-server",
                repo_url="https://github.com/example/self-test-package",
                attestation="self-test-attestation",
                trail={"listing": "listing", "repository": "repository"},
                source="self-test",
            )
        )
        session.commit()

    response = TestClient(that_app).get("/api/lineage/self-test-server")
    response.raise_for_status()
    assert isinstance(response.json(), dict)
    print("PASS")