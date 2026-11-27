from fpred.leagues import LEAGUES
from fpred.web.flags import flag


def test_every_league_has_its_own_drawn_flag_and_nothing_is_fetched() -> None:
    drawn = {code: str(flag(code)) for code in LEAGUES}
    for code, svg in drawn.items():
        assert svg.startswith('<svg class="flag"') and "<rect" in svg, code
        assert "http" not in svg and "href" not in svg, code
    assert drawn["E0"] == drawn["E1"]                          # both English
    assert len(set(drawn.values())) == 11
    assert 'aria-label="Spain"' in drawn["SP1"]
    for code, country in (("B1", "Belgium"), ("T1", "Turkey"), ("G1", "Greece"),
                          ("SC0", "Scotland")):
        assert f'aria-label="{country}"' in drawn[code], code
    assert str(flag("XX9")) == ""


def test_the_four_added_leagues_come_after_the_first_eight() -> None:
    assert list(LEAGUES)[8:12] == ["B1", "T1", "G1", "SC0"]
    assert LEAGUES["SC0"] == "Scotland: Premiership" and LEAGUES["T1"] == "Turkey: Super Lig"


def test_the_lower_divisions_come_last_with_their_countrys_flag() -> None:
    assert list(LEAGUES)[12:] == ["E2", "E3", "EC", "D2", "I2", "SP2", "F2",
                                  "SC1", "SC2", "SC3"]
    for lower, top in (("E2", "E0"), ("E3", "E0"), ("EC", "E0"), ("D2", "D1"), ("I2", "I1"),
                       ("SP2", "SP1"), ("F2", "F1"), ("SC1", "SC0"), ("SC2", "SC0"),
                       ("SC3", "SC0")):
        assert str(flag(lower)) == str(flag(top)), lower
