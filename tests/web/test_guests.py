"""Tester passes and the Ideas box: the owner makes a one-day pass for someone from the football
community, they look around (saving is off) and send ideas for improving the app."""

import re
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from fpred.db.owner import connect_owner, set_setting
from tests.web.test_app import EVIL, logged_in

MADE = datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)      # 11:00 in Lagos
MATCH = "/match/E0/T19/T00/2026-06-01"


class Now:
    """A clock the test can move forward."""

    def __init__(self) -> None:
        self.moment = MADE

    def __call__(self) -> datetime:
        return self.moment


def owner_and_clock(tmp_path):
    now = Now()
    return logged_in(owner_db=tmp_path / "owner.db", now=now), now


def make_pass(owner: TestClient, name: str = "Tunde") -> str:
    response = owner.post("/guests/make", data={"name": name})
    assert response.status_code == 303 and response.headers["location"].startswith("/guests?new=")
    html = owner.get(response.headers["location"]).text
    return re.findall(r'<code class="pass">(\d{4} \d{4})</code>', html)[0]


def as_tester(owner: TestClient, code: str) -> TestClient:
    client = TestClient(owner.app, follow_redirects=False)
    assert client.post("/login", data={"pin": code}).status_code == 303
    return client


def test_the_owner_makes_a_one_day_pass_and_a_tester_signs_in_with_it(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    code = make_pass(owner, "Tunde")
    listing = owner.get("/guests").text
    assert "Tunde" in listing and code in listing
    assert "Tue 2 Jun, 11:00" in listing                         # 24 hours on, in local time
    guest = as_tester(owner, code)
    html = guest.get("/").text
    assert "T19 v T00" in html                                   # sees the games like the owner
    banner = html[html.index('<p class="tester">'):]
    banner = banner[:banner.index("</p>")]
    assert "Tunde" in banner and "Tue 2 Jun, 11:00" in banner


def test_the_code_works_without_its_space_and_with_a_dash(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    code = make_pass(owner)
    as_tester(owner, code.replace(" ", ""))
    as_tester(owner, code.replace(" ", "-"))


def test_a_pass_stops_working_a_day_after_it_was_made(tmp_path) -> None:
    owner, now = owner_and_clock(tmp_path)
    code = make_pass(owner)
    guest = as_tester(owner, code)
    now.moment = MADE + timedelta(hours=23, minutes=59)
    assert guest.get("/").status_code == 200
    now.moment = MADE + timedelta(hours=24, seconds=1)
    assert guest.get("/").headers["location"] == "/login"        # signed out with the pass
    fresh = TestClient(owner.app, follow_redirects=False)
    assert fresh.post("/login", data={"pin": code}).status_code == 401
    assert owner.get("/").status_code == 200                     # the owner's PIN is not affected


def test_the_owner_can_stop_a_pass_early(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    code = make_pass(owner)
    guest = as_tester(owner, code)
    pass_id = re.search(r'name="pass_id" value="(\d+)"', owner.get("/guests").text).group(1)
    assert owner.post("/guests/stop", data={"pass_id": pass_id}).status_code == 303
    assert guest.get("/").headers["location"] == "/login"
    assert "stopped" in owner.get("/guests").text


def test_testers_can_look_at_every_page_but_not_touch_the_owners_records(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    guest = as_tester(owner, make_pass(owner))
    for path in ("/", "/slip", "/quick", "/tools", "/report", MATCH, "/tools/stake", "/leagues",
                 "/league/E0", "/top"):
        assert guest.get(path).status_code == 200, path
    for path, form in (("/favourite", {"team": "T19", "on": "1"}), ("/forebet", {}),
                       ("/disagree", {}), ("/ideas/done", {}), ("/guests/make", {}),
                       ("/guests/stop", {})):
        response = guest.post(path, data=form)
        assert response.status_code == 403, path
        assert "saving is off" in " ".join(response.text.split()), path
    guest.post("/tools/stake", data={"bank": "500"})             # their own bank, not the owner's
    assert 'value="500' in guest.get("/tools/stake").text
    with sqlite3.connect(tmp_path / "owner.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM favourites").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM settings WHERE name = 'bank'").fetchone()[0] == 0


def test_testers_cannot_open_the_passes_page_or_make_passes(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    guest = as_tester(owner, make_pass(owner))
    assert guest.get("/guests").status_code == 403
    assert guest.post("/guests/make", data={"name": "Me"}).status_code == 403
    assert guest.post("/guests/stop", data={"pass_id": "1"}).status_code == 403


def test_a_made_up_pass_cookie_is_refused(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    make_pass(owner)
    stranger = TestClient(owner.app, follow_redirects=False, cookies={"fpred_session": "g1.abc"})
    assert stranger.get("/").headers["location"] == "/login"


def test_wrong_pass_codes_count_towards_the_lock(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    make_pass(owner)
    stranger = TestClient(owner.app, follow_redirects=False)
    for _ in range(5):
        assert stranger.post("/login", data={"pin": "1111 1111"}).status_code == 401
    assert stranger.post("/login", data={"pin": "1111 1111"}).status_code == 429


def test_every_page_has_an_ideas_link_that_remembers_the_page(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    assert 'href="/ideas?from=/tools"' in owner.get("/tools").text
    guest = as_tester(owner, make_pass(owner))
    assert 'href="/ideas?from=/match/E0/T19/T00/2026-06-01"' in guest.get(MATCH).text


def test_a_tester_sends_an_idea_and_the_owner_reads_it(tmp_path) -> None:
    owner, now = owner_and_clock(tmp_path)
    guest = as_tester(owner, make_pass(owner, "Tunde"))
    form = guest.get(f"/ideas?from={MATCH}").text
    assert f'name="from" value="{MATCH}"' in form
    now.moment = MADE + timedelta(hours=3, minutes=20)
    response = guest.post("/ideas", data={"text": "Show the referee on the match card",
                                          "from": MATCH})
    assert response.status_code == 303
    thanks = guest.get(response.headers["location"]).text
    assert "Thanks" in thanks and "Show the referee on the match card" in thanks
    inbox = owner.get("/ideas").text
    assert "Show the referee on the match card" in inbox and "Tunde" in inbox
    assert MATCH in inbox and "14:20" in inbox                   # 13:20 UTC is 14:20 in Lagos
    idea_id = re.search(r'name="idea_id" value="(\d+)"', inbox).group(1)
    assert owner.post("/ideas/done", data={"idea_id": idea_id, "on": "1"}).status_code == 303
    inbox = owner.get("/ideas").text
    assert inbox.index("Show the referee") > inbox.index("Done (1)")


def test_a_tester_sees_only_their_own_ideas(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    ada, ben = as_tester(owner, make_pass(owner, "Ada")), as_tester(owner, make_pass(owner, "Ben"))
    ada.post("/ideas", data={"text": "Bigger team names", "from": "/"})
    ben.post("/ideas", data={"text": "A dark blue theme", "from": "/"})
    assert "Bigger team names" in ada.get("/ideas").text
    assert "A dark blue theme" not in ada.get("/ideas").text
    assert ben.post("/ideas/done", data={"idea_id": "1", "on": "1"}).status_code == 403


def test_the_owner_can_write_ideas_too(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    owner.post("/ideas", data={"text": "Add the Irish league", "from": "/leagues"})
    inbox = owner.get("/ideas").text
    assert "Add the Irish league" in inbox and "You" in inbox


def test_ideas_and_names_are_shown_as_text(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    guest = as_tester(owner, make_pass(owner, EVIL))
    guest.post("/ideas", data={"text": "<script>alert(1)</script>", "from": "/"})
    inbox = owner.get("/ideas").text
    assert "<script>alert" not in inbox and "&lt;script&gt;alert(1)&lt;/script&gt;" in inbox
    assert "<i>Evil" not in inbox and "&lt;i&gt;Evil" in inbox
    assert "<i>Evil" not in owner.get("/guests").text


def test_an_ideas_page_link_only_points_inside_the_app(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    for bad in ("https://evil.example", "//evil.example", "/\\evil.example", "javascript:x"):
        owner.post("/ideas", data={"text": f"from {bad}", "from": bad})
    inbox = owner.get("/ideas").text
    assert "evil.example\"" not in inbox and 'href="//' not in inbox
    assert 'href="javascript' not in inbox and 'href="https' not in inbox


def test_an_empty_idea_is_not_saved(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    response = owner.post("/ideas", data={"text": "   ", "from": "/"})
    assert response.status_code == 400 and "Write your idea" in response.text


def test_one_pass_can_send_at_most_thirty_ideas(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    guest = as_tester(owner, make_pass(owner))
    for n in range(30):
        assert guest.post("/ideas", data={"text": f"idea {n}", "from": "/"}).status_code == 303
    response = guest.post("/ideas", data={"text": "one more", "from": "/"})
    assert response.status_code == 429 and "one more" not in owner.get("/ideas").text


def test_a_long_idea_is_cut_to_two_thousand_characters(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    owner.post("/ideas", data={"text": "x" * 5000, "from": "/"})
    with sqlite3.connect(tmp_path / "owner.db") as conn:
        assert len(conn.execute("SELECT text FROM ideas").fetchone()[0]) == 2000


def test_the_new_pages_follow_the_page_rules(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    guest = as_tester(owner, make_pass(owner))
    guest.post("/ideas", data={"text": "Nice", "from": "/"})
    for client, path in ((owner, "/ideas"), (owner, "/guests"), (guest, "/ideas"),
                         (guest, "/ideas?sent=1")):
        response = client.get(path)
        assert response.status_code == 200, path
        html = response.text
        assert "http://" not in html and "https://" not in html, path
        assert "100%" not in html and "sure" not in html.lower(), path


# --- passes of any length -----------------------------------------------------------------

def _make_for(owner: TestClient, amount: str, unit: str, name: str = "Ada"):
    return owner.post("/guests/make", data={"name": name, "amount": amount, "unit": unit})


def test_the_owner_chooses_hours_days_or_weeks(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    for amount, unit, ends in (("3", "hours", "Mon 1 Jun, 14:00"),
                               ("2", "days", "Wed 3 Jun, 11:00"),
                               ("2", "weeks", "Mon 15 Jun, 11:00")):
        response = _make_for(owner, amount, unit)
        assert response.status_code == 303
        html = owner.get(response.headers["location"]).text
        new = html[html.index("pass new"):]
        assert f"Works until {ends}" in new


def test_a_short_pass_stops_working_when_its_hours_are_up(tmp_path) -> None:
    owner, now = owner_and_clock(tmp_path)
    html = owner.get(_make_for(owner, "3", "hours").headers["location"]).text
    code = re.findall(r'<code class="pass">(\d{4} \d{4})</code>', html)[0]
    now.moment = MADE + timedelta(hours=2, minutes=59)
    as_tester(owner, code)
    now.moment = MADE + timedelta(hours=3, minutes=1)
    late = TestClient(owner.app, follow_redirects=False)
    assert late.post("/login", data={"pin": code}).status_code == 401


def test_a_pass_without_a_length_still_lasts_one_day(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    make_pass(owner)
    assert "Tue 2 Jun, 11:00" in owner.get("/guests").text


def test_a_length_that_is_not_allowed_makes_no_pass(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    for amount, unit in (("0", "days"), ("-1", "hours"), ("abc", "days"), ("13", "weeks"),
                         ("2", "years"), ("1.5", "days")):
        response = _make_for(owner, amount, unit)
        assert response.status_code == 400, (amount, unit)
        assert "longest pass is 12 weeks" in response.text
    assert '<code class="pass">' not in owner.get("/guests").text


def test_the_owner_has_a_passes_shortcut_and_testers_do_not(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    assert 'class="passes" href="/guests"' in owner.get("/").text
    guest = as_tester(owner, make_pass(owner))
    assert 'href="/guests"' not in guest.get("/").text


def test_only_the_owner_sees_that_a_data_source_failed(tmp_path) -> None:
    owner, _ = owner_and_clock(tmp_path)
    guest = as_tester(owner, make_pass(owner))
    conn = connect_owner(tmp_path / "owner.db")
    set_setting(conn, "source_warnings", "apifootball.com: Please <pay>")
    assert "apifootball.com: Please &lt;pay&gt;" in owner.get("/").text
    assert "apifootball.com" not in guest.get("/").text
    set_setting(conn, "source_warnings", "")
    assert "data source did not answer" not in owner.get("/").text
