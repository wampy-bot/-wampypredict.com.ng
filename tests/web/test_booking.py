"""Each visitor's own slip, and the button that turns a slip into a booking code."""

import re
from io import BytesIO
from urllib.error import HTTPError

import pytest

from fpred.booking import (CODES_A_DAY, CODES_EACH, LOOKUPS_EACH, _is_what_we_asked, market_of,
                           same_team)
from fpred.db.owner import connect_owner, load_filters, picks, typed_odds
from fpred.slip import Filters
from tests.web.test_app import logged_in
from tests.web.test_guests import as_tester, make_pass
from tests.web.test_slip_pages import T05, T19, add

KICKOFFS = {"T19": "2026-06-01T19:00:00+00:00", "T05": "2026-06-06T11:30:00+00:00"}


class Service:
    """Stands in for the code service; ``change`` edits its answer for one selection."""

    def __init__(self, change=None, error=None) -> None:
        self.calls, self.change, self.error = [], change or (lambda want, answer: answer), error

    def booked(self) -> int:
        return sum(path == "book" for path, _ in self.calls)

    def __call__(self, path, body, once):
        self.calls.append((path, body))
        if self.error:
            raise self.error
        if path == "book":
            return {"code": f"ABC{self.booked():03d}", "total_odds": "3.70", "verified": True,
                    "failures": []}
        return {"plan_id": f"plan{len(self.calls)}", "picks": [self.change(want, {
            "status": "resolved", "bookable": True, "event": {"kickoff": want["kickoff"]},
            "market": {"key": want["key"], "line": want.get("line", "")},
            "outcome": {"canonical": want["outcome"]}}) for want in body["picks"]]}


def app_with(tmp_path, service):
    return logged_in(owner_db=tmp_path / "owner.db", booking=service)


def code_on(html: str) -> str | None:
    found = re.search(r'id="bookcode">(\w+)<', html)
    return found and found.group(1)


def test_two_people_on_one_pass_have_their_own_slips_and_the_owner_has_theirs(tmp_path) -> None:
    owner = app_with(tmp_path, Service())
    code = make_pass(owner)
    one, two = as_tester(owner, code), as_tester(owner, code)
    add(owner, T19, "draw")
    assert add(one, T19).status_code == 303
    add(two, T05)
    add(two, T05, "away")
    assert "Slip (1)" in one.get("/").text and "Slip (2)" in two.get("/").text
    assert "T05 v T06" not in one.get("/slip").text
    two.post("/slip/remove", data={"id": "1"})
    two.post("/slip/clear")
    assert "Slip (1)" in one.get("/").text and "Slip (0)" in two.get("/").text
    one.post("/slip/odds", data={"id": "1", "odds": "2.5"})
    one.post("/slip/filters", data={"level": "80"})
    conn = connect_owner(tmp_path / "owner.db")
    assert [(r["key"], r["book_odds"]) for r in picks(conn)] == [("draw", None)]
    assert load_filters(conn) == Filters() and list(typed_odds(conn)) == []


def test_looking_around_makes_no_file_and_a_made_up_cookie_is_replaced(tmp_path) -> None:
    owner = app_with(tmp_path, Service())
    guest = as_tester(owner, make_pass(owner))
    guest.cookies.set("fpred_visitor", "../owner")
    add(guest)
    assert all(re.fullmatch(r"[0-9a-f]{32}\.db", f.name)
               for f in (tmp_path / "visitors").iterdir())
    other = as_tester(owner, make_pass(owner))
    before = len(list((tmp_path / "visitors").iterdir()))
    for path in ("/", "/slip", "/quick"):
        other.get(path)
    assert len(list((tmp_path / "visitors").iterdir())) == before


def test_a_visitor_gets_a_code_and_the_same_slip_never_pays_twice(tmp_path) -> None:
    service = Service()
    owner = app_with(tmp_path, service)
    guest = as_tester(owner, make_pass(owner))
    add(guest)
    assert "Get booking code" in guest.get("/slip").text
    assert guest.post("/slip/code").headers["location"] == "/slip#code"
    html = guest.get("/slip").text
    assert code_on(html) == "ABC001" and "odds 3.70" in html and "wa.me" in html
    guest.post("/slip/code")
    add(owner)
    owner.post("/slip/code")                                # the same slip, made by someone else
    assert code_on(owner.get("/slip").text) == "ABC001" and service.booked() == 1
    add(guest, T05)                                         # a changed slip needs a new code
    assert code_on(guest.get("/slip").text) is None


@pytest.mark.parametrize("candidates, works", [
    ([("FC T19 Town", "T00 City", KICKOFFS["T19"])], True),
    ([("FC T19 Town", "T00 City", "2026-06-01T17:00:00+00:00")], False),        # another time
    ([("Other Town", "T00 City", KICKOFFS["T19"])], False),                     # another team
    ([("T19 Town U21", "T00 City U21", KICKOFFS["T19"])], False),               # a youth game
    ([("T19 Town", "T00 City", KICKOFFS["T19"])] * 2, False),                   # two to choose from
])
def test_a_game_spelled_differently_is_used_only_when_it_is_certain(tmp_path, candidates, works,
                                                                    monkeypatch) -> None:
    monkeypatch.setattr("fpred.booking._words", lambda name: name.lower().split())
    found = [{"event_id": f"e{n}", "home": h, "away": a, "kickoff": k}
             for n, (h, a, k) in enumerate(candidates)]
    service = Service(lambda want, answer: answer if "event_id" in want
                      else {"status": "ambiguous", "candidates": found})
    client = app_with(tmp_path, service)
    add(client)
    client.post("/slip/code")
    assert service.booked() == int(works)


@pytest.mark.parametrize("wrong", [
    {"status": "market_missing"}, {"bookable": False},
    {"market": {"key": "football:full:goals:double_chance:any", "line": ""}},
    {"outcome": {"canonical": "away"}}, {"event": {"kickoff": "2026-06-03T19:00:00Z"}},
    {"event": {}}])
def test_a_selection_that_is_not_found_exactly_is_named_and_costs_nothing(tmp_path, wrong) -> None:
    service = Service(lambda want, answer: {**answer, **wrong} if want["home_team"] == "T19"
                      else answer)
    client = app_with(tmp_path, service)
    add(client)
    add(client, T05)
    html = client.post("/slip/code").text
    alert = html[html.index('role="alert">Not found on SportyBet'):]
    alert = alert[:alert.index("</p>")]
    assert "T19 v T00, home label" in alert and "T05" not in alert and service.booked() == 0


def test_two_selections_from_one_match_are_refused_before_asking(tmp_path) -> None:
    service = Service()
    client = app_with(tmp_path, service)
    add(client)
    add(client, T19, "draw")
    assert "one selection from each match" in client.post("/slip/code").text
    assert service.calls == []


def test_a_service_that_is_down_gives_a_plain_message(tmp_path) -> None:
    client = app_with(tmp_path, Service(error=TimeoutError("slow")))
    add(client)
    response = client.post("/slip/code")
    assert response.status_code == 200 and "didn't answer" in response.text.replace("&#39;", "'")


@pytest.mark.parametrize("status, words", [(403, "finished for now"), (429, "finished for now"),
                                           (500, "answer. Try again in a few minutes")])
def test_a_plan_that_is_used_up_is_said_plainly(tmp_path, status, words) -> None:
    client = app_with(tmp_path, Service(error=HTTPError("", status, "", None, BytesIO(b"{}"))))
    add(client)
    assert words in client.post("/slip/code").text


def test_the_daily_limits(tmp_path) -> None:
    service = Service()
    owner = app_with(tmp_path, service)
    guest = as_tester(owner, make_pass(owner))
    keys = [(m, k) for m in (T19, T05) for k in ("home", "draw", "away")]
    for match, key in keys[:CODES_EACH + 1]:
        guest.post("/slip/clear")
        add(guest, match, key)
        html = guest.post("/slip/code").text
    assert service.booked() == CODES_EACH and "Come back tomorrow" in html
    conn = connect_owner(tmp_path / "owner.db")
    for n in range(CODES_A_DAY - CODES_EACH):
        conn.execute("INSERT INTO booking_codes VALUES (?, 'X', '', 'someone', '2026-06-01')", (n,))
    conn.commit()
    add(owner, *keys[5])
    assert "codes are finished" in owner.post("/slip/code").text
    assert service.booked() == CODES_EACH


def test_tapping_again_and_again_on_a_slip_that_is_not_found_stops_asking(tmp_path) -> None:
    service = Service(lambda want, answer: {"status": "not_found"})
    owner = app_with(tmp_path, service)
    code = make_pass(owner)
    guest = as_tester(owner, code)
    add(guest)
    conn = connect_owner(tmp_path / "owner.db")
    conn.execute("INSERT INTO booking_lookups VALUES (?, '2026-06-01', ?)",
                 (guest.cookies["fpred_visitor"], LOOKUPS_EACH - 1))
    conn.commit()
    assert "Not found on SportyBet" in guest.post("/slip/code").text
    assert "tried many times" in guest.post("/slip/code").text and len(service.calls) == 1
    other = as_tester(owner, code)
    add(other)
    assert "Not found on SportyBet" in other.post("/slip/code").text


def test_a_real_answer_from_the_service_is_understood() -> None:
    answer = {"index": 0, "requested": "Man City vs Tottenham", "status": "resolved", "event": {
        "id": "sr:match:72221570", "home": "Man City", "away": "Tottenham",
        "league": "Premier League", "kickoff": "2027-01-03T16:30:00+00:00"}, "market": {
        "key": "football:full:goals:total:any", "display": "Over/Under", "line": "2.5"},
        "outcome": {"canonical": "over", "odds": "1.59"}, "confidence": "exact", "bookable": True}
    want = {"kickoff": "2027-01-03T16:30:00Z", "key": "football:full:goals:total:any",
            "outcome": "over", "line": "2.5"}
    assert _is_what_we_asked(want, answer)
    assert not _is_what_we_asked({**want, "line": "3.5"}, answer)


def test_no_button_without_the_service(tmp_path) -> None:
    client = logged_in(owner_db=tmp_path / "owner.db")
    add(client)
    assert "booking code" not in client.get("/slip").text.lower()
    assert client.post("/slip/code").status_code == 404


def test_bets_are_named_as_the_service_names_them() -> None:
    goals = "football:full:goals:"
    assert market_of("X2") == (goals + "double_chance:any", "2X", None)
    assert market_of("under_2.5") == (goals + "total:any", "under", "2.5")
    assert market_of("away_over_0.5") == (goals + "team_total:away", "over", "0.5")
    assert market_of("corners_over_8.5") == ("football:full:corners:total:any", "over", "8.5")
    for key in ("home_ah_-1.5", "h1_over_1.5", "ht_home", "cards_over_3.5", "score_1-0"):
        assert market_of(key) is None


def test_team_names_spelled_differently() -> None:
    for ours, theirs in (("Ath Bilbao", "Athletic Bilbao"), ("La Coruna", "RC Deportivo de A Coruña"),
                         ("For Sittard", "Fortuna Sittard"), ("Inter", "Internazionale Milano"),
                         ("Man City", "Manchester City")):
        assert same_team(ours, theirs)
    for ours, theirs in (("Chelsea", "Arsenal"), ("Man City", "Manchester United"),
                         ("Real Madrid", "Real Sociedad"), ("Sheffield Weds", "Sheffield United"),
                         ("Ath Madrid", "Athletic Bilbao")):
        assert not same_team(ours, theirs)
