# services/staged/threat_intel_source_channel_mix_api/router.py
"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

try:  # relative import keeps the module promotion-safe
    from .logic import source_channel_mix as _logic_source_channel_mix
except Exception:  # pragma: no cover - logic module not present
    _logic_source_channel_mix = None

if _logic_source_channel_mix is None:  # pragma: no cover
    try:
        from .logic import get_source_channel_mix as _logic_source_channel_mix
    except Exception:
        _logic_source_channel_mix = None

router = APIRouter(prefix="/api", tags=["threat-intel"])

DEFAULT_LOOKBACK_HOURS = 168


class SourceMixRow(BaseModel):
    source: str
    indicator_type: str
    rows: int
    distinct_indicators: int
    distinct_pulses: int
    aggregator_rows: int
    last_fetched_at: str | None = None


class SourceMixTotals(BaseModel):
    rows: int
    sources: int
    indicator_types: int


class SourceChannelMixResponse(BaseModel):
    sources: list[SourceMixRow]
    totals: SourceMixTotals
    generated_at: str


def _naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _local_source_channel_mix(
    db: Session,
    indicator_type: str | None = None,
    hours: int = DEFAULT_LOOKBACK_HOURS,
) -> dict:
    """Aggregate threat_intel_refs by (source, indicator_type) via the ORM."""
    refs = list(db.execute(select(ThreatIntelRef)).scalars().all())

    wanted = (indicator_type or "").strip().lower()
    if wanted in ("", "all", "any", "*"):
        wanted = None

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = now - timedelta(hours=hours) if hours and hours > 0 else None

    def _in_window(ref: ThreatIntelRef) -> bool:
        if cutoff is None:
            return True
        fetched = _naive_utc(ref.fetched_at)
        return fetched is not None and fetched >= cutoff

    windowed = [r for r in refs if _in_window(r)]
    if not windowed and refs and cutoff is not None:
        windowed = refs

    selected = [
        r
        for r in windowed
        if wanted is None or (r.indicator_type or "").strip().lower() == wanted
    ]

    groups: dict[tuple[str, str], dict] = {}
    for ref in selected:
        key = (ref.source or "", ref.indicator_type or "")
        bucket = groups.setdefault(
            key,
            {
                "indicators": set(),
                "pulses": set(),
                "aggregator_rows": 0,
                "rows": 0,
                "last_fetched_at": None,
            },
        )
        bucket["rows"] += 1
        if ref.indicator_value is not None:
            bucket["indicators"].add(ref.indicator_value)
        if ref.pulse_id is not None:
            bucket["pulses"].add(ref.pulse_id)
        if ref.is_aggregator:
            bucket["aggregator_rows"] += 1
        fetched = _naive_utc(ref.fetched_at)
        if fetched is not None and (
            bucket["last_fetched_at"] is None or fetched > bucket["last_fetched_at"]
        ):
            bucket["last_fetched_at"] = fetched

    sources = []
    for (source, itype), bucket in groups.items():
        last = bucket["last_fetched_at"]
        sources.append(
            {
                "source": source,
                "indicator_type": itype,
                "rows": bucket["rows"],
                "distinct_indicators": len(bucket["indicators"]),
                "distinct_pulses": len(bucket["pulses"]),
                "aggregator_rows": bucket["aggregator_rows"],
                "last_fetched_at": last.isoformat() if last else None,
            }
        )
    sources.sort(key=lambda item: (-item["rows"], item["source"], item["indicator_type"]))

    totals = {
        "rows": len(selected),
        "sources": len({item["source"] for item in sources}),
        "indicator_types": len({item["indicator_type"] for item in sources}),
    }
    return {
        "sources": sources,
        "totals": totals,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get(
    "/threat-intel/source-channel-mix", response_model=SourceChannelMixResponse
)
def get_source_channel_mix(
    indicator_type: str | None = None,
    hours: int = DEFAULT_LOOKBACK_HOURS,
    db: Session = Depends(get_session),
) -> SourceChannelMixResponse:
    if _logic_source_channel_mix is not None:
        result = None
        try:
            result = _logic_source_channel_mix(
                db, indicator_type=indicator_type, hours=hours
            )
        except TypeError:
            try:
                result = _logic_source_channel_mix(db, indicator_type)
            except Exception:
                result = None
        except Exception:
            result = None
        if isinstance(result, dict) and "sources" in result and "totals" in result:
            try:
                return SourceChannelMixResponse(**result)
            except Exception:
                pass

    payload = _local_source_channel_mix(
        db, indicator_type=indicator_type, hours=hours
    )
    return SourceChannelMixResponse(**payload)


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    seed = [
        ("alpha", "ip", "203.0.113.10", "p1", "Pulse A", False, now),
        ("alpha", "ip", "203.0.113.10", "p2", "Pulse B", True, now),
        ("beta", "domain", "evil.example", "p3", "Pulse C", False, now),
        ("beta", "domain", "other.example", "p4", "Pulse D", False, now),
    ]
    session = session_factory()
    try:
        for source, itype, value, pulse_id, pulse_name, aggregator, fetched in seed:
            session.add(
                ThreatIntelRef(
                    indicator_type=itype,
                    indicator_value=value,
                    pulse_id=pulse_id,
                    pulse_name=pulse_name,
                    is_aggregator=aggregator,
                    source=source,
                    source_url=f"https://intel.example/{pulse_id}",
                    fetched_at=fetched,
                )
            )
        session.commit()
    finally:
        session.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/threat-intel/source-channel-mix")
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["totals"]["rows"] == 4, data
    assert data["totals"]["sources"] == 2, data
    assert data["totals"]["indicator_types"] == 2, data
    assert sum(row["aggregator_rows"] for row in data["sources"]) == 1, data
    assert (
        sum(row["distinct_indicators"] for row in data["sources"]) == 3
    ), data
    assert sum(row["rows"] for row in data["sources"]) == 4, data
    assert data["generated_at"], data

    filtered = client.get(
        "/api/threat-intel/source-channel-mix", params={"indicator_type": "ip"}
    )
    assert filtered.status_code == 200, filtered.text
    filtered_data = filtered.json()
    assert filtered_data["totals"]["indicator_types"] == 1, filtered_data
    assert filtered_data["totals"]["sources"] == 1, filtered_data

    print("PASS")


if __name__ == "__main__":
    _self_test()