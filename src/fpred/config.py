"""Where the project keeps its files.

Everything the app downloads or builds lives under ``data/``, which git ignores:
- ``data/raw/``       untouched downloads, so the database can always be rebuilt
- ``data/football.db`` the SQLite database
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Paths:
    """File locations, all relative to one root folder."""

    root: Path

    @property
    def data(self) -> Path:
        return self.root / "data"

    @property
    def raw(self) -> Path:
        return self.data / "raw"

    @property
    def db(self) -> Path:
        return self.data / "football.db"

    @property
    def goals_settings(self) -> Path:
        return self.data / "goals_settings.json"

    @property
    def reports(self) -> Path:
        return self.root / "reports"

    def ensure(self) -> None:
        """Create the data and report folders if they are missing."""
        self.raw.mkdir(parents=True, exist_ok=True)
        self.reports.mkdir(parents=True, exist_ok=True)


def get_paths(root: Path | None = None) -> Paths:
    """Return the project's paths; pass ``root`` to use another folder (tests do)."""
    return Paths(root if root is not None else PROJECT_ROOT)
