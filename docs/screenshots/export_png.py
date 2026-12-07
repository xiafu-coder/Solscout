"""Export the historical SVG illustrations to PNG (2x scale).

The three SVGs in this directory are vector reproductions of the real
2026-12-03 run output. They contain exactly one unclosed <text> spacer tag
per file — browsers render that leniently, but strict XML tools (cairosvg,
many CI image pipelines) reject it. This script repairs that single tag
IN MEMORY only (the historical SVG files themselves are never modified)
and writes shot-*.png next to them.

Usage:
    pip install cairosvg
    python docs/screenshots/export_png.py
"""

from __future__ import annotations

import re
from pathlib import Path

import cairosvg

HERE = Path(__file__).resolve().parent
SCALE = 2  # 920px-wide SVG -> 1840px PNG for crisp mobile rendering
BACKGROUND = "#0d1117"  # matches the SVG canvas color

# A <text ...> tag that ends the line with no content and no </text>:
# the single malformed spacer per historical SVG.
UNCLOSED_TEXT = re.compile(r"^(\s*<text[^>]*>)\s*$")


def repaired_svg_text(svg_path: Path) -> str:
    lines = svg_path.read_text(encoding="utf-8").splitlines()
    fixed = [UNCLOSED_TEXT.sub(r"\1</text>", ln) for ln in lines]
    return "\n".join(fixed)


def export(svg_path: Path) -> Path:
    png_path = svg_path.with_suffix(".png")
    cairosvg.svg2png(
        bytestring=repaired_svg_text(svg_path).encode("utf-8"),
        write_to=str(png_path),
        scale=SCALE,
        background_color=BACKGROUND,
    )
    return png_path


def main() -> None:
    for svg in sorted(HERE.glob("shot-*.svg")):
        png = export(svg)
        print(f"{png.name}: {png.stat().st_size} bytes")


if __name__ == "__main__":
    main()
