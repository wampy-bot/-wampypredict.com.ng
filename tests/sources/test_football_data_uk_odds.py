from datetime import date, datetime, timezone

import pytest

from fpred.sources.base import ODDS_COLUMNS, OddsSource, SourceError
from fpred.sources.football_data_uk import FootballDataUK, parse_odds_csv
from fpred.sources.raw_store import RawStore
from tests.samples import NEW_ODDS, OLD_ODDS


def test_new_format_pre_match_and_closing() -> None:
    df = parse_odds_csv(NEW_ODDS.encode(), "E0", 2026)
    assert tuple(df.columns) == ODDS_COLUMNS
    arsenal = df[df.home_team == "Arsenal"]
    assert len(arsenal) == 10  # 3 + 2 pre-match, 3 + 2 closing
    closing_home = arsenal[(arsenal.market == "1X2") & (arsenal.selection == "H") & arsenal.is_closing]
    assert closing_home.price.tolist() == [1.85]
    assert set(df.bookmaker) == {"market_avg"}


def test_bad_prices_are_left_out() -> None:
    df = parse_odds_csv(NEW_ODDS.encode(), "E0", 2026)
    everton = df[df.home_team == "Everton"]
    # pre-match: D blank, over "abc", under 1.0 -> only H and A kept; closing: 1X2 only
    assert sorted(zip(everton.market, everton.selection, everton.is_closing)) == [
        ("1X2", "A", False), ("1X2", "A", True), ("1X2", "D", True),
        ("1X2", "H", False), ("1X2", "H", True)]


def test_old_format_uses_betbrain_averages() -> None:
    df = parse_odds_csv(OLD_ODDS.encode(), "E0", 2017)
    assert len(df) == 5 and not df.is_closing.any()
    assert df[df.selection == "over"].price.tolist() == [1.62]


def test_fetch_odds_reads_the_stored_season(tmp_path) -> None:
    src = FootballDataUK(RawStore(tmp_path), fetcher=lambda url: NEW_ODDS.encode(),
                         today=lambda: date(2026, 11, 8),
                         now=lambda: datetime(2026, 11, 8, tzinfo=timezone.utc))
    assert isinstance(src, OddsSource)
    with pytest.raises(SourceError, match="E0_2627.csv"):
        src.fetch_odds("E0", 2026)          # nothing stored yet
    src.fetch_matches("E0", 2026)
    assert len(src.fetch_odds("E0", 2026)) == 15
