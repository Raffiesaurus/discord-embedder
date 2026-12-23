"""Facebook, Twitch, Bilibili, Pixiv, Tumblr, Threads and Pinterest links."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot

REWRITES = {
    # Facebook
    "https://www.facebook.com/reel/588109690402315": "https://facebed.com/reel/588109690402315",
    "https://www.facebook.com/share/r/18vYCb7kCD/?mibextid=x": "https://facebed.com/share/r/18vYCb7kCD",
    "https://m.facebook.com/OkGo/videos/271051965695290/": "https://facebed.com/OkGo/videos/271051965695290",
    "https://www.facebook.com/page/posts/some-title/1222/": "https://facebed.com/page/posts/some-title/1222",
    "https://www.facebook.com/groups/149/posts/179/": "https://facebed.com/groups/149/posts/179",
    "https://www.facebook.com/watch/?v=148&ref=sharing": "https://facebed.com/watch/?v=148",
    "https://www.facebook.com/story.php?story_fbid=45&id=10&m=1": "https://facebed.com/story.php?story_fbid=45&id=10",
    # Twitch
    "https://www.twitch.tv/someone/clip/DullGull-rNt4tMjjUM_lH_Dm?tt_medium=clips_api":
        "https://fxtwitch.seria.moe/clip/DullGull-rNt4tMjjUM_lH_Dm",
    "https://clips.twitch.tv/GoodGoodWaffleTwitchRaid": "https://fxtwitch.seria.moe/clip/GoodGoodWaffleTwitchRaid",
    "https://m.twitch.tv/clip/GoodGoodWaffleTwitchRaid": "https://fxtwitch.seria.moe/clip/GoodGoodWaffleTwitchRaid",
    # Bilibili
    "https://www.bilibili.com/en/video/BV1VxU8zmEXE/?share_source=copy_web":
        "https://vxbilibili.com/en/video/BV1VxU8zmEXE",
    "https://m.bilibili.com/video/BV1VxU8zmEXE?p=2&spm=1": "https://vxbilibili.com/video/BV1VxU8zmEXE?p=2",
    # Pixiv
    "https://www.pixiv.net/en/artworks/153515767": "https://phixiv.net/en/artworks/153515767",
    "https://www.pixiv.net/artworks/153515767": "https://phixiv.net/artworks/153515767",
    # Tumblr
    "https://www.tumblr.com/dwgif/836772136754495488/doctor-who-turn-left-411?source=share":
        "https://txtumblr.com/dwgif/836772136754495488",
    "https://changes.tumblr.com/post/817972810553196544/slug": "https://txtumblr.com/changes/817972810553196544",
    # Threads
    "https://www.threads.com/share/EN2SZOQDA": "https://vxthreads.com/share/EN2SZOQDA",
    "https://www.threads.net/@some.one/post/Cu03l_wL-5L?xmt=abc": "https://vxthreads.com/@some.one/post/Cu03l_wL-5L",
    # Pinterest
    "https://uk.pinterest.com/pin/1003176885760982188/sent/?invite_code=secret":
        "https://pinterestez.com/pin/1003176885760982188",
    "https://www.pinterest.co.uk/pin/cute-cat--1003176885760982188/":
        "https://pinterestez.com/pin/1003176885760982188",
}

LEFT_ALONE = (
    "https://www.facebook.com/zuck",
    "https://www.facebook.com/marketplace/item/28665552163055050/",
    "https://www.facebook.com/events/123456/",
    "https://www.facebook.com/watch/",
    "https://www.twitch.tv/someone",
    "https://www.twitch.tv/videos/123456789",
    "https://www.bilibili.com/",
    "https://space.bilibili.com/12345",
    "https://www.pixiv.net/en/users/12345",
    "https://www.tumblr.com/dwgif",
    "https://dwgif.tumblr.com/",
    "https://www.threads.com/@zuck",
    "https://www.pinterest.com/someone/some-board/",
    "https://notpinterest.com/pin/123456",
    "https://pin.it/3qX2TvI3y",
)


class SiteRewriteTests(unittest.TestCase):
    def test_posts_go_to_their_mirror(self) -> None:
        for url, expected in REWRITES.items():
            with self.subTest(url=url):
                self.assertEqual(bot.rewrite_resolved(url), expected)

    def test_everything_else_is_left_alone(self) -> None:
        for url in LEFT_ALONE:
            with self.subTest(url=url):
                self.assertIsNone(bot.rewrite_resolved(url))

    def test_default_mirrors_are_not_rewritten_again(self) -> None:
        for hosts in bot.DEFAULT_MIRRORS.values():
            for host in hosts:
                with self.subTest(host=host):
                    self.assertIsNone(bot.pick_source(host.split("/")[0]))

    def test_mirror_can_live_under_a_path(self) -> None:
        self.assertEqual(
            bot.rewrite_resolved("https://clips.twitch.tv/GoodGoodWaffleTwitchRaid", "mbedfx.app/tw"),
            "https://mbedfx.app/tw/clip/GoodGoodWaffleTwitchRaid",
        )

    def test_fxbilibili_gets_no_language_prefix(self) -> None:
        self.assertEqual(
            bot.rewrite_resolved(
                "https://www.bilibili.com/en/video/BV1VxU8zmEXE", "fxbilibili.seria.moe"
            ),
            "https://fxbilibili.seria.moe/video/BV1VxU8zmEXE",
        )


class RecordingSession:
    """Follows every link to final_url and records mirror check timeouts."""

    def __init__(self, final_url: str = "") -> None:
        self.final_url = final_url
        self.timeouts: list[float] = []

    def head(self, url: str, **kwargs: object) -> "RecordingSession":
        return self

    def get(self, url: str, **kwargs: object) -> "RecordingSession":
        self.timeouts.append(kwargs["timeout"].total)  # type: ignore[attr-defined]
        return self

    async def __aenter__(self) -> SimpleNamespace:
        return SimpleNamespace(url=self.final_url, status=200)

    async def __aexit__(self, *args: object) -> None:
        return None


class SiteNetworkTests(unittest.TestCase):
    def test_pinterest_short_link_is_followed_without_the_invite_code(self) -> None:
        session = RecordingSession(
            "https://uk.pinterest.com/pin/1003176885760982188/sent/?invite_code=secret"
        )
        self.assertTrue(bot.needs_resolve("https://pin.it/3qX2TvI3y"))
        result = asyncio.run(bot.rewrite_one("https://pin.it/3qX2TvI3y", session))  # type: ignore[arg-type]
        self.assertEqual(result, "https://pinterestez.com/pin/1003176885760982188")

    def test_facebook_mirrors_get_longer_to_answer(self) -> None:
        def check(url: str) -> float:
            session = RecordingSession()
            picker = bot.MirrorPicker(bot.DEFAULT_MIRRORS)
            asyncio.run(bot.rewrite_one(url, session, picker))  # type: ignore[arg-type]
            return session.timeouts[0]

        self.assertGreater(
            check("https://www.facebook.com/reel/588109690402315"),
            check("https://x.com/a/status/1"),
        )


class SiteConfigTests(unittest.TestCase):
    def test_every_site_can_be_set_from_env(self) -> None:
        configurable = {source for sources in bot.MIRROR_ENV.values() for source in sources}
        self.assertEqual(configurable, set(bot.DEFAULT_MIRRORS))

    def test_env_accepts_a_mirror_under_a_path(self) -> None:
        mirrors = bot.parse_mirrors({"MIRRORS_TWITCH": "mbedfx.app/tw"})
        self.assertEqual(mirrors["twitch.tv"], ("mbedfx.app/tw",))


if __name__ == "__main__":
    unittest.main()
