import pandas as pd

from fpred.quality import check_matches
from fpred.sources.football_data_uk import parse_matches_csv
from tests.samples import NEW


def base() -> pd.DataFrame:
    return parse_matches_csv(NEW.encode(), "E0", 2026)


def kinds(result) -> list[str]:
    return sorted(i.kind for i in result.issues)


def test_clean_data_passes_untouched() -> None:
    result = check_matches(base())
    assert result.issues == []
    assert len(result.clean) == 2


def test_impossible_rows_are_removed_with_errors() -> None:
    df = base()
    df.loc[0, "home_sot"] = 99          # more than 15 shots
    df.loc[1, "ht_home_goals"] = 3      # final score was 0-0
    result = check_matches(df)
    assert kinds(result) == ["ht_above_ft", "sot_above_shots"]
    assert all(i.level == "error" for i in result.issues)
    assert result.clean.empty
    assert result.issues[0].row.startswith("E0 2026-27 ")


def test_missing_result_and_negative_values_are_errors() -> None:
    df = base()
    df.loc[0, "home_goals"] = pd.NA
    df.loc[1, "away_fouls"] = -1
    result = check_matches(df)
    assert kinds(result) == ["negative_value", "no_result"]
    assert result.clean.empty


def test_blank_team_is_an_error() -> None:
    df = base()
    df.loc[1, "away_team"] = None
    result = check_matches(df)
    assert kinds(result) == ["no_team"]
    assert len(result.clean) == 1


def test_duplicates_keep_last_and_missing_stats_warn() -> None:
    df = pd.concat([base(), base().iloc[[0]]], ignore_index=True)
    df.loc[2, "home_goals"] = 3
    df.loc[1, "home_corners"] = pd.NA
    result = check_matches(df)
    assert kinds(result) == ["duplicate", "missing_stats"]
    assert all(i.level == "warning" for i in result.issues)
    assert len(result.clean) == 2
    arsenal = result.clean[result.clean.home_team == "Arsenal"].iloc[0]
    assert arsenal.home_goals == 3
