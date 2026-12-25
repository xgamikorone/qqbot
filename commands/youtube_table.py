"""Render YouTube query results as phone-readable PNG tables."""

import datetime
import pathlib
from collections.abc import Sequence

from PIL import Image, ImageDraw, ImageFont

from integrations import vupstats_youtube as youtube

from utils import table_text

ROWS_PER_IMAGE = 15
_FONT = pathlib.Path(__file__).resolve().parents[1] / "fonts" / "simhei.ttf"
_BEIJING = datetime.timezone(datetime.timedelta(hours=8))


def _cells(item: youtube.Channel | youtube.Broadcast, live: bool) -> list[str]:
    if isinstance(item, youtube.Channel):
        handle = "@" + item.handle.lstrip("@") if item.handle else "—"
        return [item.title, handle, item.channel_id]
    start = (
        item.start.astimezone(_BEIJING).strftime("%m-%d %H:%M")
        if item.start
        else "未知"
    )
    cells = [item.channel_title, item.title, start]
    if live:
        cells.append(
            f"{item.viewers:,}" if item.viewers is not None else "未知"
        )
    return cells


def draw(
    path: str,
    action: str,
    rows: Sequence[youtube.Channel | youtube.Broadcast],
    first: int,
    footer: str,
) -> str:
    """Writes a table with variable row heights and continuous row numbers."""
    live = action == "直播"
    if action == "频道":
        labels = ["#", "频道名称", "账号", "频道 ID"]
        widths = [100, 430, 348, 472]
    else:
        labels = ["#", "频道", "直播标题", "开播时间" if live else "计划时间"]
        widths = [100, 310, 530 if live else 700, 230]
        if live:
            labels.append("采集人数")
            widths.append(180)
    font = ImageFont.truetype(str(_FONT), 32)
    heading = ImageFont.truetype(str(_FONT), 46)
    text = table_text.TableText(32)
    body = []
    height = 0
    for i, item in enumerate(rows, first):
        cells = [
            text.wrap(value, width - 32)
            for value, width in zip([str(i), *_cells(item, live)], widths)
        ]
        row_height = max(map(len, cells)) * 42 + 32
        height += row_height
        body.append((cells, row_height))
    width = sum(widths)
    show_note = live and any(
        isinstance(row, youtube.Broadcast) and row.viewers is None
        for row in rows
    )
    total_height = height + 246 + (52 if show_note else 0)
    with Image.new("RGB", (width, total_height), "#14263d") as image:
        pen = ImageDraw.Draw(image)
        pen.rectangle((0, 0, 10, 103), fill="#ff5262")
        pen.text(
            (32, 52), f"YouTube  /  {action}", "#ffffff", heading, anchor="lm"
        )
        stamp = datetime.datetime.now(_BEIJING).strftime("%m-%d %H:%M")
        pen.text(
            (width - 24, 52),
            f"北京时间 {stamp}",
            "#c6d9ee",
            font,
            anchor="rm",
        )
        pen.rectangle((0, 104, width, 171), fill="#294361")
        x = 16
        for label, size in zip(labels, widths):
            pen.text((x, 138), label, "#ffffff", font, anchor="lm")
            x += size
        y = 172
        for index, (cells, size) in enumerate(body):
            shade = "#edf3fa" if index % 2 else "#ffffff"
            pen.rectangle((0, y, width, y + size - 1), fill=shade)
            x = 16
            for col, (lines, span) in enumerate(zip(cells, widths)):
                color = "#126190" if col == 1 else "#172d45"
                top = y + (size - len(lines) * 42) // 2
                for line in lines:
                    text.paint(image, x, top + 21, line, color)
                    top += 42
                x += span
            y += size
        pen.text((24, y + 37), footer, "#d8eafa", font, anchor="lm")
        if show_note:
            pen.text(
                (24, y + 89),
                "未知：会员限定直播或主播隐藏人数时，可能无法获取观看人数。",
                "#ffdf99",
                font,
                anchor="lm",
            )
        image.save(path)
    return path
