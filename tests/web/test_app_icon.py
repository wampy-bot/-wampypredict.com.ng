"""Step 8b part 11 (spec 10.7): a web app manifest and our own icon, so "Add to Home screen"
gives a proper icon and opens full screen."""

import struct
import zlib

import pytest

from fpred.web.icon import icon_png
from tests.web.test_app import client_for, logged_in


def size_of(png: bytes) -> tuple[int, int]:
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    length, kind = struct.unpack(">I4s", png[8:16])
    assert kind == b"IHDR" and length == 13
    return struct.unpack(">II", png[16:24])


@pytest.mark.parametrize("size", [192, 512])
def test_the_icon_is_a_real_png_of_the_right_size(size: int) -> None:
    png = icon_png(size)
    assert size_of(png) == (size, size)
    pixels = zlib.decompress(png[png.index(b"IDAT") + 4:png.index(b"IEND") - 8])
    assert len(pixels) == size * (1 + size * 4)                # one filter byte a row, RGBA
    def pixel(x: float, y: float) -> bytes:
        start = int(size * y) * (1 + size * 4) + 1 + int(size * x) * 4
        return pixels[start:start + 4]
    assert pixel(0.5, 0.72) == bytes([255, 255, 255, 255])     # the white ball
    red, green, blue = pixel(0.02, 0.02)[:3]                   # the deep green corner
    assert green > red and green > blue and green < 120
    assert pixel(0.5, 0.5)[:3] == bytes([12, 92, 54])          # the patch in the middle


def test_manifest_and_icons_are_served_without_the_pin() -> None:
    c = client_for()
    manifest = c.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    data = manifest.json()
    assert data["display"] == "standalone" and data["start_url"] == "/"
    assert data["name"] == "Football predictor"
    sizes = {(i["src"], i["sizes"]) for i in data["icons"]}
    assert ("/icon-192.png", "192x192") in sizes and ("/icon-512.png", "512x512") in sizes
    assert any(i.get("purpose") == "maskable" for i in data["icons"])
    for path, size in (("/icon-192.png", 192), ("/icon-512.png", 512)):
        response = c.get(path)
        assert response.status_code == 200 and response.headers["content-type"] == "image/png"
        assert size_of(response.content) == (size, size)


def test_every_page_points_to_the_manifest_and_icon(tmp_path) -> None:
    for html in (client_for().get("/login").text,
                 logged_in(owner_db=tmp_path / "owner.db").get("/").text):
        assert '<link rel="manifest" href="/manifest.webmanifest">' in html
        assert '<link rel="apple-touch-icon" href="/icon-192.png">' in html
        assert 'name="mobile-web-app-capable" content="yes"' in html
