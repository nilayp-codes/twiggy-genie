"""Builds "Genie Zero": Atkinson Hyperlegible's digit 0 without the slash, and nothing else.

Atkinson draws a slashed zero and has no plain one, which reads badly in prices. The outline is the
font's own zero with its two inner halves replaced by one counter, shaped like the inside of its "O".
theme.css uses it for U+0030 only. Output is committed, so building the app needs none of this.

    uv run --project ../backend --with fonttools --with brotli python scripts/make_zero_font.py \
        <Atkinson 400 latin .woff2> <Atkinson 700 latin .woff2>

The two inputs are in .next/static/media after `npm run build`.
"""

import sys
from pathlib import Path

from fontTools import subset
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

OUT = Path(__file__).resolve().parents[1] / "src" / "app" / "fonts"


def contours(font: TTFont, name: str) -> list[list[tuple]]:
    """A glyph's outline as one list of pen commands per contour."""
    pen = RecordingPen()
    font.getGlyphSet()[name].draw(pen)
    out: list[list[tuple]] = [[]]
    for command in pen.value:
        out[-1].append(command)
        if command[0] in ("closePath", "endPath"):
            out.append([])
    return out[:-1]


def box(commands: list[tuple]) -> tuple[float, float, float, float]:
    points = [p for _, args in commands for p in args if p is not None]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def replay(commands: list[tuple], pen: object) -> None:
    for operator, args in commands:
        getattr(pen, operator)(*args)


def unslash(font: TTFont) -> None:
    outer, first, second = contours(font, "zero")
    inner = contours(font, "O")[1]
    x0, y0, x1, y1 = box(first + second)  # where the slashed counter was
    ox0, oy0, ox1, oy1 = box(inner)
    sx, sy = (x1 - x0) / (ox1 - ox0), (y1 - y0) / (oy1 - oy0)
    pen = TTGlyphPen(None)
    replay(outer, pen)
    replay(inner, TransformPen(pen, (sx, 0, 0, sy, x0 - ox0 * sx, y0 - oy0 * sy)))
    font["glyf"]["zero"] = pen.glyph()


def build(source: str) -> Path:
    font = TTFont(source)
    weight = font["OS/2"].usWeightClass
    unslash(font)
    options = subset.Options(flavor="woff2", layout_features=["tnum"], name_IDs=[0], notdef_outline=False)
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=[0x30])
    subsetter.subset(font)
    for record_id, value in ((1, "Genie Zero"), (4, "Genie Zero"), (6, f"GenieZero-{weight}")):
        font["name"].setName(value, record_id, 3, 1, 0x409)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"genie-zero-{weight}.woff2"
    font.flavor = "woff2"
    font.save(path)
    return path


if __name__ == "__main__":
    for source in sys.argv[1:]:
        path = build(source)
        print(path.name, path.stat().st_size, "bytes")
