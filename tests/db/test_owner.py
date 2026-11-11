from fpred.db.owner import (
    add_pick,
    clear_picks,
    connect_owner,
    favourites,
    load_filters,
    picks,
    remove_pick,
    save_filters,
    set_book_odds,
    set_favourite,
    set_pinned,
)
from fpred.slip import Filters

MATCH = ("E0", "2026-11-21", "2026-11-21T15:00:00Z", "Arsenal", "Chelsea")


def test_favourites_are_remembered_between_openings(tmp_path) -> None:
    conn = connect_owner(tmp_path / "owner.db")
    set_favourite(conn, "Arsenal", True)
    set_favourite(conn, "Porto", True)
    set_favourite(conn, "Arsenal", True)   # twice is fine
    set_favourite(conn, "Porto", False)
    conn.close()
    assert favourites(connect_owner(tmp_path / "owner.db")) == {"Arsenal"}


def test_a_pick_is_stored_once(tmp_path) -> None:
    conn = connect_owner(tmp_path / "owner.db")
    add_pick(conn, *MATCH, "over_2.5", "Over 2.5 goals")
    add_pick(conn, *MATCH, "over_2.5", "Over 2.5 goals")
    add_pick(conn, *MATCH, "home", "Arsenal win")
    rows = picks(conn)
    assert [(r["key"], r["label"], r["pinned"], r["book_odds"]) for r in rows] == [
        ("over_2.5", "Over 2.5 goals", 0, None), ("home", "Arsenal win", 0, None)]
    assert rows[0]["home"] == "Arsenal" and rows[0]["kickoff_utc"] == "2026-11-21T15:00:00Z"


def test_pin_odds_remove_and_clear(tmp_path) -> None:
    conn = connect_owner(tmp_path / "owner.db")
    add_pick(conn, *MATCH, "over_2.5", "Over 2.5 goals")
    add_pick(conn, *MATCH, "home", "Arsenal win")
    first, second = (r["item_id"] for r in picks(conn))
    set_pinned(conn, first, True)
    set_book_odds(conn, first, 1.85)
    set_book_odds(conn, second, 2.1)
    set_book_odds(conn, second, None)
    assert [(r["pinned"], r["book_odds"]) for r in picks(conn)] == [(1, 1.85), (0, None)]
    remove_pick(conn, first)
    assert [r["key"] for r in picks(conn)] == ["home"]
    clear_picks(conn)
    assert picks(conn) == []


def test_filters_are_remembered(tmp_path) -> None:
    conn = connect_owner(tmp_path / "owner.db")
    assert load_filters(conn) == Filters()
    save_filters(conn, Filters(75, 1.4, None, "home"))
    conn.close()
    assert load_filters(connect_owner(tmp_path / "owner.db")) == Filters(75, 1.4, None, "home")
