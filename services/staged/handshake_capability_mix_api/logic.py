"""Data and computation layer for the handshake capability mix API."""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _capability_keys(capabilities: Any) -> List[str]:
    """Return the advertised capability names for one handshake."""
    if capabilities is None:
        return []
    if isinstance(capabilities, str):
        try:
            capabilities = json.loads(capabilities)
        except (TypeError, ValueError):
            return []
    if not isinstance(capabilities, dict):
        return []
    return [str(key) for key in capabilities.keys()]


def capability_mix(db: Session, source: str) -> Dict[str, Any]:
    """Count handshakes and advertised capabilities for a registry source."""
    rows = db.execute(
        select(
            McpHandshakeReading.protocol_version,
            McpHandshakeReading.capabilities,
        ).where(McpHandshakeReading.source == source)
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    for protocol_version, capabilities in rows:
        version = protocol_version or "unknown"
        entry = grouped.setdefault(
            version,
            {"source": source, "protocol_version": version, "handshakes": 0, "capability_counts": {}},
        )
        entry["handshakes"] += 1
        counts = entry["capability_counts"]
        for capability in _capability_keys(capabilities):
            counts[capability] = counts.get(capability, 0) + 1

    by_source = [grouped[version] for version in sorted(grouped)]
    return {
        "total_handshakes": len(rows),
        "by_source": by_source,
    }


def compute_capability_mix(db: Session, source: str) -> Dict[str, Any]:
    """Compatibility wrapper for the service router."""
    return capability_mix(db, source)


def get_capability_mix(db: Session, source: str) -> Dict[str, Any]:
    """Compatibility wrapper for the service router."""
    return capability_mix(db, source)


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
    McpHandshakeReading.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    test_db = SessionLocal()

    test_db.add_all(
        [
            McpHandshakeReading(
                server_id=1,
                read_date=date.today(),
                protocol_version="2024-11-05",
                source="REGISTRY_NAME",
                capabilities={"tools": {}, "resources": {}},
            ),
            McpHandshakeReading(
                server_id=2,
                read_date=date.today(),
                protocol_version="2024-11-05",
                source="REGISTRY_NAME",
                capabilities={"tools": {}, "prompts": {}},
            ),
            McpHandshakeReading(
                server_id=3,
                read_date=date.today(),
                protocol_version="2024-11-05",
                source="REGISTRY_NAME",
                capabilities=None,
            ),
        ]
    )
    test_db.commit()

    def override_get_session():
        yield test_db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/handshake/capability-mix")
    def capability_mix_endpoint(source: str, db: Session = Depends(get_session)):
        return capability_mix(db, source)

    response = TestClient(that_app).get(
        "/api/handshake/capability-mix",
        params={"source": "REGISTRY_NAME"},
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_handshakes"] == 3
    assert payload["by_source"][0]["capability_counts"]["tools"] == 2
    assert payload["by_source"][0]["capability_counts"].get("resources") == 1
    assert payload["by_source"][0]["capability_counts"].get("prompts") == 1
    assert "logging" not in payload["by_source"][0]["capability_counts"]

    print("PASS")