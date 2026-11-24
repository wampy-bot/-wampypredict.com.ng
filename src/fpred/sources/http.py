"""Plain HTTP downloads that identify this client politely."""

from __future__ import annotations

import logging
from collections.abc import Callable
from http.client import HTTPException
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fpred.sources.base import SourceError

log = logging.getLogger(__name__)

Fetcher = Callable[[str], bytes]
USER_AGENT = "fpred/0.1 (personal football predictor)"


def http_get(url: str, timeout: float = 30.0, tries: int = 3, pause: float = 10.0) -> bytes:
    """Download ``url``; any HTTP or network failure becomes a ``SourceError`` naming the URL.

    A dropped connection, timeout or SSL cut-off is tried again (``tries`` in all, ``pause``
    seconds apart): football-data.co.uk sometimes answers and then drops most of a morning's
    downloads. An HTTP error such as 404 is not tried again; asking twice will not change it.
    """
    request = Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(1, tries + 1):
        try:
            with urlopen(request, timeout=timeout) as response:
                return response.read()
        except HTTPError as exc:
            raise SourceError(f"HTTP {exc.code} for {url}") from exc
        except (URLError, HTTPException, OSError) as exc:  # timeouts, resets, cut-off downloads
            if attempt == tries:
                raise SourceError(f"could not download {url}: {exc}") from exc
            log.warning("could not download %s (%s); trying again in %.0f seconds (try %d of %d)",
                        url, exc, pause, attempt + 1, tries)
            sleep(pause)
    raise AssertionError("unreachable")  # the loop always returns or raises
