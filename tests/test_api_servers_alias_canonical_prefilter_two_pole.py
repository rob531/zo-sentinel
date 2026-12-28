"""/api/servers?q=..&risk=X reaches an ALIAS listing that answers X from its canonical (r11-277, r11-285).

A `q` search returns alias listings, and each answers with its canonical's published tier
(_hits_batch). The r11-272 risk prefilter tested only the listing's own overall_risk rows and id,
so on prod (2026-12-27) 53,304 alias listings (LOW 2,327, MEDIUM 29,592, HIGH 17,119, CRITICAL
4,266) could never be fetched under the tier they answer: q=<alias>&risk=<its tier> returned
nothing while q=<alias> alone showed that tier.

r11-289 bounds the alias statement by the canonical's registry risk_tier (prod: equal to the
alias's published tier 596/596), so aliases of other tiers no longer crowd the merged chunks.

Pole A (fix): an alias with no rows of its own reaches its canonical's tier (plain, trust-capped
MEDIUM, report-named CRITICAL); it does not reach a tier it does not answer; the default browse
(no q) still lists no alias. Pole B (before r11-285): every alias case is unreachable -> RED.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

import trust_gating_override as T
import verdict_breakdown_api as V

T0 = datetime(2026, 12, 1)
REP_URL = "https://github.com/evil-org/bad-mcp"


@pytest.fixture
def client(monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "IDENTITY_RESOLVE", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(T, "reported_server_ids", lambda: frozenset({"canrep"}))
    monkeypatch.setattr(T, "reported", lambda url: (
        {"kind": "report", "source": "test", "date": "2026-12-01"} if url == REP_URL else None))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    canon = [
        # (server_id, url, overall_risk, maintainer_trust, registry risk_tier = published tier)
        ("canhigh", "https://example.net/h", "HIGH", "UNKNOWN", "high"),               # plain HIGH
        ("cancap", "https://github.com/microsoft/x-mcp", "CRITICAL", "UNKNOWN", "MEDIUM"),  # cap
        ("canrep", REP_URL, "LOW", "UNKNOWN", "CRITICAL"),                              # report
    ]
    n = 0
    for sid, url, risk, maint, tier in canon:
        db.add(McpServerRegistry(server_id=sid, name=f"canon {sid}", registry_source="x",
                                 url=url, scan_count=1, risk_tier=tier))
        for axis, label in (("overall_risk", risk), ("maintainer_trust", maint)):
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label=label, label_index=1,
                                   p_top=0.9, model_version="v3.4_test", scored_at=T0))
        db.add(ServerIdentity(server_id=sid, base_key=sid, identity_key=sid, identity_class="c",
                              canonical_server_id=sid, rule="self"))
        a = "al-" + sid    # the alias listing: another directory's row, no score rows of its own
        db.add(McpServerRegistry(server_id=a, name=f"alias {sid}", registry_source="y",
                                 url=url + "-mirror", scan_count=1))
        db.add(ServerIdentity(server_id=a, base_key=sid, identity_key=sid, identity_class="c",
                              canonical_server_id=sid, rule="test"))
    db.commit()
    app = FastAPI()
    app.state.db = db
    app.include_router(V.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    return TestClient(app)


def _ids(client, q, risk):
    j = client.get(f"/api/servers?q={q}&risk={risk}&limit=50&after=").json()
    assert all(h["published_overall_risk"] == risk for h in j["servers"]), j
    return {h["server_id"] for h in j["servers"]}


def test_q_alone_shows_the_alias_answering_its_canonical_tier(client):
    j = client.get("/api/servers?q=al-canhigh&limit=50&after=").json()
    assert [(h["server_id"], h["published_overall_risk"]) for h in j["servers"]] == [("al-canhigh", "HIGH")]


def test_alias_reaches_its_canonical_plain_tier(client):
    assert _ids(client, "al-canhigh", "HIGH") == {"al-canhigh"}


def test_alias_reaches_trust_capped_medium(client):
    assert _ids(client, "al-cancap", "MEDIUM") == {"al-cancap"}


def test_alias_reaches_report_named_critical(client):
    assert _ids(client, "al-canrep", "CRITICAL") == {"al-canrep"}


def test_alias_does_not_reach_a_tier_it_does_not_answer(client):
    assert _ids(client, "al-canhigh", "MEDIUM") == set()
    assert _ids(client, "al-cancap", "CRITICAL") == set()
    assert _ids(client, "al-canrep", "LOW") == set()


def test_default_browse_still_lists_no_alias(client):
    j = client.get("/api/servers?risk=HIGH&limit=50").json()
    assert {h["server_id"] for h in j["servers"]} == {"canhigh"}, j


def test_identity_off_alias_answers_as_itself(client, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    assert _ids(client, "al-canhigh", "HIGH") == set()


def _walk(client, q, risk, limit):
    seen, after = [], ""
    for _ in range(100):
        j = client.get(f"/api/servers?q={q}&risk={risk}&limit={limit}&after={after}").json()
        seen += [h["server_id"] for h in j["servers"]]
        if not j["next_after"]:
            return seen
        after = j["next_after"]
    raise AssertionError("cursor never ended")


def test_keyset_walk_merges_own_and_alias_streams_without_gap_or_repeat(client):
    # q=can matches every canonical and alias; HIGH is answered by canhigh and al-canhigh,
    # MEDIUM by cancap and al-cancap (capped), CRITICAL by canrep and al-canrep (reported).
    for risk, want in (("HIGH", ["al-canhigh", "canhigh"]), ("MEDIUM", ["al-cancap", "cancap"]),
                       ("CRITICAL", ["al-canrep", "canrep"])):
        for limit in (1, 2, 50):
            assert _walk(client, "can", risk, limit) == want, (risk, limit)


def test_offset_caller_reads_the_main_stream_only(client, monkeypatch):
    # r11-293: no `after` = an offset caller, served exactly as before r11-285 (no alias read)
    calls = []
    monkeypatch.setattr(V, "_read_alias_stream", lambda db, q_: calls.append(1) or [], raising=False)
    seen, off = [], 0
    for _ in range(20):
        j = client.get(f"/api/servers?q=can&risk=HIGH&limit=1&offset={off}").json()
        seen += [h["server_id"] for h in j["servers"]]
        if j["next_offset"] is None:
            break
        off = j["next_offset"]
    assert seen == ["canhigh"] and calls == []


def test_alias_timeout_before_any_row_is_503_not_a_silent_drop(client, monkeypatch):
    # red-team r11-289 N2: serving the main rows alone would move next_after past al-canhigh
    monkeypatch.setattr(V, "_read_alias_stream", lambda db, q_: None)
    assert client.get("/api/servers?q=can&risk=HIGH&limit=50&after=").status_code == 503
    r = client.get("/api/servers?q=can&risk=HIGH&limit=50")   # offset callers never read it
    assert r.status_code == 200 and [h["server_id"] for h in r.json()["servers"]] == ["canhigh"]


def test_read_alias_stream_returns_none_only_on_statement_timeout(monkeypatch):
    from contextlib import nullcontext
    from sqlalchemy.exc import OperationalError

    class Db:
        def __init__(self, err):
            self.err = err
        def begin_nested(self):
            return nullcontext()
        def execute(self, q_):
            raise self.err

    monkeypatch.setattr(V, "arm_statement_timeout", lambda db, ms=None: None)
    to = OperationalError("SELECT", {}, Exception("canceling statement due to statement timeout"))
    monkeypatch.setattr(V, "is_statement_timeout", lambda e: e is to)
    assert V._read_alias_stream(Db(to), None) is None
    other = OperationalError("SELECT", {}, Exception("server closed the connection"))
    with pytest.raises(OperationalError):
        V._read_alias_stream(Db(other), None)


def test_alias_stmt_reads_only_aliases_whose_canonical_registry_tier_is_want(client):
    # r11-289: other-tier aliases never reach the merge (r11-285 read all of them: crowding)
    db = client.app.state.db
    cond = V.McpServerRegistry.name.ilike("%alias can%")
    for want, ids in (("HIGH", ["al-canhigh"]), ("MEDIUM", ["al-cancap"]),
                      ("CRITICAL", ["al-canrep"]), ("LOW", [])):
        got = [r.server_id for r in db.execute(V._alias_listing_stmt([cond], want)).scalars()]
        assert got == ids, (want, got)


def test_stale_canonical_registry_tier_is_not_read_and_never_mislabels(client):
    # the bound trusts the registry tier: an alias whose canonical's registry tier went stale is
    # missed (as before r11-285), never served under a tier it does not publish
    db = client.app.state.db
    db.get(V.McpServerRegistry, "canhigh").risk_tier = "LOW"
    db.commit()
    assert _ids(client, "al-canhigh", "HIGH") == set()
    assert _ids(client, "al-canhigh", "LOW") == set()


def test_exhausted_alias_stream_is_read_once_across_chunks(client, monkeypatch):
    # r11-289: a short page reads more chunks; once the alias statement returned < n rows its
    # buffer serves the later chunks. A widest prefilter makes the main stream read all six
    # q=can listings 2 per chunk, so a limit=2 HIGH page needs 3 chunks.
    from sqlalchemy import true
    monkeypatch.setattr(V, "_published_tier_prefilter", lambda want: true())
    calls = []
    real = V._read_alias_stream
    monkeypatch.setattr(V, "_read_alias_stream", lambda db, q_: calls.append(1) or real(db, q_))
    j = client.get("/api/servers?q=can&risk=HIGH&limit=2&after=").json()
    assert [h["server_id"] for h in j["servers"]] == ["al-canhigh", "canhigh"]
    assert len(calls) == 1, calls
    for limit in (1, 2, 3, 50):
        assert _walk(client, "can", "HIGH", limit) == ["al-canhigh", "canhigh"], limit


@pytest.fixture
def wide(monkeypatch):
    """r11-289 red-team fixture: 10 junk listings a-j* that pass a widened prefilter but publish
    no tier, 30 HIGH own listings b-*, and 40 HIGH aliases m-* of canonical c-y."""
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "IDENTITY_RESOLVE", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(T, "reported_server_ids", lambda: frozenset())
    monkeypatch.setattr(T, "reported", lambda url: None)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    n = 0
    own = ["c-y"] + [f"b-{i:02d}" for i in range(30)]
    for sid in own:
        db.add(McpServerRegistry(server_id=sid, name=sid, registry_source="x", url=f"https://e/{sid}",
                                 scan_count=1, risk_tier="HIGH"))
        for axis, label in (("overall_risk", "HIGH"), ("maintainer_trust", "UNKNOWN")):
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label=label, label_index=1,
                                   p_top=0.9, model_version="v3.4_test", scored_at=T0))
        db.add(ServerIdentity(server_id=sid, base_key=sid, identity_key=sid, identity_class="c",
                              canonical_server_id=sid, rule="self"))
    for i in range(10):
        db.add(McpServerRegistry(server_id=f"a-j{i:02d}", name=f"a-j{i:02d}", registry_source="x",
                                 url=f"https://e/j{i}", scan_count=1))
    for i in range(40):
        sid = f"m-{i:02d}"
        db.add(McpServerRegistry(server_id=sid, name=sid, registry_source="y", url=f"https://e/{sid}",
                                 scan_count=1))
        db.add(ServerIdentity(server_id=sid, base_key="c-y", identity_key="c-y", identity_class="c",
                              canonical_server_id="c-y", rule="t"))
    db.commit()
    from sqlalchemy import or_
    real = V._published_tier_prefilter
    monkeypatch.setattr(V, "_published_tier_prefilter",
                        lambda want: or_(real(want), McpServerRegistry.server_id.like("a-%")))
    app = FastAPI()
    app.include_router(V.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    return TestClient(app)


WANT_OWN = sorted(["c-y"] + [f"b-{i:02d}" for i in range(30)])
WANT_WIDE = sorted(WANT_OWN + [f"m-{i:02d}" for i in range(40)])


def test_offset_walk_is_the_main_stream_and_keyset_walk_reaches_every_alias(wide, monkeypatch):
    # red-team r11-289 F2/N1: an offset walk never changes units (no skip, no repeat), and N3: it
    # never reads offset+limit rows of a second stream. The keyset walk sees every HIGH row once.
    calls = []
    real = V._read_alias_stream
    monkeypatch.setattr(V, "_read_alias_stream", lambda db, q_: calls.append(1) or real(db, q_))
    for limit in (1, 2, 3, 7, 30):
        seen, off = [], 0
        for _ in range(200):
            j = wide.get(f"/api/servers?q=-&risk=HIGH&limit={limit}&offset={off}").json()
            seen += [h["server_id"] for h in j["servers"]]
            if j["next_offset"] is None:
                break
            off = j["next_offset"]
        assert seen == WANT_OWN, limit
    assert calls == []
    for limit in (1, 2, 3, 7, 30):
        assert _walk(wide, "-", "HIGH", limit) == WANT_WIDE, limit


def test_merged_first_page_next_offset_continues_the_main_stream(wide):
    # page 1 by keyset (Explore), then an offset follow-up: next_offset counts MAIN rows only
    for limit in (2, 5, 30):
        j = wide.get(f"/api/servers?q=-&risk=HIGH&limit={limit}&after=").json()
        first = [h["server_id"] for h in j["servers"]]
        seen, off = [], j["next_offset"]
        while off is not None:
            k = wide.get(f"/api/servers?q=-&risk=HIGH&limit={limit}&offset={off}").json()
            seen += [h["server_id"] for h in k["servers"]]
            off = k["next_offset"]
        own_first = [x for x in first if x in WANT_OWN]
        assert own_first + seen == WANT_OWN, (limit, first, seen)


def test_all_alias_page_gives_no_offset_that_re_serves_it(alias_first):
    j = alias_first.get("/api/servers?q=-&risk=HIGH&limit=2&after=").json()
    assert [h["server_id"] for h in j["servers"]] == ["a-y0", "a-y1"]
    assert j["next_offset"] is None and j["next_after"] == "a-y1", j


def test_alias_timeout_on_a_later_chunk_ends_the_page_and_resumes_without_gap(wide, monkeypatch):
    # widen the main prefilter's junk so a limit=5 page needs several chunks; the alias read
    # times out on every third read: the page ends before that chunk and the
    # cursor resumes there, so the walk still sees every HIGH row once
    real = V._read_alias_stream
    n = {"c": 0}

    def flaky(db, q_):
        n["c"] += 1
        return None if n["c"] % 3 == 0 else real(db, q_)
    monkeypatch.setattr(V, "_read_alias_stream", flaky)
    monkeypatch.setattr(V, "FILTERED_MAX_CHUNKS", 6)
    seen, after = [], ""
    for _ in range(200):
        r = wide.get(f"/api/servers?q=-&risk=HIGH&limit=5&after={after}")
        if r.status_code == 503:
            continue
        j = r.json()
        seen += [h["server_id"] for h in j["servers"]]
        if not j["next_after"]:
            break
        after = j["next_after"]
    assert seen == WANT_WIDE


def _app(db):
    app = FastAPI()
    app.include_router(V.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    return TestClient(app)


@pytest.fixture
def alias_first(monkeypatch):
    """HIGH aliases a-y0..a-y4 of canonical z-y sort before every main-stream row."""
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "IDENTITY_RESOLVE", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(T, "reported_server_ids", lambda: frozenset())
    monkeypatch.setattr(T, "reported", lambda url: None)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(McpServerRegistry(server_id="z-y", name="z-y", registry_source="x", url="https://e/zy",
                             scan_count=1, risk_tier="HIGH"))
    for k, (axis, label) in enumerate((("overall_risk", "HIGH"), ("maintainer_trust", "UNKNOWN"))):
        db.add(McpLlmAxisScore(id=k + 1, server_id="z-y", axis_name=axis, label=label, label_index=1,
                               p_top=0.9, model_version="v3.4_test", scored_at=T0))
    db.add(ServerIdentity(server_id="z-y", base_key="z-y", identity_key="z-y", identity_class="c",
                          canonical_server_id="z-y", rule="self"))
    for i in range(5):
        sid = f"a-y{i}"
        db.add(McpServerRegistry(server_id=sid, name=sid, registry_source="y", url=f"https://e/a{i}",
                                 scan_count=1))
        db.add(ServerIdentity(server_id=sid, base_key="z-y", identity_key="z-y", identity_class="c",
                              canonical_server_id="z-y", rule="t"))
    db.commit()
    return _app(db)
