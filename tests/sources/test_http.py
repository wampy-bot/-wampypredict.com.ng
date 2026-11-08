from http.client import IncompleteRead
from urllib.error import URLError

import pytest

from fpred.sources import http
from fpred.sources.base import SourceError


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
