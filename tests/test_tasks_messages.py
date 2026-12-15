import unittest
from unittest.mock import MagicMock, Mock, patch

from core import im_sender

from core import tasks
from core.msg_builder import TemplateMessage


class TaskMessageTests(unittest.TestCase):
    def test_friend_context_includes_account(self):
        context = tasks._friend_context({"display": "??"}, "acc-1")
        self.assertEqual(context["account_unique_id"], "acc-1")
        self.assertEqual(context["unique_id"], "acc-1")

    def test_send_text(self):
        im = Mock()
        im.type_and_send.return_value = {"ok": True}
        result = tasks._send_one(im, {"display": "好友"}, TemplateMessage(kind="text", content="你好"))
        self.assertTrue(result["ok"])
        im.type_and_send.assert_called_once()

    def test_send_image(self):
        im = Mock()
        im.send_image.return_value = {"ok": True}
        message = TemplateMessage(kind="image", path="C:/tmp/a.png")
        result = tasks._send_one(im, {"display": "好友"}, message)
        self.assertTrue(result["ok"])
        im.send_image.assert_called_once_with("C:/tmp/a.png")

    def test_send_video(self):
        im = Mock()
        im.share_video_to_friend.return_value = {"ok": True}
        message = TemplateMessage(kind="video", url="https://example.com/v")
        result = tasks._send_one(im, {"display": "好友"}, message)
        self.assertTrue(result["ok"])
        im.share_video_to_friend.assert_called_once_with("https://example.com/v", "好友")

    def test_send_video_without_url_is_not_sent(self):
        im = Mock()
        for source in ("", "other"):
            result = tasks._send_one(im, {"display": "好友"}, TemplateMessage(kind="video", video_type=source))
            self.assertFalse(result["ok"])
        im.share_video_to_friend.assert_not_called()

    def test_random_video_sources(self):
        for source in ("hot", "liked"):
            im = Mock()
            message = TemplateMessage(kind="video", video_type=source)
            tasks._send_one(im, {"display": "好友"}, message)
            im.share_video_to_friend.assert_called_once_with("", "好友", source=source)

    def test_send_video_with_filter_tags(self):
        im = Mock()
        im.share_video_to_friend.return_value = {"ok": True}
        message = TemplateMessage(kind="video", video_type="liked", tags=["猫", "狗"])
        tasks._send_one(im, {"display": "好友"}, message)
        im.share_video_to_friend.assert_called_once_with(
            "", "好友", source="liked", tags=["猫", "狗"]
        )

    @patch("core.im_sender.random.choice", side_effect=lambda candidates: candidates[0])
    def test_random_video_filters_selected_source_by_tags(self, choose):
        items = [
            {"url": "https://www.douyin.com/video/1", "title": "猫咪日常"},
            {"url": "https://www.douyin.com/video/2", "title": "成都美食"},
        ]
        page = Mock()
        with patch("core.video_pool.collect_likes", return_value=items) as likes, patch(
            "core.video_pool.collect_hot"
        ) as hot:
            result = im_sender._random_video(page, "liked", 1, tags=["猫"])
        self.assertEqual(result, "https://www.douyin.com/video/1")
        likes.assert_called_once()
        hot.assert_not_called()
        choose.assert_called_once_with([items[0]])

    @patch("core.im_sender.random.choice", side_effect=lambda candidates: candidates[0])
    def test_hot_deduplicates_and_filters_links(self, choose):
        page = Mock()
        video = "https://www.douyin.com/video/"
        page.locator.return_value.evaluate_all.side_effect = [
            [video + "1", video + "1?from=hot", "https://example.com/video/2"],
            [video + "3", video + "unknown"],
        ]
        self.assertEqual(im_sender._random_video(page, "hot", 1), video + "1")
        self.assertEqual(page.goto.call_args.args[0], "https://www.douyin.com/hot")
        choose.assert_called_once_with([video + "1", video + "3"])

    def test_liked_only_uses_current_accounts_liked_videos(self):
        page = MagicMock()
        response = page.expect_response.return_value.__enter__.return_value.value
        response.json.return_value = {"aweme_list": [
            {"aweme_id": "123", "video": {"duration": 5}},
            {"aweme_id": "456", "video": {"duration": 5}, "images": [{}]},
        ]}
        self.assertEqual(im_sender._random_video(page, "liked", 1), "https://www.douyin.com/video/123")
        self.assertEqual(page.goto.call_args.args[0], "https://www.douyin.com/user/self?showTab=like")
        page.locator.assert_not_called()

    @patch("core.im_sender._open_share_panel")
    def test_empty_likes_do_not_share_another_source(self, open_panel):
        im = MagicMock()
        page = im.page.context.new_page.return_value
        response = page.expect_response.return_value.__enter__.return_value.value
        response.json.return_value = {"aweme_list": []}
        result = im_sender.share_video_to_friend(im, "", "好友", source="liked")
        self.assertEqual(result["delivery_state"], "not_sent")
        open_panel.assert_not_called()
        page.close.assert_called_once()

    @patch("core.im_sender._find_share_recipient")
    @patch("core.im_sender._open_share_panel")
    @patch("core.im_sender._share_to_friend", return_value="toast")
    def test_fixed_video_and_short_link(self, share, open_panel, find_friend):
        im = Mock()
        page = im.page.context.new_page.return_value
        page.url = "https://www.douyin.com/video/123"
        for url in (page.url, "https://v.douyin.com/abc/"):
            self.assertTrue(im_sender.share_video_to_friend(im, url, "好友")["ok"])
            self.assertEqual(page.goto.call_args.args[0], url)
        self.assertFalse(im_sender.share_video_to_friend(im, "https://example.com/video/1", "好友")["ok"])
        self.assertEqual(share.call_count, 2)

    @patch("core.im_sender._find_share_recipient")
    @patch("core.im_sender._open_share_panel")
    @patch("core.im_sender._share_to_friend")
    def test_changed_video_cancels_before_click(self, share, open_panel, find_friend):
        im = Mock()
        page = im.page.context.new_page.return_value
        page.url = "https://www.douyin.com/video/123"
        find_friend.side_effect = lambda *_: setattr(page, "url", "https://www.douyin.com/video/456")
        result = im_sender.share_video_to_friend(im, page.url, "好友")
        self.assertEqual(result["delivery_state"], "not_sent")
        self.assertIn("已切换", result["reason"])
        share.assert_not_called()
        page.close.assert_called_once()

    def test_send_sticker(self):
        im = Mock()
        im.send_sticker.return_value = {"ok": True}
        message = TemplateMessage(
            kind="sticker",
            content="续火花",
            meta={"category": "", "accessible_name": "续火花", "fallback_index": None},
        )
        result = tasks._send_one(im, {"display": "好友"}, message)
        self.assertTrue(result["ok"])
        sticker = im.send_sticker.call_args.args[0]
        self.assertEqual(sticker.name, "续火花")


if __name__ == "__main__":
    unittest.main()
