"""harvest/acp_registry_reading.py: shape totals and repository matching, with made-up names only."""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "harvest"))
import acp_registry_reading as R  # noqa: E402


def bin_entry(i, sums):
    return {"id": f"a{i}", "name": f"A{i}", "repository": f"https://github.com/example-org/a{i}",
            "distribution": {"binary": {f"t{j}": ({"sha256": "0" * 64} if s else {"cmd": "./x"}) for j, s in enumerate(sums)}}}


REG = {"agents": [
    bin_entry(1, [True, True]),
    bin_entry(2, [True, False]),
    {"id": "n1", "name": "N1", "repository": "https://github.com/example-org/n1", "distribution": {"npx": {"package": "@example/n1@1.2.3"}}},
    {"id": "n2", "name": "N2", "distribution": {"npx": {"package": "n2"}}},
    {"id": "n3", "name": "N3", "distribution": {"npx": {"package": "n3@latest"}}},
    {"id": "u1", "name": "U1", "distribution": {"uvx": {"package": "u1==0.1.4"}}},
    {"id": "u2", "name": "U2", "distribution": {"uvx": {"package": "u2"}}},
]}


def test_pinning():
    assert R.is_pinned("@example/n1@1.2.3") and R.is_pinned("u1==0.1.4") and R.is_pinned("u@0.1.44")
    assert not R.is_pinned("n2") and not R.is_pinned("@example/n2") and not R.is_pinned("n3@latest")
    assert not R.is_pinned("n@^1.2.3") and not R.is_pinned(None)


def test_shape():
    assert R.shape(REG) == {"agents": 7, "binary_entries": 2, "binary_without_checksum": 1, "unpinned_runner_entries": 3}
    assert R.shape({})["agents"] == 0 and R.shape({"agents": "x"})["agents"] == 0


def fake(q):
    book = {"a1": [{"url": "https://github.com/Example-Org/a1.git"}], "n1": [{"url": "https://github.com/other/n1"}]}
    return book.get(q, [])


def test_match_rule_on_hit_and_miss():
    assert R.match_entry(REG["agents"][0], fake) is True          # case and .git suffix do not matter
    assert R.match_entry(REG["agents"][2], fake) is False         # same short name, another owner: not a match
    assert R.match_entry(REG["agents"][3], fake) is None          # no repository: cannot be matched


def test_match_totals_and_unproven_rule():
    out = R.match(REG, fake, REG["agents"][0], REG["agents"][2])
    assert out["checks_proven"] == 2 and (out["matched"], out["unmatched"], out["no_repository"]) == (1, 2, 4)
    bad = R.match(REG, fake, REG["agents"][1], REG["agents"][2])  # the "hit" is not a hit: nothing is counted
    assert bad["checks_proven"] == 1 and bad["matched"] == 0 and bad["unmatched"] == 0


def test_cli_shape_only(tmp_path):
    (tmp_path / "r.json").write_text(json.dumps(REG))
    assert R.main(["--from", str(tmp_path / "r.json"), "--out", str(tmp_path / "o"), "--no-lookup"]) == 0
    assert json.loads((tmp_path / "o" / "r0.json").read_text())["agents"] == 7
    (tmp_path / "e.json").write_text("{}")
    assert R.main(["--from", str(tmp_path / "e.json"), "--out", str(tmp_path / "o2"), "--no-lookup"]) == 1
