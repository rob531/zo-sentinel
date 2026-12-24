"""/app Overview: "By registry source" must count servers the way "in registry" does.

Live 2026-12-24: the KPI read 603,036 in registry (listings minus 87,635 alias
listings, 0018) while the source list right under it summed to 687,372, because
by_source still counted every alias listing. One screen, two definitions.
Invariant: sum(by_source) <= registry_total, with each alias counted once under
its canonical's source; identity off/unreadable fails open to per-listing for both.
"""
import pathlib
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _mk(rows, ident=True):
    from app.db import Base
    from app import models as Mo
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if ident:
        Base.metadata.create_all(eng)
    else:
        Mo.McpServerRegistry.__table__.create(eng)
    S = sessionmaker(bind=eng)
    with S() as s:
        for sid, src, tier, canon in rows:
            s.add(Mo.McpServerRegistry(server_id=sid, registry_source=src, risk_tier=tier))
            if ident and canon is not None:
                s.add(Mo.ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                                        identity_class="merged" if canon != sid else "single",
                                        canonical_server_id=canon, rule="t"))
        s.commit()
    return S


# gh (github) is canonical; gl (glama) is its alias; z (glama) stands alone.
BASE = [("gh", "github", "LOW", "gh"), ("gl", "glama", "CRITICAL", "gh"), ("z", "glama", "MEDIUM", "z")]


def _summary(S):
    import dashboard_summary_api as D
    with S() as s:
        return D.compute_summary(s)


def test_by_source_counts_each_server_once():
    out = _summary(_mk(BASE))
    assert out["registry_total"] == 2
    assert {x["source"]: x["count"] for x in out["by_source"]} == {"github": 1, "glama": 1}
    assert sum(x["count"] for x in out["by_source"]) <= out["registry_total"]


def test_source_whose_listings_are_all_aliases_drops_out():
    rows = BASE + [("p", "pulsemcp", None, "gh")]
    out = _summary(_mk(rows))
    assert "pulsemcp" not in {x["source"] for x in out["by_source"]}
    assert sum(x["count"] for x in out["by_source"]) <= out["registry_total"] == 2


def test_top10_ranked_after_alias_subtraction():
    # big: 5 listings, 4 of them aliases of b0 -> 1 server; mid: 3 standalone servers.
    rows = [("b0", "big", "LOW", "b0")] + [(f"b{i}", "big", "LOW", "b0") for i in range(1, 5)]
    rows += [(f"m{i}", "mid", "LOW", f"m{i}") for i in range(3)]
    rows += [(f"s{k}", f"src{k:02d}", "LOW", f"s{k}") for k in range(9)]   # 9 one-server sources
    out = _summary(_mk(rows))
    srcs = [x["source"] for x in out["by_source"]]
    assert srcs[0] == "mid" and len(srcs) == 10
    assert sum(x["count"] for x in out["by_source"]) <= out["registry_total"]


def test_internal_source_aliases_do_not_touch_public_sources():
    rows = BASE + [("cp", "candidate_promoter", None, "gh")]
    out = _summary(_mk(rows))
    assert {x["source"]: x["count"] for x in out["by_source"]} == {"github": 1, "glama": 1}


@pytest.mark.parametrize("mode", ["kill_switch", "no_identity_table"])
def test_fail_open_is_per_listing_for_kpi_and_sources_together(mode, monkeypatch):
    if mode == "kill_switch":
        monkeypatch.setenv("IDENTITY_RESOLVE", "0")
        S = _mk(BASE)
    else:
        S = _mk([(a, b, c, None) for a, b, c, _ in BASE], ident=False)
    out = _summary(S)
    assert out["registry_total"] == 3
    assert {x["source"]: x["count"] for x in out["by_source"]} == {"glama": 2, "github": 1}
    assert sum(x["count"] for x in out["by_source"]) <= out["registry_total"]


def test_partial_identity_failure_cannot_split_kpi_from_list(monkeypatch):
    """Red-team catch: two separate fail-open reads could leave the KPI per server and
    the list per listing (one read times out). One read means they fail open together."""
    from app import identity as I
    real = I._q
    calls = []

    def flaky(db, sql, params):
        calls.append(sql)
        return [] if len(calls) > 1 else real(db, sql, params)   # only the first read succeeds
    monkeypatch.setattr(I, "_q", flaky)
    out = _summary(_mk(BASE))
    assert sum(x["count"] for x in out["by_source"]) <= out["registry_total"]
