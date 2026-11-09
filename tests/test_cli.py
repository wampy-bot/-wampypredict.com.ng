from datetime import date, datetime, timezone

import pytest

from fpred.cli import main
from fpred.config import get_paths
from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from tests.synthetic import simulate_league
from fpred.sources.base import SourceError
from tests.samples import NEW, OLD


def fake_fetch(url: str) -> bytes:
    return (OLD if "/1718/" in url else NEW).encode()


def test_load_history_then_status(tmp_path, capsys) -> None:
    paths = get_paths(tmp_path)
    code = main(["load-history", "--competition", "E0", "--seasons", "10"],
                paths=paths, fetcher=fake_fetch, today=date(2026, 11, 7))
    assert code == 0
    assert (paths.raw / "football_data_uk" / "E0_2627.csv").is_file()
    assert main(["status"], paths=paths) == 0
    out = capsys.readouterr().out
    assert "E0  2026-27  2 matches  2026-08-16 to 2026-11-01" in out
    assert "E0  2017-18  1 matches" in out


def test_competition_code_is_case_insensitive_and_checked(tmp_path, capsys) -> None:
    paths = get_paths(tmp_path)
    assert main(["load-history", "--competition", "e0", "--seasons", "1"],
                paths=paths, fetcher=fake_fetch, today=date(2026, 11, 7)) == 0
    assert "New teams: Arsenal, Chelsea, Everton, Fulham" in capsys.readouterr().out
    main(["status"], paths=paths)
    out = capsys.readouterr().out
    assert "E0  2026-27" in out and "e0" not in out
    with pytest.raises(SystemExit):
        main(["load-history", "--competition", "XX"], paths=paths, fetcher=fake_fetch)


def test_replay_writes_the_report(tmp_path, capsys) -> None:
    paths = get_paths(tmp_path)
    paths.ensure()
    conn = connect(paths.db); init_db(conn)
    upsert_matches(conn, simulate_league(seasons=4, start_year=2023)[0], "football_data_uk",
                   datetime(2026, 11, 8, tzinfo=timezone.utc))
    conn.close()
    assert main(["replay", "--competition", "E0", "--seasons", "1"],
                paths=paths, today=date(2026, 11, 8)) == 0
    assert (tmp_path / "reports" / "replay_E0.md").is_file()
    assert "1X2" in capsys.readouterr().out


def test_a_failed_season_gives_exit_code_1(tmp_path, capsys) -> None:
    def flaky(url: str) -> bytes:
        if "/2526/" in url:
            raise SourceError(f"HTTP 503 for {url}")
        return fake_fetch(url)
    code = main(["load-history", "--competition", "E0", "--seasons", "2"],
                paths=get_paths(tmp_path), fetcher=flaky, today=date(2026, 11, 7))
    assert code == 1
    assert "2025-26" in capsys.readouterr().out


def test_tune_writes_settings_and_report(tmp_path, capsys) -> None:
    paths = get_paths(tmp_path)
    paths.ensure()
    conn = connect(paths.db); init_db(conn)
    upsert_matches(conn, simulate_league(seasons=6, start_year=2021)[0], "football_data_uk",
                   datetime(2026, 11, 9, tzinfo=timezone.utc))
    conn.close()
    assert main(["tune", "--test-seasons", "1", "--tuning-seasons", "2"],
                paths=paths, today=date(2026, 11, 9)) == 0
    assert paths.goals_settings("E0").is_file()
    assert (tmp_path / "reports" / "tuning_E0.md").is_file()
    assert "prior strength" in capsys.readouterr().out
