"""/mcp search_servers: the listing whose whole name is the query comes first."""
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import mcp_endpoint as M
from app import public_pages as P
from app.models import Base, McpServerRegistry, ServerIdentity


@pytest.fixture
def db(monkeypatch):
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def _sqlite_words(conn, cur, st, params, ctx, many):
        return st.replace(" ILIKE ", " LIKE "), params     # sqlite LIKE already ignores ASCII case

    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine)
    monkeypatch.setattr(P, "_session", make)
    monkeypatch.setattr(M, "_SEARCH_CACHE", M._TTLCache())
    with make() as s:
        yield s


def _add(db, sid, name, tier):
    db.add(McpServerRegistry(server_id=sid, name=name, registry_source="github",
                             url=f"https://github.com/ex/{sid}", risk_tier=tier))
    db.commit()


def _ids(q, limit=5):
    r = M.call_tool("search_servers", {"query": q, "limit": limit})
    return [i["server_id"] for i in r["structuredContent"]["results"]]


@pytest.mark.parametrize("tier", ["CRITICAL", "unassessed", None])
@pytest.mark.parametrize("q", ["notion-mcp", "Notion-MCP"])
def test_whole_name_is_first_among_many_longer_names(db, q, tier):
    for k in range(60):
        _add(db, f"other{k:02d}", f"someone{k}-notion-mcp-helper", "LOW")
    _add(db, "whole", "notion-mcp", tier)
    for limit in (1, 3, 5, 10):
        got = _ids(q, limit)
        assert got[0] == "whole" and len(got) == limit


def test_assessed_listing_leads_when_several_share_the_whole_name(db):
    for k in range(60):
        _add(db, f"bare{k:02d}", "notion", None)
    _add(db, "rated", "notion", "HIGH")
    assert _ids("notion")[0] == "rated"


def test_pattern_characters_in_the_query_match_only_themselves(db):
    _add(db, "dash", "a-b", "LOW")
    _add(db, "under", "a_b", None)
    assert _ids("a_b") == ["under"]


def test_whole_name_rank_follows_the_main_listing(db):
    _add(db, "longer", "notion-mcp-helper", "LOW")
    _add(db, "main", "Notion (official listing)", "MEDIUM")
    _add(db, "twin", "notion-mcp", None)
    for sid in ("main", "twin"):
        db.add(ServerIdentity(server_id=sid, base_key="k", identity_key="k", identity_class="merged",
                              canonical_server_id="main", rule="test"))
    db.commit()
    assert _ids("notion-mcp") == ["main", "longer"]


def test_rank_puts_whole_name_after_the_exact_url_and_keeps_assessed_first():
    rows = [("bare", "x-notion", "github", "u1", None),
            ("rated", "notion-tools", "github", "u2", "LOW"),
            ("whole", "Notion", "github", "u3", None)]
    assert [r[0] for r in M.rank_search_rows(rows, "notion")] == ["whole", "rated", "bare"]
    assert [r[0] for r in M.rank_search_rows(rows, "u1")] == ["bare", "rated", "whole"]


def test_ordinary_fragment_search_still_shows_assessed_before_unassessed(db):
    _add(db, "bare", "my-files-server", None)
    _add(db, "rated", "files-server-two", "MEDIUM")
    assert _ids("files-server") == ["rated", "bare"]


def test_whole_name_read_that_fails_leaves_the_other_results(monkeypatch):
    def broken():
        raise RuntimeError("statement timeout")
    monkeypatch.setattr(P, "_session", broken)
    assert M._named_candidates("notion", 5) == []
