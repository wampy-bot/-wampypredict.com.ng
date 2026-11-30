from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fpred.heartbeat import last_good_run, missed_run, record_good_run

LAGOS = ZoneInfo("Africa/Lagos")   # UTC+1, no summer time


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=LAGOS).astimezone(timezone.utc)


def test_a_good_run_is_remembered_and_read_back(tmp_path) -> None:
    path = tmp_path / "last-daily-ok.txt"
    assert last_good_run(path) is None
    record_good_run(path, at(1, 8, 3))
    assert last_good_run(path) == at(1, 8, 3)


def test_an_unreadable_file_counts_as_no_run(tmp_path) -> None:
    path = tmp_path / "last-daily-ok.txt"
    path.write_text("rubbish", encoding="utf-8")
    assert last_good_run(path) is None


def test_nothing_is_missed_while_the_last_run_is_after_the_latest_due_time() -> None:
    assert missed_run(at(1, 8, 5), at(1, 11, 0), LAGOS) is None
    assert missed_run(at(1, 18, 2), at(2, 7, 59), LAGOS) is None   # overnight gap is normal


def test_a_run_gets_75_minutes_before_it_counts_as_missed() -> None:
    last = at(1, 8, 5)
    assert missed_run(last, at(1, 13, 14), LAGOS) is None
    assert missed_run(last, at(1, 13, 16), LAGOS) == at(1, 12)


def test_the_overnight_and_morning_runs_are_checked_too() -> None:
    assert missed_run(at(1, 12, 4), at(1, 21, 0), LAGOS) == at(1, 18)
    assert missed_run(at(1, 18, 4), at(2, 9, 30), LAGOS) == at(2, 8)


def test_no_good_run_at_all_is_missed() -> None:
    assert missed_run(None, at(1, 10, 0), LAGOS) == at(1, 8)
    assert missed_run(None, at(1, 7, 0), LAGOS) == at(1, 8) - timedelta(hours=14)
