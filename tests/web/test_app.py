import re
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from fpred.config import get_paths
from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.evaluate.report import BEATS, NOT_YET
from fpred.evaluate.tuning import GoalsSettings, model_fingerprint, save_settings
from fpred.predict import Card, Line, MatchPrediction, Predictor
from fpred.sources.base import SourceError
from fpred.web.app import create_app, fair_odds, percent
from tests.synthetic import simulate_league

TODAY = date(2026, 6, 1)
EVIL = "<i>Evil & Sons"
FIXTURES = pd.DataFrame(
    [("E0", "2026-05-31", "2026-05-31T14:00:00Z", "T01", "T02"),   # yesterday: not shown
     ("E0", "2026-06-01", "2026-06-01T19:00:00Z", "T19", "T00"),
     ("E0", "2026-06-06", "2026-06-06T11:30:00Z", "T05", "T06"),
     ("E0", "2026-06-06", "2026-06-06T16:30:00Z", "T09", "T10"),
     ("E0", "2026-06-07", None, EVIL, "T03"),                      # day 7, no kickoff time
     ("E0", "2026-06-08", "2026-06-08T14:00:00Z", "T07", "T08"),   # day 8: not shown
     ("E1", "2026-06-02", "2026-06-02T18:45:00Z", "Leeds", "Hull"),
     ("SP1", "2026-06-02", "2026-06-02T19:00:00Z", "Sevilla", "Betis"),
     ("XX9", "2026-06-02", None, "Nowhere", "Noclub")],            # a league the app doesn't cover
    columns=["competition", "match_date", "kickoff_utc", "home_team", "away_team"])


class FakePredictor:
    """Returns fixed chances, to check how the page shows them."""

    def __init__(self, chances=(0.5, 0.3, 0.2), error: Exception | None = None,
                 verdict: str = NOT_YET) -> None:
        self.chances, self.error, self.verdict = chances, error, verdict

    def predict(self, home: str, away: str, today: date) -> MatchPrediction:
        if self.error:
            raise self.error
        lines = tuple(Line(key, f"{key} label", chance, self.verdict)
                      for key, chance in zip(("home", "draw", "away"), self.chances))
        return MatchPrediction(home, away, (Card("Match result", lines, ("a reason",)),),
                               (), 1.5, 1.0, True)

    def grid(self, home: str, away: str, today: date) -> np.ndarray:
        return np.array([[0.10, 0.10, 0.05], [0.15, 0.20, 0.05], [0.20, 0.10, 0.05]])


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def client_for(predictor=None, fixtures=lambda: FIXTURES, clock=None, owner_db=None,
               now=lambda: datetime(2026, 6, 1, 0, 0, tzinfo=timezone.utc),
               results=lambda first, last: {}, **more) -> TestClient:
    one = predictor or FakePredictor()
    app = create_app(predictors={code: one for code in ("E0", "SP1", "E1")}, fixtures=fixtures,
                     pin="4821",
                     secret="test-secret", today=lambda: TODAY, tz=ZoneInfo("Africa/Lagos"),
                     clock=clock or Clock(), now=now, results=results, **more,
                     owner_db=owner_db or Path(tempfile.mkdtemp()) / "owner.db")
    return TestClient(app, follow_redirects=False)


def logged_in(**kwargs) -> TestClient:
    client = client_for(**kwargs)
    assert client.post("/login", data={"pin": "4821"}).status_code == 303
    return client


# --- PIN ---------------------------------------------------------------------------------

def test_pages_need_the_pin() -> None:
    client = client_for()
    for path in ("/", "/match/E0/T19/T00/2026-06-01"):
        response = client.get(path)
        assert response.status_code == 303 and response.headers["location"] == "/login"
    assert client.get("/login").status_code == 200


def test_wrong_pin_is_rejected() -> None:
    client = client_for()
    response = client.post("/login", data={"pin": "0000"})
    assert response.status_code == 401
    assert "set-cookie" not in response.headers
    assert client.get("/").status_code == 303


def test_right_pin_opens_the_pages() -> None:
    client = client_for()
    response = client.post("/login", data={"pin": "4821"})
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert "httponly" in response.headers["set-cookie"].lower()
    assert client.get("/").status_code == 200


def test_the_pin_box_shows_the_digits_and_the_phone_does_not_fill_in_an_old_one() -> None:
    box = re.search(r'<input id="pin"[^>]*>', client_for().get("/login").text).group(0)
    assert 'type="password"' not in box and 'autocomplete="off"' in box
    assert 'inputmode="numeric"' in box


def test_spaces_a_phone_keyboard_adds_around_the_pin_are_ignored() -> None:
    client = client_for()
    response = client.post("/login", data={"pin": " 4821 "})
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert client.post("/login", data={"pin": "48 21"}).status_code == 401


def test_a_made_up_cookie_is_rejected() -> None:
    client = client_for()
    client.cookies.set("fpred_session", "9999999999.deadbeef")
    assert client.get("/").status_code == 303


def test_a_cookie_signed_with_another_secret_is_rejected() -> None:
    cookie = logged_in().cookies.get("fpred_session")
    other = TestClient(create_app(predictors={"E0": FakePredictor()}, fixtures=lambda: FIXTURES, pin="4821",
                                  secret="another-secret", today=lambda: TODAY,
                                  owner_db=Path(tempfile.mkdtemp()) / "owner.db"),
                       follow_redirects=False)
    other.cookies.set("fpred_session", cookie)
    assert other.get("/").status_code == 303


def test_five_wrong_pins_lock_the_form_for_a_minute() -> None:
    clock = Clock()
    client = client_for(clock=clock)
    for _ in range(5):
        assert client.post("/login", data={"pin": "0000"}).status_code == 401
    assert client.post("/login", data={"pin": "4821"}).status_code == 429
    clock.now += 61
    assert client.post("/login", data={"pin": "4821"}).status_code == 303


# --- fixtures page -----------------------------------------------------------------------

def test_fixtures_page_shows_the_next_seven_days_grouped_by_date() -> None:
    html = logged_in().get("/?day=week").text
    assert "T19" in html and "T05" in html and "T03" in html
    assert "T01" not in html and "T07" not in html
    assert html.index("Monday 1 June") < html.index("T19") < html.index("Saturday 6 June") \
        < html.index("T05") < html.index("Sunday 7 June")
    assert "20:00" in html and "12:30" in html  # kickoffs in the PC's time zone (Lagos, UTC+1)
    assert 'href="/match/E0/T19/T00/2026-06-01"' in html


def test_fixtures_page_groups_matches_by_league_in_the_app_order() -> None:
    html = logged_in().get("/?day=week").text
    heading = lambda code, name: re.search(  # noqa: E731
        rf'id="{code}">(?:(?!</h2>).)*?{name}', html, re.S).start()
    assert (heading("E0", "England: Premier League") < html.index("T19 v T00")
            < heading("SP1", "Spain: La Liga") < html.index("Sevilla v Betis")
            < heading("E1", "England: Championship") < html.index("Leeds v Hull"))
    assert 'href="/match/SP1/Sevilla/Betis/2026-06-02"' in html
    assert "Nowhere" not in html


def test_match_page_names_the_league_and_needs_a_known_league() -> None:
    client = logged_in()
    assert "Spain: La Liga" in client.get("/match/SP1/Sevilla/Betis/2026-06-02").text
    assert client.get("/match/E0/Sevilla/Betis/2026-06-02").status_code == 404
    assert client.get("/match/XX9/Nowhere/Noclub/2026-06-02").status_code == 404


def test_fixtures_page_says_so_when_there_are_none() -> None:
    html = logged_in(fixtures=lambda: FIXTURES.head(1)).get("/").text
    assert "No matches in the next 7 days" in html
    # the source only lists an old round: say so, so an empty page is not a mystery
    assert "newest match in the fixture list is Sunday 31 May" in html


def test_empty_fixture_list_has_no_newest_match_note() -> None:
    html = logged_in(fixtures=lambda: FIXTURES.head(0)).get("/").text
    assert "No matches in the next 7 days" in html
    assert "newest match" not in html


def test_fixtures_page_survives_a_failed_download() -> None:
    def broken() -> pd.DataFrame:
        raise SourceError("could not download fixtures")
    response = logged_in(fixtures=broken).get("/")
    assert response.status_code == 200 and "get the fixtures. Check the internet" in response.text


def test_pages_are_phone_first_with_light_and_dark() -> None:
    html = logged_in().get("/").text
    assert 'name="viewport"' in html and "prefers-color-scheme: dark" in html


# --- match page --------------------------------------------------------------------------

def test_match_page_shows_chance_fair_odds_label_and_reason() -> None:
    html = logged_in().get("/match/E0/T19/T00/2026-06-01").text
    assert "T19" in html and "T00" in html
    assert "50%" in html and "2.00" in html      # chance and fair odds = 1 / chance
    assert "30%" in html and "3.33" in html
    assert NOT_YET in html and "a reason" in html


def test_team_names_are_escaped_on_both_pages() -> None:
    client = logged_in()
    index = client.get("/?day=week").text
    link = re.search(r'href="(/match/[^"]*Evil[^"]*)"', index).group(1)
    for html in (index, client.get(link).text):
        assert "<i>Evil" not in html
        assert "&lt;i&gt;Evil &amp; Sons" in html
    assert client.get(link).status_code == 200


def test_no_market_is_ever_shown_as_certain_or_impossible() -> None:
    html = logged_in(predictor=FakePredictor((0.99999, 0.999, 0.000001))).get(
        "/match/E0/T19/T00/2026-06-01").text
    assert "100%" not in html
    assert not re.search(r"(?<![\d.])0%", html)
    assert "1.00<" not in html
    assert "over 99%" in html and "under 1%" in html


def test_percent_and_fair_odds_never_claim_certainty() -> None:
    assert percent(0.5) == "50%" and percent(0.994) == "99%"
    assert percent(0.995) == "over 99%" and percent(1.0) == "over 99%"
    assert percent(0.004) == "under 1%" and percent(0.0) == "under 1%"
    assert fair_odds(0.25) == "4.00" and fair_odds(1.0) == "1.01"
    assert fair_odds(0.0) == "1000+"


def test_a_match_that_is_not_in_the_fixtures_is_not_found() -> None:
    client = logged_in()
    assert client.get("/match/E0/T19/T99/2026-06-01").status_code == 404
    assert client.get("/match/E0/T07/T08/2026-06-08").status_code == 404  # outside the 7 days


def test_too_little_history_gives_a_plain_message() -> None:
    client = logged_in(predictor=FakePredictor(error=ValueError("Run: uv run fpred load-history")))
    response = client.get("/match/E0/T19/T00/2026-06-01")
    assert response.status_code == 503 and "load-history" in response.text


# --- with the real model -----------------------------------------------------------------

@pytest.fixture(scope="module")
def real_client(tmp_path_factory) -> TestClient:
    paths = get_paths(tmp_path_factory.mktemp("web"))
    paths.ensure()
    conn = connect(paths.db)
    init_db(conn)
    upsert_matches(conn, simulate_league(seasons=2, start_year=2024)[0], "football_data_uk",
                   datetime(2026, 6, 1, tzinfo=timezone.utc))
    conn.close()
    save_settings(GoalsSettings(
        competition="E0", prior_strength=1.0, calibrations={}, verdicts={"1X2": BEATS},
        tuning_seasons=["2020-21"], test_seasons=["2023-24"],
        created_utc="2026-11-09T00:00:00Z", model=model_fingerprint()), paths.goals_settings("E0"))
    return logged_in(predictor=Predictor(paths.db, paths.goals_settings("E0"), "E0"))


def test_real_match_page_labels_tested_and_untested_markets(real_client) -> None:
    html = real_client.get("/match/E0/T19/T00/2026-06-01").text
    for title in ("Match result", "Goals", "Halves", "Each team to score", "Handicap",
                  "Most likely scores", "Head-to-head"):
        assert title in html
    assert BEATS in html                 # 1X2 was tested
    assert (html.index('class="panel p-preview"') < html.index("<h3>Head-to-head")
            < html.index('class="panel p-stats"'))    # head-to-head is on the Preview tab
    assert html.count(NOT_YET) >= 15     # goals, halves, team to score, handicap, double chance
    assert "100%" not in html and "sure" not in html.lower()
    assert "little data" not in html.lower()


def test_real_match_page_for_an_unknown_team_has_a_little_data_note(real_client) -> None:
    link = re.search(r'href="(/match/[^"]*Evil[^"]*)"', real_client.get("/?day=week").text).group(1)
    response = real_client.get(link)
    assert response.status_code == 200
    assert "Little data" in response.text and "Match result" in response.text


# --- count cards (step 4) -----------------------------------------------------------------

class CountsPredictor(FakePredictor):
    def predict(self, home: str, away: str, today: date) -> MatchPrediction:
        base = super().predict(home, away, today)
        corners = Card("Corners", (Line("corners_over_8.5", "Over 8.5 corners", 0.74, BEATS),),
                       ("The model expects about 10.4 corners in this match.",), "counts")
        woodwork = Card("Woodwork", (), ("No number: the free data does not record it.",), "counts")
        return MatchPrediction(home, away, (*base.cards, corners, woodwork), (), 1.5, 1.0, True)


def test_count_cards_show_their_lines_and_a_card_without_lines_shows_only_its_reason() -> None:
    html = logged_in(predictor=CountsPredictor()).get("/match/E0/T19/T00/2026-06-01").text
    assert "Over 8.5 corners" in html and "74%" in html
    assert 'name="key" value="corners_over_8.5"' in html
    woodwork = html[html.index("<h3>Woodwork</h3>"):]
    woodwork = woodwork[:woodwork.index("</section>")]
    assert "No number" in woodwork and "Add to slip" not in woodwork
    assert "confidence ladder" in html.lower()


# --- missed daily run warning --------------------------------------------------------------

def test_the_owner_is_warned_when_a_daily_run_was_missed(tmp_path) -> None:
    beat = tmp_path / "last-daily-ok.txt"
    beat.write_text("2026-06-01T07:03:00+00:00", encoding="utf-8")   # the 08:00 run, Lagos
    late = lambda: datetime(2026, 6, 1, 12, 30, tzinfo=timezone.utc)   # 13:30 Lagos: 12:00 missed
    page = logged_in(now=late, heartbeat=beat).get("/").text
    assert "The 12:00 daily update has not run" in page and "last good run 1 Jun 08:03" in page


def test_no_warning_while_the_runs_are_on_time(tmp_path) -> None:
    beat = tmp_path / "last-daily-ok.txt"
    beat.write_text("2026-06-01T11:02:00+00:00", encoding="utf-8")   # the 12:00 run
    fine = lambda: datetime(2026, 6, 1, 12, 30, tzinfo=timezone.utc)
    assert "daily update has not run" not in logged_in(now=fine, heartbeat=beat).get("/").text


def test_no_warning_when_the_app_is_not_told_where_runs_are_recorded() -> None:
    late = lambda: datetime(2026, 6, 1, 12, 30, tzinfo=timezone.utc)
    assert "daily update has not run" not in logged_in(now=late).get("/").text
