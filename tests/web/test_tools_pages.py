"""Step 7c pages (spec 10.6): Quick slip, the Tools page and the same-match builder."""

import re
from datetime import date, datetime, timezone

import pytest

from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.db.owner import connect_owner, picks
from fpred.evaluate.report import BEATS
from fpred.predict import Card, Line, MatchPrediction
from tests.synthetic import add_stats, simulate_league
from tests.web.test_app import FakePredictor, client_for, logged_in

MATCH = "/match/E0/T19/T00/2026-06-01"
T19 = {"competition": "E0", "home": "T19", "away": "T00", "date": "2026-06-01"}
T05 = {"competition": "E0", "home": "T05", "away": "T06", "date": "2026-06-06"}
ODDS = {("E0", "2026-06-06", "T05", "T06"): {"home": 2.40},      # 50% at 2.40 = +20%
        ("E0", "2026-06-06", "T09", "T10"): {"home": 2.10}}      # +5%: inside the margin
FORM = {"content-type": "application/x-www-form-urlencoded"}


class TwoCards(FakePredictor):
    """Match result plus a goals card, so markets can be told apart."""

    def predict(self, home: str, away: str, today: date) -> MatchPrediction:
        base = super().predict(home, away, today)
        goals = Card("Goals", (Line("over_2.5", "Over 2.5 goals", 0.8, self.verdict),
                               Line("under_2.5", "Under 2.5 goals", 0.2, self.verdict)), ("why",))
        return MatchPrediction(home, away, (*base.cards, goals), (), 1.5, 1.0, True)


def slip_rows(owner):
    conn = connect_owner(owner)
    try:
        return [(r["home"], r["key"]) for r in picks(conn)]
    finally:
        conn.close()


# --- Quick slip ---------------------------------------------------------------------------

def test_quick_slip_form_offers_days_games_leagues_markets_and_styles(tmp_path) -> None:
    html = logged_in(owner_db=tmp_path / "owner.db").get("/quick").text
    assert 'type="range"' in html and 'name="games"' in html
    for text in ("Today", "Tomorrow", "Sat 6", "Week", "England: Premier League",
                 "Spain: La Liga", "Match result", "Corners", "Most confident", "Best value",
                 "Mix", "From my bankers", "Only tested markets"):
        assert text in html, text
    assert "Whole slip" not in html                         # nothing built until asked


def test_quick_slip_says_why_only_some_leagues_are_listed(tmp_path) -> None:
    html = logged_in(owner_db=tmp_path / "owner.db").get("/quick").text
    leagues = html[html.index("<label>Leagues</label>"):html.index("<label>Markets</label>")]
    assert "Only leagues with games in the next 7 days are listed" in leagues
    assert "Thursday or Friday" in leagues


def test_quick_slip_builds_the_most_confident_slip_with_its_real_chance(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db", predictor=TwoCards(verdict=BEATS))
    html = client.get("/quick?go=1&day=2026-06-06&games=2&league=E0&market=Match+result"
                      "&market=Goals&style=confident&tested=1").text
    assert "T05 v T06: Over 2.5 goals" in html and "T09 v T10: Over 2.5 goals" in html
    assert "Whole slip" in html and "64%" in html           # 0.8 x 0.8
    assert "T19" not in html[html.index("Whole slip"):]     # another day
    only_result = client.get("/quick?go=1&day=2026-06-06&games=2&league=E0"
                             "&market=Match+result&style=confident&tested=1").text
    assert "T05 v T06: home label" in only_result and "25%" in only_result


def test_quick_slip_leaves_untested_markets_out_unless_asked(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db", predictor=TwoCards())   # not reliable yet
    query = "/quick?go=1&day=week&games=3&market=Goals&style=confident"
    strict = client.get(query + "&tested=1").text
    assert "No slip" in strict and "not reliable yet" in strict
    loose = client.get(query).text
    assert "Over 2.5 goals" in loose and "Whole slip" in loose and "51%" in loose   # 0.8 cubed


def test_quick_slip_best_value_uses_the_fixture_lists_odds(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db", predictor=TwoCards(verdict=BEATS),
                       book_odds=lambda: ODDS)
    html = client.get("/quick?go=1&day=2026-06-06&games=2&market=Match+result&style=value"
                      "&tested=1").text
    result = html[html.index("Whole slip"):]
    assert "T05 v T06: home label" in result and "T09 v T10" not in result
    assert "Only 1 of the 2 games" in html and "2.40" in result and "+20%" in result
    assert "bookmakers were more accurate" in html


def test_quick_slip_from_bankers_starts_with_pinned_lines(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    client = logged_in(owner_db=owner, predictor=TwoCards(verdict=BEATS))
    client.post("/slip/add", data={**T05, "key": "away"})
    slip = client.get("/slip").text
    client.post("/slip/pin", data={"id": re.search(r'name="id" value="(\d+)"', slip).group(1),
                                   "on": "1"})
    html = client.get("/quick?go=1&day=2026-06-06&games=2&market=Goals&style=bankers"
                      "&tested=1").text
    result = html[html.index("Whole slip"):]
    assert "T05 v T06: away label" in result and "T09 v T10: Over 2.5 goals" in result
    assert "16%" in result                                   # 0.2 x 0.8


def test_quick_slip_can_be_put_on_the_slip(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    client = logged_in(owner_db=owner, predictor=TwoCards(verdict=BEATS))
    html = client.get("/quick?go=1&day=2026-06-06&games=2&market=Goals&style=confident"
                      "&tested=1").text
    assert 'action="/quick/save"' in html
    response = client.post("/quick/save", headers=FORM, content=(
        "day=2026-06-06&games=2&market=Goals&style=confident&tested=1"))
    assert response.status_code == 303 and response.headers["location"] == "/slip"
    assert slip_rows(owner) == [("T05", "over_2.5"), ("T09", "over_2.5")]
    assert client_for(owner_db=owner).get("/quick").headers["location"] == "/login"
    assert client_for(owner_db=owner).post("/quick/save", data={}).headers["location"] == "/login"


# --- Tools page ---------------------------------------------------------------------------

def test_tools_page_is_a_grid_of_cards_in_three_groups(tmp_path) -> None:
    html = logged_in(owner_db=tmp_path / "owner.db").get("/tools").text
    body = html[html.index("<main>"):html.index("<footer>")]
    assert body.index(">Slips<") < body.index(">Calculators<") < body.index(">Analysis<")
    for href in ("/tools/split", "/tools/join", "/tools/odds", "/tools/returns", "/tools/hedge",
                 "/tools/dutching", "/tools/stake", "/tools/compare", "/tools/trends"):
        assert f'class="tile" href="{href}"' in body, href
    assert body.count('class="tile"') == 9 and body.count('class="ico"') == 9
    for absent in ("booking", "arb", "player"):
        assert absent not in body.lower()
    assert client_for().get("/tools").headers["location"] == "/login"
    assert client_for().get("/tools/odds").headers["location"] == "/login"


def test_split_deals_the_slip_into_parts_each_with_its_own_chance(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    assert "Your slip is empty" in client.get("/tools/split").text
    for match in (T19, T05):
        client.post("/slip/add", data={**match, "key": "home"})
    html = client.get("/tools/split?parts=2").text
    assert "Part 1" in html and "Part 2" in html and "Part 3" not in html
    assert html.count("50%") >= 2 and "25%" in html          # each part, and all parts together
    assert "T19 v T00: home label" in html and html.count("<textarea") == 2


def test_join_adds_pasted_lines_to_the_slip_and_lists_what_it_could_not_read(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    client = logged_in(owner_db=owner)
    assert 'action="/tools/join"' in client.get("/tools/join").text
    client.post("/slip/add", data={**T19, "key": "home"})
    html = client.post("/tools/join", data={"text": (
        "T19 v T00: home label\nT05 v T06: draw label\nT05 v T06: no such line\n"
        "Nowhere v Noclub: Draw\n")}).text
    assert slip_rows(owner) == [("T19", "home"), ("T05", "draw")]
    assert "1 line added" in html and "1 was already on your slip" in html
    assert "T05 v T06: no such line" in html and "Nowhere v Noclub: Draw" in html
    assert "15%" in html                                     # the joined slip: 0.5 x 0.3


def test_calculators_work_from_what_is_typed(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    odds = client.get("/tools/odds?value=2.50&kind=decimal").text
    assert "3/2" in odds and "+150" in odds and "40%" in odds
    assert "can't read" in client.get("/tools/odds?value=abc&kind=decimal").text
    returns = client.get("/tools/returns?stake=10&odds=2.0+1.5").text
    assert "3.00" in returns and "30.00" in returns and "20.00" in returns
    hedge = client.get("/tools/hedge?stake=10&odds=4&hedge=2").text
    assert "20.00" in hedge and "+10.00" in hedge
    assert "locks in a loss" in client.get("/tools/hedge?stake=10&odds=2&hedge=1.5").text
    dutching = client.get("/tools/dutching?stake=100&odds=2.0,4.0").text
    assert "66.67" in dutching and "33.33" in dutching and "+33.33" in dutching
    assert "lose" in client.get("/tools/dutching?stake=100&odds=1.5+1.5+1.5").text


def test_stake_size_is_only_suggested_for_flagged_lines_on_tested_markets(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    client = logged_in(owner_db=owner, predictor=FakePredictor(verdict=BEATS))
    assert "no lines with bookmaker odds" in client.get("/tools/stake").text
    client.post("/slip/add", data={**T19, "key": "home"})
    client.post("/slip/add", data={**T05, "key": "home"})
    items = re.findall(r'action="/slip/odds">\s*<input type="hidden" name="id" value="(\d+)"',
                       client.get("/slip").text)
    for item, odds in zip(items, ("2.80", "2.10")):
        client.post("/slip/odds", data={"id": item, "odds": odds})
    response = client.post("/tools/stake", data={"bank": "1000"})
    assert response.status_code == 303 and response.headers["location"] == "/tools/stake"
    html = client.get("/tools/stake").text
    assert 'value="1000"' in html
    assert "20.00" in html and "Capped at 2%" in html        # 50% at 2.80: quarter Kelly 5.6%
    assert "No stake suggested" in html                       # 50% at 2.10: inside the margin
    assert "quarter" in html.lower() and "tested" in html.lower()
    untested = logged_in(owner_db=owner).get("/tools/stake").text
    assert "20.00" not in untested and "not reliable yet" in untested


# --- Analysis ------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def football_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("analysis") / "football.db"
    conn = connect(path)
    init_db(conn)
    upsert_matches(conn, add_stats(simulate_league(seasons=2, start_year=2024)[0]),
                   "football_data_uk", datetime(2026, 6, 1, tzinfo=timezone.utc))
    conn.close()
    return path


def test_compare_two_teams_shows_facts_side_by_side(tmp_path, football_db) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db", football_db=football_db)
    form = client.get("/tools/compare").text
    assert '<option value="T19"' in form and 'name="a"' in form and 'name="b"' in form
    html = client.get("/tools/compare?league=E0&a=T19&b=T00").text
    for text in ("T19", "T00", "Last 5", "Goals scored", "Corners", "Head-to-head",
                 "not a prediction"):
        assert text in html, text
    assert "Pick two different teams" in client.get("/tools/compare?league=E0&a=T19&b=T19").text
    assert "results database" in logged_in().get("/tools/compare").text


def test_trends_by_league_are_shown_as_facts(tmp_path, football_db) -> None:
    html = logged_in(owner_db=tmp_path / "owner.db", football_db=football_db).get(
        "/tools/trends").text
    for text in ("England: Premier League", "2025-26", "380 matches", "Home wins",
                 "Over 2.5 goals", "Both teams scored", "Corners a game", "not predictions"):
        assert text in html, text
    assert "Spain: La Liga" not in html                       # nothing stored for it


# --- same-match builder ----------------------------------------------------------------------

def test_the_match_page_has_a_same_match_builder_button(tmp_path) -> None:
    html = logged_in(owner_db=tmp_path / "owner.db").get(MATCH).text
    assert f'href="{MATCH}/builder"' in html and "Same-match builder" in html


def test_builder_prices_lines_from_one_match_together(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    client = logged_in(owner_db=owner, predictor=TwoCards(verdict=BEATS))
    blank = client.get(MATCH + "/builder").text
    assert blank.count('type="checkbox"') == 5 and "Chance that all of them win" not in blank
    html = client.get(MATCH + "/builder?key=home&key=over_2.5").text
    assert html.count(" checked") == 2 and "Chance that all of them win" in html
    # from the fake score grid: a home win with 3 or more goals is only the 2-1 cell (10%)
    assert "10%" in html and "fair odds 10.00" in html
    clash = client.get(MATCH + "/builder?key=home&key=away").text
    assert "can't all win" in clash
    response = client.post("/builder/add", headers=FORM, content=(
        "competition=E0&home=T19&away=T00&date=2026-06-01&key=home&key=over_2.5"))
    assert response.status_code == 303 and response.headers["location"] == "/slip"
    assert slip_rows(owner) == [("T19", "home"), ("T19", "over_2.5")]


def test_builder_is_closed_after_kickoff_and_without_the_pin(tmp_path) -> None:
    late = lambda: datetime(2026, 6, 1, 19, 30, tzinfo=timezone.utc)  # noqa: E731
    owner = tmp_path / "owner.db"
    assert logged_in(owner_db=owner, now=late).get(MATCH + "/builder").status_code == 404
    assert "Same-match builder" not in logged_in(owner_db=owner, now=late).get(MATCH).text
    assert client_for(owner_db=owner).get(MATCH + "/builder").headers["location"] == "/login"
    assert logged_in(owner_db=owner).get("/match/E0/T19/T99/2026-06-01/builder").status_code == 404
