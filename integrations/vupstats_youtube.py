"""Read-only YouTube monitoring queries from VUPStats."""

import asyncio
import dataclasses
import datetime
import enum
import re
import time
from collections.abc import Mapping

import aiohttp

_BASE_URL = "https://www.vupstats.moe/api/youtube"
_PAGE_SIZE = 100
_MAX_PAGES = 20
_CACHE_SECONDS = 300
CHANNEL_ID_PATTERN = re.compile(r"UC[A-Za-z0-9_-]{22}")


class YouTubeError(RuntimeError):
    """The monitoring query could not return usable results."""


class BroadcastKind(enum.Enum):
    """Supported public broadcast lists."""

    LIVE = "live"
    UPCOMING = "upcoming"


@dataclasses.dataclass(frozen=True)
class Channel:
    """An enabled channel in the upstream monitoring catalog."""

    channel_id: str
    title: str
    handle: str


@dataclasses.dataclass(frozen=True)
class Broadcast:
    """The subset of a broadcast displayed by the bot."""

    channel_title: str
    title: str
    start: datetime.datetime | None
    viewers: int | None


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _timestamp(value: object) -> datetime.datetime | None:
    if not isinstance(value, str):
        return None
    try:
        result = datetime.datetime.fromisoformat(value)
    except ValueError:
        return None
    return result if result.tzinfo is not None else None


class YouTubeClient:
    """Queries a fixed anonymous origin and caches only the channel catalog."""

    def __init__(self) -> None:
        self._catalog: tuple[Channel, ...] = ()
        self._expires = 0.0
        self._refresh_lock = asyncio.Lock()

    async def _get(
        self, endpoint: str, params: Mapping[str, str | int]
    ) -> list[Mapping[str, object]]:
        try:
            timeout = aiohttp.ClientTimeout(total=6)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(
                    f"{_BASE_URL}/{endpoint}",
                    params=params,
                    allow_redirects=False,
                ) as response:
                    if response.status != 200:
                        raise YouTubeError("YouTube 监控接口暂时不可用。")
                    payload: object = await response.json()
        except TimeoutError:
            raise
        except aiohttp.ContentTypeError as error:
            raise YouTubeError("YouTube 监控数据格式异常。") from error
        except ValueError as error:
            raise YouTubeError("YouTube 监控数据格式异常。") from error
        except aiohttp.ClientError as error:
            raise YouTubeError("暂时无法连接 YouTube 监控接口。") from error
        if not isinstance(payload, list) or not all(
            isinstance(row, dict) for row in payload
        ):
            raise YouTubeError("YouTube 监控数据格式异常。")
        return payload

    async def channels(self) -> tuple[Channel, ...]:
        """Returns all enabled channels, never guessing from a partial catalog."""
        async with self._refresh_lock:
            if time.monotonic() < self._expires:
                return self._catalog
            channels: dict[str, Channel] = {}
            async with asyncio.timeout(12):
                for page in range(_MAX_PAGES):
                    rows = await self._get(
                        "channels",
                        {"limit": _PAGE_SIZE, "offset": page * _PAGE_SIZE},
                    )
                    for row in rows:
                        channel_id = _text(row.get("channel_id"))
                        if not CHANNEL_ID_PATTERN.fullmatch(channel_id):
                            raise YouTubeError("YouTube 监控频道数据格式异常。")
                        channels[channel_id] = Channel(
                            channel_id,
                            _text(row.get("title")) or channel_id,
                            _text(row.get("handle")),
                        )
                    if len(rows) < _PAGE_SIZE:
                        self._catalog = tuple(channels.values())
                        self._expires = time.monotonic() + _CACHE_SECONDS
                        return self._catalog
            raise YouTubeError("监控频道列表过长，暂时无法完整匹配。")

    async def broadcasts(
        self,
        kind: BroadcastKind,
        *,
        channel_id: str | None,
        limit: int,
        offset: int = 0,
    ) -> list[Broadcast]:
        """Fetches one bounded page, preserving unknown timestamps and counts."""
        params: dict[str, str | int] = {"limit": limit}
        if offset:
            params["offset"] = offset
        if channel_id is not None:
            params["channel_id"] = channel_id
        rows = await self._get(kind.value, params)
        broadcasts = []
        for row in rows:
            viewers = row.get("concurrent_viewers")
            start = _timestamp(row.get("scheduled_start_time"))
            if kind is BroadcastKind.LIVE:
                start = _timestamp(row.get("actual_start_time")) or start
            broadcasts.append(
                Broadcast(
                    _text(row.get("channel_title"))
                    or _text(row.get("channel_id"))
                    or "未知频道",
                    _text(row.get("title")) or "未提供标题",
                    start,
                    viewers if type(viewers) is int and viewers >= 0 else None,
                )
            )
        return broadcasts
