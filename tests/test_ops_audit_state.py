"""Tests for tools/ops_audit_state.py -- the ops audit's spend memory.

The bugs under test are the ones that shipped a wrong number quietly:
history that was overwritten every run, and a delta that goes NEGATIVE
across a top-up.
"""
import json
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))

import ops_audit_state as oas  # noqa: E402


@pytest.fixture()
def statefile(tmp_path):
    return tmp_path / "ops_audit_state.json"


def test_missing_file_yields_empty_state_not_an_exception(statefile):
    st = oas.load(statefile)
    assert st["entries"] == [] and st["credits"] == []
    assert oas.month_to_date(st)["spend_usd"] is None


def test_v1_single_object_is_migrated_not_discarded(statefile):
    statefile.write_text(json.dumps({"date": "2026-07-26", "balance": 18.784}))
    st = oas.load(statefile)
    assert st["migrated_from"] == 1
    assert st["entries"] == [{"date": "2026-07-26", "at": "", "balance": 18.784}]


def test_corrupt_file_is_healed_rather_than_fatal(statefile):
    statefile.write_text("{not json at all")
    st = oas.load(statefile)
    assert st["entries"] == [] and st["migrated_from"] == "unreadable"


def test_history_accumulates_and_same_day_upserts(statefile):
    oas.record(20.0, "2026-07-01", statefile)
    oas.record(18.0, "2026-07-02", statefile)
    oas.record(17.5, "2026-07-02", statefile)   # re-run of the same day
    st = oas.load(statefile)
    assert [e["date"] for e in st["entries"]] == ["2026-07-01", "2026-07-02"]
    assert st["entries"][-1]["balance"] == 17.5


def test_mtd_is_plain_delta_when_no_credits(statefile):
    oas.record(25.0, "2026-07-01", statefile)
    oas.record(17.14, "2026-07-27", statefile)
    mtd = oas.month_to_date(oas.load(statefile), "2026-07")
    assert mtd["spend_usd"] == pytest.approx(7.86)
    assert mtd["complete_month"] is True and mtd["basis_days"] == 26


def test_midmonth_topup_does_not_make_spend_negative(statefile):
    """THE BUG: balance rose over the month, but $25 was spent."""
    oas.record(2.0, "2026-07-01", statefile)
    oas.record_credit(25.0, "2026-07-17", credit_id=3148330, path=statefile)
    oas.record(17.14, "2026-07-27", statefile)
    mtd = oas.month_to_date(oas.load(statefile), "2026-07")
    naive = 2.0 - 17.14
    assert naive < 0                              # what the old math said
    assert mtd["spend_usd"] == pytest.approx(9.86)  # 2 + 25 - 17.14
    assert mtd["credits_added"] == 25.0


def test_credit_recording_is_idempotent_on_id(statefile):
    oas.record_credit(25.0, "2026-07-17", credit_id=3148330, path=statefile)
    oas.record_credit(25.0, "2026-07-17", credit_id=3148330, path=statefile)
    assert len(oas.load(statefile)["credits"]) == 1


def test_same_invoice_recorded_as_int_then_str_is_ONE_credit(statefile):
    """THE 2026-08-06 INCIDENT, reproduced.

    The test directly above this one -- test_credit_recording_is_idempotent_on_id
    -- passes int 3148330 BOTH times, so it exercises the one case that was
    never broken. In production the id is written once by a Python caller (int)
    and re-recorded every morning through argparse, which has no `type=` and
    therefore yields str. ("id", 3148330) != ("id", "3148330"), the dedup filter
    matched nothing, and the single $25 top-up was counted twice:

        credits_ever             $25.00 -> $50.00
        since_funding.spend_usd  $10.23 -> $35.23
        budget.level             GREEN  -> RED

    A fabricated budget overrun, on an account funded once and still holding
    $14.77 -- and under the away window that RED emails the chairman.

    The lesson is not "add a test". It is that a fixture written by the same
    understanding that wrote the code agrees with the code: this file already
    had a test named for idempotency, using the very invoice that broke, and it
    could not see it. R4 -- run the case that ACTUALLY happened, in the types it
    actually arrives in.
    """
    oas.record_credit(25.0, "2026-07-17", credit_id=3148330, path=statefile)
    oas.record_credit(25.0, "2026-07-17", credit_id="3148330", path=statefile)
    credits = oas.load(statefile)["credits"]
    assert len(credits) == 1, credits
    assert sum(c["amount"] for c in credits) == 25.0


def test_same_invoice_recorded_as_str_then_int_is_ONE_credit(statefile):
    """The reverse order too, or the fix is merely order-dependent."""
    oas.record_credit(25.0, "2026-07-17", credit_id="3148330", path=statefile)
    oas.record_credit(25.0, "2026-07-17", credit_id=3148330, path=statefile)
    assert len(oas.load(statefile)["credits"]) == 1


def test_NEGATIVE_CONTROL_distinct_invoices_are_never_collapsed(statefile):
    """The assertion that has to be able to go RED.

    A record_credit() that dropped every prior credit would satisfy all three
    idempotency tests above while silently erasing funding history -- the same
    $25-vs-$50 error with the sign flipped, and it would UNDER-report burn,
    which is the direction that costs money rather than merely alarming.
    """
    oas.record_credit(25.0, "2026-07-17", credit_id=3148330, path=statefile)
    oas.record_credit(25.0, "2026-08-01", credit_id=3999999, path=statefile)
    credits = oas.load(statefile)["credits"]
    assert len(credits) == 2, credits
    assert sum(c["amount"] for c in credits) == 50.0


def test_blank_id_is_absent_not_an_id_whose_value_is_empty(statefile):
    """An empty --id from the shell must fall back to the (date, amount) key."""
    oas.record_credit(25.0, "2026-07-17", credit_id="", path=statefile)
    oas.record_credit(25.0, "2026-07-17", credit_id="   ", path=statefile)
    credits = oas.load(statefile)["credits"]
    assert len(credits) == 1, credits
    assert credits[0]["id"] is None


def test_credit_before_first_entry_is_not_double_counted(statefile):
    """A top-up that predates the first sample is already IN that balance."""
    oas.record_credit(25.0, "2026-07-01", credit_id=1, path=statefile)
    oas.record(25.0, "2026-07-10", statefile)
    oas.record(20.0, "2026-07-20", statefile)
    mtd = oas.month_to_date(oas.load(statefile), "2026-07")
    assert mtd["spend_usd"] == pytest.approx(5.0)
    assert mtd["credits_added"] == 0.0


def test_mtd_declares_a_partial_basis(statefile):
    """History that starts mid-month must not masquerade as a full month."""
    oas.record(18.78, "2026-07-26", statefile)
    oas.record(17.14, "2026-07-27", statefile)
    mtd = oas.month_to_date(oas.load(statefile), "2026-07")
    assert mtd["complete_month"] is False
    assert mtd["basis_days"] == 1
    assert mtd["first_entry_date"] == "2026-07-26"


def test_cli_round_trip(statefile, capsys):
    oas.main(["record", "--balance", "17.14", "--date", "2026-07-27",
              "--path", str(statefile), "--month", "2026-07"])
    out = json.loads(capsys.readouterr().out)
    assert out["entries"] == 1 and out["mtd"]["current_balance"] == 17.14


def test_since_funding_is_exact_without_history(statefile):
    """One credit + one balance is enough -- no dense history required."""
    oas.record_credit(25.0, "2026-07-17", credit_id=3148330, path=statefile)
    oas.record(17.10, "2026-07-27", statefile)
    sf = oas.since_funding(oas.load(statefile))
    assert sf["spend_usd"] == pytest.approx(7.90)
    assert sf["credits_ever"] == 25.0 and sf["last_funded"] == "2026-07-17"


def test_since_funding_beats_a_thin_monthly_basis(statefile):
    """The month delta UNDERSTATES the burn when history starts late; the
    funding-based number does not. Both are reported for exactly this reason."""
    oas.record_credit(25.0, "2026-07-17", credit_id=1, path=statefile)
    oas.record(18.78, "2026-07-26", statefile)
    oas.record(17.10, "2026-07-27", statefile)
    st = oas.load(statefile)
    assert oas.month_to_date(st, "2026-07")["spend_usd"] == pytest.approx(1.68)
    assert oas.since_funding(st)["spend_usd"] == pytest.approx(7.90)


def test_since_funding_declines_to_guess_without_a_credit_event(statefile):
    oas.record(17.10, "2026-07-27", statefile)
    assert oas.since_funding(oas.load(statefile))["spend_usd"] is None



if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))


# --- FU-035: THE BUDGET LINE IS NOW CODE, NOT PROSE ------------------------
# A threshold that lives only in a SKILL's prose fires only if the reading
# agent applies it. These pin the verdict itself.


def _state_with(balance, credits=25.0):
    st = oas.empty_state()
    st["entries"] = [{"date": "2026-07-29", "at": "x", "balance": balance}]
    if credits is not None:
        st["credits"] = [{"date": "2026-07-17", "at": "x", "amount": credits,
                          "id": 1}]
    return st


def _thin_complete(first_balance, last_balance, prior_credit=25.0):
    # A month OBSERVED FROM THE 1ST with two consecutive gap-free days: THIN
    # (basis_days 1 < MTD_DENSE_MIN_DAYS) but COMPLETE, so MTD is the trustworthy
    # trigger (thin-complete re-file 2026-12-03). The credit predates the month,
    # so in-month credits are 0 and the balance drop is pure spend.
    st = oas.empty_state()
    st["entries"] = [{"date": "2026-07-01", "at": "x", "balance": first_balance},
                     {"date": "2026-07-02", "at": "x", "balance": last_balance}]
    st["credits"] = [{"date": "2026-06-15", "at": "x", "amount": prior_credit,
                      "id": 1}]
    return st


def test_budget_green_below_the_red_line():
    # Thin-but-complete month: $9.56 spent in-month -> GREEN on MTD, not the old
    # since_funding false-RED.
    b = oas.budget_status(_thin_complete(25.0, 15.44), month="2026-07")
    assert b["level"] == "GREEN"
    assert b["metric"] == "mtd__thin_complete"
    assert b["spend_usd"] == pytest.approx(9.56)
    assert b["remaining_usd"] == pytest.approx(15.44)


def test_budget_red_exactly_at_the_line_is_red_not_green():
    # ">=$20 spent" -- the boundary belongs to RED. $25 -> $5 = $20 in-month.
    b = oas.budget_status(_thin_complete(25.0, 5.0), month="2026-07")
    assert b["spend_usd"] == pytest.approx(20.0)
    assert b["level"] == "RED"


def test_budget_red_above_the_line():
    b = oas.budget_status(_thin_complete(25.0, 1.0), month="2026-07")
    assert b["level"] == "RED"


def test_no_credit_history_is_UNKNOWN_never_a_confident_green():
    # The FU-035 failure shape: absent history must not read as all-clear.
    b = oas.budget_status(_state_with(15.44, credits=None))
    assert b["level"] == "UNKNOWN"
    assert b["level"] != "GREEN"
    assert b["spend_usd"] is None


def test_thin_incomplete_month_is_unknown_not_a_since_funding_false_red():
    # thin-complete re-file 2026-12-03: two same-month entries that do NOT start
    # on the 1st -> the month is thin AND incomplete, so MTD under-reports and
    # since_funding is NOT a RED trigger (it only climbs on drawdown and latches
    # a false RED forever on a healthy account). The honest verdict is UNKNOWN --
    # a finding, never a since_funding-driven false RED and never a silent GREEN.
    st = oas.empty_state()
    st["entries"] = [{"date": "2026-07-28", "at": "x", "balance": 7.0},
                     {"date": "2026-07-29", "at": "x", "balance": 5.0}]
    st["credits"] = [{"date": "2026-07-17", "at": "x", "amount": 25.0, "id": 1}]
    b = oas.budget_status(st, month="2026-07")
    assert b["level"] == "UNKNOWN"
    assert b["metric"] == "thin_incomplete__unknown"
    assert b["since_funding_usd"] == pytest.approx(20.0)  # reported, not the trigger


def test_show_actually_emits_the_budget_block(statefile, capsys):
    # An uncalled helper is a placebo -- assert the CLI surfaces the verdict.
    # A thin-but-complete healthy month (prior-month credit, flat balance from
    # the 1st) must read GREEN through the CLI.
    oas.record_credit(25.0, "2026-06-15", 1, path=statefile)
    oas.record(15.44, "2026-07-01", statefile)
    oas.record(15.44, "2026-07-02", statefile)
    rc = oas.main(["show", "--path", str(statefile), "--month", "2026-07"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["budget"]["level"] == "GREEN"
    assert out["budget"]["metric"] == "mtd__thin_complete"
    assert out["budget"]["red_at_usd"] == 20.0


# --- FU-035 cure: MTD-when-dense basis selection -----------------------------
# (peer decision budget-basis-mtd-when-dense, CLEARED 2026-10-25). since_funding
# is a LIFETIME figure that only climbs on drawdown, so once it crosses $20 it
# latches RED forever on a healthy account (latched 2026-09-29). The budget is a
# MONTHLY one, so a DENSE month (complete_month and basis_days >= 7) is judged on
# month-to-date instead. BOTH poles are pinned: the cure must still RED a real
# monthly overspend, or it is a blind GREEN. A fixed month= is passed so the
# verdict never depends on today() -- that scar (a test that expires unattended)
# already cost this suite a red month-boundary once.


def _dense_month(first_date, first_balance, last_date, last_balance, credits):
    st = oas.empty_state()
    st["entries"] = [{"date": first_date, "at": "x", "balance": first_balance},
                     {"date": last_date, "at": "x", "balance": last_balance}]
    st["credits"] = [{"date": d, "at": "x", "amount": a, "id": i}
                     for (d, a, i) in credits]
    return st


def test_dense_month_is_judged_on_mtd_not_the_latched_lifetime_red():
    # The live 2026-10 shape: MTD $11.23 is GREEN while lifetime since_funding
    # $31.32 would latch RED. A dense month must read the MONTHLY figure. This
    # test REDS on the old since_funding-only code -- it is the discriminator.
    st = _dense_month("2026-10-01", 4.91, "2026-10-29", 3.68,
                      [("2026-10-06", 10.0, "a"), ("2026-07-17", 25.0, "b")])
    b = oas.budget_status(st, month="2026-10")
    assert b["metric"] == "mtd__dense"
    assert b["spend_usd"] == pytest.approx(11.23)
    assert b["level"] == "GREEN"
    # the lifetime figure is still REPORTED (so the operator sees it) and WOULD
    # have tripped RED -- it simply no longer triggers.
    assert b["since_funding_usd"] == pytest.approx(31.32)
    assert b["since_funding_usd"] >= b["red_at_usd"]


def test_dense_month_still_REDS_a_real_monthly_overspend():
    # POSITIVE CONTROL: the cure is not a blind GREEN. Open the month at $25 and
    # draw down to $3 => $22 spent in-month, with no in-month top-up to mask it.
    st = _dense_month("2026-11-01", 25.0, "2026-11-20", 3.0,
                      [("2026-10-15", 25.0, "a")])
    b = oas.budget_status(st, month="2026-11")
    assert b["metric"] == "mtd__dense"
    assert b["spend_usd"] == pytest.approx(22.0)
    assert b["level"] == "RED"


def test_thin_month_with_gaps_is_unknown_not_a_since_funding_false_red():
    # thin-complete re-file 2026-12-03: first entry IS on the 1st but the 4-day
    # span holds only 2 samples (missing_days 2), so the month is thin AND gapped
    # -- MTD under-reports the unobserved days. The old code fell back to
    # since_funding and latched a $21 false RED on a healthy account; the honest
    # verdict is now UNKNOWN (a finding), never a since_funding-driven RED.
    st = _dense_month("2026-10-01", 5.0, "2026-10-04", 4.0,
                      [("2026-07-17", 25.0, "a")])
    assert oas.month_to_date(st, month="2026-10")["missing_days"] == 2
    b = oas.budget_status(st, month="2026-10")
    assert b["metric"] == "thin_incomplete__unknown"
    assert b["level"] == "UNKNOWN"
    assert b["since_funding_usd"] == pytest.approx(21.0)  # reported, not the trigger


def test_thin_complete_gapfree_month_is_measured_green_not_a_false_red():
    # thin-complete re-file 2026-12-03, THE core new behavior: a healthy month
    # observed from the 1st with no gaps reads GREEN on its measured MTD even
    # though basis_days < MTD_DENSE_MIN_DAYS -- the exact first-of-month false RED
    # the old since_funding fallback produced. Prior-month credit => in-month
    # credits 0, flat balance => $0 spend.
    st = _dense_month("2026-10-01", 9.0, "2026-10-02", 9.0,
                      [("2026-09-15", 25.0, "a")])
    b = oas.budget_status(st, month="2026-10")
    assert b["metric"] == "mtd__thin_complete"
    assert b["level"] == "GREEN"
    # lifetime since_funding ($16) is still REPORTED but did not trigger.
    assert b["since_funding_usd"] == pytest.approx(16.0)


def test_thin_complete_month_still_REDS_a_real_overspend():
    # POSITIVE CONTROL for the thin-complete path: not a blind GREEN. $25 -> $2
    # over two gap-free days from the 1st = $23 in-month, no masking top-up.
    st = _dense_month("2026-10-01", 25.0, "2026-10-02", 2.0,
                      [("2026-09-15", 25.0, "a")])
    b = oas.budget_status(st, month="2026-10")
    assert b["metric"] == "mtd__thin_complete"
    assert b["spend_usd"] == pytest.approx(23.0)
    assert b["level"] == "RED"


# --- observation coverage (FU-207 class) -------------------------------------
# The audit is the only writer of entries[], so a missing date is a missed run.
# These pin a REPORT, not a gate: no exit code or verdict depends on them.

def _st(dates):
    return {"schema": 2,
            "entries": [{"date": d, "at": d + "T00:00:00+00:00",
                         "balance": 10.0} for d in dates],
            "credits": []}


def test_coverage_names_the_day_the_lane_did_not_run():
    c = oas.coverage(_st(["2026-07-01", "2026-07-03"]))
    assert c["missing_dates"] == ["2026-07-02"]
    assert c["complete"] is False
    assert c["observed_days"] == 2
    assert c["span_days"] == 3


def test_coverage_catches_a_gap_in_a_MONTH_SEAM():
    """THE CASE THE FIRST DRAFT COULD NOT SEE, pinned so it cannot regress.

    The live 2026-08-01 file: 07-26..07-30 then 08-01, missing 07-31. Scoped
    to July it is complete; scoped to August it is complete; the missed run
    is only visible when the scan spans months. A month-scoped detector
    reports CLEAN on the exact event it was built for.
    """
    real = ["2026-07-26", "2026-07-27", "2026-07-28", "2026-07-29",
            "2026-07-30", "2026-08-01"]
    assert oas.coverage(_st(real), month="2026-07")["complete"] is True
    assert oas.coverage(_st(real), month="2026-08")["complete"] is True
    c = oas.coverage(_st(real))          # default scope = all history
    assert c["missing_dates"] == ["2026-07-31"]
    assert c["scope"] == "all"


def test_coverage_is_clean_when_every_day_was_observed():
    c = oas.coverage(_st(["2026-07-01", "2026-07-02", "2026-07-03"]))
    assert c["missing_dates"] == []
    assert c["complete"] is True
    assert c["observed_days"] == c["span_days"] == 3


def test_no_entries_is_unknown_coverage_not_complete():
    # R6: unknown != zero. An empty history must not report itself complete.
    c = oas.coverage(_st([]))
    assert c["complete"] is None
    assert c["observed_days"] == 0


def test_mtd_carries_observed_days_beside_its_calendar_basis():
    # The whole point: basis_days is a calendar span and can overstate how
    # much of the window was actually looked at.
    st = _st(["2026-07-01", "2026-07-03"])
    m = oas.month_to_date(st, month="2026-07")
    assert m["basis_days"] == 2          # calendar span, unchanged
    assert m["observed_days"] == 2       # but only 2 of the 3 days were seen
    assert m["missing_days"] == 1


def test_show_emits_coverage_and_does_not_scope_it_to_the_month(tmp_path,
                                                               capsys):
    """An uncalled helper is a placebo -- and a MIS-called one is worse.

    `--month` narrows the MTD read; passing it through to coverage would
    reintroduce the seam blindness above, so show must call coverage with
    no month even when the user asked for one.
    """
    p = tmp_path / "s.json"
    oas.save(_st(["2026-07-30", "2026-08-01"]), p)
    rc = oas.main(["show", "--month", "2026-08", "--path", str(p)])
    assert rc == 0                       # report, not a gate
    out = json.loads(capsys.readouterr().out)
    assert out["coverage"]["missing_dates"] == ["2026-07-31"]
    assert out["mtd"]["month"] == "2026-08"   # --month still honoured by mtd


# ---------------------------------------------------------------------------
# FU-268: an in-memory call must not persist to DEFAULT_PATH.
#
# On 2026-08-06 a read-only probe called record_credit(state={"credits": []})
# with no path=. Because save() resolves `path or DEFAULT_PATH`, that partial
# state was written over D:\zo\runs\ops_audit_state.json -- 11 balance samples
# and schema:2 destroyed, a real top-up re-dated, a fabricated invoice appended,
# budget.level blinded to UNKNOWN. The file had already been clobbered once, on
# 2026-07-28, by a different lane.
#
# Two of these tests are POSITIVE CONTROLS. Without them a `pass` is blind: a
# record_credit() that wrote nothing at all, ever, would satisfy the first two.
# ---------------------------------------------------------------------------


@pytest.fixture()
def canonical(tmp_path, monkeypatch):
    """A populated DEFAULT_PATH standing in for the live state file."""
    p = tmp_path / "canonical.json"
    p.write_text(json.dumps({
        "schema": 2,
        "entries": [{"date": "2026-08-05", "at": "", "balance": 14.77}],
        "credits": [{"date": "2026-07-17", "at": "", "amount": 25.0,
                     "id": "3148330", "source": "vast_invoice"}],
    }), encoding="utf-8")
    monkeypatch.setattr(oas, "DEFAULT_PATH", p)
    return p


def test_record_credit_with_state_and_no_path_leaves_default_file_untouched(canonical):
    before = canonical.read_bytes()
    st = oas.record_credit(25.0, "2026-01-01", credit_id="probe",
                           state={"credits": []})
    assert canonical.read_bytes() == before, (
        "an in-memory call persisted over DEFAULT_PATH -- FU-268 regression")
    assert len(st["credits"]) == 1, "the caller must still get its state back"


def test_record_with_state_and_no_path_leaves_default_file_untouched(canonical):
    before = canonical.read_bytes()
    oas.record(1.23, date="2026-01-01", state={"entries": [], "credits": []})
    assert canonical.read_bytes() == before, (
        "an in-memory call persisted over DEFAULT_PATH -- FU-268 regression")


def test_control_explicit_path_still_writes_even_with_state(statefile):
    """POSITIVE CONTROL. Naming a path is how you ask for persistence."""
    oas.record_credit(25.0, "2026-07-17", credit_id=3148330,
                      state={"credits": []}, path=statefile)
    assert statefile.exists()
    assert len(json.loads(statefile.read_text())["credits"]) == 1


def test_control_no_state_still_persists_to_the_default_file(canonical):
    """POSITIVE CONTROL. The ordinary CLI path -- no state= -- must still write.

    Insensitive to the fix by design: this is what makes it a control rather
    than a second positive. A fix that suppressed every write would pass the
    two assertions above and fail here.
    """
    oas.record_credit(25.0, "2026-08-06", credit_id="9000001")
    creds = json.loads(canonical.read_text())["credits"]
    assert {c["id"] for c in creds} == {"3148330", "9000001"}
    assert len(json.loads(canonical.read_text())["entries"]) == 1, (
        "the pre-existing history must survive a normal write")
