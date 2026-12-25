"""Offline mixed-font rendering and live viewer note checks."""

import pathlib
import tempfile
import unittest

from PIL import Image, ImageChops

from commands import youtube_table
from integrations import vupstats_youtube as youtube
from utils import table_text


class TableTextTests(unittest.TestCase):
    """Exercise actual bundled fonts and PNG output."""

    def test_mixed_script_wrap_and_color(self) -> None:
        text = table_text.TableText(32)
        lines = text.wrap("中あ한♫♡🔥️\U0010ffff", 64)
        self.assertEqual(
            "中あ한♫♡🔥", "".join(g.char for line in lines for g in line)
        )
        for line in lines:
            self.assertLessEqual(sum(g.width for g in line), 64)
        with Image.new("RGB", (40, 40), "white") as tile:
            text.paint(tile, 0, 20, text.wrap("🔥", 40)[0], "black")
            red, _, blue = tile.split()
            self.assertIsNotNone(ImageChops.subtract(red, blue).getbbox())

    def test_note_only_for_missing_live_viewers(self) -> None:
        heights = []
        with tempfile.TemporaryDirectory() as tmp:
            path = str(pathlib.Path(tmp) / "table.png")
            for action, count in (("直播", None), ("直播", 0), ("预告", None)):
                rows = [youtube.Broadcast("频道", "标题", None, count)]
                youtube_table.draw(path, action, rows, 1, "测试")
                with Image.open(path) as image:
                    heights.append(image.height)
        self.assertGreater(heights[0], heights[1])
        self.assertEqual(heights[1], heights[2])
