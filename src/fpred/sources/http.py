"""Plain HTTP downloads that identify this client politely."""

from __future__ import annotations

from collections.abc import Callable
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fpred.sources.base import SourceError

Fetcher = Callable[[str], bytes]
USER_AGENT = "fpred/0.1 (personal football predictor)"


def http_get(url: str, timeout: float = 30.0) -> bytes:
    """Download ``url``; any HTTP or network failure becomes a ``SourceError`` naming the URL."""
    request = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read()
    except HTTPError as exc:
        raise SourceError(f"HTTP {exc.code} for {url}") from exc
    except (URLError, HTTPException, OSError) as exc:  # timeouts, resets, cut-off downloads
        raise SourceError(f"could not download {url}: {exc}") from exc
