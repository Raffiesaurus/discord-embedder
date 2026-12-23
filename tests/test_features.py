"""Repost safety, opt-out, mirrors, replies and self-delete. No token required."""

from __future__ import annotations

import asyncio
import logging
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot

LINK = "https://x.com/a/status/1"
MIRRORED = "https://fixupx.com/a/status/1"


def rewrite(text: str) -> str:
    """Run the same find-and-replace the bot does, without the network."""
    pairs = [(url, bot.rewrite_resolved(url)) for url in bot.find_links(text)]
    return bot.apply_rewrites(text, [(url, new) for url, new in pairs if new])


class FakeChannel(discord.TextChannel):
    def __init__(self) -> None:
        self.id = 2


class FakeAttachment:
    filename = "pic.png"

    def __init__(self, broken: bool = False) -> None:
        self.broken = broken

    def is_spoiler(self) -> bool:
        return False

    async def to_file(self, **kwargs: object) -> str:
        if self.broken:
            raise RuntimeError("cdn down")
        return "file"


def fake_message(content: str = LINK, **overrides: object) -> SimpleNamespace:
    data = dict(
        id=1,
        content=content,
        author=SimpleNamespace(
            id=30, bot=False, display_name="Raffie", display_avatar=SimpleNamespace(url="u")
        ),
        webhook_id=None,
        guild=SimpleNamespace(id=5),
        channel=FakeChannel(),
        attachments=[],
        type=discord.MessageType.default,
        reference=None,
        delete=AsyncMock(),
    )
    data.update(overrides)
    return SimpleNamespace(**data)


class FakeResponse:
    def __init__(self, status: object) -> None:
        self.status = status

    async def __aenter__(self) -> "FakeResponse":
        if self.status is None:
            raise asyncio.TimeoutError
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class FakeSession:
    """Answers mirror checks with a status per host. None means a timeout."""

    closed = False

    def __init__(self, statuses: dict[str, object] | None = None) -> None:
        self.statuses = statuses or {}
        self.checked: list[str] = []

    def get(self, url: str, **kwargs: object) -> FakeResponse:
        host = url.split("/")[2]
        self.checked.append(host)
        return FakeResponse(self.statuses.get(host, 200))


class QuietTestCase(unittest.TestCase):
    def setUp(self) -> None:
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)


class LinkFindingTests(unittest.TestCase):
    def test_spoiler_with_tracking_stays_closed(self) -> None:
        self.assertEqual(rewrite(f"||{LINK}?s=20||"), f"||{MIRRORED}||")

    def test_bold_and_strikethrough_with_tracking_stay_closed(self) -> None:
        self.assertEqual(rewrite(f"**{LINK}?s=20**"), f"**{MIRRORED}**")
        self.assertEqual(rewrite(f"~~{LINK}?s=20~~"), f"~~{MIRRORED}~~")

    def test_trailing_underscore_is_part_of_the_link(self) -> None:
        self.assertEqual(rewrite("https://x.com/some_"), "https://fixupx.com/some_")

    def test_suppressed_and_code_links_are_left_alone(self) -> None:
        for text in (
            f"<{LINK}>",
            f"[post](<{LINK}>)",
            f"`{LINK}`",
            f"``see ` {LINK}``",
            f"```\n{LINK}\n```",
        ):
            with self.subTest(text=text):
                self.assertEqual(rewrite(text), text)

    def test_same_link_is_rewritten_only_where_not_suppressed(self) -> None:
        self.assertEqual(rewrite(f"<{LINK}> {LINK}"), f"<{LINK}> {MIRRORED}")


class MirrorTests(QuietTestCase):
    def choose(self, picker: object, session: FakeSession) -> object:
        return asyncio.run(bot.rewrite_one(LINK, session, picker))  # type: ignore[arg-type]

    def picker(self, *hosts: str, **kwargs: object) -> object:
        return bot.MirrorPicker({**bot.DEFAULT_MIRRORS, "x.com": hosts}, **kwargs)

    def test_first_mirror_is_used_when_up(self) -> None:
        self.assertEqual(
            self.choose(self.picker("a.co", "b.co"), FakeSession()), "https://a.co/a/status/1"
        )

    def test_backup_is_used_on_server_error_or_timeout(self) -> None:
        for status in (502, None):
            with self.subTest(status=status):
                self.assertEqual(
                    self.choose(self.picker("a.co", "b.co"), FakeSession({"a.co": status})),
                    "https://b.co/a/status/1",
                )

    def test_missing_post_does_not_count_as_down(self) -> None:
        self.assertEqual(
            self.choose(self.picker("a.co", "b.co"), FakeSession({"a.co": 404})),
            "https://a.co/a/status/1",
        )

    def test_first_mirror_is_used_when_all_are_down(self) -> None:
        self.assertEqual(
            self.choose(self.picker("a.co", "b.co"), FakeSession({"a.co": 502, "b.co": 502})),
            "https://a.co/a/status/1",
        )

    def test_check_is_remembered_then_repeated_after_the_ttl(self) -> None:
        now = [0.0]
        picker = self.picker("a.co", "b.co", ttl=300, clock=lambda: now[0])
        self.choose(picker, FakeSession({"a.co": 502}))
        session = FakeSession()
        self.assertEqual(self.choose(picker, session), "https://b.co/a/status/1")
        self.assertEqual(session.checked, [])
        now[0] = 301
        self.assertEqual(self.choose(picker, session), "https://a.co/a/status/1")

    def test_single_mirror_is_not_checked(self) -> None:
        session = FakeSession()
        self.choose(self.picker("a.co"), session)
        self.assertEqual(session.checked, [])

    def test_env_overrides_one_site_and_keeps_the_rest(self) -> None:
        mirrors = bot.parse_mirrors({"MIRRORS_TWITTER": " A.co, b.co ", "MIRRORS_REDDIT": ""})
        self.assertEqual(mirrors["x.com"], ("a.co", "b.co"))
        self.assertEqual(mirrors["twitter.com"], ("a.co", "b.co"))
        self.assertEqual(mirrors["reddit.com"], bot.DEFAULT_MIRRORS["reddit.com"])

    def test_env_rejects_values_that_are_not_mirrors(self) -> None:
        for raw in ("https://a.co", "a.co/", "a.co/x?y=1", "nope"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                bot.parse_mirrors({"MIRRORS_TIKTOK": raw})


class RepostTests(QuietTestCase):
    def run_message(self, message: SimpleNamespace) -> tuple[bot.Embedder, AsyncMock]:
        send = AsyncMock(return_value=SimpleNamespace(id=99))

        async def go() -> bot.Embedder:
            client = bot.Embedder(bot.RepostStore(":memory:"))
            self.addCleanup(client.reposts.close)
            client.allowed_guilds = None
            client.http_session = FakeSession()  # type: ignore[assignment]
            client._get_webhook = AsyncMock(  # type: ignore[method-assign]
                return_value=SimpleNamespace(send=send, channel_id=2)
            )
            await client._process_message(message)  # type: ignore[arg-type]
            return client

        return asyncio.run(go()), send

    def test_failed_attachment_leaves_the_original(self) -> None:
        message = fake_message(attachments=[FakeAttachment(), FakeAttachment(broken=True)])
        _, send = self.run_message(message)
        send.assert_not_called()
        message.delete.assert_not_called()

    def test_good_attachment_is_reposted_and_original_deleted(self) -> None:
        message = fake_message(attachments=[FakeAttachment()])
        _, send = self.run_message(message)
        self.assertEqual(send.call_args.kwargs["files"], ["file"])
        message.delete.assert_awaited_once()

    def test_repost_author_is_recorded(self) -> None:
        client, _ = self.run_message(fake_message())
        self.assertEqual(client.reposts.author_of(99), 30)

    def test_store_failure_still_deletes_the_original(self) -> None:
        message = fake_message()
        error = bot.sqlite3.OperationalError("disk full")
        with patch.object(bot.RepostStore, "record", side_effect=error):
            self.run_message(message)
        message.delete.assert_awaited_once()

    def test_reply_links_back(self) -> None:
        reference = SimpleNamespace(
            jump_url="https://discord.com/channels/5/2/7", resolved=None
        )
        message = fake_message(type=discord.MessageType.reply, reference=reference)
        _, send = self.run_message(message)
        self.assertEqual(
            send.call_args.kwargs["content"],
            f"-# ↪ Replying to [a message](<https://discord.com/channels/5/2/7>)\n{MIRRORED}",
        )

    def test_plain_message_has_no_reply_line(self) -> None:
        _, send = self.run_message(fake_message())
        self.assertEqual(send.call_args.kwargs["content"], MIRRORED)


class ReplyLineTests(unittest.TestCase):
    URL = "https://discord.com/channels/5/2/7"

    def test_name_is_shown_and_escaped(self) -> None:
        self.assertEqual(
            bot.reply_line("Raffie", self.URL),
            f"-# ↪ Replying to **Raffie** · [jump](<{self.URL}>)",
        )
        self.assertIn(r"\*\*x\*\*", bot.reply_line("**x**", self.URL))

    def test_line_is_dropped_when_it_would_not_fit(self) -> None:
        body = "x" * 1990
        self.assertEqual(bot.with_reply_line(body, bot.reply_line("R", self.URL)), body)


class StoreTests(unittest.TestCase):
    def test_authors_survive_a_restart(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "reposts.db")
            store = bot.RepostStore(path)
            store.record(1, 30)
            store.close()
            again = bot.RepostStore(path)
            self.assertEqual(again.author_of(1), 30)
            again.close()

    def test_forgotten_reposts_have_no_author(self) -> None:
        store = bot.RepostStore(":memory:")
        self.addCleanup(store.close)
        store.record(1, 30)
        store.record(2, 30)
        store.forget([1])
        self.assertIsNone(store.author_of(1))
        self.assertEqual(store.author_of(2), 30)


class DeleteCommandTests(QuietTestCase):
    def client(self) -> bot.Embedder:
        client = bot.Embedder(bot.RepostStore(":memory:"))
        self.addCleanup(client.reposts.close)
        return client

    def press(self, user_id: int, message: SimpleNamespace) -> str:
        interaction = SimpleNamespace(
            user=SimpleNamespace(id=user_id),
            response=SimpleNamespace(defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )

        async def go() -> None:
            client = self.client()
            client.reposts.record(99, 30)
            await client.delete_my_repost(interaction, message)  # type: ignore[arg-type]

        asyncio.run(go())
        self.assertTrue(interaction.response.defer.call_args.kwargs["ephemeral"])
        return interaction.followup.send.call_args.args[0]

    def test_author_can_delete(self) -> None:
        message = fake_message(id=99)
        self.assertEqual(self.press(30, message), "Deleted.")
        message.delete.assert_awaited_once()

    def test_someone_else_cannot(self) -> None:
        message = fake_message(id=99)
        self.assertIn("Only the person", self.press(31, message))
        message.delete.assert_not_called()

    def test_ordinary_message_is_refused(self) -> None:
        message = fake_message(id=100)
        self.assertIn("isn't a repost", self.press(30, message))
        message.delete.assert_not_called()

    def test_failure_is_reported(self) -> None:
        response = SimpleNamespace(status=403, reason="Forbidden")
        error = discord.Forbidden(response, "no")  # type: ignore[arg-type]
        message = fake_message(id=99, delete=AsyncMock(side_effect=error))
        self.assertIn("couldn't delete", self.press(30, message))

    def test_command_is_registered_for_messages(self) -> None:
        async def go() -> object:
            return self.client().tree.get_command(
                "Delete my repost", type=discord.AppCommandType.message
            )

        self.assertIsNotNone(asyncio.run(go()))

    def test_deleted_messages_are_forgotten_in_any_server(self) -> None:
        async def go() -> list[int | None]:
            client = self.client()
            for message_id in (1, 2, 3):
                client.reposts.record(message_id, 30)
            await client.on_raw_message_delete(
                SimpleNamespace(guild_id=5, message_id=1)  # type: ignore[arg-type]
            )
            await client.on_raw_bulk_message_delete(
                SimpleNamespace(guild_id=5, message_ids={2})  # type: ignore[arg-type]
            )
            return [client.reposts.author_of(i) for i in (1, 2, 3)]

        self.assertEqual(asyncio.run(go()), [None, None, 30])


if __name__ == "__main__":
    unittest.main()
