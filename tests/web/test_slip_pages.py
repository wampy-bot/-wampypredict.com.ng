"""Step 7b pages: favourites, add to slip, the slip with its filters, pins and removed list."""

import re
from datetime import datetime, timezone

from fpred.db.owner import connect_owner, frozen, typed_odds
from fpred.evaluate.report import BEATS, NOT_YET
from tests.web.test_app import EVIL, FakePredictor, client_for, logged_in

T19 = {"competition": "E0", "home": "T19", "away": "T00", "date": "2026-06-01"}
T05 = {"competition": "E0", "home": "T05", "away": "T06", "date": "2026-06-06"}
MATCH = "/match/E0/T19/T00/2026-06-01"


def add(client, match=T19, key="home"):
    return client.post("/slip/add", data={**match, "key": key, "next": MATCH})


def section(html: str, start: str, end: str | None = None) -> str:
    """The part of the page from one heading to the next."""
    begin = html.index(start)
    return html[begin:html.index(end, begin) if end else len(html)]


def item_id(html: str, label: str) -> str:
    """The slip item id of the row showing ``label``."""
    row = html[html.index(label):]
    return re.search(r'name="id" value="(\d+)"', row).group(1)


# --- favourites --------------------------------------------------------------------------

def test_starring_a_team_puts_its_matches_first(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    before = client.get("/?day=week").text
    assert "Favourites" not in before
    assert before.index("T05 v T06") < before.index("T09 v T10")  # kickoff order
    response = client.post("/favourite", data={"team": "T10", "on": "1", "next": MATCH})
    assert response.status_code == 303 and response.headers["location"] == MATCH
    after = client.get("/?day=week").text
    favourites = section(after, ">Favourites<", 'id="E0"')
    assert "T09 v T10" in favourites and "T05 v T06" not in favourites
    league = section(after, 'id="E0"', 'id="SP1"')
    assert league.index("T09 v T10") < league.index("T05 v T06")  # starred first within the day
    client.post("/favourite", data={"team": "T10", "on": "0", "next": "/"})
    assert "Favourites" not in client.get("/?day=week").text


def test_the_match_page_has_a_star_for_each_team(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    html = client.get(MATCH).text
    assert html.count('action="/favourite"') == 2 and 'aria-pressed="true"' not in html
    client.post("/favourite", data={"team": "T19", "on": "1", "next": MATCH})
    assert client.get(MATCH).text.count('aria-pressed="true"') == 1


def test_stars_and_slip_need_the_pin(tmp_path) -> None:
    client = client_for(owner_db=tmp_path / "owner.db")
    for path, data in (("/favourite", {"team": "T10", "on": "1"}), ("/slip/add", {**T19, "key": "home"}),
                       ("/slip/filters", {"level": "80"}), ("/slip/clear", {})):
        response = client.post(path, data=data)
        assert response.status_code == 303 and response.headers["location"] == "/login"
    assert client.get("/slip").status_code == 303
    client.post("/login", data={"pin": "4821"})
    html = client.get("/slip").text
    assert "Your slip is empty" in html and "Favourites" not in client.get("/").text


def test_a_redirect_never_leaves_the_app(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    for target in ("https://example.com/", "//example.com/", "/\\example.com"):
        response = client.post("/favourite", data={"team": "T10", "on": "1", "next": target})
        assert response.headers["location"] == "/"


# --- adding to the slip ------------------------------------------------------------------

def test_add_to_slip_from_the_match_page(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    assert client.get(MATCH).text.count('action="/slip/add"') == 5  # our pick, one per line, Bets box
    assert add(client).status_code == 303
    assert "On your slip" in client.get(MATCH).text
    slip = client.get("/slip").text
    assert "T19 v T00" in slip and "home label" in slip and "50%" in slip and "2.00" in slip
    assert NOT_YET in slip


def test_only_a_real_line_of_a_listed_match_can_be_added(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    assert add(client, key="made_up").status_code == 404
    assert add(client, {**T19, "away": "T99"}).status_code == 404
    assert "Your slip is empty" in client.get("/slip").text


def test_the_slip_link_shows_how_many_selections_it_holds(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    assert "Slip (0)" in client.get("/").text
    add(client)
    add(client, T05)
    assert "Slip (2)" in client.get("/").text


# --- the slip's chance -------------------------------------------------------------------

def test_two_matches_multiply_and_show_one_in_n(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    add(client)
    add(client, T05)
    total = section(client.get("/slip").text, "Whole slip", "Selections")
    assert "25%" in total and "about 1 in 4" in total and "4.00" in total


T09 = {"competition": "E0", "home": "T09", "away": "T10", "date": "2026-06-06"}
LEEDS = {"competition": "E1", "home": "Leeds", "away": "Hull", "date": "2026-06-02"}


def test_the_whole_slip_chance_is_shown_big(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    add(client)
    add(client, T05)
    total = section(client.get("/slip").text, "Whole slip", "Selections")
    big = total[total.index('class="bigchance"'):]
    assert '<span class="n">25%</span>' in big[:big.index("</div>")]


def test_a_slip_of_more_than_three_matches_gets_a_warning(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    for match in (T19, T05, T09):
        add(client, match)
    assert "More than 3 matches" not in client.get("/slip").text
    add(client, LEEDS)
    total = section(client.get("/slip").text, "Whole slip", "Selections")
    assert "More than 3 matches" in total and "4 matches" in total


def test_a_slip_under_one_in_ten_gets_a_warning(tmp_path) -> None:
    client = logged_in(predictor=FakePredictor((0.3, 0.3, 0.4)), owner_db=tmp_path / "owner.db")
    add(client)
    assert "Less than a 1 in 10 chance" not in client.get("/slip").text      # 30%
    add(client, T05)                                                         # 9%
    total = section(client.get("/slip").text, "Whole slip", "Selections")
    assert "Less than a 1 in 10 chance" in total and "More than 3 matches" not in total


def test_a_selection_under_half_says_it_is_more_likely_to_lose(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    add(client, key="home")                                                  # 50%: not under
    add(client, T05, key="away")                                             # 20%
    cards = section(client.get("/slip").text, "Selections")
    assert cards.count("More likely to lose than win") == 1
    assert cards.index("More likely to lose than win") > cards.index("T05 v T06")


def test_two_picks_in_one_match_that_cannot_both_win(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    add(client, key="home")
    add(client, key="away")
    total = section(client.get("/slip").text, "Whole slip", "Selections")
    assert "can't all win" in total and "%" not in total


def test_the_slip_counts_unreliable_selections(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    add(client)
    add(client, T05)
    assert "2 of these selections are labelled" in client.get("/slip").text


def test_the_slip_never_shows_certainty(tmp_path) -> None:
    client = logged_in(predictor=FakePredictor((0.99999, 0.000009, 0.000001)),
                       owner_db=tmp_path / "owner.db")
    add(client)
    html = client.get("/slip").text
    assert "100%" not in html and "over 99%" in html and "1.00<" not in html
    assert "sure" not in html.lower() and "safe" not in html.lower()


# --- filters, pins and the removed list --------------------------------------------------

def test_confidence_level_removes_with_a_reason_and_a_pin_puts_it_back(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    add(client)
    assert client.post("/slip/filters", data={"level": "60", "odds_min": "", "odds_max": "",
                                              "side": "all"}).status_code == 303
    html = client.get("/slip").text
    removed = section(html, "Removed games")
    assert "home label" in removed and "below your 60% level (50%)" in removed
    assert "Your slip is empty" not in html and "Nothing passes your filters" in html
    client.post("/slip/pin", data={"id": item_id(removed, "home label"), "on": "1"})
    html = client.get("/slip").text
    assert "Removed games" not in html
    kept = section(html, "Selections")
    assert "Pinned" in kept and "below your 60% level (50%)" in kept
    assert "25%" not in html and "50%" in section(html, "Whole slip", "Selections")


def test_filters_are_remembered_and_shown_in_the_form(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    logged_in(owner_db=owner).post("/slip/filters", data={
        "level": "75", "odds_min": "1.4", "odds_max": "3", "side": "home"})
    html = logged_in(owner_db=owner).get("/slip").text
    assert '<option value="75" selected>' in html and '<option value="home" selected>' in html
    assert 'name="odds_min" value="1.4"' in html and 'name="odds_max" value="3.0"' in html


def test_odds_range_and_typed_bookmaker_odds(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    add(client)                    # 50%, fair odds 2.00
    add(client, T05, key="away")   # 20%, fair odds 5.00
    client.post("/slip/filters", data={"level": "0", "odds_min": "1.5", "odds_max": "3",
                                       "side": "all"})
    removed = section(client.get("/slip").text, "Removed games")
    assert "odds 5.00 outside 1.50 to 3.00 (fair odds: no bookmaker odds typed)" in removed
    client.post("/slip/odds", data={"id": item_id(removed, "away label"), "odds": "2.9"})
    html = client.get("/slip").text
    assert "Removed games" not in html and 'name="odds" value="2.9"' in html
    assert "Bookmaker odds so far" in html     # only one of the two has typed odds
    client.post("/slip/odds", data={"id": item_id(html, "home label"), "odds": "2.1"})
    assert "6.09" in section(client.get("/slip").text, "Whole slip", "Selections")  # 2.9 x 2.1


def test_home_only_filter(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    add(client, key="home")
    add(client, T05, key="draw")
    client.post("/slip/filters", data={"level": "0", "side": "home"})
    html = client.get("/slip").text
    assert "home label" in section(html, "Selections", "Removed games")
    assert "no home or away side, and you chose home only" in section(html, "Removed games")


def test_a_match_that_has_kicked_off_leaves_the_slip(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    early = lambda: datetime(2026, 6, 1, 18, 59, tzinfo=timezone.utc)  # noqa: E731
    late = lambda: datetime(2026, 6, 1, 19, 0, tzinfo=timezone.utc)   # noqa: E731
    client = logged_in(owner_db=owner, now=early)
    add(client)
    client.post("/slip/pin", data={"id": item_id(client.get("/slip").text, "home label"), "on": "1"})
    assert "Removed games" not in client.get("/slip").text
    html = logged_in(owner_db=owner, now=late).get("/slip").text
    assert "the match has kicked off" in section(html, "Removed games")
    assert add(logged_in(owner_db=owner, now=late)).status_code == 404  # too late to add


def test_remove_one_and_clear_all(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    add(client)
    add(client, T05)
    html = client.get("/slip").text
    client.post("/slip/remove", data={"id": item_id(html, "T19 v T00")})
    html = client.get("/slip").text
    assert "T19 v T00" not in html and "T05 v T06" in html
    client.post("/slip/clear")
    assert "Your slip is empty" in client.get("/slip").text


def test_copy_text_lists_the_kept_selections(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    add(client)
    add(client, T05, key="draw")
    text = re.search(r"<textarea[^>]*>(.*?)</textarea>", client.get("/slip").text, re.S).group(1)
    assert text.strip().splitlines() == ["T19 v T00: home label", "T05 v T06: draw label"]


def test_team_names_are_escaped_on_the_slip(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    add(client, {"competition": "E0", "home": EVIL, "away": "T03", "date": "2026-06-07"})
    html = client.get("/slip").text
    assert "<i>Evil" not in html and "&lt;i&gt;Evil &amp; Sons v T03" in html


# --- step 5: value badge, typed odds on record, frozen predictions ---------------------------

def test_typed_odds_get_a_value_badge_only_when_the_market_is_tested(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db", predictor=FakePredictor(verdict=BEATS))
    add(client)                                             # home: 50%
    client.post("/slip/odds", data={"id": item_id(client.get("/slip").text, "home label"),
                                    "odds": "2.40"})
    html = client.get("/slip").text
    assert "Value flag: +20%" in html and 'class="value flag"' in html
    assert "average price across bookmakers" in html          # the honest caution
    client.post("/slip/odds", data={"id": item_id(html, "home label"), "odds": "2.10"})
    html = client.get("/slip").text
    assert "inside the 10% margin" in html and 'class="value flag"' not in html

    untested = logged_in(owner_db=tmp_path / "other.db")    # lines say "not reliable yet"
    add(untested)
    untested.post("/slip/odds", data={"id": item_id(untested.get("/slip").text, "home label"),
                                      "odds": "3.00"})
    html = untested.get("/slip").text
    assert "not counted as value" in html and 'class="value flag"' not in html


def test_typed_odds_are_kept_on_record_with_the_chance_shown(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    client = logged_in(owner_db=owner, predictor=FakePredictor(verdict=BEATS))
    add(client)
    slip_id = item_id(client.get("/slip").text, "home label")
    client.post("/slip/odds", data={"id": slip_id, "odds": "2.40"})
    conn = connect_owner(owner)
    (row,) = typed_odds(conn)
    assert (row["home"], row["away"], row["key"], row["odds"], row["chance"], row["verdict"]) == (
        "T19", "T00", "home", 2.40, 0.5, BEATS)
    conn.close()
    client.post("/slip/remove", data={"id": slip_id})       # leaving the slip keeps the record
    conn = connect_owner(owner)
    assert len(typed_odds(conn)) == 1
    conn.close()
    add(client)
    client.post("/slip/odds", data={"id": item_id(client.get("/slip").text, "home label"),
                                    "odds": ""})            # clearing the box forgets it
    conn = connect_owner(owner)
    assert typed_odds(conn) == []
    conn.close()


def test_odds_cannot_be_changed_after_kickoff(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    early = lambda: datetime(2026, 6, 1, 18, 59, tzinfo=timezone.utc)  # noqa: E731
    late = lambda: datetime(2026, 6, 1, 19, 0, tzinfo=timezone.utc)   # noqa: E731
    client = logged_in(owner_db=owner, now=early, predictor=FakePredictor(verdict=BEATS))
    add(client)
    slip_id = item_id(client.get("/slip").text, "home label")
    client.post("/slip/odds", data={"id": slip_id, "odds": "2.40"})
    after = logged_in(owner_db=owner, now=late, predictor=FakePredictor(verdict=BEATS))
    after.post("/slip/odds", data={"id": slip_id, "odds": "9.00"})
    conn = connect_owner(owner)
    assert [r["odds"] for r in typed_odds(conn)] == [2.40]
    conn.close()


def test_opening_a_match_page_freezes_what_it_shows(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    client = logged_in(owner_db=owner)
    assert client.get(MATCH).status_code == 200
    client.get(MATCH)                                       # a second look changes nothing
    conn = connect_owner(owner)
    rows = frozen(conn)
    assert [(r["key"], r["chance"], r["issued_on"]) for r in rows] == [
        ("home", 0.5, "2026-06-01"), ("draw", 0.3, "2026-06-01"), ("away", 0.2, "2026-06-01")]
    assert rows[0]["kickoff_utc"] == "2026-06-01T19:00:00Z"
    conn.close()


def test_a_match_page_opened_after_kickoff_freezes_nothing(tmp_path) -> None:
    owner = tmp_path / "owner.db"
    late = lambda: datetime(2026, 6, 1, 19, 30, tzinfo=timezone.utc)  # noqa: E731
    assert logged_in(owner_db=owner, now=late).get(MATCH).status_code == 200
    conn = connect_owner(owner)
    assert conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0] == 0
    conn.close()
