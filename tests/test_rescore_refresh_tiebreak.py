"""Q0184 regression tests: a capped refresh slice must be a representative sample
of its cohort, not a URL-alphabetical single-source block.

Every wave stamps ONE scored_at on all its rows, so the 2026-10-03 cohort is a
single 130,810-row tie (77% github, 14% npm, the rest glama/pulsemcp/
mcp_registry). The refresh sort keyed only on (changed, distrusted, scored_at),
so ties kept the registry's URL order. 'https://github.com/...' sorts first,
and the 12-23 wave was 21,836/21,839 github. Its maintainer_trust came out at
99.3% UNKNOWN_AUTHOR: the on-ladder rate is a property of the source (github
0.7-1.3%, npm 3-10% in every wave since 10-20), not of the model. score_validity
refused the wave. The next ~5 waves would walk the same github block.
"""
from __future__ import annotations

import importlib.util
import random
from collections import Counter
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "tools" / "rescore" / "weekly_rescore.py"
PHASES_PATH = ROOT / "tools" / "rescore" / "weekly_rescore_lib" / "phases.py"

OLD = datetime(2026, 10, 3, 20, 39, 17, 716015)
NEW = datetime(2026, 12, 15, 8, 35, 49)


@pytest.fixture(scope="module")
def wr():
    spec = importlib.util.spec_from_file_location("weekly_rescore", MODULE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cohort(n_github=7700, n_npm=1400, n_glama=900):
    """One tie cohort in registry URL order (how ph_export hands it over)."""
    rows = ([(f"gh{i:05d}", f"https://github.com/o{i:05d}/r", True) for i in range(n_github)]
            + [(f"gl{i:05d}", f"https://glama.ai/mcp/servers/{i:05d}", True) for i in range(n_glama)]
            + [(f"np{i:05d}", f"https://www.npmjs.com/package/p{i:05d}", True) for i in range(n_npm)])
    rows.sort(key=lambda r: (r[1], r[0]))
    return rows


def _src(sid):
    return sid[:2]


def test_capped_slice_is_representative_of_the_tie_cohort(wr):
    rows = _cohort()
    scored_at = {r[0]: OLD for r in rows}
    rows.sort(key=wr.refresh_sort_key(set(), set(), scored_at))
    mix = Counter(_src(r[0]) for r in rows[:2000])
    # cohort shares: gh 0.77, np 0.14, gl 0.09 -- a 2000 sample stays within a few points
    assert abs(mix["gh"] / 2000 - 0.77) < 0.04
    assert abs(mix["np"] / 2000 - 0.14) < 0.03
    assert abs(mix["gl"] / 2000 - 0.09) < 0.03


def test_old_key_reproduces_the_single_source_block(wr):
    """Pole B of the defect, pinned: the pre-fix key gives an all-github slice."""
    rows = _cohort()
    scored_at = {r[0]: OLD for r in rows}
    rows.sort(key=lambda r: (True, True, scored_at[r[0]]))
    assert Counter(_src(r[0]) for r in rows[:2000]) == {"gh": 2000}


def test_order_is_independent_of_input_order(wr):
    rows = _cohort(500, 200, 100)
    scored_at = {r[0]: OLD for r in rows}
    a = sorted(rows, key=wr.refresh_sort_key(set(), set(), scored_at))
    shuffled = rows[:]
    random.Random(7).shuffle(shuffled)
    b = sorted(shuffled, key=wr.refresh_sort_key(set(), set(), scored_at))
    assert [r[0] for r in a] == [r[0] for r in b]


def test_priority_keys_still_dominate_the_tiebreak(wr):
    rows = _cohort(300, 100, 0) + [("fresh1", "https://a.example/x", True)]
    scored_at = {r[0]: OLD for r in rows}
    scored_at["fresh1"] = NEW
    scored_at["gh00299"] = NEW
    changed = {"gh00150"}
    distrusted = {NEW}
    rows.sort(key=wr.refresh_sort_key(changed, distrusted, scored_at))
    assert rows[0][0] == "gh00150"                       # changed first
    assert {rows[1][0], rows[2][0]} == {"fresh1", "gh00299"}  # distrusted cohort next
    assert all(scored_at[r[0]] == OLD for r in rows[3:])     # then the old cohort


def test_sequential_waves_tile_the_cohort_without_overlap(wr):
    rows = _cohort(3000, 600, 400)
    scored_at = {r[0]: OLD for r in rows}
    seen = set()
    for wave in range(4):
        pool = sorted(rows, key=wr.refresh_sort_key(set(), set(), scored_at))
        cut = [r[0] for r in pool[:1000]]
        assert all(scored_at[s] == OLD for s in cut), f"wave {wave} reached rescored rows"
        assert not seen & set(cut)
        seen |= set(cut)
        for s in cut:                     # import stamps the wave's own scored_at
            scored_at[s] = datetime(2026, 12, 29, 9 + wave)
    assert len(seen) == 4000


def test_export_uses_the_shared_key():
    """The helper must be what ph_export sorts with, not a dead twin."""
    src = PHASES_PATH.read_text(encoding="utf-8")
    assert "refresh_rows.sort(key=refresh_sort_key(changed_priority, distrusted, scored_at))" in src
