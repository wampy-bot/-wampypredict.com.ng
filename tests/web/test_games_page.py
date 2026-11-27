"""Step 8b part 6 (spec 10.7): the Games page by league or by time, a day strip with arrows,
form boxes beside each team and a badge with our main pick."""

import re

import pytest

from tests.research.conftest import store, toy_league
from tests.web.test_app import logged_in


@pytest.fixture(scope="module")
def football_db(tmp_path_factory):
    return store(tmp_path_factory.mktemp("games") / "football.db", toy_league())


def body(html: str) -> str:
    return html[html.index("<main>"):html.index("<footer>")]


def test_by_league_or_by_time(tmp_path) -> None:
    c = logged_in(owner_db=tmp_path / "owner.db")
    by_league = body(c.get("/?day=tomorrow").text)
    assert 'href="/?day=tomorrow&amp;view=time"' in by_league and "By league" in by_league
    assert by_league.index("Sevilla v Betis") < by_league.index("Leeds v Hull")   # league order
    by_time = body(c.get("/?day=tomorrow&view=time").text)
    assert by_time.index("Leeds v Hull") < by_time.index("Sevilla v Betis")       # 18:45 first
    assert 'aria-current="page">By time' in by_time
    assert "Spain: La Liga" in by_time                          # each game names its league
    tabs = by_time[by_time.index('<nav class="days"'):]
    assert 'href="/?day=today&amp;view=time"' in tabs[:tabs.index("</nav>")]   # view is kept


def days_nav(html: str) -> str:
    nav = html[html.index('<nav class="days"'):]
    return nav[:nav.index("</nav>")]


def test_day_tiles_run_from_two_days_ago_to_six_days_ahead_with_their_counts(tmp_path) -> None:
    c = logged_in(owner_db=tmp_path / "owner.db")
    nav = days_nav(body(c.get("/").text))
    assert re.findall(r'href="/\?day=([^"&]+)"', nav) == [
        "2026-05-30", "yesterday", "today", "tomorrow", "2026-06-03", "2026-06-04",
        "2026-06-05", "2026-06-06", "2026-06-07", "week"]
    for text in ("Yesterday", "Today", "Tomorrow", "Sat", "Sun", "Week"):
        assert text in nav
    tiles = dict(re.findall(r'href="/\?day=([^"&]+)".*?<span class="c">(\d+)</span>', nav, re.S))
    assert tiles["today"] == "1" and tiles["tomorrow"] == "2" and tiles["2026-06-06"] == "2"
    assert re.search(r'class="on" aria-current="page"[^>]*>.*?Today', nav, re.S)
    wednesday = body(c.get("/?day=2026-06-03").text)
    assert "No games on this day" in wednesday
    assert re.search(r'href="/\?day=2026-06-03" class="on"', days_nav(wednesday))


def test_each_game_has_form_boxes_for_both_teams_and_our_pick(tmp_path, football_db) -> None:
    html = body(logged_in(owner_db=tmp_path / "owner.db", football_db=football_db).get("/").text)
    card = html[html.rindex('<a class="card fixture', 0, html.index("T19 v T00")):]
    card = card[:card.index("</a>")]
    assert len(re.findall(r'class="fbox sm [wdl]"', card)) == 10
    assert 'class="badge pick"' in card and "Home 50%" in card
    plain = body(logged_in(owner_db=tmp_path / "o2.db").get("/").text)
    assert "Home 50%" in plain and "fbox sm" not in plain       # no results database: no form


def game_card(html: str, teams: str) -> str:
    return next(c for c in re.findall(r'<a class="card fixture.*?</a>', html, re.S) if teams in c)


def test_each_game_shows_all_three_chances_and_a_bar(tmp_path) -> None:
    html = body(logged_in(owner_db=tmp_path / "owner.db").get("/").text)
    card = game_card(html, "T19 v T00")
    assert 'class="bar3"' in card
    assert "width: 50.0%" in card and "width: 30.0%" in card and "width: 20.0%" in card
    assert ">50%<" in card and ">20%<" in card and "Draw 30%" in card
    assert "not reliable yet" in card               # this league's result market is untested


def test_the_hero_lists_the_days_strongest_tested_picks(tmp_path) -> None:
    from fpred.evaluate.report import BEATS
    from tests.web.test_app import FakePredictor
    tested = body(logged_in(owner_db=tmp_path / "a.db",
                            predictor=FakePredictor(verdict=BEATS)).get("/").text)
    hero = tested[tested.index('<section class="hero"'):]
    hero = hero[:hero.index("</section>")]
    assert 'class="ticket" href="/match/E0/T19/T00/2026-06-01"' in hero
    assert "home label" in hero and "50%" in hero and "T19 v T00" in hero
    assert "not reliable yet" not in game_card(tested, "T19 v T00")
    untested = body(logged_in(owner_db=tmp_path / "b.db").get("/").text)
    hero = untested[untested.index('<section class="hero"'):]
    assert 'class="ticket"' not in hero[:hero.index("</section>")]


def test_yesterday_shows_the_scores_and_whether_our_pick_was_right(tmp_path) -> None:
    from datetime import date, datetime, timezone

    from fpred.db.owner import connect_owner, freeze
    from fpred.settle import Result
    from tests.web.test_app import FakePredictor
    owner = tmp_path / "owner.db"
    conn = connect_owner(owner)                     # our pick for T01 v T02: home win, 50%
    freeze(conn, "E0", "2026-05-31", "2026-05-31T14:00:00Z",
           FakePredictor().predict("T01", "T02", date(2026, 5, 30)), date(2026, 5, 30),
           datetime(2026, 5, 30, 9, tzinfo=timezone.utc))
    freeze(conn, "E0", "2026-05-31", "2026-05-31T16:00:00Z",
           FakePredictor().predict("T03", "T04", date(2026, 5, 30)), date(2026, 5, 30),
           datetime(2026, 5, 30, 9, tzinfo=timezone.utc))
    conn.close()
    results = {("E0", "2026-05-31", "T01", "T02"): Result(2, 1),
               ("E0", "2026-05-31", "T07", "T08"): Result(0, 0)}
    c = logged_in(owner_db=owner, results=lambda first, last: {
        k: v for k, v in results.items() if first <= k[1] <= last})
    html = body(c.get("/?day=yesterday").text)
    played = re.findall(r'<div class="card fixture game past.*?</div>\s*</div>', html, re.S)
    assert len(played) == 3
    t01 = next(card for card in played if "T01" in card)
    assert '<span class="sc">2</span>' in t01 and '<span class="sc">1</span>' in t01
    assert "home label" in t01 and "✓ right" in t01
    assert "Result not in yet" in next(card for card in played if "T03" in card)
    assert "No pick" in next(card for card in played if "T07" in card)
    hero = html[html.index('<section class="hero"'):html.index("</section>")]
    assert '<span class="n">3</span>' in hero and "games played yesterday" in hero
    assert "Our pick was right in 1 of 1" in hero
    assert days_nav(html).count('<span class="c">3</span>') == 1   # the tile counts them too
    assert "href=\"/match/" not in "".join(played)                 # no match page after the day


def test_search_finds_teams_and_leagues_over_the_whole_week(tmp_path) -> None:
    c = logged_in(owner_db=tmp_path / "owner.db")
    html = body(c.get("/?q=sevIL").text)
    assert "Sevilla v Betis" in html and "T19 v T00" not in html and "Leeds v Hull" not in html
    assert 'value="sevIL"' in html and '<span class="n">1</span>' in html
    assert "game matches" in html
    league = body(c.get("/?q=championship").text)
    assert "Leeds v Hull" in league and "Sevilla" not in league
    none = body(c.get("/?q=zzz").text)
    assert "No games in the next 7 days match" in none


def test_the_kick_off_filter_keeps_games_in_that_part_of_the_day(tmp_path) -> None:
    c = logged_in(owner_db=tmp_path / "owner.db")   # Saturday in Lagos: 12:30 and 17:30
    early = body(c.get("/?day=2026-06-06&when=early").text)
    assert "T05 v T06" in early and "T09 v T10" not in early
    afternoon = body(c.get("/?day=2026-06-06&when=afternoon").text)
    assert "T09 v T10" in afternoon and "T05 v T06" not in afternoon
    evening = body(c.get("/?day=2026-06-06&when=evening").text)
    assert "No games on this day" in evening or "No games" in evening
    assert 'href="/?day=2026-06-06&amp;when=early" class="on"' in early


def test_each_league_heading_counts_its_games_and_opens_the_league(tmp_path) -> None:
    html = body(logged_in(owner_db=tmp_path / "owner.db").get("/?day=2026-06-06").text)
    head = html[html.index('id="E0"'):]
    head = head[:head.index("</h2>")]
    assert 'href="/league/E0"' in head and "2 games" in head
