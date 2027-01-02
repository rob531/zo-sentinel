"""Logic for the vulnerability advisory identity-key inventory service."""
from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Tuple

from fastapi import APIRouter, Depends
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import VulnAdvisory


router = APIRouter(prefix="/api")


def _canonical_json_value(value: Any) -> str:
    """Return a stable representation of a JSON value."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _identity_items(identities: Any) -> Iterator[Tuple[str, Any]]:
    """Yield key/value pairs from the supported JSON identity shapes."""
    if isinstance(identities, Mapping):
        for key, value in identities.items():
            yield str(key), value
        return

    if isinstance(identities, list):
        for entry in identities:
            if not isinstance(entry, Mapping):
                continue
            if "key" in entry and "value" in entry:
                yield str(entry["key"]), entry["value"]
            else:
                for key, value in entry.items():
                    yield str(key), value


def identity_key_inventory(db: Session) -> Dict[str, Any]:
    """Build the identity-key inventory from real advisory rows."""
    rows = db.execute(select(VulnAdvisory.identities)).all()
    advisory_counts: Dict[str, int] = {}
    distinct_values: Dict[str, set[str]] = {}

    for (identities,) in rows:
        for key, value in _identity_items(identities):
            advisory_counts[key] = advisory_counts.get(key, 0) + 1
            distinct_values.setdefault(key, set()).add(
                _canonical_json_value(value)
            )

    keys: List[Dict[str, Any]] = [
        {
            "key": key,
            "advisories": advisory_counts[key],
            "distinct_values": len(distinct_values[key]),
        }
        for key in advisory_counts
    ]
    keys.sort(key=lambda item: (-item["advisories"], item["key"]))

    return {
        "total_advisories": len(rows),
        "keys": keys,
    }


@router.get("/vuln/advisories/identity-keys")
def get_identity_key_inventory(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Return the vulnerability advisory identity-key inventory."""
    return identity_key_inventory(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                VulnAdvisory(
                    id=1,
                    feed="contract-feed",
                    summary="First advisory",
                    severity="HIGH",
                    ecosystem="PyPI",
                    package="example-one",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.invalid/1",
                    published_at=datetime.now(timezone.utc),
                    fetched_at=datetime.now(timezone.utc),
                    identities={"shared": "value-1"},
                    content_hash="hash-1",
                ),
                VulnAdvisory(
                    id=2,
                    feed="contract-feed",
                    summary="Second advisory",
                    severity="HIGH",
                    ecosystem="PyPI",
                    package="example-two",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.invalid/2",
                    published_at=datetime.now(timezone.utc),
                    fetched_at=datetime.now(timezone.utc),
                    identities={"shared": "value-2"},
                    content_hash="hash-2",
                ),
                VulnAdvisory(
                    id=3,
                    feed="contract-feed",
                    summary="Third advisory",
                    severity="HIGH",
                    ecosystem="PyPI",
                    package="example-three",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.invalid/3",
                    published_at=datetime.now(timezone.utc),
                    fetched_at=datetime.now(timezone.utc),
                    identities={"shared": "value-3"},
                    content_hash="hash-3",
                ),
            ]
        )
        session.commit()

    def override_session() -> Iterator[Session]:
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_session

    with TestClient(test_app) as client:
        response = client.get("/api/vuln/advisories/identity-keys")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_advisories"] == 3
        shared = next(item for item in payload["keys"] if item["key"] == "shared")
        assert shared["advisories"] == 3
        assert shared["distinct_values"] == 3

    print("PASS")