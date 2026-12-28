"""Logic for the package provenance ecosystem mix API."""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


def get_ecosystem_mix(db: Session) -> Dict[str, Any]:
    """Return distinct server counts and server shares by ecosystem."""
    rows = db.execute(
        select(
            McpPackageProvenance.ecosystem,
            func.count(func.distinct(McpPackageProvenance.server_id)),
        )
        .group_by(McpPackageProvenance.ecosystem)
    ).all()

    total_servers = int(
        db.execute(
            select(func.count(func.distinct(McpPackageProvenance.server_id)))
        ).scalar()
        or 0
    )

    ecosystems: List[Dict[str, Any]] = []
    for ecosystem, server_count in rows:
        count = int(server_count)
        ecosystems.append(
            {
                "ecosystem": str(ecosystem or "unknown"),
                "servers": count,
                "share_pct": round((count / total_servers) * 100, 2)
                if total_servers
                else 0.0,
            }
        )

    ecosystems.sort(key=lambda item: (-item["servers"], item["ecosystem"]))
    return {"total_servers": total_servers, "ecosystems": ecosystems}


def ecosystem_mix(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the ecosystem mix computation."""
    return get_ecosystem_mix(db)


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpPackageProvenance.__table__.create(engine)

    from app.db import SessionLocal

    session = SessionLocal(bind=engine)
    try:
        session.add_all(
            [
                McpPackageProvenance(server_id="server-1", ecosystem="npm"),
                McpPackageProvenance(server_id="server-2", ecosystem="npm"),
                McpPackageProvenance(server_id="server-3", ecosystem="pypi"),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_get_session():
        test_session = SessionLocal(bind=engine)
        try:
            yield test_session
        finally:
            test_session.close()

    that_app = FastAPI()

    @that_app.get("/api/provenance/ecosystem/mix")
    def ecosystem_mix_endpoint(db: Session = Depends(get_session)):
        return get_ecosystem_mix(db)

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/provenance/ecosystem/mix")
        assert response.status_code == 200
        payload = response.json()
        assert set(payload) == {"total_servers", "ecosystems"}
        assert len(payload["ecosystems"]) == 2
        assert payload["ecosystems"][0]["servers"] == 2

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()