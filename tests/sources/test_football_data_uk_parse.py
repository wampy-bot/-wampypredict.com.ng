from datetime import date

import pandas as pd
import pytest

from fpred.sources.base import CANONICAL_MATCH_COLUMNS, SourceError
from fpred.sources.football_data_uk import (
    current_season_start, match_url, parse_matches_csv, season_code, season_label,
)
from tests.samples import NEW, OLD


def test_season_helpers() -> None:
    assert season_code(2025) == "2526"
    assert season_label(2025) == "2025-26"
    assert current_season_start(date(2026, 11, 7)) == 2026
    assert current_season_start(date(2027, 3, 1)) == 2026
    assert current_season_start(date(2026, 7, 1)) == 2026
    assert match_url("E0", 2026) == "https://www.football-data.co.uk/mmz4281/2627/E0.csv"


def test_new_format_maps_columns_and_drops_blank_rows() -> None:
    df = parse_matches_csv(b"\xef\xbb\xbf" + NEW.encode(), "E0", 2026)
    assert tuple(df.columns) == CANONICAL_MATCH_COLUMNS
    assert len(df) == 2
    first = df.iloc[0]
    assert (first.competition, first.season, first.match_date) == ("E0", "2026-27", "2026-08-16")
    assert (first.home_team, first.away_team, first.referee) == ("Arsenal", "Chelsea", "M Oliver")
    assert (first.home_goals, first.away_corners, first.away_yellows) == (2, 4, 2)
    assert first.home_xg == pytest.approx(1.85)
    assert str(df["home_goals"].dtype) == "Int64"


def test_uk_times_become_utc() -> None:
    df = parse_matches_csv(NEW.encode(), "E0", 2026)
    assert df.iloc[0].kickoff_utc == "2026-08-16T11:30:00Z"  # BST, UTC+1
    assert df.iloc[1].kickoff_utc == "2026-11-01T15:00:00Z"  # GMT, UTC+0


def test_old_format_two_digit_year_no_time_no_xg() -> None:
    df = parse_matches_csv(OLD.encode(), "E0", 2017)
    row = df.iloc[0]
    assert row.match_date == "2017-08-11"
    assert row.kickoff_utc is None
    assert row.season == "2017-18"
    assert pd.isna(row.home_xg)
    assert row.home_shots == 27


def test_a_web_page_instead_of_a_data_file_is_a_source_error() -> None:
    page = b"<!DOCTYPE html><html><body>Just a moment...</body></html>"
    with pytest.raises(SourceError, match="not a football-data.co.uk match file"):
        parse_matches_csv(page, "E0", 2026)


def test_decimal_in_a_count_column_is_a_source_error() -> None:
    text = NEW.replace("H,M Oliver,1.85,0.92,15,", "H,M Oliver,1.85,0.92,15.5,")
    with pytest.raises(SourceError, match="whole numbers"):
        parse_matches_csv(text.encode(), "E0", 2026)


def test_kickoff_in_the_clock_change_hour_has_no_time_but_the_row_stays() -> None:
    text = NEW.replace("01/11/2026,15:00", "25/10/2026,01:30")  # 01:30 happens twice that night
    df = parse_matches_csv(text.encode(), "E0", 2026)
    assert len(df) == 2
    assert df.iloc[1].kickoff_utc is None


def test_byte_undefined_in_windows_1252_still_decodes() -> None:
    content = OLD.encode().replace(b"Leicester", b"Leic\x81ester")
    df = parse_matches_csv(content, "E0", 2017)
    assert len(df) == 1 and df.iloc[0].away_team.startswith("Leic")


def test_windows_1252_names_decode() -> None:
    text = OLD.replace("Leicester", "Atlético")
    df = parse_matches_csv(text.encode("cp1252"), "E0", 2017)
    assert df.iloc[0].away_team == "Atlético"
