"""Colour extraction for scraped media (stdlib only).

PNG and PPM/BMP thumbnails are decoded directly. Other formats (notably JPEG)
fall back to a deterministic palette derived from the source metadata, so the
pipeline never depends on a third-party imaging library and reruns of the same
sources produce byte-identical output.
"""

from __future__ import annotations

import colorsys
import hashlib
import struct
import zlib
from collections import Counter

RGB = tuple[int, int, int]


def rgb_to_hex(rgb: RGB) -> str:
    return "#%02x%02x%02x" % rgb


def hex_to_rgb(value: str) -> RGB:
    h = value.lstrip("#")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def luminance(rgb: RGB) -> float:
    r, g, b = (c / 255 for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def saturation(rgb: RGB) -> float:
    return colorsys.rgb_to_hsv(*(c / 255 for c in rgb))[1]


def _quantise(rgb: RGB, step: int = 32) -> RGB:
    return tuple(min(255, (c // step) * step + step // 2) for c in rgb)  # type: ignore[return-value]


def dominant_colors(pixels: list[RGB], count: int = 5) -> list[str]:
    """Most common quantised colours, skipping near-black/near-white noise."""
    usable = [p for p in pixels if 12 < sum(p) / 3 < 245]
    if not usable:
        usable = pixels
    counts = Counter(_quantise(p) for p in usable)
    # Weight by saturation so grey backgrounds don't wash out the palette.
    ranked = sorted(counts.items(), key=lambda kv: kv[1] * (0.2 + saturation(kv[0])), reverse=True)
    picked: list[RGB] = []
    for colour, _ in ranked:
        if all(sum(abs(a - b) for a, b in zip(colour, other)) > 72 for other in picked):
            picked.append(colour)
        if len(picked) >= count:
            break
    return [rgb_to_hex(c) for c in picked]


def _png_pixels(data: bytes) -> list[RGB]:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, header = 8, b"", None
    palette: list[RGB] = []
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        kind, chunk = data[pos + 4 : pos + 8], data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", chunk[:13])
        elif kind == b"PLTE":
            palette = [tuple(chunk[i : i + 3]) for i in range(0, len(chunk) - 2, 3)]  # type: ignore[misc]
        elif kind == b"IDAT":
            idat += chunk
        elif kind == b"IEND":
            break
    if header is None:
        raise ValueError("PNG has no IHDR")
    width, height, depth, colour_type, _comp, _filt, interlace = header
    if depth != 8 or interlace != 0:
        raise ValueError(f"unsupported PNG (depth={depth}, interlace={interlace})")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour_type)
    if channels is None:
        raise ValueError(f"unsupported PNG colour type {colour_type}")
    raw = zlib.decompress(idat)
    stride = width * channels
    pixels: list[RGB] = []
    prev = bytearray(stride)
    offset = 0
    # Sample at most ~40k pixels; thumbnails are small and palettes don't need more.
    step = max(1, (width * height) // 40000)
    index = 0
    for _y in range(height):
        filter_type = raw[offset]
        line = bytearray(raw[offset + 1 : offset + 1 + stride])
        offset += 1 + stride
        for i in range(stride):
            left = line[i - channels] if i >= channels else 0
            up = prev[i]
            up_left = prev[i - channels] if i >= channels else 0
            if filter_type == 1:
                line[i] = (line[i] + left) & 0xFF
            elif filter_type == 2:
                line[i] = (line[i] + up) & 0xFF
            elif filter_type == 3:
                line[i] = (line[i] + (left + up) // 2) & 0xFF
            elif filter_type == 4:
                p = left + up - up_left
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - up_left)
                predictor = left if pa <= pb and pa <= pc else up if pb <= pc else up_left
                line[i] = (line[i] + predictor) & 0xFF
            elif filter_type != 0:
                raise ValueError(f"unsupported PNG filter {filter_type}")
        prev = line
        for x in range(width):
            if index % step == 0:
                px = line[x * channels : (x + 1) * channels]
                if colour_type == 3:
                    pixels.append(palette[px[0]] if px[0] < len(palette) else (0, 0, 0))
                elif colour_type in (0, 4):
                    pixels.append((px[0], px[0], px[0]))
                else:
                    pixels.append((px[0], px[1], px[2]))
            index += 1
    return pixels


def _ppm_pixels(data: bytes) -> list[RGB]:
    parts = data.split(None, 4)
    if len(parts) < 4 or parts[0] not in (b"P6", b"P3"):
        raise ValueError("not a PPM")
    width, height, maxval = int(parts[1]), int(parts[2]), int(parts[3])
    scale = 255 / maxval
    if parts[0] == b"P6":
        body = parts[4]
        return [
            tuple(int(body[i + c] * scale) for c in range(3))  # type: ignore[misc]
            for i in range(0, min(len(body), width * height * 3) - 2, 3)
        ]
    values = [int(v) for v in parts[4].split()]
    return [tuple(int(values[i + c] * scale) for c in range(3)) for i in range(0, len(values) - 2, 3)]  # type: ignore[misc]


def _bmp_pixels(data: bytes) -> list[RGB]:
    if data[:2] != b"BM" or len(data) < 54:
        raise ValueError("not a BMP")
    offset = struct.unpack("<I", data[10:14])[0]
    width = struct.unpack("<i", data[18:22])[0]
    height = abs(struct.unpack("<i", data[22:26])[0])
    bpp = struct.unpack("<H", data[28:30])[0]
    if bpp not in (24, 32):
        raise ValueError(f"unsupported BMP depth {bpp}")
    bytes_per_px = bpp // 8
    row = ((width * bytes_per_px + 3) // 4) * 4
    pixels = []
    for y in range(height):
        base = offset + y * row
        for x in range(width):
            i = base + x * bytes_per_px
            if i + 2 < len(data):
                pixels.append((data[i + 2], data[i + 1], data[i]))
    return pixels


def _pillow_pixels(data: bytes) -> list[RGB]:
    """Optional Pillow decode (JPEG/WebP/...); ImportError when not installed."""
    import io

    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        image = image.convert("RGB")
        image.thumbnail((160, 160))
        return list(image.getdata())


def palette_from_image(data: bytes, count: int = 5) -> list[str]:
    """Extract a palette from image bytes; raises ValueError if undecodable."""
    for decoder in (_png_pixels, _ppm_pixels, _bmp_pixels, _pillow_pixels):
        try:
            pixels = decoder(data)
        except Exception:
            continue
        if pixels:
            return dominant_colors(pixels, count)
    raise ValueError("image format not supported for palette extraction (PNG/PPM/BMP only)")


def palette_from_text(text: str, count: int = 5) -> list[str]:
    """Deterministic fallback palette seeded by source metadata."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    base_hue = digest[0] / 255
    colours = []
    for i in range(count):
        hue = (base_hue + i * 0.13 + digest[i + 1] / 2550) % 1.0
        sat = 0.45 + (digest[i + 8] % 45) / 100
        val = 0.35 + (digest[i + 16] % 55) / 100
        r, g, b = colorsys.hsv_to_rgb(hue, min(sat, 0.95), min(val, 0.95))
        colours.append(rgb_to_hex((round(r * 255), round(g * 255), round(b * 255))))
    return colours
