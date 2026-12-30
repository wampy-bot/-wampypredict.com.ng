"""Step 8a pages (spec 10.7): leagues, research tables, streaks, referees and team pages."""

import re
from datetime import date, datetime, timezone

import pytest

from fpred.db.owner import connect_owner, freeze
from fpred.evaluate.report import BEATS
from tests.research.conftest import store, toy_league
from tests.web.test_app import FakePredictor, client_for, logged_in

TABLE = "/league/E0"


@pytest.fixture(scope="module")
def football_db(tmp_path_factory):
    return store(tmp_path_factory.mktemp("leagues") / "football.db", toy_league())


def client(tmp_path, football_db, **kwargs):
    return logged_in(owner_db=tmp_path / "owner.db", football_db=football_db, **kwargs)


def body(html: str) -> str:
    return html[html.index("<main>"):html.index("<footer>")]


# --- part 1: leagues ----------------------------------------------------------------------------

def test_the_menu_has_a_leagues_button_and_the_list_has_our_leagues_with_flags(
        tmp_path, football_db) -> None:
    c = client(tmp_path, football_db)
    menu = c.get("/").text
    menu = menu[menu.index('<nav class="tabbar"'):]
    assert 'href="/leagues"' in menu and "Leagues" in menu
    html = body(c.get("/leagues").text)
    for name in ("England: Premier League", "Spain: La Liga", "Italy: Serie A",
                 "Germany: Bundesliga", "France: Ligue 1", "Netherlands: Eredivisie",
                 "Portugal: Primeira Liga", "England: Championship", "Belgium: Pro League",
                 "Turkey: Super Lig", "Greece: Super League", "Scotland: Premiership",
                 "England: League One", "England: National League", "Germany: 2. Bundesliga",
                 "Spain: Segunda Division", "Scotland: League Two"):
        assert name in html, name
    assert html.count('class="flag"') == 22 and 'href="/league/E0"' in html
    assert "2025-26" in html                                   # the season shown for E0
    assert client_for().get("/leagues").headers["location"] == "/login"


def test_the_table_tab_has_every_column_form_boxes_and_the_note(tmp_path, football_db) -> None:
    html = body(client(tmp_path, football_db).get(TABLE).text)
    tabs = html[html.index('<nav class="tabs"'):]
    tabs = tabs[:tabs.index("</nav>")]
    for tab in ("Table", "Fixtures", "Results", "Stats"):
        assert tab in tabs, tab
    for header in ("P", "W", "D", "L", "GF", "GA", "GD", "Pts", "Last 5"):
        assert f">{header}<" in html, header
    assert html.count("<tr") == 21                             # header + 20 teams
    assert len(re.findall(r'class="fbox [wdl]"', html)) == 100  # 5 boxes a team
    assert "deductions" in html and "38" in html               # 38 games played
    away = body(client(tmp_path, football_db).get(TABLE + "?venue=away").text)
    assert ">19<" in away and 'aria-current="page">Away' in away


def test_the_fixtures_tab_shows_our_main_pick_and_opens_the_match(tmp_path, football_db) -> None:
    html = body(client(tmp_path, football_db).get(TABLE + "?tab=fixtures").text)
    assert 'href="/match/E0/T19/T00/2026-06-01"' in html
    assert "home label" in html and "50%" in html             # the likeliest of 1X2
    assert "Sevilla" not in html                               # another league


def test_the_results_tab_ticks_or_crosses_our_frozen_picks(tmp_path, football_db) -> None:
    owner = tmp_path / "owner.db"
    league = toy_league()
    last = league[league["season"] == "2025-26"].iloc[-1]
    conn = connect_owner(owner)
    freeze(conn, "E0", last["match_date"], None,
           FakePredictor(verdict=BEATS).predict(last["home_team"], last["away_team"], date(2026, 5, 1)),
           date(2026, 5, 1), datetime(2026, 5, 1, tzinfo=timezone.utc))
    conn.close()
    html = body(logged_in(owner_db=owner, football_db=football_db).get(TABLE + "?tab=results").text)
    score = f'{int(last["home_goals"])}-{int(last["away_goals"])}'
    assert f'{last["home_team"]}' in html and score in html
    won = last["home_goals"] > last["away_goals"]
    assert ('class="hit"' if won else 'class="miss"') in html
    assert html.count('class="hit"') + html.count('class="miss"') == 1


def test_the_stats_tab_sorts_and_switches_venue_and_window(tmp_path, football_db) -> None:
    c = client(tmp_path, football_db)
    html = body(c.get(TABLE + "?tab=stats").text)
    for header in ("GF", "GA", "BTTS", "Over 2.5", "Corners for", "Corners against", "Yellows",
                   "Fouls", "Clean sheets", "Failed to score"):
        assert header in html, header
    assert "%" in html and "Past matches" in html
    by_gf = body(c.get(TABLE + "?tab=stats&sort=goals_for").text)
    teams = re.findall(r'<td class="team"><a [^>]*>([^<]+)</a>', by_gf)
    assert len(teams) == 20 and teams[0] == "T19"              # the strongest attack
    asc = body(c.get(TABLE + "?tab=stats&sort=goals_for&order=asc").text)
    assert re.findall(r'<td class="team"><a [^>]*>([^<]+)</a>', asc)[-1] == "T19"
    last6 = body(c.get(TABLE + "?tab=stats&window=last6&venue=home").text)
    assert re.search(r'<td class="team">.*?</td>\s*<td>6</td>', last6, re.S)
    assert "100%" not in by_gf


def test_league_pages_refuse_unknown_leagues_and_say_when_there_is_no_data(tmp_path) -> None:
    c = logged_in(owner_db=tmp_path / "owner.db")             # no results database
    assert "results database" in c.get("/leagues").text
    assert c.get("/league/XX9").status_code == 404
    assert client_for().get(TABLE).headers["location"] == "/login"


# --- part 2: research tables ---------------------------------------------------------------------

def teams_in(html: str) -> list[str]:
    return re.findall(r'<td class="team">.*?<a [^>]*>([^<]+)</a>', html)


def test_research_tables_cover_btts_goals_corners_and_cards(tmp_path, football_db) -> None:
    c = client(tmp_path, football_db)
    leagues = body(c.get("/leagues").text)
    assert 'href="/research"' in leagues
    expected = {"btts": ("BTTS", "Failed to score", "Clean sheets"),
                "goals": ("Over 1.5", "Over 2.5", "Over 3.5", "Goals a game"),
                "corners": ("Corners for", "Corners against", "Total", "Over 9.5"),
                "cards": ("Yellows", "Reds", "Fouls", "Cards in game")}
    for table, headers in expected.items():
        html = body(c.get(f"/research?table={table}").text)
        for header in headers:
            assert header in html, (table, header)
        assert len(teams_in(html)) == 20, table
        assert "class=\"flag\"" in html and "Past matches" in html
        assert "100%" not in html


def test_research_tables_sort_and_filter_by_league_and_window(tmp_path, football_db) -> None:
    c = client(tmp_path, football_db)
    first = teams_in(body(c.get("/research?table=corners&sort=corners_for").text))[0]
    last = teams_in(body(c.get("/research?table=corners&sort=corners_for&order=asc").text))[-1]
    assert first == last == "T19"                               # the most corners in the toy
    assert teams_in(body(c.get("/research?table=goals&league=SP1").text)) == []
    assert len(teams_in(body(c.get("/research?table=goals&league=E0").text))) == 20
    last6 = body(c.get("/research?table=btts&window=last6").text)
    assert re.search(r'<td class="team">.*?</td>\s*<td>E0</td>\s*<td>6</td>', last6, re.S)
    assert "England: Premier League" in body(c.get("/research").text)  # league filter options
    assert client_for().get("/research").headers["location"] == "/login"


# --- part 3: streaks -----------------------------------------------------------------------------

def test_the_streaks_page_lists_active_streaks_with_filters(tmp_path, football_db) -> None:
    c = client(tmp_path, football_db)
    assert 'href="/streaks"' in body(c.get("/leagues").text)
    html = body(c.get("/streaks").text)
    for text in ("Wins", "Unbeaten", "Without a win", "Over 2.5 goals", "Scored in every game",
                 "Overall", "Home only", "Away only", "this season"):
        assert text in html, text
    lengths = [int(n) for n in re.findall(r'<td class="len">(\d+)</td>', html)]
    assert lengths and min(lengths) >= 3 and lengths == sorted(lengths, reverse=True)
    longer = body(c.get("/streaks?min=6").text)
    assert all(int(n) >= 6 for n in re.findall(r'<td class="len">(\d+)</td>', longer))
    wins = body(c.get("/streaks?kind=wins&min=1").text)
    kinds = set(re.findall(r'<td class="kind">([^<]+)</td>', wins))
    assert kinds == {"Wins"}
    assert re.findall(r'<td class="len">', body(c.get("/streaks?league=SP1").text)) == []
    assert client_for().get("/streaks").headers["location"] == "/login"


def test_streaks_show_each_teams_next_match(tmp_path, football_db) -> None:
    html = body(client(tmp_path, football_db).get("/streaks?min=1&kind=scored").text)
    row = html[html.index('<a href="/team/E0/T19">'):]
    row = row[:row.index("</tr>")]
    assert 'href="/match/E0/T19/T00/2026-06-01"' in row and "T00" in row
    assert "no game in the next 7 days" in html                 # T02 has no fixture


def test_the_league_page_has_a_streaks_tab(tmp_path, football_db) -> None:
    html = body(client(tmp_path, football_db).get(TABLE + "?tab=streaks").text)
    assert 'aria-current="page">Streaks' in html
    assert re.findall(r'<td class="len">(\d+)</td>', html)
    assert 'href="/streaks?league=E0"' in html


# --- part 4: referees ------------------------------------------------------------------------------

def test_the_referees_page_is_england_only_and_says_so(tmp_path, football_db) -> None:
    c = client(tmp_path, football_db)
    assert 'href="/referees"' in body(c.get("/leagues").text)
    html = body(c.get("/referees").text)
    assert "A Ref" in html and "B Ref" in html
    assert "England and Scotland only" in html and "Scottish Premiership" in html
    for header in ("Games", "Yellows", "Reds", "Fouls", "Home wins"):
        assert header in html, header
    assert re.search(r"A Ref</td>\s*<td>E0</td>\s*<td>\d+</td>", html)
    assert "B Ref" not in body(c.get("/referees?league=E1").text)
    assert client_for().get("/referees").headers["location"] == "/login"


def test_the_match_page_shows_the_named_referees_numbers(tmp_path, football_db) -> None:
    named = {("E0", "2026-06-01", "T19", "T00"): "A Ref", ("E0", "2026-06-06", "T05", "T06"): "New Ref"}
    c = client(tmp_path, football_db, referees=lambda: named)
    card = body(c.get("/match/E0/T19/T00/2026-06-01").text)
    card = card[card.index("Referee: A Ref"):]
    card = card[:card.index("</section>")]
    assert "games" in card and "Yellow cards a game" in card and "League average" in card
    assert "No stored games" in body(c.get("/match/E0/T05/T06/2026-06-06").text)
    assert "Referee:" not in body(c.get("/match/E0/T09/T10/2026-06-06").text)   # none named


# --- part 5: team pages ---------------------------------------------------------------------------

def test_the_team_page_has_form_results_records_averages_streaks_and_next_games(
        tmp_path, football_db) -> None:
    c = client(tmp_path, football_db)
    html = body(c.get("/team/E0/T19").text)
    for text in ("T19", "England: Premier League", "Last 10 results", "At home", "Away",
                 "Averages", "Streaks", "Next games"):
        assert text in html, text
    form = html[html.index('class="formrow"'):]
    assert len(re.findall(r'class="fbox [wdl]"', form[:form.index("</div>")])) == 5
    assert html.count('class="card result"') == 10
    assert 'href="/match/E0/T19/T00/2026-06-01"' in html and "home label" in html
    whole = c.get("/team/E0/T19").text
    assert "http" not in whole and "100%" not in whole and "sure" not in whole.lower()
    assert c.get("/team/E0/Nobody").status_code == 404
    assert c.get("/team/XX9/T19").status_code == 404
    assert client_for().get("/team/E0/T19").headers["location"] == "/login"


def test_team_names_link_to_their_pages(tmp_path, football_db) -> None:
    c = client(tmp_path, football_db)
    assert 'href="/team/E0/T19"' in body(c.get("/match/E0/T19/T00/2026-06-01").text)
    assert 'href="/team/E0/T19"' in body(c.get(TABLE).text)
    page = body(c.get("/team/E0/T19").text)
    assert len(re.findall(r'href="/team/E0/T(?!19)[0-9]{2}"', page)) >= 10    # opponents link too


# --- step 8b part 8: team ratings ------------------------------------------------------------------

def test_the_ratings_page_ranks_teams_with_arrows(tmp_path, football_db) -> None:
    from fpred.predict import Predictor
    model = Predictor(football_db, tmp_path / "no_settings.json", "E0")
    c = logged_in(owner_db=tmp_path / "owner.db", football_db=football_db, predictor=model)
    assert 'href="/ratings"' in body(c.get("/leagues").text)
    html = body(c.get("/ratings?league=E0").text)
    for header in ("Attack", "Defence", "Overall", "4 weeks"):
        assert header in html, header
    teams = re.findall(r'<td class="team"><a [^>]*>([^<]+)</a>', html)
    assert len(teams) == 20 and teams[0] == "T19" and teams[-1] == "T00"
    assert re.search(r'class="(up|down|steady)"', html)
    assert "goals let in" in html
    fake = body(logged_in(owner_db=tmp_path / "o2.db", football_db=football_db).get(
        "/ratings?league=E0").text)
    assert "No ratings" in fake
    assert client_for().get("/ratings").headers["location"] == "/login"


# --- step 8b part 9: top 10 ------------------------------------------------------------------------

def test_the_top_10_page_lists_tested_picks_linked_to_their_matches(tmp_path) -> None:
    c = logged_in(owner_db=tmp_path / "owner.db", predictor=FakePredictor(verdict=BEATS))
    html = body(c.get("/top").text)
    for title in ("Match result", "Over or under 2.5 goals", "Corners"):
        assert title in html, title
    result = html[html.index("<h2>Match result"):html.index("<h2>Over or under")]
    assert result.count('class="card fixture"') == 6 and "50%" in result
    lead = html[html.index('<section class="hero"'):html.index("</section>")]
    assert "Pick of the day · Today" in lead and 'name="home" value="T19"' in lead
    assert "Fair odds 2.00" in lead and "a reason" in lead and 'action="/slip/add"' in lead
    assert 'href="/match/E0/T19/T00/2026-06-01"' in result
    assert "No tested" in html                                  # the fake has no goal lines
    untested = body(logged_in(owner_db=tmp_path / "o2.db").get("/top").text)
    assert 'class="card fixture"' not in untested and "not reliable yet" in untested
    assert 'href="/top"' in body(c.get("/leagues").text) or 'href="/top"' in c.get("/quick").text
    assert client_for().get("/top").headers["location"] == "/login"


# --- step 8b part 10: hot and cold -------------------------------------------------------------------

def test_the_hot_and_cold_page_compares_form_with_the_ratings(tmp_path, football_db) -> None:
    from fpred.predict import Predictor
    model = Predictor(football_db, tmp_path / "no_settings.json", "E0")
    c = logged_in(owner_db=tmp_path / "owner.db", football_db=football_db, predictor=model)
    assert 'href="/hotcold"' in body(c.get("/leagues").text)
    html = body(c.get("/hotcold?league=E0").text)
    assert "Hotter than expected" in html and "Colder than expected" in html
    assert "luck" in html and "already counts" in html
    for row in re.findall(r'<td class="team"><a [^>]*>[^<]+</a></td>\s*<td>(\d+)</td>', html):
        assert int(row) == 6                                    # last 6 games each
    fake = body(logged_in(owner_db=tmp_path / "o2.db", football_db=football_db).get(
        "/hotcold").text)
    assert "not set up" in fake
    assert client_for().get("/hotcold").headers["location"] == "/login"


# --- the four added leagues ----------------------------------------------------------------------

def test_scotlands_table_says_the_league_splits_after_33_games(tmp_path, football_db) -> None:
    c = client(tmp_path, football_db)
    scotland = body(c.get("/league/SC0").text)
    assert "33 games" in scotland and "top six" in scotland
    assert "33 games" not in body(c.get(TABLE).text)
