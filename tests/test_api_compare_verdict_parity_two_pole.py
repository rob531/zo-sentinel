"""Two-pole: GET /api/compare must carry the same trust_gate record as GET /api/verdict/{id}
(r11-182). Pole B (origin/main) drops masquerade_flag / display_label / report and calls a
listed-but-unscored server found=False; pole A matches the single-server verdict."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_compare_api as C
import trust_gating_override as T
import verdict_breakdown_api as V
from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry

MV = "v3.4_test"
AX = (("overall_risk", "HIGH"), ("auth_strength", "WEAK"), ("capability_breadth", "BROAD"),
      ("data_sensitivity", "HIGH"), ("network_egress", "EXTERNAL"),
      ("maintainer_trust", "UNKNOWN_AUTHOR"), ("exploit_surface", "MODERATE"))
REPORT = {"source": "TestCERT", "date": "2026-12-01", "kind": "report"}


@pytest.fixture()
def client(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpServerRegistry(server_id="squat", name="payments", url="https://github.com/g00gle/mcp"))
    s.add(McpServerRegistry(server_id="named", name="named", url="https://github.com/acme/bad-mcp"))
    s.add(McpServerRegistry(server_id="plain", name="plain", url="https://github.com/nobody/x"))
    s.add(McpServerRegistry(server_id="queued", name="Queued One", url="https://github.com/nobody/q"))
    i = 0
    for sid in ("squat", "named", "plain"):
        for ax, lbl in AX:
            i += 1
            s.add(McpLlmAxisScore(id=i, server_id=sid, axis_name=ax, label=lbl, model_version=MV))
    s.commit(); s.close()
    real = T.reported
    monkeypatch.setattr(T, "reported",
                        lambda url: REPORT if url == "https://github.com/acme/bad-mcp" else real(url))
    app = FastAPI()
    app.include_router(V.router); app.include_router(C.router)

    def _o():
        d = TS()
        try:
            yield d
        finally:
            d.close()
    app.dependency_overrides[get_session] = _o
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    return TestClient(app)


def _cmp(client, ids):
    r = client.get("/api/compare", params={"ids": ids})
    assert r.status_code == 200, r.text
    return {s["server_id"]: s for s in r.json()["servers"]}


def test_masquerade_warning_reaches_compare(client):
    assert T.is_masquerade("https://github.com/g00gle/mcp", "payments")   # fixture is a real squat
    one = client.get("/api/verdict/squat").json()
    assert one["masquerade_flag"] is True
    c = _cmp(client, "squat,plain")["squat"]
    assert c.get("masquerade_flag") is True
    assert c.get("display_label") == one["display_label"]
    assert "impersonation" in (c.get("display_label") or "").lower()


def test_reported_reason_reaches_compare(client):
    one = client.get("/api/verdict/named").json()
    assert one["report"] == REPORT
    c = _cmp(client, "named,plain")["named"]
    assert c["published_overall_risk"] == one["published_overall_risk"]
    assert c.get("report") == REPORT
    assert c.get("display_label") == one["display_label"]


def test_listed_unscored_is_unassessed_not_missing(client):
    one = client.get("/api/verdict/queued").json()
    assert one["status"] == "unassessed" and one["published_overall_risk"] == "UNASSESSED"
    c = _cmp(client, "queued,plain")["queued"]
    assert c["found"] is True
    assert c.get("status") == "unassessed"
    assert c["published_overall_risk"] == "UNASSESSED"
    assert c["name"] == "Queued One"


def test_every_field_matches_verdict_for_scored(client):
    c = _cmp(client, "squat,named,plain")
    for sid in ("squat", "named", "plain"):
        one = client.get(f"/api/verdict/{sid}").json()
        for k in ("published_overall_risk", "model_overall_risk", "trusted", "trust_basis",
                  "masquerade_flag", "display_label", "report", "status", "scored_at"):
            assert c[sid].get(k) == one.get(k), (sid, k, c[sid].get(k), one.get(k))


# invariance (both poles): unknown ids stay not-found; values of the plain server unchanged
def test_unknown_id_still_not_found(client):
    c = _cmp(client, "nope,plain")
    assert c["nope"]["found"] is False
    assert c["plain"]["published_overall_risk"] == "HIGH" and len(c["plain"]["axes"]) == 7
