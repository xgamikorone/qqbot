"""Short-link resolution tests without network access."""

import unittest
from unittest import mock

from integrations import bilibili_links


class BilibiliLinkTests(unittest.IsolatedAsyncioTestCase):
    """Checks both short domains, failure handling, and safe redirects."""

    async def test_resolves_short_domains_and_pasted_share_text(self) -> None:
        for text in (
            "https://bili2233.cn/AncZgdt",
            "bili2233.cn/AncZgdt",
            "https://b23.tv/abc",
            "分享视频 https://bili2233.cn/AncZgdt 看一下",
        ):
            with self.subTest(text=text):
                session = mock.MagicMock()
                reply = session.get.return_value.__aenter__.return_value
                reply.status = 302
                reply.headers = {
                    "Location": "https://www.bilibili.com/video/BV1zYsfeQEn2/?x=1"
                }
                with mock.patch(
                    "integrations.bilibili_links.aiohttp.ClientSession"
                ) as factory:
                    factory.return_value.__aenter__.return_value = session
                    result = await bilibili_links.resolve_video_input(text)
                self.assertEqual("BV1zYsfeQEn2", result)
                session.get.assert_called_once()
                self.assertFalse(
                    session.get.call_args.kwargs["allow_redirects"]
                )

    async def test_legacy_input_does_not_make_network_requests(self) -> None:
        with mock.patch(
            "integrations.bilibili_links.aiohttp.ClientSession"
        ) as factory:
            for text in (
                "BV1zYsfeQEn2",
                "https://www.bilibili.com/video/BV1zYsfeQEn2",
                "https://evil.example/bili2233.cn/AncZgdt",
            ):
                self.assertEqual(
                    text, await bilibili_links.resolve_video_input(text)
                )
            factory.assert_not_called()

    async def test_rejects_unsafe_or_non_video_redirects_and_loops(
        self,
    ) -> None:
        for location in (
            "http://127.0.0.1/private",
            "https://evil.example/video/BV1zYsfeQEn2",
            "https://www.bilibili.com.evil.example/video/BV1zYsfeQEn2",
            "https://user@b23.tv/abc",
            "https://www.bilibili.com/",
            "/AncZgdt",
        ):
            with self.subTest(location=location):
                session = mock.MagicMock()
                reply = session.get.return_value.__aenter__.return_value
                reply.status = 302
                reply.headers = {"Location": location}
                with mock.patch(
                    "integrations.bilibili_links.aiohttp.ClientSession"
                ) as factory:
                    factory.return_value.__aenter__.return_value = session
                    with self.assertRaises(bilibili_links.ShortLinkError):
                        await bilibili_links.resolve_video_input(
                            "https://bili2233.cn/AncZgdt"
                        )
                self.assertLessEqual(session.get.call_count, 5)

    async def test_timeout_and_missing_redirect_are_friendly_errors(
        self,
    ) -> None:
        for timeout in (False, True):
            session = mock.MagicMock()
            reply = session.get.return_value.__aenter__
            if timeout:
                reply.side_effect = TimeoutError()
            else:
                reply.return_value.status = 404
            with mock.patch(
                "integrations.bilibili_links.aiohttp.ClientSession"
            ) as factory:
                factory.return_value.__aenter__.return_value = session
                with self.assertRaises(bilibili_links.ShortLinkError):
                    await bilibili_links.resolve_video_input(
                        "https://bili2233.cn/AncZgdt"
                    )
