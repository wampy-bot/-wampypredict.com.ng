"""The phone-app look (spec 10.6): bottom menu, day tabs, the big count, and nothing fetched
from anywhere else."""

import re
from datetime import datetime, timezone

from tests.web.test_app import FIXTURES, logged_in

PAGES = ("/", "/?day=week", "/slip", "/quick", "/tools", "/report",
         "/match/E0/T19/T00/2026-06-01", "/tools/split", "/tools/join", "/tools/odds",
         "/tools/returns", "/tools/hedge", "/tools/dutching", "/tools/stake", "/tools/compare",
         "/tools/trends", "/match/E0/T19/T00/2026-06-01/builder", "/leagues", "/league/E0",
         "/league/E0?tab=fixtures", "/league/E0?tab=stats", "/research", "/streaks",
         "/league/E0?tab=streaks", "/referees", "/top", "/ratings", "/hotcold")


def test_every_page_has_the_bottom_menu_with_its_own_item_lit(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    for path, item in (("/", "Games"), ("/leagues", "Leagues"), ("/quick", "Quick slip"),
                       ("/tools", "Tools"),
                       ("/report", "Report"), ("/tools/odds", "Tools")):
        html = client.get(path).text
        menu = html[html.index('<nav class="tabbar"'):]
        for href in ('href="/"', 'href="/leagues"', 'href="/quick"', 'href="/tools"',
                     'href="/report"'):
            assert href in menu, (path, href)
        lit = re.findall(r'<a href="[^"]*" aria-current="page">.*?</svg>([^<]+)</a>', menu)
        assert lit == [item], path
        assert menu.count("<svg") == 5                     # an icon on every item
    assert "tabbar" not in client.get("/login").text.split("</style>")[1]   # no menu before the PIN


def test_the_slip_is_one_tap_away_from_every_page(tmp_path) -> None:
    html = logged_in(owner_db=tmp_path / "owner.db").get("/tools").text
    assert 'class="slip" href="/slip"' in html and "Slip (0)" in html


def test_pages_load_nothing_from_outside_and_never_claim_certainty(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    for path in PAGES:
        response = client.get(path)
        assert response.status_code == 200, path
        html = response.text
        assert "http://" not in html and "https://" not in html, path
        for link in re.findall(r"<link [^>]*>", html):          # only our own manifest and icon
            assert re.search(r'href="/[a-z]', link), (path, link)
        # the only url( allowed is the app's own display font
        assert ("<script src" not in html and "@import" not in html
                and "url(" not in html.replace('url("/fonts/anton.woff2")', "")), path
        assert "100%" not in html and "sure" not in html.lower(), path
        assert "prefers-color-scheme: dark" in html, path


def test_the_games_page_opens_on_today_with_a_big_count() -> None:
    html = logged_in().get("/").text
    assert "T19 v T00" in html and "T05 v T06" not in html           # today only
    hero = html[html.index('<section class="hero"'):]
    hero = hero[:hero.index("</section>")]
    assert '<span class="n">1</span>' in hero and "game open today" in hero
    tabs = html[html.index('<nav class="days"'):]
    tabs = tabs[:tabs.index("</nav>")]
    assert re.findall(r'href="/\?day=([^"]+)"', tabs)[2:] == [
        "today", "tomorrow", "2026-06-03", "2026-06-04", "2026-06-05", "2026-06-06",
        "2026-06-07", "week"]
    for text in ("Today", "Tomorrow", "Sat", "Sun", "Week"):
        assert text in tabs
    assert re.search(r'class="on" aria-current="page".*?Today', tabs, re.S)


def test_a_day_tab_shows_that_day_and_its_count() -> None:
    client = logged_in()
    saturday = client.get("/?day=2026-06-06").text
    assert "T05 v T06" in saturday and "T09 v T10" in saturday and "T19 v T00" not in saturday
    assert '<span class="n">2</span>' in saturday and "games open on Saturday 6 June" in saturday
    tomorrow = client.get("/?day=tomorrow").text
    assert "Leeds v Hull" in tomorrow and "Sevilla v Betis" in tomorrow
    week = client.get("/?day=week").text
    assert '<span class="n">6</span>' in week and "games open in the next 7 days" in week
    assert "T19 v T00" in client.get("/?day=nonsense").text          # nonsense = the usual page


def test_a_started_game_is_not_counted_as_open() -> None:
    late = lambda: datetime(2026, 6, 1, 19, 30, tzinfo=timezone.utc)  # noqa: E731
    html = logged_in(now=late).get("/?day=today").text
    assert '<span class="n">0</span>' in html and "1 already started" in html
    assert "T19 v T00" in html


def test_with_no_games_today_the_page_opens_on_the_week() -> None:
    later = FIXTURES[FIXTURES["match_date"] != "2026-06-01"]
    html = logged_in(fixtures=lambda: later).get("/").text
    assert "T05 v T06" in html and "games open in the next 7 days" in html
    empty_day = logged_in(fixtures=lambda: later).get("/?day=today").text
    assert "No games on this day" in empty_day
