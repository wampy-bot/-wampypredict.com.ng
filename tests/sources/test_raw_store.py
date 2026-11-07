import hashlib
import json
from datetime import datetime, timezone

import pytest

from fpred.sources.raw_store import RawStore

NOW = datetime(2026, 11, 7, 12, 0, tzinfo=timezone.utc)


def test_save_is_byte_exact_with_sidecar(tmp_path) -> None:
    store = RawStore(tmp_path)
    content = b"\xef\xbb\xbfDiv,Date\r\nE0,01/11/2026\r\n"
    rec = store.save("football_data_uk", "E0_2627.csv", content, "https://x/E0.csv", NOW)
    assert store.read("football_data_uk", "E0_2627.csv") == content
    meta = json.loads((rec.path.parent / "E0_2627.csv.meta.json").read_text())
    assert meta == {"url": "https://x/E0.csv",
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "downloaded_at_utc": "2026-11-07T12:00:00Z"}


def test_failed_write_leaves_no_partial_file(tmp_path, monkeypatch) -> None:
    store = RawStore(tmp_path)
    monkeypatch.setattr("fpred.sources.raw_store.os.replace",
                        lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        store.save("football_data_uk", "E0_2627.csv", b"data", "u", NOW)
    assert not store.has("football_data_uk", "E0_2627.csv")
    assert list((tmp_path / "football_data_uk").glob("*")) == []
