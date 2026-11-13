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
    tabs = by_time[by_time.index('<nav class="tabs"'):]
    assert 'href="/?day=today&amp;view=time"' in tabs[:tabs.index("</nav>")]   # view is kept


def test_the_day_strip_steps_a_day_at_a_time_within_the_week(tmp_path) -> None:
    c = logged_in(owner_db=tmp_path / "owner.db")
    today = body(c.get("/").text)
    strip = today[today.index('<nav class="daystrip"'):]
    strip = strip[:strip.index("</nav>")]
    assert 'aria-label="Previous day"' not in strip and 'href="/?day=2026-06-02"' in strip
    assert "Today" in strip
    wednesday = body(c.get("/?day=2026-06-03").text)
    strip = wednesday[wednesday.index('<nav class="daystrip"'):]
    strip = strip[:strip.index("</nav>")]
    assert 'href="/?day=2026-06-02"' in strip and 'href="/?day=2026-06-04"' in strip
    assert "Wed 3 Jun" in strip and "No games on this day" in wednesday
    last = body(c.get("/?day=2026-06-07").text)
    strip = last[last.index('<nav class="daystrip"'):]
    assert 'aria-label="Next day"' not in strip[:strip.index("</nav>")] and "T03" in last


def test_each_game_has_form_boxes_for_both_teams_and_our_pick(tmp_path, football_db) -> None:
    html = body(logged_in(owner_db=tmp_path / "owner.db", football_db=football_db).get("/").text)
    card = html[html.rindex('<a class="card fixture', 0, html.index("T19 v T00")):]
    card = card[:card.index("</a>")]
    assert len(re.findall(r'class="fbox sm [wdl]"', card)) == 10
    assert 'class="badge pick"' in card and "Home 50%" in card
    plain = body(logged_in(owner_db=tmp_path / "o2.db").get("/").text)
    assert "Home 50%" in plain and "fbox sm" not in plain       # no results database: no form
