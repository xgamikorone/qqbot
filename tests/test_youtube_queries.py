"""Offline coverage of YouTube matching, queries, and the public HTTP client."""

import datetime
import pathlib
import unittest
from unittest import mock

from commands import base
from commands import image_query, youtube_table
from commands import youtube as command
from integrations import vupstats_youtube as youtube

_MIKO = youtube.Channel(
    "UC-hM6YJuNYVAmUWxeIr9FeA", "Miko Ch. さくらみこ", "@sakuramiko"
)
_OTHER = youtube.Channel("UC" + "x" * 22, "Sakura Clips", "@sakuraclips")


class ChannelMatchingTests(unittest.TestCase):
    """Keeps canonical IDs, aliases, and ambiguous matches predictable."""

    def test_exact_and_partial_matches(self) -> None:
        for query in (
            _MIKO.channel_id,
            "＠ＳＡＫＵＲＡＭＩＫＯ",
            "35",
            "樱巫女",
            "みこ",
            "miko",
        ):
            with self.subTest(query=query):
                self.assertEqual(
                    ([_MIKO], []),
                    command.match_channels(
                        query,
                        [_MIKO, _OTHER],
                        {_MIKO.channel_id: ("35", "樱巫女")},
                    ),
                )

    def test_prefix_does_not_hide_other_partial_matches(self) -> None:
        self.assertEqual(
            ([_MIKO, _OTHER], []),
            command.match_channels(
                "sakura",
                [_MIKO, _OTHER],
                {},
            ),
        )
        self.assertEqual(
            ([_MIKO, _OTHER], []),
            command.match_channels(
                "主播",
                [_MIKO, _OTHER],
                {_MIKO.channel_id: ("主播",), _OTHER.channel_id: ("主播",)},
            ),
        )

    def test_spelling_similarity_only_suggests(self) -> None:
        self.assertEqual(
            ([], [_MIKO]),
            command.match_channels("sakurmiko", [_MIKO, _OTHER], {}),
        )

    def test_exact_alias_takes_precedence_over_partial_handle(self) -> None:
        self.assertEqual(
            ([_OTHER], []),
            command.match_channels(
                "miko", [_MIKO, _OTHER], {_OTHER.channel_id: ("miko",)}
            ),
        )


class YouTubeCommandTests(unittest.IsolatedAsyncioTestCase):
    """Exercises command registration and both reply paths with no QQ sends."""

    def setUp(self) -> None:
        instance = command.YouTubeCommand(mock.Mock())
        assert isinstance(instance, image_query.ImageQueryCommand)
        self.instance = instance
        self.send = mock.AsyncMock()
        self.reply = mock.AsyncMock()
        self.client = mock.Mock(spec=youtube.YouTubeClient)
        self.client.channels.return_value = (_MIKO, _OTHER)
        self.client.broadcasts.return_value = [
            youtube.Broadcast(
                _MIKO.title,
                "标题",
                datetime.datetime.fromisoformat("2026-01-01T18:00:00+00:00"),
                None,
            ),
        ]
        patcher = mock.patch.object(command, "_CLIENT", self.client)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_registered_and_guild_group_share_alias_lookup(self) -> None:
        self.assertIs(command.YouTubeCommand, base._command_registry["yt"])
        self.assertFalse(self.instance.supports_scene("user"))
        message = mock.Mock()
        api = self.instance.client.api
        api.post_message = mock.AsyncMock()
        with mock.patch.object(
            self.instance,
            "reply_group_local_image",
            new_callable=mock.AsyncMock,
        ) as group:
            self.assertTrue(
                await self.instance.execute_guild(message, ["直播", "35"])
            )
            self.assertTrue(
                await self.instance.execute_group(message, ["直播", "35"])
            )
            group.assert_awaited_once()
            api.post_message.assert_awaited_once()
            self.assertEqual(
                message.id,
                api.post_message.await_args_list[-1].kwargs["msg_id"],
            )
            for path in (
                group.await_args_list[-1].args[1],
                api.post_message.await_args_list[-1].kwargs["file_image"],
            ):
                self.assertFalse(pathlib.Path(path).exists())
            self.client.broadcasts.assert_awaited_with(
                youtube.BroadcastKind.LIVE,
                channel_id=_MIKO.channel_id,
                limit=46,
                offset=0,
            )

    async def test_ambiguous_query_lists_candidates_and_does_not_fetch(
        self,
    ) -> None:
        self.assertFalse(
            await self.instance.query_and_reply(
                ["直播", "sakura"], self.reply, self.send
            )
        )
        output = self.reply.await_args_list[-1].args[0]
        self.assertIn("匹配到多个频道", output)
        self.assertIn("@sakuraclips", output)
        self.assertIn("@sakuramiko", output)
        self.client.broadcasts.assert_not_awaited()
        self.assertTrue(
            await self.instance.query_and_reply(
                ["频道", "sakura"], self.reply, self.send
            )
        )
        self.client.broadcasts.assert_not_awaited()

    async def test_upcoming_without_filter_uses_beijing_time_and_no_catalog(
        self,
    ) -> None:
        self.assertTrue(
            await self.instance.query_and_reply(["预告"], self.reply, self.send)
        )
        self.client.channels.assert_not_awaited()
        self.client.broadcasts.assert_awaited_once_with(
            youtube.BroadcastKind.UPCOMING,
            channel_id=None,
            limit=46,
            offset=0,
        )
        self.send.assert_awaited_once()
        self.assertEqual(
            ["Miko Ch. さくらみこ", "标题", "01-02 02:00", "未知"],
            youtube_table._cells(self.client.broadcasts.return_value[0], True),
        )

    async def test_batch_boundaries_and_upload_failure(self) -> None:
        self.client.broadcasts.return_value *= 46
        with mock.patch.object(
            youtube_table, "draw", return_value="mock.png"
        ) as draw:
            await self.instance.query_and_reply(["直播"], self.reply, self.send)
            self.assertEqual(
                [1, 16, 31], [call.args[3] for call in draw.call_args_list]
            )
            self.assertIn("-p 2", draw.call_args.args[4])
        self.client.broadcasts.return_value = (
            self.client.broadcasts.return_value[:1]
        )
        self.send.side_effect = RuntimeError("upload")
        with self.assertRaises(RuntimeError):
            await self.instance.query_and_reply(
                ["直播", "-p", "2"], self.reply, self.send
            )
        self.assertEqual(
            45, self.client.broadcasts.await_args_list[-1].kwargs["offset"]
        )
        self.assertFalse(
            pathlib.Path(self.send.await_args_list[-1].args[0]).exists()
        )

    async def test_spelling_suggestion_does_not_fetch_broadcasts(self) -> None:
        self.assertFalse(
            await self.instance.query_and_reply(
                ["直播", "sakurmiko"], self.reply, self.send
            )
        )
        self.assertIn("你是不是想找", self.reply.await_args_list[-1].args[0])
        self.client.broadcasts.assert_not_awaited()

    async def test_empty_list_and_timeout_have_different_replies(self) -> None:
        self.client.broadcasts.return_value = []
        self.assertTrue(
            await self.instance.query_and_reply(["直播"], self.reply, self.send)
        )
        self.assertIn("暂无", self.reply.await_args_list[-1].args[0])
        self.client.broadcasts.side_effect = TimeoutError
        with mock.patch.object(self.instance, "reply_group", self.reply):
            self.assertFalse(
                await self.instance.execute_group(mock.Mock(), ["直播"])
            )
        self.assertIn("超时", self.reply.await_args_list[-1].args[1])


class YouTubeClientTests(unittest.IsolatedAsyncioTestCase):
    """Verifies anonymous requests, pagination, and response validation."""

    def setUp(self) -> None:
        self.client = youtube.YouTubeClient()
        self.factory = mock.MagicMock()
        self.session = mock.MagicMock()
        self.factory.return_value.__aenter__.return_value = self.session
        self.response = mock.Mock()
        self.session.get.return_value.__aenter__.return_value = self.response
        self.response.status = 200
        self.response.json = mock.AsyncMock()
        patcher = mock.patch(
            "integrations.vupstats_youtube.aiohttp.ClientSession", self.factory
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_channel_pagination_completes_before_caching(self) -> None:
        self.response.json.side_effect = [
            [
                {
                    "channel_id": _MIKO.channel_id,
                    "title": _MIKO.title,
                    "handle": _MIKO.handle,
                }
            ],
            [
                {
                    "channel_id": _OTHER.channel_id,
                    "title": _OTHER.title,
                    "handle": _OTHER.handle,
                }
            ],
            [],
        ]
        with mock.patch.object(youtube, "_PAGE_SIZE", 1):
            self.assertEqual((_MIKO, _OTHER), await self.client.channels())
            self.assertEqual((_MIKO, _OTHER), await self.client.channels())
        self.assertEqual(
            [0, 1, 2],
            [
                call.kwargs["params"]["offset"]
                for call in self.session.get.call_args_list
            ],
        )
        self.assertFalse(self.session.get.call_args.kwargs["allow_redirects"])
        self.assertNotIn("headers", self.session.get.call_args.kwargs)

    async def test_incomplete_catalog_is_not_used_for_matching(self) -> None:
        self.response.json.return_value = [{"channel_id": _MIKO.channel_id}]
        with mock.patch.object(youtube, "_PAGE_SIZE", 1):
            with mock.patch.object(youtube, "_MAX_PAGES", 1):
                with self.assertRaisesRegex(
                    youtube.YouTubeError, "无法完整匹配"
                ):
                    await self.client.channels()
        self.response.json.return_value = [{"channel_id": _OTHER.channel_id}]
        self.assertEqual(
            [_OTHER.channel_id],
            [item.channel_id for item in await self.client.channels()],
        )

    async def test_live_only_requests_public_endpoint_and_preserves_zero(
        self,
    ) -> None:
        self.response.json.return_value = [{"concurrent_viewers": 0}]
        rows = await self.client.broadcasts(
            youtube.BroadcastKind.LIVE, channel_id=_MIKO.channel_id, limit=6
        )
        self.assertEqual(
            [youtube.Broadcast("未知频道", "未提供标题", None, 0)], rows
        )
        self.session.get.assert_called_once_with(
            "https://www.vupstats.moe/api/youtube/live",
            params={"limit": 6, "channel_id": _MIKO.channel_id},
            allow_redirects=False,
        )

    async def test_non_list_or_http_failure_is_not_an_empty_catalog(
        self,
    ) -> None:
        self.response.json.return_value = {"detail": "unexpected"}
        with self.assertRaisesRegex(youtube.YouTubeError, "格式异常"):
            await self.client.channels()
        self.response.status = 503
        with self.assertRaisesRegex(youtube.YouTubeError, "暂时不可用"):
            await self.client.channels()
