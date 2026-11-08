from datetime import date

from fpred.cli import main
from fpred.config import get_paths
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


def test_a_failed_season_gives_exit_code_1(tmp_path, capsys) -> None:
    def flaky(url: str) -> bytes:
        if "/2526/" in url:
            raise SourceError(f"HTTP 503 for {url}")
        return fake_fetch(url)
    code = main(["load-history", "--competition", "E0", "--seasons", "2"],
                paths=get_paths(tmp_path), fetcher=flaky, today=date(2026, 11, 7))
    assert code == 1
    assert "2025-26" in capsys.readouterr().out
