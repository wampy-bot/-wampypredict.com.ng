from datetime import date, datetime, timezone

import pytest

from fpred.sources.base import DataSource, SourceError
from fpred.sources.football_data_uk import FootballDataUK
from fpred.sources.raw_store import RawStore
from tests.samples import NEW, OLD


class FakeFetcher:
    def __init__(self, payload: bytes) -> None:
        self.payload, self.calls = payload, []

    def __call__(self, url: str) -> bytes:
        self.calls.append(url)
        return self.payload


def make(tmp_path, payload):
    fetch = FakeFetcher(payload)
    src = FootballDataUK(RawStore(tmp_path), fetcher=fetch,
                         today=lambda: date(2026, 11, 7),
                         now=lambda: datetime(2026, 11, 7, tzinfo=timezone.utc))
    return src, fetch


def test_is_a_data_source(tmp_path) -> None:
    src, _ = make(tmp_path, OLD.encode())
    assert isinstance(src, DataSource)
    assert src.capabilities.name == "football_data_uk"


def test_past_season_downloaded_once(tmp_path) -> None:
    src, fetch = make(tmp_path, OLD.encode())
    src.fetch_matches("E0", 2017)
    df = src.fetch_matches("E0", 2017)
    assert fetch.calls == ["https://www.football-data.co.uk/mmz4281/1718/E0.csv"]
    assert len(df) == 1


def test_current_season_always_refreshed(tmp_path) -> None:
    src, fetch = make(tmp_path, NEW.encode())
    src.fetch_matches("E0", 2026)
    src.fetch_matches("E0", 2026)
    assert len(fetch.calls) == 2


def test_season_saved_mid_season_is_downloaded_again_after_it_ends(tmp_path) -> None:
    store = RawStore(tmp_path)
    store.save("football_data_uk", "E0_2526.csv", NEW.encode(), "u",
               datetime(2026, 3, 1, tzinfo=timezone.utc))  # saved while 2025-26 was still running
    fetch = FakeFetcher(NEW.encode())
    src = FootballDataUK(store, fetcher=fetch, today=lambda: date(2026, 11, 8),
                         now=lambda: datetime(2026, 11, 8, tzinfo=timezone.utc))
    src.fetch_matches("E0", 2025)
    src.fetch_matches("E0", 2025)
    assert fetch.calls == ["https://www.football-data.co.uk/mmz4281/2526/E0.csv"]


def test_edited_stored_copy_is_downloaded_again(tmp_path) -> None:
    src, fetch = make(tmp_path, OLD.encode())
    src.fetch_matches("E0", 2017)
    stored = RawStore(tmp_path).path_for("football_data_uk", "E0_1718.csv")
    stored.write_bytes(OLD.replace("Leicester,4,3", "Leicester,5,3").encode())  # hand edit
    df = src.fetch_matches("E0", 2017)
    assert len(fetch.calls) == 2
    assert df.iloc[0].home_goals == 4


def test_empty_stored_copy_is_downloaded_again(tmp_path) -> None:
    src, fetch = make(tmp_path, OLD.encode())
    src.fetch_matches("E0", 2017)
    RawStore(tmp_path).path_for("football_data_uk", "E0_1718.csv").write_bytes(b"")
    assert len(src.fetch_matches("E0", 2017)) == 1
    assert len(fetch.calls) == 2


def test_corrupt_sidecar_means_download_again(tmp_path) -> None:
    src, fetch = make(tmp_path, OLD.encode())
    src.fetch_matches("E0", 2017)
    sidecar = RawStore(tmp_path).path_for("football_data_uk", "E0_1718.csv.meta.json")
    sidecar.write_text("{")
    src.fetch_matches("E0", 2017)
    assert len(fetch.calls) == 2


def test_unreadable_download_is_not_stored(tmp_path) -> None:
    src, fetch = make(tmp_path, b"<html>error page</html>")
    with pytest.raises(SourceError):
        src.fetch_matches("E0", 2017)
    assert not RawStore(tmp_path).has("football_data_uk", "E0_1718.csv")


def test_fetch_error_propagates_as_source_error(tmp_path) -> None:
    def boom(url: str) -> bytes:
        raise SourceError(f"HTTP 429 for {url}")
    src = FootballDataUK(RawStore(tmp_path), fetcher=boom, today=lambda: date(2026, 11, 7))
    with pytest.raises(SourceError, match="1718/E0.csv"):
        src.fetch_matches("E0", 2017)
