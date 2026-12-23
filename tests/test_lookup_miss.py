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
    assert lm.load_key({lm.KEY_ENV_VAR: "x" * 16}) == b"x" * 16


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
        "first_day": "2026-12-01", "last_day": "2026-12-01", "count": 1, "distinct_days": 1, "sources": ["mcp"],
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
