"""identity_switch: which listings a set of links moves, and which links are never made."""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools/canonical")]
import identity_switch as W  # noqa: E402
import trust_gating_override as T  # noqa: E402
import version_floors as V  # noqa: E402

K = "github.com/acme/acme-tool"


def row(i, source, url, name, tier, base, main=None, desc="", meta=None):
    return dict(zip(W.COLS, (i, source, url, name, json.dumps(meta or {}), tier, desc, base, base, main or i)))


def world(p_tier="LOW", g_tier="HIGH", p_url="https://www.npmjs.com/package/acme-tool", p_name="acme-tool", **kw):
    g = row("g", "github", "https://github.com/acme/acme-tool", "acme/acme-tool", g_tier, K, meta={"stars": 7})
    p = row("p", "npm", p_url, p_name, p_tier, "pkg:npm/" + p_name, **kw)
    return {"g": g, "p": p}


def test_a_link_shows_the_main_listings_rating():
    rows = world()
    keep, dropped, moved = W.vet(rows, {"p": K}, {"p": "proof"})
    assert keep == {"p": K} and not dropped and [(r["server_id"], a, b) for r, a, b in moved] == [("p", "p", "g")]
    [d] = W.dry_rows(rows, moved, keep, {"p": "package"}, {"g"})
    assert (d["old"], d["new"], d["stars"], d["lookups_30d"], d["protected"], d["official"]) == ("LOW", "HIGH", 7, 1, [], False)
    assert d["evidence"]["listing"]["package"] == "npm/acme-tool" and d["evidence"]["main_listing"]["repository"] == K


def test_equal_ratings_are_not_in_the_file_and_unrated_is():
    rows = world(g_tier="LOW")
    assert W.dry_rows(rows, W.simulate(rows, {"p": K}), {"p": K}, {}) == []
    rows = world(p_tier="unassessed")
    [d] = W.dry_rows(rows, W.simulate(rows, {"p": K}), {"p": K}, {})
    assert (d["old"], d["new"]) == ("UNRATED", "HIGH")


def test_protected_listings_never_move():
    (eco, name), _ = next(iter(V.FLOORS.items()))
    assert eco == "npm"
    rows = world(p_url="https://www.npmjs.com/package/" + name, p_name=name)
    assert W.vet(rows, {"p": K}, {"p": "proof"})[1] == {"p": "protected listing: version_floor"}
    rows = world()
    reported = sorted(T.REPORTED_SERVER_IDS)[0]
    rows[reported] = dict(rows.pop("p"), server_id=reported, main=reported)
    keep, dropped, moved = W.vet(rows, {reported: K}, {reported: "proof"})
    assert not keep and not moved and "public_report" in dropped[reported]


def test_withheld_and_model_lowering_and_same_rating():
    assert W.vet(world(desc="pays with x402"), {"p": K}, {"p": "proof"})[1] == {"p": "rating withheld"}
    rows = world(p_tier="CRITICAL")
    assert W.vet(rows, {"p": K}, {"p": "model"})[1] == {"p": "would lower a rating without fixed proof"}
    assert W.vet(rows, {"p": K}, {"p": "both"})[0] == {"p": K}
    assert W.vet(rows, {"p": K}, {"p": "proof"}, only="same")[1] == {"p": W.ASK_JUDGE}
    assert W.vet(world(g_tier="LOW"), {"p": K}, {"p": "proof"}, only="same")[0] == {"p": K}
    assert W.vet(rows, {"p": K}, {"p": "proof"}, only="from_unrated")[1] == {"p": W.ASK_JUDGE}
    assert W.vet(world(p_tier=None), {"p": K}, {"p": "proof"}, only="from_unrated")[0] == {"p": K}


def test_a_listing_stored_as_unrated_on_purpose_is_left_alone():
    for kw in ({"p_tier": "UNRATED"}, {"g_tier": "UNRATED"}, {"p_tier": "unrated "}):
        for only in (None, "same", "from_unrated"):
            keep, dropped, moved = W.vet(world(**kw), {"p": K}, {"p": "proof"}, only=only)
            assert (keep, dropped, moved) == ({}, {"p": "rating withheld"}, [])
    assert W.vet(world(p_tier="unassessed"), {"p": K}, {"p": "proof"})[0] == {"p": K}      # not assessed yet is not withheld


def test_a_link_may_not_split_the_group_it_leaves():
    rows = world()
    # A directory row that names the same package today shows the package listing's rating.
    rows["d"] = row("d", "glama", "https://glama.ai/x", "Acme", "MEDIUM", "pkg:npm/acme-tool", "p",
                    meta={"npm_package": "acme-tool"})
    assert W.vet(rows, {"p": K}, {"p": "proof"})[1] == {"p": "would split a group"}
    keep, dropped, moved = W.vet(rows, {"p": K, "d": K}, {"p": "proof", "d": "proof"})
    assert set(keep) == {"p", "d"} and not dropped and {b for _, _, b in moved} == {"g"}
