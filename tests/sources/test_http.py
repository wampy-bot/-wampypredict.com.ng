from http.client import IncompleteRead, RemoteDisconnected
from urllib.error import HTTPError, URLError

import pytest

from fpred.sources import http
from fpred.sources.base import SourceError


@pytest.fixture(autouse=True)
def pauses(monkeypatch) -> list[float]:
    """Record the pauses between tries instead of sleeping."""
    seen: list[float] = []
    monkeypatch.setattr(http, "sleep", seen.append)
    return seen


class FakeResponse:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def read(self) -> bytes:
        return self.body

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def test_http_get_sends_user_agent_and_returns_body(monkeypatch) -> None:
    seen = {}

    def fake_urlopen(request, timeout):
        seen["ua"] = request.get_header("User-agent")
        seen["timeout"] = timeout
        return FakeResponse(b"Div,Date\n")

    monkeypatch.setattr(http, "urlopen", fake_urlopen)
    assert http.http_get("https://example.com/E0.csv", timeout=5.0) == b"Div,Date\n"
    assert seen == {"ua": "fpred/0.1 (personal football predictor)", "timeout": 5.0}


def test_http_get_dropped_connection_names_the_url(monkeypatch) -> None:
    class Dropped(FakeResponse):
        def read(self) -> bytes:
            raise IncompleteRead(b"Div,Da", 5000)

    monkeypatch.setattr(http, "urlopen", lambda request, timeout: Dropped(b""))
    with pytest.raises(SourceError, match="https://example.com/E0.csv"):
        http.http_get("https://example.com/E0.csv")


def test_http_get_network_error_names_the_url(monkeypatch) -> None:
    def fake_urlopen(request, timeout):
        raise URLError("no route to host")

    monkeypatch.setattr(http, "urlopen", fake_urlopen)
    with pytest.raises(SourceError, match="https://example.com/E0.csv"):
        http.http_get("https://example.com/E0.csv")


def test_http_get_tries_again_after_a_dropped_connection(monkeypatch, pauses) -> None:
    # Mornings of 2026-11-21 and 22: the site answered, then dropped most downloads.
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        if len(calls) < 3:
            raise RemoteDisconnected("Remote end closed connection without response")
        return FakeResponse(b"Div,Date\n")

    monkeypatch.setattr(http, "urlopen", fake_urlopen)
    assert http.http_get("https://example.com/E0.csv") == b"Div,Date\n"
    assert len(calls) == 3
    assert pauses == [10.0, 10.0]


def test_http_get_gives_up_after_three_tries(monkeypatch, pauses) -> None:
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        raise URLError("EOF occurred in violation of protocol")

    monkeypatch.setattr(http, "urlopen", fake_urlopen)
    with pytest.raises(SourceError, match="https://example.com/E0.csv"):
        http.http_get("https://example.com/E0.csv")
    assert len(calls) == 3
    assert pauses == [10.0, 10.0]                       # no pause after the last try


def test_http_get_does_not_try_again_after_an_http_error(monkeypatch, pauses) -> None:
    # A 404 (an old season that does not exist) will not change by asking again.
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        raise HTTPError(request.full_url, 404, "Not Found", None, None)

    monkeypatch.setattr(http, "urlopen", fake_urlopen)
    with pytest.raises(SourceError, match="HTTP 404"):
        http.http_get("https://example.com/E0.csv")
    assert len(calls) == 1
    assert pauses == []
