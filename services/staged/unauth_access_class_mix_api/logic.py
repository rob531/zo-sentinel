"""Logic for the unauthenticated-access class mix service."""
from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def get_unauth_access_class_mix(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    """Return the row, server, and source mix for each access class."""
    filters = []
    if source is not None:
        filters.append(McpUnauthAccess.source == source)

    total_query = select(
        func.count(),
        func.count(func.distinct(McpUnauthAccess.server_id)),
    )
    class_query = (
        select(
            McpUnauthAccess.unauth_access,
            func.count().label("rows"),
            func.count(func.distinct(McpUnauthAccess.server_id)).label("servers"),
            func.count(func.distinct(McpUnauthAccess.source)).label("sources"),
        )
        .group_by(McpUnauthAccess.unauth_access)
        .order_by(McpUnauthAccess.unauth_access)
    )

    if filters:
        total_query = total_query.where(*filters)
        class_query = class_query.where(*filters)

    totals = db.execute(total_query).one()
    class_rows = db.execute(class_query).all()

    classes: List[Dict[str, object]] = []
    for access_class, rows, servers, sources in class_rows:
        classes.append(
            {
                "unauth_access": access_class if access_class is not None else "unknown",
                "rows": int(rows),
                "servers": int(servers),
                "sources": int(sources),
            }
        )

    return {
        "total_rows": int(totals[0]),
        "distinct_servers": int(totals[1]),
        "classes": classes,
    }


unauth_access_class_mix = get_unauth_access_class_mix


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
    McpUnauthAccess.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                McpUnauthAccess(
                    server_id="server-1",
                    url="https://one.example",
                    unauth_access="public",
                    source="catalog",
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    url="https://two.example",
                    unauth_access="public",
                    source="scan",
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    url="https://three.example",
                    unauth_access="private",
                    source="catalog",
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    def override_get_session():
        with SessionLocal() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/unauth-access/class-mix")
    def read_class_mix(
        source: Optional[str] = None,
        db: Session = Depends(get_session),
    ):
        return get_unauth_access_class_mix(db, source)

    with TestClient(that_app) as client:
        response = client.get("/api/unauth-access/class-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == 3
        assert payload["distinct_servers"] == 3
        public_class = next(
            item for item in payload["classes"] if item["unauth_access"] == "public"
        )
        assert public_class["rows"] == 2

    print("PASS")