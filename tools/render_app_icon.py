"""Export the Subframe Slash + dot mark and Windows app icon variants.

Pillow is needed only when regenerating assets; the application remains
standard-library-only at runtime. The geometry matches direction E in the
whereisit Subframe logo directions page (24 x 24 viewBox).
"""
from __future__ import annotations

import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "assets" / "brand"
LIGHT_INK = "#292C30"
LIGHT_SECONDARY = "#9CA1A8"
DARK_INK = "#F3F2EF"
DARK_SECONDARY = "#6E747C"
APP_INK = DARK_INK
APP_SECONDARY = DARK_SECONDARY
SIZES = (256, 128, 96, 64, 48, 32, 24, 16)
SIDEBAR_SIZES = (40, 56, 60, 72, 80, 112)
SCALE = 64

# Two leaning slabs and a dot, in the exact proportions of Subframe direction E.
SLABS = (
    ((2, 5), (6.5, 5), (9.5, 19), (5, 19)),
    ((8.5, 5), (13, 5), (16, 19), (11.5, 19)),
)


def symbol_svg(primary: str, secondary: str) -> str:
    return (
        f'  <path d="M2 5h4.5l3 14H5z" fill="{primary}"/>\n'
        f'  <path d="M8.5 5H13l3 14h-4.5z" fill="{secondary}"/>\n'
        f'  <circle cx="19.5" cy="7.5" r="2.5" fill="{primary}"/>\n'
    )


def mark_svg(primary: str, secondary: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" '
        'viewBox="0 0 24 24" fill="none">\n'
        + symbol_svg(primary, secondary)
        + '</svg>\n'
    )


def source_svg() -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" '
        'viewBox="0 0 24 24" fill="none">\n'
        + symbol_svg(APP_INK, APP_SECONDARY)
        + '</svg>\n'
    )


def draw_symbol(draw: ImageDraw.ImageDraw, offset: float, scale: float,
                primary: str, secondary: str) -> None:
    for points, colour in zip(SLABS, (primary, secondary)):
        draw.polygon([(offset + x * scale, offset + y * scale)
                      for x, y in points], fill=colour)
    draw.ellipse((offset + 17 * scale, offset + 5 * scale,
                  offset + 22 * scale, offset + 10 * scale), fill=primary)


def render_mark(primary: str, secondary: str) -> Image.Image:
    image = Image.new("RGBA", (24 * SCALE, 24 * SCALE), (0, 0, 0, 0))
    draw_symbol(ImageDraw.Draw(image), 0, SCALE, primary, secondary)
    return image


def render_master() -> Image.Image:
    n = 24 * SCALE
    image = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    draw_symbol(ImageDraw.Draw(image), 0, SCALE, APP_INK, APP_SECONDARY)
    return image


def png_bytes(image: Image.Image, size: int) -> bytes:
    stream = io.BytesIO()
    image.resize((size, size), Image.Resampling.LANCZOS).save(
        stream, format="PNG", optimize=True)
    return stream.getvalue()


def ico_with_png_frames(frames: list[tuple[int, bytes]]) -> bytes:
    """Write exact PNG exports into the ICO, including a sharp 16 px frame."""
    count = len(frames)
    header = struct.pack("<HHH", 0, 1, count)
    entries = bytearray()
    payload = bytearray()
    offset = 6 + count * 16
    for size, data in frames:
        dimension = 0 if size == 256 else size
        entries += struct.pack("<BBBBHHII", dimension, dimension, 0, 0,
                               1, 32, len(data), offset)
        payload += data
        offset += len(data)
    return header + entries + payload


def main() -> None:
    BRAND.mkdir(parents=True, exist_ok=True)
    (BRAND / "mark-source.svg").write_text(
        mark_svg(LIGHT_INK, LIGHT_SECONDARY), encoding="utf-8")
    (BRAND / "mark-reversed.svg").write_text(
        mark_svg(DARK_INK, DARK_SECONDARY), encoding="utf-8")
    (BRAND / "app-icon-source.svg").write_text(source_svg(), encoding="utf-8")

    mark = render_mark(LIGHT_INK, LIGHT_SECONDARY)
    icon = render_master()
    frames = []
    for size in sorted(set(SIZES + SIDEBAR_SIZES), reverse=True):
        (BRAND / f"mark-{size}.png").write_bytes(png_bytes(mark, size))
        data = png_bytes(icon, size)
        (BRAND / f"app-icon-{size}.png").write_bytes(data)
        if size in SIZES:
            frames.append((size, data))
    (ROOT / "assets" / "icon.ico").write_bytes(ico_with_png_frames(frames))
    print("Exported Slash + dot mark and app icon:", ", ".join(map(str, SIZES)))


if __name__ == "__main__":
    main()
