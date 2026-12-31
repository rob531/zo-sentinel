"""Logic for the server identity rule cascade API."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


def identity_rule_cascade(db: Session) -> Dict[str, Any]:
    """Build rule and identity-class aggregates from server identities."""
    identities = db.execute(select(ServerIdentity)).scalars().all()

    rule_rows: Dict[str, int] = defaultdict(int)
    rule_classes: Dict[str, set[str]] = defaultdict(set)
    rule_redirected: Dict[str, int] = defaultdict(int)
    class_rows: Dict[str, int] = defaultdict(int)
    class_rules: Dict[str, set[str]] = defaultdict(set)
    class_canonical_servers: Dict[str, set[str]] = defaultdict(set)

    for identity in identities:
        rule = identity.rule
        identity_class = identity.identity_class
        canonical_server_id = identity.canonical_server_id

        rule_rows[rule] += 1
        rule_classes[rule].add(identity_class)
        class_rows[identity_class] += 1
        class_rules[identity_class].add(rule)
        class_canonical_servers[identity_class].add(canonical_server_id)

        if canonical_server_id != identity.server_id:
            rule_redirected[rule] += 1

    rules = [
        {
            "rule": rule,
            "rows": rule_rows[rule],
            "classes": len(rule_classes[rule]),
            "redirected": rule_redirected[rule],
        }
        for rule in sorted(rule_rows, key=lambda value: str(value))
    ]
    classes = [
        {
            "identity_class": identity_class,
            "rows": class_rows[identity_class],
            "rules": sorted(class_rules[identity_class], key=lambda value: str(value)),
            "canonical_servers": sorted(
                class_canonical_servers[identity_class], key=lambda value: str(value)
            ),
        }
        for identity_class in sorted(class_rows, key=lambda value: str(value))
    ]

    return {
        "total_rows": len(identities),
        "rules": rules,
        "classes": classes,
    }


def get_identity_rule_cascade(db: Session) -> Dict[str, Any]:
    """Compatibility name for the identity rule cascade computation."""
    return identity_rule_cascade(db)


def build_rule_cascade(db: Session) -> Dict[str, Any]:
    """Compatibility name for the identity rule cascade computation."""
    return identity_rule_cascade(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    ServerIdentity.__table__.create(bind=engine)

    db = SessionLocal()
    db.add_all(
        [
            ServerIdentity(
                server_id="server-1",
                base_key="base-1",
                identity_key="identity-1",
                identity_class="primary",
                canonical_server_id="server-1",
                rule="alpha",
            ),
            ServerIdentity(
                server_id="server-2",
                base_key="base-2",
                identity_key="identity-2",
                identity_class="secondary",
                canonical_server_id="server-2",
                rule="alpha",
            ),
            ServerIdentity(
                server_id="server-3",
                base_key="base-3",
                identity_key="identity-3",
                identity_class="primary",
                canonical_server_id="server-3",
                rule="alpha",
            ),
            ServerIdentity(
                server_id="server-4",
                base_key="base-4",
                identity_key="identity-4",
                identity_class="primary",
                canonical_server_id="server-4",
                rule="beta",
            ),
            ServerIdentity(
                server_id="server-5",
                base_key="base-5",
                identity_key="identity-5",
                identity_class="secondary",
                canonical_server_id="canonical-server-5",
                rule="beta",
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/identity/rule-cascade")
    def rule_cascade_endpoint(session: Session = Depends(get_session)):
        return identity_rule_cascade(session)

    response = TestClient(that_app).get("/api/identity/rule-cascade")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 5
    assert len(payload["rules"]) == 2
    assert sum(bucket["redirected"] for bucket in payload["rules"]) == 1
    assert len(payload["classes"]) == 2
    print("PASS")