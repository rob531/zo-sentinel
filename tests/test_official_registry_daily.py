"""harvest/official_registry_daily.py: a day with nothing to load is a good day (exit 0)."""
import importlib
import pathlib
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "harvest"))


@pytest.fixture()
def day(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICIAL_REGISTRY_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["daily"])
    import official_registry_daily as d
    d = importlib.reload(d)
    d.START = datetime(2020, 1, 1, tzinfo=timezone.utc)

    def run(reports, clear=True, fetch_ok=True, apply_ok=True):
        """reports: (to_insert, left_for_later) for each report-only call. -> (exit code, writes)."""
        todo, writes = iter(reports), []

        def tool(*a):
            if a[0] == "--fetch":
                pathlib.Path(a[1]).write_text("")
                return {"ok": fetch_ok}
            if "--apply" in a:
                writes.append(1)
                return {"ok": apply_ok}
            n, left = next(todo)
            return {"ok": True, "to_insert": n, "left_for_later": left, "held_back": {"no_repository": 9, "endpoint_held": 1}}

        monkeypatch.setattr(d, "tool", tool)
        monkeypatch.setattr(d, "link", lambda: None)
        monkeypatch.setattr(d, "sightings", lambda: run.recorded)
        monkeypatch.setattr(d, "clear", lambda: clear)
        return d.main(), len(writes)
    run.mod, run.recorded = d, True
    return run


def test_nothing_new_or_only_held_back_entries_exits_0_even_without_a_clean_identity_pass(day):
    assert day([(0, 0)], clear=False) == (0, 0)
    assert day([(0, 0)], clear=False) == (0, 0)


def test_at_most_three_batches_a_day_and_stop_when_the_list_is_done(day):
    assert day([(5000, 9000), (5000, 4000), (4000, 0)]) == (0, 3)
    assert day([(5000, 90000)] * 5) == (0, 3)
    assert day([(20, 0)]) == (0, 1)


def test_second_pause_in_a_row_fails_and_a_quiet_day_resets_the_count(day):
    assert day([(10, 0)], clear=False) == (0, 0)
    assert day([(10, 0)], clear=False) == (1, 0)
    assert day([(0, 0)], clear=False) == (0, 0)
    assert day([(10, 0)], clear=False) == (0, 0)


def test_nothing_is_added_when_todays_list_could_not_be_recorded(day):
    day.recorded = False
    assert day([(10, 0)]) == (1, 0)


def test_real_errors_exit_1(day):
    assert day([], fetch_ok=False)[0] == 1
    assert day([(10, 0)], apply_ok=False)[0] == 1


def test_self_test(day):
    assert day.mod.self_test() == 0


def test_a_failed_link_check_does_not_fail_the_day(day, monkeypatch):
    def boom(*a, **k):
        raise OSError("no gh")
    monkeypatch.setattr(day.mod.subprocess, "run", boom)
    day.mod.link()
    assert "links: FAILED" in pathlib.Path(day.mod.H, "daily.log").read_text()
