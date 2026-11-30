"""Notice a missed daily run.

Each good ``fpred daily`` run writes its time to a small file. The pages compare that with
the run times (08:00, 12:00 and 18:00 local) and warn the owner when the latest due run has
not finished well after its time.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone, tzinfo
from pathlib import Path

RUN_HOURS = (8, 12, 18)            # local times the daily job is scheduled for
GRACE = timedelta(minutes=75)      # time a run gets (site wait, downloads, fitting) before it counts as missed


def record_good_run(path: Path, when: datetime) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(when.astimezone(timezone.utc).isoformat(), encoding="utf-8")


def last_good_run(path: Path) -> datetime | None:
    try:
        when = datetime.fromisoformat(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return when if when.tzinfo else None


def missed_run(last: datetime | None, now: datetime, tz: tzinfo | None) -> datetime | None:
    """The due time (UTC) of the latest run that should have finished by ``now`` but has no
    good run at or after it, or None when nothing is missed."""
    local = now.astimezone(tz)
    due = None
    for back in range(3):
        day = local.date() - timedelta(days=back)
        for hour in sorted(RUN_HOURS, reverse=True):
            slot = datetime.combine(day, time(hour), tzinfo=local.tzinfo)
            if slot + GRACE <= local:
                due = slot
                break
        if due is not None:
            break
    if due is None:
        return None
    due_utc = due.astimezone(timezone.utc)
    return due_utc if last is None or last < due_utc else None
