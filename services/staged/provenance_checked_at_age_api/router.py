"""HTTP surface for provenance checked-at-age reporting."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpPackageProvenance, McpServerRegistry

from .logic import provenance_checked_at_age

router = APIRouter(prefix="/api/provenance", tags=["provenance"])


class CheckedAtAgeBand(BaseModel):
    band: str
    ecosystem: str
    count: int


class CheckedAtAgeResponse(BaseModel):
    as_of: datetime
    bands: list[CheckedAtAgeBand]
    total_rows: int
    distinct_servers: int


def _response_payload(result: Any) -> dict[str, Any]:
    if isinstance(result, CheckedAtAgeResponse):
        return result.model_dump()

    if isinstance(result, Mapping):
        payload = dict(result)
        if "rows" in payload and "meta" in payload:
            meta = dict(payload["meta"])
            return {
                "as_of": meta.get("as_of", payload.get("as_of")),
                "bands": payload["rows"],
                "total_rows": meta.get("total_rows", payload.get("total_rows", 0)),
                "distinct_servers": meta.get(
                    "distinct_servers", payload.get("distinct_servers", 0)
                ),
            }
        return payload

    if isinstance(result, tuple) and len(result) == 4:
        as_of, bands, total_rows, distinct_servers = result
        return {
            "as_of": as_of,
            "bands": bands,
            "total_rows": total_rows,
            "distinct_servers": distinct_servers,
        }

    raise TypeError("provenance_checked_at_age returned an unsupported result")


@router.get("/checked-at-age", response_model=CheckedAtAgeResponse)
def get_checked_at_age(db: Session = Depends(get_session)) -> CheckedAtAgeResponse:
    result = provenance_checked_at_age(db)
    return CheckedAtAgeResponse.model_validate(_response_payload(result))


def _self_test() -> None:
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.metadata.create_all(
        engine, tables=[McpServerRegistry.__table__, McpPackageProvenance.__table__]
    )

    now = datetime.now(timezone.utc).replace(microsecond=0)
    offsets = [timedelta(hours=0), timedelta(days=3), timedelta(days=10), timedelta(days=40)]
    ecosystems = ["npm", "npm", "pypi", "pypi"]

    with Session(engine) as session:
        for index, (offset, ecosystem) in enumerate(zip(offsets, ecosystems), start=1):
            server_id = f"server-{index}"
            session.add(
                McpServerRegistry(
                    server_id=server_id,
                    name=f"Server {index}",
                    risk_tier="standard",
                )
            )
            session.add(
                McpPackageProvenance(
                    id=index,
                    server_id=server_id,
                    ecosystem=ecosystem,
                    package=f"package-{index}",
                    package_version="1.0.0",
                    checked_at=now - offset,
                )
            )
        session.commit()

        def override_get_session() -> Any:
            yield session

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = override_get_session

        response = TestClient(test_app).get("/api/provenance/checked-at-age")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total_rows"] == 4, body
        assert body["distinct_servers"] == 4, body
        assert sum(row["count"] for row in body["bands"] if row["band"] == ">30d") == 1, body

    print("PASS")


if __name__ == "__main__":
    _self_test()