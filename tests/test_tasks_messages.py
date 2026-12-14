import unittest
from unittest.mock import Mock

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
        result = tasks._send_one(im, {"display": "好友"}, TemplateMessage(kind="video"))
        self.assertFalse(result["ok"])
        im.share_video_to_friend.assert_not_called()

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
