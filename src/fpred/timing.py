"""Kickoff times: stored as UTC text, compared with the clock."""

from __future__ import annotations

from datetime import date, datetime, timezone

UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def parse_utc(kickoff_utc: object) -> datetime | None:
    if not isinstance(kickoff_utc, str):
        return None
    return datetime.strptime(kickoff_utc, UTC_FORMAT).replace(tzinfo=timezone.utc)


def kicked_off(match_date: str, kickoff_utc: object, now: datetime, today: date) -> bool:
    """True once the match day has passed or its kickoff time has been reached. A match with
    no kickoff time counts as open for the whole of its match day."""
    if match_date < today.isoformat():
        return True
    kickoff = parse_utc(kickoff_utc)
    return kickoff is not None and kickoff <= now
