"""Step 8b part 7 (spec 10.7): the match page in tabs: Preview, Stats, Projections, Bets."""

import re

import pytest

from fpred.evaluate.report import BEATS, NOT_YET
from tests.research.conftest import store, toy_league
from tests.web.test_app import FakePredictor, logged_in

MATCH = "/match/E0/T19/T00/2026-06-01"
T19 = {"competition": "E0", "home": "T19", "away": "T00", "date": "2026-06-01"}


@pytest.fixture(scope="module")
def football_db(tmp_path_factory):
    return store(tmp_path_factory.mktemp("tabs") / "football.db", toy_league())


def panel(html: str, name: str) -> str:
    start = html.index(f'<div class="panel p-{name}"')
    return html[start:html.index("<!-- end panel -->", start)]


def test_four_tabs_with_preview_first_and_a_chosen_tab_remembered(tmp_path) -> None:
    c = logged_in(owner_db=tmp_path / "owner.db")
    html = c.get(MATCH).text
    labels = re.findall(r'<label for="t-(\w+)">([^<]+)</label>', html)
    assert labels == [("preview", "Preview"), ("stats", "Stats"),
                      ("projections", "Projections"), ("bets", "Bets")]
    assert re.search(r'id="t-preview" checked', html)
    assert re.search(r'id="t-bets" checked', c.get(MATCH + "?tab=bets").text)
    assert re.search(r'id="t-preview" checked', c.get(MATCH + "?tab=nonsense").text)


def test_preview_has_our_pick_form_head_to_head_and_the_referee(tmp_path, football_db) -> None:
    named = {("E0", "2026-06-01", "T19", "T00"): "A Ref"}
    html = logged_in(owner_db=tmp_path / "owner.db", football_db=football_db,
                     referees=lambda: named).get(MATCH).text
    preview = panel(html, "preview")
    assert "Our pick" in preview and "home label" in preview and "50%" in preview
    assert "Fair odds 2.00" in preview and 'name="key" value="home"' in preview
    assert len(re.findall(r'class="fbox [wdl]"', preview)) == 10
    assert "Referee: A Ref" in preview
    assert "a reason" in preview                                # the key facts behind it


def test_stats_put_the_home_side_at_home_beside_the_away_side_away(tmp_path, football_db) -> None:
    html = logged_in(owner_db=tmp_path / "owner.db", football_db=football_db).get(MATCH).text
    stats = panel(html, "stats")
    assert "T19 at home" in stats and "T00 away" in stats
    for row in ("Goals scored a game", "Goals let in a game", "Both teams scored",
                "Over 2.5 goals", "Clean sheets", "Corners for", "Yellow cards"):
        assert row in stats, row
    assert re.search(r"<td>19</td>\s*<td>Games</td>\s*<td>19</td>", stats)
    plain = panel(logged_in(owner_db=tmp_path / "o2.db").get(MATCH).text, "stats")
    assert "results database" in plain


def test_projections_list_every_market_with_its_label_and_fair_odds(tmp_path) -> None:
    html = logged_in(owner_db=tmp_path / "owner.db").get(MATCH).text
    projections = panel(html, "projections")
    assert "Match result" in projections and "fair odds 2.00" in projections
    assert NOT_YET in projections and "tested: beats guessing" in projections
    assert projections.count('action="/disagree"') == 3
    assert f'name="next" value="{MATCH}?tab=projections"' in projections


def test_bets_hold_typed_odds_value_the_builder_and_forebet(tmp_path) -> None:
    c = logged_in(owner_db=tmp_path / "owner.db", predictor=FakePredictor(verdict=BEATS))
    bets = panel(c.get(MATCH).text, "bets")
    assert f'href="{MATCH}/builder"' in bets and 'action="/forebet"' in bets
    assert 'action="/slip/add"' in bets and "None of this match" in bets
    response = c.post("/slip/add", data={**T19, "key": "home", "next": MATCH + "?tab=bets"})
    assert response.headers["location"] == MATCH + "?tab=bets"
    bets = panel(c.get(MATCH + "?tab=bets").text, "bets")
    item = re.search(r'action="/slip/odds">\s*<input type="hidden" name="id" value="(\d+)"',
                     bets).group(1)
    response = c.post("/slip/odds", data={"id": item, "odds": "2.80", "next": MATCH + "?tab=bets"})
    assert response.headers["location"] == MATCH + "?tab=bets"
    bets = panel(c.get(MATCH + "?tab=bets").text, "bets")
    assert 'value="2.8"' in bets and "Value flag: +40%" in bets
    untested = panel(logged_in(owner_db=tmp_path / "owner.db").get(MATCH).text, "bets")
    assert "not reliable yet" in untested and "Value flag" not in untested
