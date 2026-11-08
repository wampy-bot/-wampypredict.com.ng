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


def test_result_problems_still_remove_the_row() -> None:
    df = base()
    df.loc[1, "ht_home_goals"] = 3      # final score was 0-0
    df.loc[0, "home_goals"] = pd.NA
    result = check_matches(df)
    assert kinds(result) == ["ht_above_ft", "no_result"]
    assert all(i.level == "error" for i in result.issues)
    assert result.clean.empty
    assert result.issues[0].row.startswith("E0 2026-27 ")


def test_impossible_stats_are_blanked_but_the_result_is_kept() -> None:
    df = base()
    df.loc[0, "away_sot"] = 9           # away side had 8 shots
    df.loc[1, "away_fouls"] = -1
    result = check_matches(df)
    assert kinds(result) == ["negative_value", "sot_above_shots"]
    assert all(i.level == "warning" for i in result.issues)
    assert len(result.clean) == 2
    arsenal = result.clean.iloc[0]
    assert pd.isna(arsenal.away_sot) and pd.isna(arsenal.away_shots)
    assert (arsenal.home_shots, arsenal.home_sot, arsenal.home_goals) == (15, 6, 2)
    assert pd.isna(result.clean.iloc[1].away_fouls)


def test_negative_goals_are_still_an_error() -> None:
    df = base()
    df.loc[1, "ht_away_goals"] = -1
    result = check_matches(df)
    assert kinds(result) == ["negative_value"]
    assert result.issues[0].level == "error"
    assert len(result.clean) == 1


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
