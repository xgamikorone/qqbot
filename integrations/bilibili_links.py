"""Bounded resolution of Bilibili video short links."""

import asyncio
import re
from urllib import parse

import aiohttp

_SHORT_HOSTS = frozenset({"b23.tv", "bili2233.cn"})
_VIDEO_HOSTS = frozenset({"www.bilibili.com", "bilibili.com", "m.bilibili.com"})
_SHORT_LINK = re.compile(
    r"(?<![\w./@-])(?:https?://)?(?:b23\.tv|bili2233\.cn)"
    r"/[A-Za-z0-9]+(?:\?[^\s<>\[\]（）]*)?",
    re.IGNORECASE,
)
_VIDEO_PATH = re.compile(r"/video/(BV[0-9A-Za-z]{10})(?:/|$)")


class ShortLinkError(ValueError):
    """A short link could not be safely resolved to a video."""


def _validate_url(url: str) -> parse.SplitResult:
    """Rejects arbitrary hosts and credentials before any request."""
    try:
        parts = parse.urlsplit(url)
        valid = (
            parts.scheme in {"http", "https"}
            and parts.hostname in _SHORT_HOSTS | _VIDEO_HOSTS
            and parts.username is None
            and parts.password is None
            and parts.port in {None, 80, 443}
        )
    except ValueError:
        valid = False
    if not valid:
        raise ShortLinkError("短链接跳转地址不受支持，请直接提供 BV 号。")
    return parts


async def resolve_video_input(text: str) -> str:
    """Resolves known short links; leaves other legacy query input unchanged.

    Args:
        text: A BV identifier, URL, or pasted share text.

    Returns:
        The resolved BV identifier or the unchanged non-short-link input.

    Raises:
        ShortLinkError: Resolution fails, times out, or leaves approved hosts.
    """
    match = _SHORT_LINK.search(text)
    if match is None:
        return text
    url = match.group()
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    try:
        async with asyncio.timeout(10):
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=10)
            ) as session:
                for _ in range(5):
                    parts = _validate_url(url)
                    if parts.hostname in _VIDEO_HOSTS:
                        video = _VIDEO_PATH.search(parts.path)
                        if video:
                            return video.group(1)
                        break
                    async with session.get(url, allow_redirects=False) as reply:
                        if reply.status not in {301, 302, 303, 307, 308}:
                            break
                        location = reply.headers.get("Location")
                        if not location:
                            break
                        url = parse.urljoin(url, location)
    except (aiohttp.ClientError, TimeoutError) as error:
        raise ShortLinkError(
            "短链接解析失败或超时，请稍后重试或提供 BV 号。"
        ) from error
    raise ShortLinkError("短链接未跳转到可识别的视频，请直接提供 BV 号。")
