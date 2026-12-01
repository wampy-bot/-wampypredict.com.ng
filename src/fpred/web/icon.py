"""The app's own home-screen icon and web app manifest (spec 10.7, step 8b part 11).

The icon is drawn here: a red tile shading from deep to masthead red with a white ball and an
ink patch in the middle, kept inside the centre so phones that crop icons to a circle
or a rounded square keep all of it. Nothing is fetched or copied from anywhere.
"""

from __future__ import annotations

import json
import struct
import zlib
from functools import lru_cache

import numpy as np

DEEP = np.array([168, 27, 21], dtype=float)      # #a81b15
TURF = np.array([215, 38, 30], dtype=float)      # #d7261e, masthead red
CHALK = np.array([255, 255, 255], dtype=float)
PATCH = np.array([20, 20, 20], dtype=float)      # ink

MANIFEST = {
    "name": "WAMPY Predict",
    "short_name": "WAMPY",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "background_color": "#E8E8E2",
    "theme_color": "#D7261E",
    "icons": [
        {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ],
}


def manifest_json() -> str:
    return json.dumps(MANIFEST, indent=2)


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


@lru_cache(maxsize=4)
def icon_png(size: int) -> bytes:
    """A ``size`` x ``size`` PNG of the app icon."""
    y, x = np.mgrid[0:size, 0:size].astype(float) + 0.5
    u, v = x / size, y / size
    shade = ((u + v) / 2)[..., None]
    rgb = DEEP + (TURF - DEEP) * shade                       # the green tile
    dx, dy = u - 0.5, v - 0.5
    ball = dx * dx + dy * dy <= 0.30 ** 2
    rgb[ball] = CHALK
    # a pentagon patch in the middle of the ball
    angles = np.pi / 2 + np.arange(5) * 2 * np.pi / 5
    corners = np.stack([0.5 + 0.12 * np.cos(angles), 0.5 - 0.12 * np.sin(angles)], axis=1)
    inside = np.ones_like(u, dtype=bool)
    for (x1, y1), (x2, y2) in zip(corners, np.roll(corners, -1, axis=0)):
        inside &= (x2 - x1) * (v - y1) - (y2 - y1) * (u - x1) <= 0
    rgb[inside & ball] = PATCH
    # five short seams from the patch towards the edge of the ball
    for angle in angles:
        tx, ty = np.cos(angle), -np.sin(angle)
        along = dx * tx + dy * ty
        across = np.abs(dx * ty - dy * tx)
        rgb[ball & (along > 0.12) & (along < 0.28) & (across < 0.012)] = PATCH
    pixels = np.dstack([rgb, np.full((size, size), 255.0)]).round().astype(np.uint8)
    raw = b"".join(b"\x00" + row.tobytes() for row in pixels)
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header)
            + _chunk(b"IDAT", zlib.compress(raw, 9)) + _chunk(b"IEND", b""))
