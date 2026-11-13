"""Step 6 pages: the report card, the Forebet entry and the "I disagree" flags."""

from datetime import date, datetime, timezone

from fpred.db.owner import (
    connect_owner,
    disagrees,
    forebets,
    freeze,
    record_odds,
    set_setting,
)
from fpred.evaluate.report import BEATS
from fpred.settle import Result
from tests.web.test_app import FakePredictor, client_for, logged_in

MATCH = "/match/E0/T19/T00/2026-06-01"
T19 = {"competition": "E0", "home": "T19", "away": "T00", "date": "2026-06-01"}
KEY = ("E0", "2026-06-01", "T19", "T00")
LATE = lambda: datetime(2026, 6, 1, 19, 0, tzinfo=timezone.utc)  # noqa: E731


def rows(owner, reader):
    conn = connect_owner(owner)
    try:
        return [dict(r) for r in reader(conn)]
    finally:
        conn.close()


# --- "I disagree" ------------------------------------------------------------------------

def test_a_line_can_be_flagged_and_unflagged_before_kickoff(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    client = logged_in(owner_db=owner)
    html = client.get(MATCH).text
    assert html.count('action="/disagree"') == 3 and "I disagree" in html
    response = client.post("/disagree", data={**T19, "key": "home", "on": "1", "next": MATCH})
    assert response.status_code == 303 and response.headers["location"] == MATCH
    (flag,) = rows(owner, disagrees)
    assert (flag["key"], flag["chance"], flag["label"]) == ("home", 0.5, "home label")
    assert "You disagree" in client.get(MATCH).text
    client.post("/disagree", data={**T19, "key": "home", "on": "0", "next": MATCH})
    assert rows(owner, disagrees) == []


def test_flags_and_forebet_entries_are_refused_after_kickoff_or_without_the_pin(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    late = logged_in(owner_db=owner, now=LATE)
    assert late.post("/disagree", data={**T19, "key": "home", "on": "1"}).status_code == 404
    assert late.post("/forebet", data={**T19, "pick": "1"}).status_code == 404
    stranger = client_for(owner_db=owner)
    for path in ("/disagree", "/forebet"):
        response = stranger.post(path, data={**T19, "key": "home", "on": "1", "pick": "1"})
        assert response.status_code == 303 and response.headers["location"] == "/login"
    assert stranger.get("/report").headers["location"] == "/login"
    assert rows(owner, disagrees) == [] and rows(owner, forebets) == []
    assert logged_in(owner_db=owner).post(
        "/disagree", data={**T19, "key": "no_such_line", "on": "1"}).status_code == 404


# --- Forebet ------------------------------------------------------------------------------

def test_forebet_pick_and_chances_are_typed_on_the_match_page(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    client = logged_in(owner_db=owner)
    assert 'action="/forebet"' in client.get(MATCH).text
    client.post("/forebet", data={**T19, "pick": "1", "p_home": "55", "p_draw": "25",
                                  "p_away": "20", "next": MATCH})
    (entry,) = rows(owner, forebets)
    assert (entry["pick"], entry["p_home"], entry["p_draw"], entry["p_away"]) == (
        "1", 0.55, 0.25, 0.20)
    html = client.get(MATCH).text
    assert 'value="55"' in html and "Saved" in html
    client.post("/forebet", data={**T19, "pick": "X", "p_home": "", "p_draw": "abc",
                                  "p_away": "20"})           # chances are all or nothing
    (entry,) = rows(owner, forebets)
    assert (entry["pick"], entry["p_home"], entry["p_away"]) == ("X", None, None)
    client.post("/forebet", data={**T19, "pick": ""})         # no pick = remove the entry
    assert rows(owner, forebets) == []
    client.post("/forebet", data={**T19, "pick": "7"})        # nonsense is ignored
    assert rows(owner, forebets) == []


# --- report card ---------------------------------------------------------------------------

def test_an_empty_report_card_says_how_to_start(tmp_path) -> None:
    html = logged_in(owner_db=tmp_path / "owner.db").get("/report").text
    assert "Report card" in html and "Nothing has been settled yet" in html
    assert "uv run fpred daily" in html
    assert 'href="/report"' in logged_in(owner_db=tmp_path / "o.db").get("/").text


def seeded(tmp_path, results):
    """One played match (T19 2-0 T00) with a frozen prediction, typed odds, a Forebet pick and
    a disagree flag, all entered the day before."""
    owner = tmp_path / "owner.db"
    eve = datetime(2026, 5, 31, 8, 0, tzinfo=timezone.utc)
    conn = connect_owner(owner)
    freeze(conn, "E0", "2026-06-01", "2026-06-01T19:00:00Z",
           FakePredictor(verdict=BEATS).predict("T19", "T00", date(2026, 5, 31)),
           date(2026, 5, 31), eve)
    record_odds(conn, *KEY, "2026-06-01T19:00:00Z", "home", "T19 win", 2.40, 0.5, BEATS, eve)
    set_setting(conn, "daily_last_run", "2026-06-01T07:00:00Z")
    conn.close()
    early = lambda: datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)  # noqa: E731
    client = logged_in(owner_db=owner, now=early, results=lambda first, last: results)
    client.post("/forebet", data={**T19, "pick": "X"})
    client.post("/disagree", data={**T19, "key": "home", "on": "1"})
    return client


def test_the_report_card_scores_everything_once_the_match_is_played(tmp_path) -> None:
    html = seeded(tmp_path, {KEY: Result(2, 0)}).get("/report").text
    assert "Nothing has been settled yet" not in html
    assert "Match result" in html and "50-60%" in html        # calibration: home 50%, won
    assert "Model right: 1 of 1" in html and "Forebet right: 0 of 1" in html
    assert "You were right 0 of 1" in html                    # disagreed with a pick that won
    assert "+1.40" in html and "1 pretend bet" in html        # 2.40 odds, won
    assert "too few" in html.lower()                          # one match proves nothing
    assert "Last daily update" in html
    assert "sure" not in html.lower()


def test_the_report_card_waits_for_results(tmp_path) -> None:
    html = seeded(tmp_path, {}).get("/report").text
    assert "Nothing has been settled yet" in html
    assert "1 match frozen and waiting for its result" in html
    assert "1 waiting" in html


# --- Forebet's other picks: over/under 2.5, both teams to score, corners ---------------------

def extra(owner):
    from fpred.db.owner import forebet_picks
    return {r["market"]: (r["side"], r["line"], r["app_chance"]) for r in rows(owner, forebet_picks)}


class WithGoals(FakePredictor):
    """Adds goal lines and a corner chance, so the app has a view to compare."""

    def predict(self, home, away, today):
        from fpred.predict import Card, Line, MatchPrediction
        base = super().predict(home, away, today)
        goals = Card("Goals", (Line("over_2.5", "Over 2.5 goals", 0.6, BEATS),
                               Line("btts_yes", "Both teams score: yes", 0.4, BEATS)), ("why",))
        return MatchPrediction(home, away, (*base.cards, goals), (), 1.5, 1.0, True)

    def count_over(self, home, away, stat, line, today):
        return (0.3, BEATS) if stat == "corners" else None


def test_the_forebet_form_takes_goals_btts_and_corners_picks(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    client = logged_in(owner_db=owner, predictor=WithGoals())
    html = client.get(MATCH).text
    for name in ('name="ou"', 'name="btts"', 'name="corners_side"', 'name="corners_line"'):
        assert name in html, name
    assert "never fetched" in html
    client.post("/forebet", data={**T19, "pick": "", "ou": "under", "btts": "yes",
                                  "corners_side": "over", "corners_line": "9.5"})
    assert extra(owner) == {"ou25": ("under", None, 0.6), "btts": ("yes", None, 0.4),
                            "corners": ("over", 9.5, 0.3)}
    assert rows(owner, forebets) == []                       # no 1X2 pick was typed
    html = client.get(MATCH).text
    assert 'value="9.5"' in html and html.count("selected") >= 3
    assert "under 2.5 goals" in html and "over 9.5 corners" in html
    # blank = remove that pick; a corners pick needs a half line
    client.post("/forebet", data={**T19, "pick": "1", "ou": "", "btts": "no",
                                  "corners_side": "over", "corners_line": "9"})
    assert extra(owner) == {"btts": ("no", None, 0.4)}
    assert [r["pick"] for r in rows(owner, forebets)] == ["1"]
    client.post("/forebet", data={**T19, "pick": "1", "ou": "sideways", "btts": "maybe",
                                  "corners_side": "under", "corners_line": "abc"})
    assert extra(owner) == {}                                # nonsense is not a pick


def test_other_forebet_picks_are_refused_after_kickoff(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    late = logged_in(owner_db=owner, predictor=WithGoals(), now=LATE)
    assert late.post("/forebet", data={**T19, "ou": "over"}).status_code == 404
    assert extra(owner) == {}


def test_a_pick_is_kept_even_when_the_app_has_no_chance_for_it(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    client = logged_in(owner_db=owner)                       # plain predictor: 1X2 only
    client.post("/forebet", data={**T19, "ou": "over", "corners_side": "under",
                                  "corners_line": "10.5"})
    assert extra(owner) == {"ou25": ("over", None, None), "corners": ("under", 10.5, None)}


def test_the_report_compares_each_forebet_market(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    early = lambda: datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)  # noqa: E731
    played = {KEY: Result(2, 1, 1, 1, {"corners": 11})}
    client = logged_in(owner_db=owner, predictor=WithGoals(), now=early,
                       results=lambda first, last: played)
    client.post("/forebet", data={**T19, "pick": "", "ou": "under", "btts": "yes",
                                  "corners_side": "over", "corners_line": "9.5"})
    html = client.get("/report").text
    goals = html[html.index("Over or under 2.5 goals"):html.index("Both teams to score")]
    assert "App right: 1 of 1" in goals and "Forebet right: 0 of 1" in goals
    btts = html[html.index("Both teams to score"):html.index("<h3>Corners")]
    assert "App right: 0 of 1" in btts and "Forebet right: 1 of 1" in btts
    corners = html[html.index("<h3>Corners"):]
    assert "App right: 0 of 1" in corners and "Forebet right: 1 of 1" in corners
    assert "disagreed on 1" in goals and "too few" in html.lower()
    assert "sure" not in html.lower() and "100%" not in html
    nothing = logged_in(owner_db=tmp_path / "o2.db").get("/report").text
    assert "Over or under 2.5 goals" not in nothing
