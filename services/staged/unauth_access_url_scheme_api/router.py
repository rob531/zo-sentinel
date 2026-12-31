"""HTTP surface for unauthenticated-access URL scheme statistics."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess

try:
    from .logic import get_url_scheme_stats as _get_url_scheme_stats
except ImportError:
    try:
        from .logic import url_scheme_stats as _get_url_scheme_stats
    except ImportError:
        try:
            from .logic import get_url_scheme_breakdown as _get_url_scheme_stats
        except ImportError:
            try:
                from .logic import url_scheme_breakdown as _get_url_scheme_stats
            except ImportError:
                from . import logic as _logic

                def _get_url_scheme_stats(db: Session) -> Any:
                    preferred = (
                        "get_url_scheme_stats",
                        "url_scheme_stats",
                        "get_url_scheme_summary",
                        "url_scheme_summary",
                        "get_url_scheme_breakdown",
                        "url_scheme_breakdown",
                        "get_url_scheme_report",
                        "url_scheme_report",
                    )
                    candidates = [
                        name
                        for name in preferred
                        if callable(getattr(_logic, name, None))
                    ]
                    if not candidates:
                        candidates = [
                            name
                            for name in dir(_logic)
                            if not name.startswith("_")
                            and "url" in name.lower()
                            and "scheme" in name.lower()
                            and callable(getattr(_logic, name))
                        ]
                    if not candidates:
                        raise ImportError("logic.py does not expose URL-scheme statistics")
                    return getattr(_logic, candidates[0])(db)


router = APIRouter(prefix="/api", tags=["unauth-access"])


class SchemeStats(BaseModel):
    scheme: str
    rows: int
    distinct_servers: int
    distinct_sources: int


class HostCount(BaseModel):
    host: str
    count: int


class UrlSchemeResponse(BaseModel):
    generated_at: datetime
    total_rows: int
    schemes: list[SchemeStats]
    top_hosts: list[HostCount]


@router.get("/unauth-access/url-scheme", response_model=UrlSchemeResponse)
def get_url_scheme_statistics(
    db: Session = Depends(get_session),
) -> UrlSchemeResponse:
    result = _get_url_scheme_stats(db)

    if isinstance(result, UrlSchemeResponse):
        return result
    if isinstance(result, Mapping):
        payload = dict(result)
    elif hasattr(result, "_asdict"):
        payload = dict(result._asdict())
    elif isinstance(result, (tuple, list)):
        if len(result) == 2:
            total_rows, schemes, top_hosts = sum(
                int(item.get("rows", 0)) for item in result[0]
            ), result[0], result[1]
            payload = {
                "total_rows": total_rows,
                "schemes": schemes,
                "top_hosts": top_hosts,
            }
        elif len(result) == 3:
            total_rows, schemes, top_hosts = result
            payload = {
                "total_rows": total_rows,
                "schemes": schemes,
                "top_hosts": top_hosts,
            }
        elif len(result) == 4:
            generated_at, total_rows, schemes, top_hosts = result
            payload = {
                "generated_at": generated_at,
                "total_rows": total_rows,
                "schemes": schemes,
                "top_hosts": top_hosts,
            }
        else:
            raise TypeError("unsupported URL-scheme statistics result")
    else:
        raise TypeError("unsupported URL-scheme statistics result")

    payload.setdefault("generated_at", datetime.now(timezone.utc))
    return UrlSchemeResponse(**payload)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    seeded_urls = [
        ("server-1", "scan", "https://a.example"),
        ("server-2", "scan", "http://b.example"),
        ("server-3", "catalog", "wss://c.example"),
        ("server-4", "scan", "https://a.example"),
        ("server-5", "catalog", "https://d.example"),
    ]

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestSession() as session:
        session.add_all(
            McpUnauthAccess(
                server_id=server_id,
                source=source,
                unauth_access=True,
                url=url,
            )
            for server_id, source, url in seeded_urls
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/unauth-access/url-scheme")
        assert response.status_code == 200
        body = response.json()
        assert body["total_rows"] == 5
        scheme_counts = {item["scheme"]: item["rows"] for item in body["schemes"]}
        assert scheme_counts["https"] == 3
        assert scheme_counts["http"] == 1
        assert body["top_hosts"][0] == {"host": "a.example", "count": 2}

    print("PASS")