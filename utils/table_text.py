"""Measure and paint mixed-script table cells with bundled Noto fonts."""

import dataclasses
import functools
import pathlib
import unicodedata

from fontTools import ttLib
from PIL import Image, ImageDraw, ImageFont

_ROOT = pathlib.Path(__file__).resolve().parents[1] / "fonts"
_EMOJI = "NotoColorEmoji.ttf"


@functools.lru_cache(maxsize=4)
def _coverage(name: str) -> frozenset[int]:
    with ttLib.TTFont(str(_ROOT / name), lazy=True) as font:
        return frozenset(font.getBestCmap() or {})


@dataclasses.dataclass(frozen=True)
class Glyph:
    """A measured character; a missing text font denotes a color bitmap."""

    char: str
    width: float
    font: ImageFont.FreeTypeFont | None


class TableText:
    """Use the same glyph selection for wrapping and painting each cell."""

    def __init__(self, size: int) -> None:
        self.size = size
        self.faces = [
            (_coverage(name), ImageFont.truetype(str(_ROOT / name), size))
            for name in (
                "NotoSansCJKsc-Regular.otf",
                "NotoSansSymbols2-Regular.ttf",
                "simhei.ttf",
            )
        ]
        # Noto Color Emoji provides a fixed 109 px bitmap strike.
        try:
            self.emoji = ImageFont.truetype(str(_ROOT / _EMOJI), 109)
        except OSError:
            self.emoji = None
        self.icons: dict[str, Image.Image] = {}

    def _glyph(self, char: str) -> Glyph | None:
        code = ord(char)
        if unicodedata.category(char) in {"Cf", "Cc"} or code in {
            0xFE0E,
            0xFE0F,
        }:
            return None
        if self.emoji and code > 127 and code in _coverage(_EMOJI):
            return Glyph(char, self.size, None)
        for codes, face in self.faces:
            if code in codes:
                return Glyph(char, face.getlength(char), face)
        return None

    def wrap(self, value: str, width: int) -> list[list[Glyph]]:
        """Wrap measured glyphs, skipping unavailable characters."""
        lines: list[list[Glyph]] = [[]]
        used = 0.0
        for char in unicodedata.normalize("NFC", " ".join(value.split()))[:256]:
            glyph = self._glyph(char)
            if glyph is None:
                continue
            if used + glyph.width > width and lines[-1]:
                lines.append([])
                used = 0.0
            lines[-1].append(glyph)
            used += glyph.width
        return lines

    def _icon(self, char: str) -> Image.Image:
        if char not in self.icons:
            tile = Image.new("RGBA", (136, 128))
            ImageDraw.Draw(tile).text(
                (0, 0), char, font=self.emoji, embedded_color=True
            )
            tile.thumbnail((self.size, self.size), Image.Resampling.LANCZOS)
            self.icons[char] = tile
        return self.icons[char]

    def paint(
        self,
        image: Image.Image,
        x: float,
        y: int,
        line: list[Glyph],
        color: str,
    ) -> None:
        """Draw one line centered vertically at y."""
        pen = ImageDraw.Draw(image)
        for glyph in line:
            if glyph.font is None:
                icon = self._icon(glyph.char)
                image.paste(icon, (round(x), y - icon.height // 2), icon)
            else:
                pen.text(
                    (round(x), y), glyph.char, color, glyph.font, anchor="lm"
                )
            x += glyph.width
