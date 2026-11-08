from fpred.db.connection import connect, init_db
from fpred.db.teams import list_unmatched, resolve_team


def test_primary_source_creates_and_reuses(tmp_path) -> None:
    conn = connect(tmp_path / "t.db"); init_db(conn); init_db(conn)
    a = resolve_team(conn, "football_data_uk", "Man United", create=True)
    assert a == resolve_team(conn, "football_data_uk", "Man United", create=True)
    assert a != resolve_team(conn, "football_data_uk", "Man City", create=True)


def test_unknown_name_from_secondary_source_is_listed_not_guessed(tmp_path) -> None:
    conn = connect(tmp_path / "t.db"); init_db(conn)
    resolve_team(conn, "football_data_uk", "Man United", create=True)
    assert resolve_team(conn, "thesportsdb", "Manchester United", create=False) is None
    assert list_unmatched(conn) == [("thesportsdb", "Manchester United")]
