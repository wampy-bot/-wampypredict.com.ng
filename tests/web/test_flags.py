from fpred.leagues import LEAGUES
from fpred.web.flags import flag


def test_every_league_has_its_own_drawn_flag_and_nothing_is_fetched() -> None:
    drawn = {code: str(flag(code)) for code in LEAGUES}
    for code, svg in drawn.items():
        assert svg.startswith('<svg class="flag"') and "<rect" in svg, code
        assert "http" not in svg and "href" not in svg, code
    assert drawn["E0"] == drawn["E1"]                          # both English
    assert len(set(drawn.values())) == 7
    assert 'aria-label="Spain"' in drawn["SP1"]
    assert str(flag("XX9")) == ""
