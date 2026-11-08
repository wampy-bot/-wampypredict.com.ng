import pytest

from fpred.sources.football_data_uk import match_url, parse_matches_csv
from fpred.sources.http import http_get


@pytest.mark.network
def test_real_2025_26_premier_league_file_parses() -> None:
    df = parse_matches_csv(http_get(match_url("E0", 2025)), "E0", 2025)
    assert len(df) == 380
    assert df["home_corners"].notna().all()
