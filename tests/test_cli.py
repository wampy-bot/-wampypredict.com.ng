import socket
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from fpred.cli import competitions_for, main
from fpred.config import get_paths
from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from tests.synthetic import simulate_league
from fpred.sources.base import SourceError
from tests.samples import NEW, OLD


def fake_fetch(url: str) -> bytes:
    return (OLD if "/1718/" in url else NEW).encode()


def test_load_history_then_status(tmp_path, capsys) -> None:
    paths = get_paths(tmp_path)
    code = main(["load-history", "--competition", "E0", "--seasons", "10"],
                paths=paths, fetcher=fake_fetch, today=date(2026, 11, 7))
    assert code == 0
    assert (paths.raw / "football_data_uk" / "E0_2627.csv").is_file()
    assert main(["status"], paths=paths) == 0
    out = capsys.readouterr().out
    assert "E0  2026-27  2 matches  2026-08-16 to 2026-11-01" in out
    assert "E0  2017-18  1 matches" in out


def test_competition_code_is_case_insensitive_and_checked(tmp_path, capsys) -> None:
    paths = get_paths(tmp_path)
    assert main(["load-history", "--competition", "e0", "--seasons", "1"],
                paths=paths, fetcher=fake_fetch, today=date(2026, 11, 7)) == 0
    assert "New teams: Arsenal, Chelsea, Everton, Fulham" in capsys.readouterr().out
    main(["status"], paths=paths)
    out = capsys.readouterr().out
    assert "E0  2026-27" in out and "e0" not in out
    with pytest.raises(SystemExit):
        main(["load-history", "--competition", "XX"], paths=paths, fetcher=fake_fetch)


def test_load_history_loads_every_league_by_default(tmp_path, capsys) -> None:
    paths = get_paths(tmp_path)
    assert main(["load-history", "--seasons", "1"], paths=paths, fetcher=fake_fetch,
                today=date(2026, 11, 7)) == 0
    out = capsys.readouterr().out
    for code in ("E0", "SP1", "I1", "D1", "F1", "N1", "P1", "E1"):
        assert f"{code}  2026-27  2 rows" in out
        assert (paths.raw / "football_data_uk" / f"{code}_2627.csv").is_file()


def test_all_means_every_league_and_a_code_means_one() -> None:
    assert competitions_for("ALL") == ["E0", "SP1", "I1", "D1", "F1", "N1", "P1", "E1",
                                       "B1", "T1", "G1", "SC0", "E2", "E3", "EC", "D2",
                                       "I2", "SP2", "F2", "SC1", "SC2", "SC3"]
    assert competitions_for("SP1") == ["SP1"]


def test_replay_writes_the_report(tmp_path, capsys) -> None:
    paths = get_paths(tmp_path)
    paths.ensure()
    conn = connect(paths.db); init_db(conn)
    upsert_matches(conn, simulate_league(seasons=4, start_year=2023)[0], "football_data_uk",
                   datetime(2026, 11, 8, tzinfo=timezone.utc))
    conn.close()
    assert main(["replay", "--competition", "E0", "--seasons", "1"],
                paths=paths, today=date(2026, 11, 8)) == 0
    assert (tmp_path / "reports" / "replay_E0.md").is_file()
    assert "1X2" in capsys.readouterr().out


def test_a_failed_season_gives_exit_code_1(tmp_path, capsys) -> None:
    def flaky(url: str) -> bytes:
        if "/2526/" in url:
            raise SourceError(f"HTTP 503 for {url}")
        return fake_fetch(url)
    code = main(["load-history", "--competition", "E0", "--seasons", "2"],
                paths=get_paths(tmp_path), fetcher=flaky, today=date(2026, 11, 7))
    assert code == 1
    assert "2025-26" in capsys.readouterr().out


def test_tune_writes_settings_and_report(tmp_path, capsys) -> None:
    paths = get_paths(tmp_path)
    paths.ensure()
    conn = connect(paths.db); init_db(conn)
    upsert_matches(conn, simulate_league(seasons=6, start_year=2021)[0], "football_data_uk",
                   datetime(2026, 11, 9, tzinfo=timezone.utc))
    conn.close()
    assert main(["tune", "--test-seasons", "1", "--tuning-seasons", "2"],
                paths=paths, today=date(2026, 11, 9)) == 0
    assert paths.goals_settings("E0").is_file()
    assert (tmp_path / "reports" / "tuning_E0.md").is_file()
    assert "prior strength" in capsys.readouterr().out


def test_tune_counts_writes_labels_and_report(tmp_path, capsys) -> None:
    from tests.synthetic import add_stats
    paths = get_paths(tmp_path)
    paths.ensure()
    conn = connect(paths.db); init_db(conn)
    upsert_matches(conn, add_stats(simulate_league(seasons=5, start_year=2022)[0]),
                   "football_data_uk", datetime(2026, 11, 9, tzinfo=timezone.utc))
    conn.close()
    assert main(["tune-counts", "--competition", "E0", "--test-seasons", "1", "--tuning-seasons", "2"],
                paths=paths, today=date(2026, 11, 9)) == 0
    assert paths.count_settings("E0").is_file()
    assert (tmp_path / "reports" / "counts_E0.md").is_file()
    out = capsys.readouterr().out
    assert "corners" in out and "shots: tested: beats guessing" in out


def test_tune_counts_without_data_says_what_to_run(tmp_path, capsys) -> None:
    assert main(["tune-counts"], paths=get_paths(tmp_path), today=date(2026, 11, 9)) == 1
    assert "load-history" in capsys.readouterr().out


FIXTURES_CSV = ("Div,Date,Time,HomeTeam,AwayTeam\n"
                "E0,10/11/2026,20:00,Arsenal,Chelsea\n"
                "P1,11/11/2026,20:15,Porto,Benfica\n")


class FakeServer:
    def __call__(self, app, host: str, port: int) -> None:
        self.app, self.host, self.port = app, host, port


def serve(tmp_path, monkeypatch, env_text: str | None):
    monkeypatch.delenv("FPRED_PIN", raising=False)
    monkeypatch.delenv("FPRED_SECRET", raising=False)
    paths = get_paths(tmp_path)
    if env_text is not None:
        paths.env_file.write_text(env_text, encoding="utf-8")
    server = FakeServer()
    code = main(["serve", "--port", str(FREE_PORT)], paths=paths,
                fetcher=lambda url: FIXTURES_CSV.encode(), today=date(2026, 11, 10), server=server)
    assert code == 0
    return server, TestClient(server.app, follow_redirects=False)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


FREE_PORT = _free_port()


def test_serve_refuses_a_port_another_program_is_using(tmp_path, capsys) -> None:
    server = FakeServer()
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        code = main(["serve", "--port", str(port)], paths=get_paths(tmp_path),
                    fetcher=lambda url: FIXTURES_CSV.encode(), server=server)
    assert code == 1 and not hasattr(server, "app")
    out = capsys.readouterr().out
    assert f"Port {port} is already used" in out and f"--port {port + 1}" in out


def test_serve_listens_on_the_home_network_and_prints_the_phone_address(tmp_path, capsys,
                                                                        monkeypatch) -> None:
    server, client = serve(tmp_path, monkeypatch, "FPRED_PIN=4821\nFPRED_SECRET=s3cret\n")
    assert (server.host, server.port) == ("0.0.0.0", FREE_PORT)
    out = capsys.readouterr().out
    assert "On your phone" in out and f":{FREE_PORT}" in out
    assert "4821" not in out and "s3cret" not in out  # what is in the env file is never printed
    assert client.post("/login", data={"pin": "0000"}).status_code == 401
    assert client.post("/login", data={"pin": "4821"}).status_code == 303
    page = client.get("/?day=week").text
    assert "Arsenal v Chelsea" in page and "Portugal: Primeira Liga" in page
    assert "Porto v Benfica" in page


def test_serve_without_a_fixed_pin_does_not_start(tmp_path, capsys, monkeypatch) -> None:
    """One standard PIN: the app never makes up a new one for a run."""
    monkeypatch.delenv("FPRED_PIN", raising=False)
    paths = get_paths(tmp_path)
    paths.env_file.write_text("FPRED_SECRET=s3cret\n", encoding="utf-8")
    server = FakeServer()
    code = main(["serve", "--port", str(FREE_PORT)], paths=paths,
                fetcher=lambda url: FIXTURES_CSV.encode(), server=server)
    assert code == 1 and not hasattr(server, "app")
    out = capsys.readouterr().out
    assert "FPRED_PIN" in out and ".env" in out


def test_daily_loads_results_freezes_the_week_and_says_so(tmp_path, capsys) -> None:
    from fpred.db.owner import connect_owner, frozen
    paths = get_paths(tmp_path)
    paths.ensure()
    conn = connect(paths.db); init_db(conn)
    upsert_matches(conn, simulate_league(seasons=2, start_year=2025)[0], "football_data_uk",
                   datetime(2026, 11, 9, tzinfo=timezone.utc))
    conn.close()

    def fetch(url: str) -> bytes:
        if url.endswith("fixtures.csv"):
            return ("Div,Date,Time,HomeTeam,AwayTeam\n"
                    "E0,12/11/2026,20:00,T01,T02\n").encode()
        raise SourceError("no such file")           # every season file fails to download

    code = main(["daily"], paths=paths, fetcher=fetch, today=date(2026, 11, 10),
                now=datetime(2026, 11, 10, 8, 0, tzinfo=timezone.utc))  # not the real clock
    out = capsys.readouterr().out
    assert code == 1                                # results did not refresh: say so, loudly
    assert "Results: 0 new" in out and "did not load" in out
    assert "Frozen: 1 of 1 open matches" in out
    conn = connect_owner(paths.owner_db)
    assert {(r["home"], r["away"]) for r in frozen(conn)} == {("T01", "T02")}
    conn.close()
