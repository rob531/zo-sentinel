"""Tests for app/lookup_miss.py (report-only lookup-miss tripwire, I-089 T1).

Offline and deterministic. Undo: delete this file and app/lookup_miss.py.
"""
import ast
import json
import pathlib

from app import lookup_miss as lm

KEY = b"unit-test-key-0123456789"
OTHER_KEY = b"another-test-key-9876543210"
TODAY = "2026-12-20"


def _asked(store, name, days, key=KEY, source="mcp"):
    for day in days:
        assert lm.record_miss(store, name, key, day, source) == lm.RECORDED


def _store_three_days(name="Acme-Weather_Server"):
    store = {}
    _asked(store, name, ["2026-12-01", "2026-12-03", "2026-12-05"])
    return store


# ---- key handling -------------------------------------------------------

def test_no_default_key():
    assert lm.load_key({}) is None
    assert lm.load_key({lm.KEY_ENV_VAR: ""}) is None
    assert lm.load_key({lm.KEY_ENV_VAR: "short"}) is None
    assert lm.load_key({lm.KEY_ENV_VAR: "0123456789abcdef"}) == b"0123456789abcdef"


def test_no_key_records_nothing():
    store = {}
    assert lm.record_miss(store, "some-name", None, TODAY) == lm.SKIPPED_NO_KEY
    assert lm.record_miss(store, "some-name", b"short", TODAY) == lm.SKIPPED_NO_KEY
    assert store == {}
    assert lm.miss_key("some-name", None) is None


def test_hash_is_keyed_and_normalised():
    a = lm.miss_key("Acme_Weather.Server", KEY)
    assert a == lm.miss_key("acme-weather-server", KEY)
    assert a == lm.miss_key("  ACME--weather__server ", KEY)
    assert a != lm.miss_key("acme-weather-server", OTHER_KEY)
    assert a != lm.miss_key("acme-weather-servers", KEY)
    assert len(a) == 64


# ---- no raw names kept --------------------------------------------------

def test_store_holds_no_raw_name_or_free_text():
    store = {}
    lm.record_miss(store, "Private-Internal-Tool", KEY, TODAY, source="user typed: private-internal-tool")
    blob = json.dumps(store).lower()
    assert "private" not in blob and "internal" not in blob and "typed" not in blob
    (row,) = store.values()
    assert row["sources"] == ["other"]
    assert set(row) == {"days", "sources"}


# ---- the positive case --------------------------------------------------

def test_lead_when_asked_on_several_days_before_listing():
    store = _store_three_days()
    rep = lm.find_leads(store, [("acme.weather.server", "2026-12-10")], KEY, TODAY)
    assert rep["status"] == lm.STATUS_COMPLETE
    (lead,) = rep["leads"]
    assert lead["name"] == "acme.weather.server"
    assert lead["first_asked"] == "2026-12-01"
    assert lead["first_listed"] == "2026-12-10"
    assert lead["times_asked_before_listing"] == 3
    assert lead["days_asked_before_listing"] == 3
    assert "2026-12-01" in lead["note"] and "2026-12-10" in lead["note"]


# ---- negative controls (must NOT produce a lead) ------------------------

def test_negative_one_off_miss():
    store = {}
    _asked(store, "one-off", ["2026-12-01"])
    assert lm.find_leads(store, [("one-off", "2026-12-10")], KEY, TODAY)["leads"] == []


def test_negative_many_asks_on_a_single_day():
    store = {}
    _asked(store, "burst", ["2026-12-01"] * 9)
    assert lm.find_leads(store, [("burst", "2026-12-10")], KEY, TODAY)["leads"] == []


def test_negative_asked_only_after_or_on_listing_day():
    store = {}
    _asked(store, "late", ["2026-12-10", "2026-12-11", "2026-12-12"])
    assert lm.find_leads(store, [("late", "2026-12-10")], KEY, TODAY)["leads"] == []


def test_negative_never_listed_name_stays_unreadable():
    store = _store_three_days("secret-project-x")
    rep = lm.find_leads(store, [("unrelated", "2026-12-10")], KEY, TODAY)
    assert rep["leads"] == []
    assert "secret" not in json.dumps(rep) and "secret" not in json.dumps(store)


def test_negative_own_jobs_not_counted():
    store = {}
    for day in ["2026-12-01", "2026-12-02", "2026-12-03"]:
        assert lm.record_miss(store, "own", KEY, day, is_own=True) == lm.SKIPPED_OWN
    assert store == {}


def test_negative_wrong_key_does_not_join():
    store = _store_three_days()
    assert lm.find_leads(store, [("acme-weather-server", "2026-12-10")], OTHER_KEY, TODAY)["leads"] == []


# ---- broken input never reads as clean ----------------------------------

def test_broken_listings_land_on_incomplete():
    store = _store_three_days()
    listings = [("acme-weather-server", "not-a-date"), ("x",), None, ("", "2026-12-10"), (42, "2026-12-10")]
    rep = lm.find_leads(store, listings, KEY, TODAY)
    assert rep["status"] == lm.STATUS_INCOMPLETE
    assert rep["leads"] == []
    assert rep["listings_unreadable"] == 5
    assert "could not be read" in rep["not_read"]


def test_no_listings_is_incomplete_not_complete():
    rep = lm.find_leads(_store_three_days(), [], KEY, TODAY)
    assert rep["status"] == lm.STATUS_INCOMPLETE
    assert "nothing was compared" in rep["not_read"]


def test_no_key_report_is_not_run():
    rep = lm.find_leads(_store_three_days(), [("acme-weather-server", "2026-12-10")], None, TODAY)
    assert rep["status"] == lm.STATUS_NOT_RUN and rep["leads"] == []
    assert "No key" in rep["not_read"]


def test_complete_empty_report_is_not_an_all_clear():
    rep = lm.find_leads({}, [("fine", "2026-12-10")], KEY, TODAY)
    assert rep["status"] == lm.STATUS_COMPLETE and rep["leads"] == []
    assert "not evidence" in rep["not_read"]


def test_broken_record_inputs_are_skipped_and_corrupt_rows_do_not_lead():
    store = {}
    assert lm.record_miss(store, None, KEY, TODAY) == lm.SKIPPED_BAD_NAME
    assert lm.record_miss(store, "...", KEY, TODAY) == lm.SKIPPED_BAD_NAME
    assert lm.record_miss(store, "a\x00b", KEY, TODAY) == lm.SKIPPED_BAD_NAME
    assert lm.record_miss(store, "x" * 201, KEY, TODAY) == lm.SKIPPED_BAD_NAME
    assert lm.record_miss(store, "ok", KEY, "yesterday") == lm.SKIPPED_BAD_DAY
    assert store == {}
    bad = {lm.miss_key("ok", KEY): {"days": {"junk": "many", "2026-12-01": "x"}}, lm.miss_key("ok2", KEY): "oops"}
    rep = lm.find_leads(bad, [("ok", "2026-12-10"), ("ok2", "2026-12-10")], KEY, TODAY)
    assert rep["leads"] == []


# ---- housekeeping -------------------------------------------------------

def test_store_cap_and_expiry():
    store = {}
    assert lm.record_miss(store, "a", KEY, TODAY, max_keys=1) == lm.RECORDED
    assert lm.record_miss(store, "b", KEY, TODAY, max_keys=1) == lm.SKIPPED_STORE_FULL
    assert lm.record_miss(store, "a", KEY, TODAY, max_keys=1) == lm.RECORDED
    assert len(store) == 1

    store = {}
    _asked(store, "old", ["2026-01-01"])
    _asked(store, "mixed", ["2026-01-01", "2026-12-01"])
    assert lm.expire(store, "bad-date") == 0 and len(store) == 2
    assert lm.expire(store, TODAY) == 1
    (row,) = store.values()
    assert lm.summarise(row) == {
        "readable": True, "first_day": "2026-12-01", "last_day": "2026-12-01", "count": 1, "distinct_days": 1, "sources": ["mcp"],
    }


def test_module_is_standard_library_only_and_has_no_io():
    src = pathlib.Path(lm.__file__).read_text(encoding="utf-8")
    imported = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= {"__future__", "datetime", "hashlib", "hmac", "os", "re", "unicodedata", "typing"}
    for banned in ("open(", "urllib", "requests", "sqlalchemy", "print("):
        assert banned not in src


# ---- review additions: hostile input must not crash or read as complete ----

def test_repetitive_key_counts_as_no_key():
    for weak in ("x" * 16, "0" * 64, "abab" * 8, " " * 40):
        assert lm.load_key({lm.KEY_ENV_VAR: weak}) is None
        store = {}
        assert lm.record_miss(store, "some-name", weak.encode(), TODAY) == lm.SKIPPED_NO_KEY
        assert store == {} and lm.miss_key("some-name", weak.encode()) is None
    assert lm.load_key([]) is None and lm.load_key({lm.KEY_ENV_VAR: b"0123456789abcdef"}) is None


def test_record_miss_never_crashes_and_never_keeps_what_it_was_given():
    name = "Zz-Raw-Name-Marker"
    digest = lm.miss_key(name, KEY)
    for bad_store in (None, [], "store", 7):
        assert lm.record_miss(bad_store, name, KEY, TODAY) == lm.SKIPPED_BAD_STORE
    for bad_row in ("oops", {}, {"days": []}, {"days": {TODAY: "x"}}, {"days": {TODAY: -1}}, {"days": {"junk": 1}}):
        store = {digest: bad_row}
        assert lm.record_miss(store, name, KEY, TODAY) == lm.SKIPPED_BAD_STORE
        assert store == {digest: bad_row}
    store = {digest: {"days": {}, "sources": ["free text zz-raw-name-marker", 9, None]}}
    assert lm.record_miss(store, name, KEY, TODAY + " zz-raw-name-marker", source=[name]) == lm.RECORDED
    assert lm.record_miss(store, name, KEY, TODAY, source={"n": name}, max_keys="1") == lm.RECORDED
    assert store == {digest: {"days": {TODAY: 2}, "sources": ["other"]}}
    assert "marker" not in json.dumps(store).lower()


def test_summarise_and_expire_survive_corrupt_input():
    for bad in ("oops", None, {"days": ["2026-12-01"]}, {"days": {"2026-12-01": "x"}}):
        assert lm.summarise(bad)["readable"] is False and lm.summarise(bad)["count"] == 0
    assert lm.summarise({"days": {}, "sources": None})["sources"] == []
    store = _store_three_days()
    for bad_age in ("x", None, -1, 10 ** 12, True):
        assert lm.expire(store, TODAY, bad_age) == 0
    assert lm.expire(None, TODAY) == 0 and len(store) == 1


def test_unreadable_store_or_listings_are_incomplete_not_complete():
    good = [("acme-weather-server", "2026-12-10")]

    def broken_feed():
        yield ("fine", "2026-12-10")
        raise OSError("feed went away")

    cases = [
        lm.find_leads(None, good, KEY, TODAY),
        lm.find_leads([], good, KEY, TODAY),
        lm.find_leads(_store_three_days(), None, KEY, TODAY),
        lm.find_leads(_store_three_days(), 5, KEY, TODAY),
        lm.find_leads({}, broken_feed(), KEY, TODAY),
        lm.find_leads({}, good, KEY, "not a date"),
    ]
    for rep in cases:
        assert rep["status"] == lm.STATUS_INCOMPLETE
    assert "store could not be read" in cases[0]["not_read"]
    assert "to the end" in cases[4]["not_read"]
    assert "date of this report" in cases[5]["not_read"]


def test_corrupt_stored_rows_make_the_report_incomplete_and_never_a_lead():
    digest = lm.miss_key("ok", KEY)
    for days in ({"2026-12-01": float("inf"), "2026-12-02": 5}, {"2026-12-01": -5, "2026-12-02": 9, "2026-12-03": 1},
                 {"2026-12-01": "3", "2026-12-02": 3}, {"junk": 3, "2026-12-02": 3}, {"2026-12-01": True, "2026-12-02": 3}):
        rep = lm.find_leads({digest: {"days": days}}, [("ok", "2026-12-10")], KEY, TODAY)
        assert rep["leads"] == [] and rep["status"] == lm.STATUS_INCOMPLETE
        assert rep["store_rows_unreadable"] == 1 and "stored row" in rep["not_read"]


def test_full_store_is_incomplete():
    store = {"%064x" % i: {"days": {"2026-12-01": 1}, "sources": []} for i in range(lm.MAX_STORE_KEYS)}
    assert lm.record_miss(store, "one-more", KEY, TODAY) == lm.SKIPPED_STORE_FULL
    rep = lm.find_leads(store, [("one-more", "2026-12-25")], KEY, TODAY)
    assert rep["status"] == lm.STATUS_INCOMPLETE and "size limit" in rep["not_read"]


def test_negative_name_listed_twice_uses_its_earliest_day_in_any_order():
    store = _store_three_days()  # asked 1, 3 and 5 December
    pairs = [("acme-weather-server", "2026-12-10"), ("Acme_Weather.Server", "2026-11-01")]
    for listings in (pairs, pairs[::-1]):
        rep = lm.find_leads(store, listings, KEY, TODAY)
        assert rep["leads"] == [] and rep["listings_read"] == 2


def test_bad_thresholds_fall_back_to_defaults_and_stored_free_text_never_reaches_a_lead():
    digest = lm.miss_key("ok", KEY)
    store = {digest: {"days": {"2026-12-01": 2, "2026-12-02": 1}, "sources": ["zz raw text", "page"]}}
    for a, b in ((0, 0), ("3", None), (-4, True), (float("nan"), 1.5)):
        rep = lm.find_leads(store, [("ok", "2026-12-10")], KEY, TODAY, a, b)
        assert rep["thresholds"] == {"min_times": lm.MIN_TIMES_ASKED, "min_days": lm.MIN_DISTINCT_DAYS}
        (lead,) = rep["leads"]
        assert lead["sources"] == ["other", "page"] and "zz" not in json.dumps(rep)
    empty = lm.find_leads({digest: {"days": {}}}, [("ok", "2026-12-10")], KEY, TODAY, 0, 0)
    assert empty["leads"] == [] and empty["status"] == lm.STATUS_COMPLETE
