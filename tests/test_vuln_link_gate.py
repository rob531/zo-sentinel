"""The rating judge's limits on a scheduled advisory-link write (tools/evidence/vuln_link_gate.py)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "evidence"))
import vuln_link_gate as G  # noqa: E402


def _add(*sids):
    return [{"server_id": s, "advisory_id": "GHSA-%d" % i} for i, s in enumerate(sids)]


def _eff(sid, before="MEDIUM", after="MEDIUM", judged=False):
    return {"server_id": sid, "shown_before": before, "shown_after": after, "judge_decision": judged}


def test_a_run_that_changes_nothing_shown_is_written():
    got = G.decide(_add("a", "a", "b"), [_eff("a"), _eff("b")])
    assert got["decision"] == "write" and got["links_to_write"] == 3 and got["hold_servers"] == []


def test_no_links_is_nothing_to_write():
    assert G.decide([], [])["decision"] == "nothing_to_write"


def test_a_listing_that_would_leave_critical_is_held_and_the_rest_written():
    got = G.decide(_add("a", "b"), [_eff("a", "CRITICAL", "HIGH"), _eff("b")])
    assert got["decision"] == "write" and got["hold_servers"] == ["a"] and got["links_to_write"] == 1
    assert got["packet"][0]["why"] == "leaves_critical"


def test_a_listing_staying_critical_is_not_held():
    assert G.decide(_add("a"), [_eff("a", "CRITICAL", "critical")])["hold_servers"] == []


def test_a_judge_decided_listing_is_held():
    got = G.decide(_add("a"), [_eff("a", judged=True)])
    assert got["decision"] == "nothing_to_write" and got["packet"][0]["why"] == "judge_decision"


def test_a_listing_with_no_known_effect_is_held():
    got = G.decide(_add("a", "b"), [_eff("b")])
    assert got["hold_servers"] == ["a"] and got["packet"][0]["why"] == "effect_not_known"


def test_the_standing_hold_list_is_kept_and_not_sent_again():
    got = G.decide(_add("a", "b"), [_eff("a"), _eff("b")], hold=["a", "zz"])
    assert got["hold_servers"] == ["a"] and got["held_by_this_run"] == [] and got["links_held"] == 1


def test_twenty_five_shown_changes_pass_and_twenty_six_pause():
    ids = ["s%02d" % i for i in range(26)]
    eff = [_eff(s, "UNRATED", "MEDIUM") for s in ids]
    assert G.decide(_add(*ids[:25]), eff)["decision"] == "write"
    got = G.decide(_add(*ids), eff)
    assert got["decision"] == "pause" and len(got["packet"]) == 26


def test_the_limit_counts_the_whole_utc_day():
    eff = [_eff("a", "UNRATED", "MEDIUM")]
    assert G.decide(_add("a"), eff, changed_today=24)["decision"] == "write"
    assert G.decide(_add("a"), eff, changed_today=25)["decision"] == "pause"


def test_the_scheduled_run_holds_every_listing_whose_shown_rating_would_change():
    got = G.decide(_add("a", "b"), [_eff("a", "UNRATED", "MEDIUM"), _eff("b")], hold_shown_changes=True)
    assert got["decision"] == "write" and got["hold_servers"] == ["a"] and got["shown_changes_this_run"] == 0
    assert got["packet"][0]["why"] == "shown_change"


def test_the_command_writes_its_three_files_and_exit_code(tmp_path):
    wa, ef, log = tmp_path / "w.jsonl", tmp_path / "e.jsonl", tmp_path / "log.jsonl"
    wa.write_text("".join(json.dumps(r) + "\n" for r in _add("a", "b")), encoding="utf-8")
    ef.write_text(json.dumps(_eff("a", "UNRATED", "LOW")) + "\n" + json.dumps(_eff("b", judged=True)) + "\n",
                  encoding="utf-8")
    log.write_text(json.dumps({"day": "2027-01-03", "shown_changes": 25}) + "\n"
                   + json.dumps({"day": "2027-01-02", "shown_changes": 99}) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    base = ["--would-add", str(wa), "--effects", str(ef), "--out", str(out), "--day", "2027-01-03"]
    assert G.main(base) == 0
    assert json.loads((out / "decision.json").read_text())["decision"] == "write"
    assert (out / "hold.txt").read_text() == "b\n"
    assert G.main(base + ["--day-log", str(log)]) == 3
    assert len((out / "packet.jsonl").read_text().splitlines()) == 2


def test_it_refuses_to_write_inside_the_checkout(tmp_path):
    f = tmp_path / "x.jsonl"
    f.write_text("", encoding="utf-8")
    assert G.main(["--would-add", str(f), "--effects", str(f), "--out", str(G.ROOT / "zz_gate_out")]) == 2
