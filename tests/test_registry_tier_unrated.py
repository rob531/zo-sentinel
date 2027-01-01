"""registry.risk_tier holds UNRATED exactly where the page withholds the rating, and only when switched on."""
import json
import os
import random
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "tools", "rescore"))
import apply_risk_tier_backfill as B  # noqa: E402
import rating_evidence as R  # noqa: E402
import registry_tier_drift_guard as G  # noqa: E402
from app import public_pages as P  # noqa: E402
from app.models import (Base, McpLlmAxisScore, McpServerRegistry, McpUnauthAccess, ServerIdentity,  # noqa: E402
                        ThreatIntelRef, VulnAdvisory, VulnLink)

ANSWERS = {"auth_strength": "WEAK", "capability_breadth": "NARROW", "data_sensitivity": "PUBLIC",
           "network_egress": "NONE", "maintainer_trust": "ESTABLISHED", "exploit_surface": "LIMITED"}
OBS_DDL = ("CREATE TABLE mcp_auth_observations (endpoint VARCHAR(700) PRIMARY KEY, server_id VARCHAR(128), "
           "outcome VARCHAR(16), pkce_s256 BOOLEAN, observed_at OBSERVED, sweep VARCHAR(64))")


def seed(s, n=400, seed_=7):
    """Servers of every kind, with every mix of answers, checks of our own, and advisories."""
    rnd, now, k = random.Random(seed_), datetime.now(timezone.utc), 0
    s.add(VulnAdvisory(id="CRIT", feed="osv", severity="CRITICAL", source_url="https://osv.dev/CRIT"))
    s.add(ThreatIntelRef(indicator_type="domain", indicator_value="bad.example.net", pulse_id="p1", source="otx",
                         source_url="https://otx.example/p1"))
    s.add(VulnAdvisory(id="LOWV", feed="osv", severity="LOW", source_url="https://osv.dev/LOWV"))
    for i in range(n):
        sid = f"s{i:04d}"
        remote = f"https://h{i}.example.com/mcp"
        url = rnd.choice([f"https://github.com/o{i}/r", remote, None, "https://github.com/azure/azure-mcp",
                          f"https://github.com/g00gle/r{i}", "https://bad.example.net/mcp",
                          "https://github.com/zellkernel/productivity-suite-mcp"])
        meta = json.dumps({"remotes": [{"url": remote}]}) if rnd.random() < .3 else rnd.choice([None, "", "{bad"])
        name = rnd.choice([f"tool-{i}", f"com.acme{i}/tool", "x402-pay"]) if i % 9 == 0 else f"tool-{i}"
        s.add(McpServerRegistry(server_id=sid, name=name, url=url, meta=meta,
                                registry_source=rnd.choice(["github", "mcp_registry", "npm"]),
                                description=rnd.choice(["Reads notes.", "Reads notes.", "", None, name]),
                                risk_tier="MEDIUM"))
        if rnd.random() < .05:
            continue                                                       # never scored
        for mv, age in (("v4", 9), ("v5", 1)):
            for ax, lab in {**ANSWERS, "overall_risk": rnd.choice(["LOW", "MEDIUM", "HIGH", "CRITICAL"])}.items():
                k += 1
                unknown = R.NO_ANSWER.get(ax)
                if unknown and rnd.random() < .45:
                    lab = rnd.choice([unknown, unknown.lower(), None])
                s.add(McpLlmAxisScore(id=k, server_id=sid, axis_name=ax, label=lab, p_top=.8, model_version=mv,
                                      scored_at=now - timedelta(days=age)))
        if rnd.random() < .3:
            s.add(McpUnauthAccess(server_id=sid, unauth_access=rnd.choice(["OPEN", "GATED", "UNREACHABLE"])))
        if rnd.random() < .5:
            s.flush()
            s.execute(text("INSERT INTO mcp_auth_observations VALUES (:e,:s,:o,:p,:t,'x')"),
                      {"e": remote, "s": rnd.choice([sid, None]), "o": rnd.choice(["open", "oauth", "static", "unclear"]),
                       "p": False, "t": (now - timedelta(days=rnd.choice([1, 90]))).isoformat()})
        if i % 7 == 3:                                                     # a second listing of server i-1
            s.add(ServerIdentity(server_id=sid, base_key=f"b{i}", identity_key=f"k{i}", identity_class="repo", rule="t",
                                 canonical_server_id=f"s{i - 1:04d}"))
        if rnd.random() < .2:
            s.add(VulnLink(advisory_id=rnd.choice(["CRIT", "LOWV"]), server_id=sid, match_basis="repo_exact",
                           match_value="x", match_confidence=rnd.choice([1.0, .5])))
    s.commit()


class Cur:
    """The planner's PostgreSQL reads answered from sqlite. The SQL itself needs PostgreSQL."""

    def __init__(self, s):
        self.s, self.n = s, 0

    def fetchall(self):
        return self.rows

    def execute(self, sql, params=()):
        self.n += 1
        q = lambda t: [tuple(r) for r in self.s.execute(text(t)).all()]  # noqa: E731
        if "r.url, r.name" in sql:
            canon = dict(q("SELECT server_id, canonical_server_id FROM server_identity"))
            regs = {r[0]: r[1:] for r in q("SELECT server_id, url, name, description FROM mcp_server_registry")}
            family = lambda i: {i, canon.get(i, i)} | {a for a, c in canon.items() if c == canon.get(i, i)}  # noqa: E731
            self.rows = [(i, m, *regs[m]) for i in params[0] for m in sorted(family(i)) if m in regs]
        elif "DISTINCT ON" in sql:                  # the planner's own rows, for a few ids
            self.rows = [r for r in planner_rows(self.s) if r[0] in params[0]]
        elif "threat_intel_refs" in sql:
            self.rows = [r for r in q("SELECT indicator_value FROM threat_intel_refs WHERE indicator_type='domain'")
                         if r[0] in params[0]]
        elif "vuln_links" in sql:
            linked = {r[0] for r in q("SELECT server_id FROM vuln_links")}
            canon = dict(q("SELECT server_id, canonical_server_id FROM server_identity"))
            family = lambda i: {i, canon.get(i, i)} | {a for a, c in canon.items() if c == canon.get(i, i)}  # noqa: E731
            self.rows = [(i,) for i in params[0] if family(i) & linked]
        elif "unnest" in sql:
            want = dict(zip(params[0], params[1]))
            hit = [(a, b, c) for a, m, b, c in q("SELECT server_id, model_version, axis_name, label "
                                                 "FROM mcp_llm_axis_scores") if want.get(a) == m and b in params[2]]
            if "HAVING" in sql:
                count = {i: 0 for i in want}
                for a, _, c in hit:
                    count[a] += (c or "").strip().upper() not in params[3]
                self.rows = [(i,) for i, c in count.items() if c <= params[4]]
            else:
                self.rows = [r for r in hit if r[2] is not None]
        elif "mcp_auth_observations" in sql:
            rows = q("SELECT server_id, endpoint, outcome, pkce_s256, observed_at FROM mcp_auth_observations "
                     "ORDER BY observed_at DESC")
            self.rows = [r for r in rows
                         if r[0] in params[0] or r[1] in params[1]]
        elif "mcp_unauth_access" in sql:
            self.rows = [r for r in q("SELECT server_id, unauth_access FROM mcp_unauth_access") if r[0] in params[0]]
        else:
            self.rows = [r for r in q("SELECT server_id, registry_source, metadata FROM mcp_server_registry")
                         if r[0] in params[0]]


def planner_rows(s):
    lab = {(a, b): c for a, b, c in s.query(McpLlmAxisScore.server_id, McpLlmAxisScore.axis_name,
                                           McpLlmAxisScore.label).filter_by(model_version="v5")}
    return [(r.server_id, r.name, r.description, r.url, r.risk_tier,
             "v5" if (r.server_id, "overall_risk") in lab else None, lab.get((r.server_id, "overall_risk")),
             lab.get((r.server_id, "maintainer_trust"))) for r in s.query(McpServerRegistry)]


@pytest.fixture()
def db():
    # sqlite hands raw SQL a string for a timestamp; the app's PostgreSQL driver gives a datetime
    sqlite3.register_converter("OBSERVED", lambda b: datetime.fromisoformat(b.decode()))
    eng = create_engine("sqlite://", poolclass=StaticPool,
                        connect_args={"check_same_thread": False, "detect_types": sqlite3.PARSE_DECLTYPES})
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    s.execute(text(OBS_DDL))
    seed(s)
    yield s
    s.close()


def test_registry_and_page_agree_for_every_kind_of_server(db, monkeypatch):
    monkeypatch.setenv(R.ENV_SWITCH, "1")
    rows = planner_rows(db)
    held, records = B.withheld(Cur(db), rows), B.other_records(Cur(db), rows)
    assert records                                     # some server is named on another of its listings
    shown = {True: 0, False: 0}
    for r in rows:
        target, _ = B.plan_row(*r, withhold=r[0] in held, others=records.get(r[0], ()))
        v = P.load_public_view(db, r[0])
        if v["held_back"]:
            assert target is None
            continue
        want = R.UNRATED if v["status"] == "unrated" else (v["tier"] or B.ST.UNASSESSED)
        assert target == want, (r, v["rating_evidence"])
        shown[target == R.UNRATED] += 1
    assert min(shown.values()) > 50                    # the sample really holds both
    was = {r[0]: B.plan_row(*r)[0] for r in rows}
    assert {was[s] for s in held} <= set(R.WITHHOLDABLE) and len({was[s] for s in held}) == 2
    assert sum(1 for s, t in was.items() if t in ("HIGH", "CRITICAL")) > 50      # and none of these moved


def test_the_sync_keeps_a_listing_the_judge_ruled_on(db, monkeypatch):
    import decided_rating_changes as DRC
    monkeypatch.setenv(R.ENV_SWITCH, "1")
    monkeypatch.setenv(DRC.ENV_SWITCH, "0")
    rows = planner_rows(db)
    held = B.withheld(Cur(db), rows)
    from trust_gating_override import _repo_key
    pick = next(r for r in rows if r[0] in held and _repo_key(r[3]))
    monkeypatch.setitem(DRC.DECIDED_TIERS, _repo_key(pick[3]), {"decision_id": "RC-TEST", "server_id": pick[0],
                                                               "tier": "HIGH", "old_tier": "MEDIUM"})
    other = next(s for s in sorted(held) if s != pick[0])
    monkeypatch.setitem(R.HELD_AT_RATING, other, "test")
    kept = {}
    again = B.withheld(Cur(db), rows, None, kept)
    assert other not in again and "listing" in kept[other]
    assert pick[0] not in again and len(again) < len(held)
    assert all(set(why) <= {"advisory", "listing", "threat"} for why in kept.values())


def test_off_reads_nothing_and_plans_as_before(db, monkeypatch):
    monkeypatch.setenv(R.ENV_SWITCH, "0")
    cur, rows = Cur(db), planner_rows(db)
    assert B.withheld(cur, rows) == frozenset() and cur.n == 0
    assert B.plan(rows, B.withheld(cur, rows)) == B.plan(rows)


def test_switch_env_wins_over_the_checked_in_file_which_matches_fly(tmp_path, monkeypatch):
    """The checked-in file and fly.toml must say the same: the page reads Fly, the sync reads the file."""
    import re
    monkeypatch.delenv(R.ENV_SWITCH, raising=False)
    fly = (B.UNRATED_FILE.resolve().parents[2] / "fly.toml").read_text(encoding="utf-8")
    on_fly = re.search(r'^\s*%s\s*=\s*"1"\s*$' % R.ENV_SWITCH, fly, re.M) is not None
    assert B.unrated_on() is on_fly
    f = tmp_path / "f.txt"
    f.write_text("# 1 = on\n1\n")
    assert B.unrated_on(f) is True and B.unrated_on(tmp_path / "missing") is False
    monkeypatch.setenv(R.ENV_SWITCH, "0")
    assert B.unrated_on(f) is False


def test_guard_reads_unrated_from_the_live_site(monkeypatch):
    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"result": {"structuredContent": {"status": "unrated", "tier": None}}}).encode()
    monkeypatch.setattr(G.urllib.request, "urlopen", lambda *a, **k: Resp())
    assert G.live_tier("https://x", "s") == ("UNRATED", True)


def test_an_unrated_main_listing_keeps_its_place():
    """Rating judge, 2026-12-31: a main listing shown as Unrated is not replaced by another listing
    of the same server that has a rating (this test asserted the opposite until then). A main with
    no assessment at all still gives way, and a fresh pick still prefers a rated listing."""
    sys.path.insert(0, os.path.join(_ROOT, "tools", "canonical"))
    import identity_rules as I
    mk = lambda sid, t: I.parse_listing(sid, "github", "https://github.com/a/b", "b", None, t)  # noqa: E731
    assert I._pick_canonical([mk("a", "UNRATED"), mk("b", "LOW")], "a") == "a"
    assert I._pick_canonical([mk("a", "UNRATED"), mk("b", "CRITICAL")], "a") == "a"
    assert I._pick_canonical([mk("a", "UNRATED"), mk("b", "UNRATED")], "b") == "b"
    assert I._pick_canonical([mk("a", "unassessed"), mk("b", "LOW")], "a") == "b"
    assert I._pick_canonical([mk("a", None), mk("b", "LOW")], "a") == "b"
    assert I._pick_canonical([mk("a", "UNRATED"), mk("b", "LOW")], None) == "b"
    assert I._pick_canonical([mk("a", "MEDIUM"), mk("b", "LOW")], "a") == "a"


def test_search_and_lists_show_and_filter_unrated(db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import config_scan_api as S
    import scoring_consistency_audit_api as C
    import server_registry_search_api as Q
    import verdict_breakdown_api as V
    from app import mcp_endpoint as M
    from app.db import get_session
    monkeypatch.setenv(R.ENV_SWITCH, "1")
    rows = planner_rows(db)
    changes, _ = B.plan(rows, B.withheld(Cur(db), rows))
    for sid, _, new in changes:
        db.get(McpServerRegistry, sid).risk_tier = new
    db.commit()
    stored = {r.server_id for r in db.query(McpServerRegistry).filter_by(risk_tier="UNRATED")}
    app = FastAPI()
    for m in (V, Q, C):
        app.include_router(m.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="u", role="admin")
    c = TestClient(app)
    found = c.get("/servers/search", params={"risk_tier": "unrated", "limit": 100}).json()["results"]
    assert found and all(x["risk_tier"] == "UNRATED" and x["server_id"] in stored for x in found)
    listed = c.get("/api/servers", params={"risk": "unrated", "limit": 100}).json()["servers"]
    assert len(listed) > 30 and all(x["server_id"] in stored for x in listed)
    every = c.get("/api/servers", params={"limit": 100}).json()["servers"]
    assert all((x["published_overall_risk"] == "UNRATED") == (x["server_id"] in stored) for x in every)
    one = c.get(f"/servers/{sorted(stored)[0]}/scoring-consistency").json()
    assert (one["status"], one["derived_risk_tier"], one["consistency_score"]) == ("unrated", 0, None)
    assert one["overall_risk_axis"]["label"] == "unknown"
    assert M.rank_search_rows([("a", "n", "s", "u", "UNRATED"), ("b", "n", "s", "v", "LOW")], "n")[0][0] == "b"
    thin = db.get(McpServerRegistry, sorted(stored)[0])
    monkeypatch.setattr(S, "_resolve_registry_server", lambda *a: thin)
    got = S.scan_config(db, json.dumps({"mcpServers": {"x": {"command": "npx", "args": ["x"]}}}))["results"][0]
    assert got["risk_tier"] == "UNRATED" and "overall_risk" not in got["axes"]


def test_raw_score_routes_drop_the_withheld_label_only(db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import axis_change_attribution_probe as A
    import axis_scores_query_api as X
    import entity_detail_view as E
    import scoring_timeline_api as T
    import server_axis_scores_summary_router as Y
    import server_risk_axes_api as K
    import verdict_export_router as W
    import verdict_summary_api as Z
    from app.db import get_session
    db.query(McpServerRegistry).filter(McpServerRegistry.server_id != "s0002").delete()
    db.query(McpLlmAxisScore).filter(McpLlmAxisScore.server_id != "s0002").delete()
    db.query(McpLlmAxisScore).filter_by(axis_name="overall_risk", model_version="v5").update({"label": "CRITICAL"})
    db.query(McpLlmAxisScore).filter_by(axis_name="overall_risk", model_version="v4").update({"label": "HIGH"})
    db.get(McpServerRegistry, "s0002").risk_tier = "UNRATED"
    db.commit()
    app = FastAPI()
    for m in (A, X, E, T, Y, K, W, Z):
        app.include_router(m.router)
    app.dependency_overrides[get_session] = lambda: db
    c = TestClient(app)
    paths = [p.replace("{server_id}", "s0002") for p in (
        "/axis-scores", "/axis-scores/servers/{server_id}", "/axis-scores/summary/{server_id}",
        "/servers/{server_id}/scoring-timeline?limit=100", "/servers/{server_id}/axis-scores-summary",
        "/servers/{server_id}/risk_axes", "/export/{server_id}", "/verdict_summary/{server_id}")]
    paths += [next(r.path for r in E.router.routes).replace("{server_id}", "s0002"),
              next(r.path for r in A.router.routes)]
    for path in paths:
        monkeypatch.setenv(R.ENV_SWITCH, "0")
        off = c.get(path)
        assert off.status_code == 200 and "CRITICAL" in off.text, (path, off.text[:300])
        monkeypatch.setenv(R.ENV_SWITCH, "1")
        on = c.get(path)
        assert on.status_code == 200 and "CRITICAL" not in on.text and "HIGH" not in on.text, path
        if path != paths[-1]:
            assert "exploit_surface" in on.text, path
