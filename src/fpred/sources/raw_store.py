"""Untouched copies of every download, so the database can always be rebuilt.

Each file sits at ``raw_dir/<source>/<name>`` with a ``<name>.meta.json`` sidecar recording
where it came from, its SHA-256 and when it was downloaded (UTC). Writes are atomic: a failed
write never leaves a half-written file behind.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class RawRecord:
    path: Path
    url: str
    sha256: str
    downloaded_at_utc: str


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False)
    try:
        with tmp:
            tmp.write(content)
        os.replace(tmp.name, path)
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)
        raise


class RawStore:
    def __init__(self, raw_dir: Path) -> None:
        self.raw_dir = raw_dir

    def path_for(self, source: str, name: str) -> Path:
        return self.raw_dir / source / name

    def has(self, source: str, name: str) -> bool:
        return self.path_for(source, name).is_file()

    def read(self, source: str, name: str) -> bytes:
        return self.path_for(source, name).read_bytes()

    def meta(self, source: str, name: str) -> RawRecord | None:
        """The sidecar record for a stored file, or ``None`` if there is none."""
        path = self.path_for(source, name)
        sidecar = path.with_name(name + ".meta.json")
        try:
            data = json.loads(sidecar.read_text())
            return RawRecord(path=path, url=data["url"], sha256=data["sha256"],
                             downloaded_at_utc=data["downloaded_at_utc"])
        except (OSError, ValueError, KeyError, TypeError):  # missing or damaged sidecar
            return None

    def save(self, source: str, name: str, content: bytes, url: str, now: datetime) -> RawRecord:
        """Store ``content`` byte for byte, then its sidecar."""
        path = self.path_for(source, name)
        record = RawRecord(
            path=path,
            url=url,
            sha256=hashlib.sha256(content).hexdigest(),
            downloaded_at_utc=now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        _atomic_write(path, content)
        meta = {"url": record.url, "sha256": record.sha256,
                "downloaded_at_utc": record.downloaded_at_utc}
        _atomic_write(path.with_name(name + ".meta.json"), json.dumps(meta, indent=2).encode())
        return record
