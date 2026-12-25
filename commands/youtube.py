"""YouTube live, upcoming and monitored channel image queries."""

import difflib
import pathlib
import tempfile
import unicodedata
from collections.abc import Mapping, Sequence

import yaml

from integrations import vupstats_youtube as youtube
from . import base
from . import help_catalog
from . import text_query, image_query, youtube_table

_ALIASES_PATH = (
    pathlib.Path(__file__).resolve().parents[1]
    / "config"
    / "youtube_aliases.yaml"
)
_CLIENT = youtube.YouTubeClient()
_SUGGESTIONS = 5
_BATCH = youtube_table.ROWS_PER_IMAGE * 3
_USAGE = "用法：/yt 直播 [频道]、/yt 预告 [频道]、/yt 频道 [关键词]"


def _normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _load_aliases(path: pathlib.Path) -> dict[str, tuple[str, ...]]:
    try:
        data: object = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise youtube.YouTubeError("YouTube 频道别名配置无法读取。") from error
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise youtube.YouTubeError("YouTube 频道别名配置格式错误。")
    aliases: dict[str, tuple[str, ...]] = {}
    for channel_id, names in data.items():
        if (
            not isinstance(channel_id, str)
            or not youtube.CHANNEL_ID_PATTERN.fullmatch(channel_id)
            or not isinstance(names, list)
            or not all(isinstance(name, str) and name.strip() for name in names)
        ):
            raise youtube.YouTubeError("YouTube 频道别名配置格式错误。")
        aliases[channel_id] = tuple(names)
    return aliases


def match_channels(
    query: str,
    channels: Sequence[youtube.Channel],
    aliases: Mapping[str, Sequence[str]],
) -> tuple[list[youtube.Channel], list[youtube.Channel]]:
    """Returns actual matches and, only if none match, spelling suggestions.

    Canonical IDs keep their case. Exact names take precedence over substring
    matches. Prefixes rank first among partial matches but never hide ambiguity.
    """
    raw = unicodedata.normalize("NFKC", query).strip()
    exact_id = [item for item in channels if item.channel_id == raw]
    if exact_id:
        return exact_id, []
    needle = _normalize(raw).removeprefix("@")
    if not needle:
        return [], []
    exact = []
    prefixes = []
    substrings = []
    similar: list[tuple[float, youtube.Channel]] = []
    for item in channels:
        names = tuple(
            _normalize(name).removeprefix("@")
            for name in (
                item.title,
                item.handle,
                *aliases.get(item.channel_id, ()),
            )
            if name.strip()
        )
        if needle in names:
            exact.append(item)
        elif any(name.startswith(needle) for name in names):
            prefixes.append(item)
        elif any(needle in name for name in names):
            substrings.append(item)
        elif len(needle) >= 3:
            score = max(
                (
                    difflib.SequenceMatcher(None, needle, name).ratio()
                    for name in names
                ),
                default=0.0,
            )
            if score >= 0.72:
                similar.append((score, item))
    matches = exact or (prefixes + substrings)
    if matches:
        return matches, []
    similar.sort(key=lambda entry: entry[0], reverse=True)
    return [], [item for _, item in similar[:_SUGGESTIONS]]


def _one_line(value: str) -> str:
    return " ".join(value.split())[:100]


def _channel_list(channels: Sequence[youtube.Channel]) -> str:
    lines = []
    for item in channels:
        handle = (
            f" (@{_one_line(item.handle).lstrip('@')})" if item.handle else ""
        )
        lines.append(f"{_one_line(item.title)}{handle}\n{item.channel_id}")
    return "\n".join(lines)


async def _send_tables(
    action: str,
    rows: Sequence[youtube.Broadcast | youtube.Channel],
    offset: int,
    send_image: image_query.ImageSender,
) -> None:
    step = youtube_table.ROWS_PER_IMAGE
    with tempfile.TemporaryDirectory() as directory:
        for start in range(0, min(len(rows), _BATCH), step):
            chunk = rows[start : start + step]
            first = offset + start + 1
            footer = f"第 {first}–{first+len(chunk)-1} 条"
            if len(rows) > _BATCH:
                footer += f"    查看更多：原命令末尾加 -p {offset//_BATCH+2}"
            path = str(pathlib.Path(directory) / f"youtube-{first}.png")
            await image_query.render_chart(
                youtube_table.draw, path, action, chunk, first, footer
            )
            await send_image(path)


@base.command("yt", "查youtube")
class YouTubeCommand(image_query.ImageQueryCommand):
    """Queries the public VUPStats monitoring catalog in QQ conversations."""

    name = "yt"
    cn_name = "YouTube"
    help = help_catalog.CommandHelp(
        title="YouTube 直播查询",
        category="直播数据",
        summary="查在播、预告和已监控频道，支持简称和别名",
        usage="/yt <直播|预告|频道> [频道关键词] [-p 页码]",
        examples=("/yt 直播 樱巫女", "/yt 预告", "/yt 频道 miko"),
    )

    async def query_and_reply(
        self,
        args: list[str],
        reply: text_query.TextSender,
        send_image: image_query.ImageSender,
    ) -> bool:
        """Resolves a user query and replies without guessing ambiguous names."""
        if not args or args[0] not in {"直播", "预告", "频道"}:
            await reply(_USAGE)
            return False
        action = args[0]
        offset = 0
        if "-p" in args:
            page = args[-1]
            if (
                args[-2] != "-p"
                or not page.isdecimal()
                or len(page) > 6
                or not 1 <= int(page) <= 10_000_000 // _BATCH + 1
            ):
                await reply("页码应为正整数，例如 /yt 预告 -p 2")
                return False
            offset = (int(page) - 1) * _BATCH
            args = args[:-2]
        query = " ".join(args[1:]).strip()
        if len(query) > 100:
            await reply("频道关键词太长，请输入不超过 100 字的名称或简称。")
            return False
        channel_id = None
        try:
            if action == "频道" or query:
                catalog = await _CLIENT.channels()
                if not catalog:
                    await reply("VUPStats 暂无已监控的 YouTube 频道。")
                    return True
                if query:
                    matches, suggestions = match_channels(
                        query, catalog, _load_aliases(_ALIASES_PATH)
                    )
                    if not matches:
                        message = "在 VUPStats 已监控的频道中没有找到匹配。"
                        if suggestions:
                            message += "\n你是不是想找：\n" + _channel_list(
                                suggestions
                            )
                        await reply(message)
                        return False
                    if len(matches) > 1 and action != "频道":
                        if len(matches) > _SUGGESTIONS:
                            await reply(
                                "匹配到多个频道，请根据表格补充关键词。"
                            )
                            await self._channels(
                                matches, offset, reply, send_image
                            )
                            return False
                        await reply(
                            "匹配到多个频道，请补充关键词或使用 @handle / 频道 ID：\n"
                            + _channel_list(matches)
                        )
                        return False
                    if action == "频道":
                        catalog = tuple(matches)
                    else:
                        channel_id = matches[0].channel_id
                if action == "频道":
                    return await self._channels(
                        catalog, offset, reply, send_image
                    )
            return await self._broadcasts(
                action, channel_id, reply, send_image, offset
            )
        except youtube.YouTubeError as error:
            await reply(str(error))
            return False

    async def _channels(
        self,
        catalog: Sequence[youtube.Channel],
        offset: int,
        reply: text_query.TextSender,
        send_image: image_query.ImageSender,
    ) -> bool:
        if offset >= len(catalog):
            await reply("该页暂无频道，请检查页码。")
            return False
        await _send_tables(
            "频道", catalog[offset : offset + _BATCH + 1], offset, send_image
        )
        return True

    async def _broadcasts(
        self,
        action: str,
        channel_id: str | None,
        reply: text_query.TextSender,
        send_image: image_query.ImageSender,
        offset: int,
    ) -> bool:
        live = action == "直播"
        kind = (
            youtube.BroadcastKind.LIVE
            if live
            else youtube.BroadcastKind.UPCOMING
        )
        rows = await _CLIENT.broadcasts(
            kind, channel_id=channel_id, limit=_BATCH + 1, offset=offset
        )
        if not rows:
            if offset:
                await reply("该页暂无场次，请检查页码。")
                return False
            empty = "在播" if live else "直播预告"
            await reply(f"VUPStats 暂无符合条件的 YouTube {empty}记录。")
            return True
        await _send_tables(action, rows, offset, send_image)
        return True
