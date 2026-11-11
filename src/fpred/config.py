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
    def owner_db(self) -> Path:
        """Favourite teams and the slip: the owner's choices, not rebuildable from raw files."""
        return self.data / "owner.db"

    def goals_settings(self, competition: str) -> Path:
        """Tuned goals-model settings for one competition (written by `fpred tune`)."""
        return self.data / f"goals_settings_{competition}.json"

    def count_settings(self, competition: str) -> Path:
        """Tested labels for the count markets (written by `fpred tune-counts`)."""
        return self.data / f"count_settings_{competition}.json"

    @property
    def reports(self) -> Path:
        return self.root / "reports"

    @property
    def env_file(self) -> Path:
        """Keys and the page PIN (gitignored)."""
        return self.root / ".env"

    def ensure(self) -> None:
        """Create the data and report folders if they are missing."""
        self.raw.mkdir(parents=True, exist_ok=True)
        self.reports.mkdir(parents=True, exist_ok=True)


def load_env(path: Path) -> dict[str, str]:
    """``NAME=value`` lines from an env file; comments and other lines are skipped."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    values = {}
    for line in text.splitlines():
        name, equals, value = line.partition("=")
        name = name.strip()
        if not equals or not name or name.startswith("#") or " " in name:
            continue
        values[name] = value.strip().strip("\"'")
    return values


def get_paths(root: Path | None = None) -> Paths:
    """Return the project's paths; pass ``root`` to use another folder (tests do)."""
    return Paths(root if root is not None else PROJECT_ROOT)
