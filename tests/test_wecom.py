import unittest
from unittest.mock import patch

import requests

from core.notify import send_one


class WeComTests(unittest.TestCase):
    def setUp(self):
        self.robot = {"type": "qywx_robot", "qywx_key": "secret-key"}
        self.app = {"type": "qywx_app", "qywx_corpid": "corp", "qywx_corpsecret": "secret",
                    "qywx_agentid": "123", "qywx_touser": "@all"}

    @patch("core.notify._post")
    def test_webhook_or_key(self, post):
        post.return_value.json.return_value = {"errcode": 0}
        for key in ("secret-key", "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=secret-key"):
            self.assertEqual(send_one(dict(self.robot, qywx_key=key), "通知"), (True, ""))
            self.assertEqual(post.call_args.args[0], "https://qyapi.weixin.qq.com/cgi-bin/webhook/send")
            self.assertEqual(post.call_args.kwargs["params"], {"key": "secret-key"})
            self.assertEqual(post.call_args.kwargs["json"]["text"]["content"], "通知")

    @patch("core.notify._post")
    def test_invalid_webhook(self, post):
        for key in ("https://example.org/?key=secret-key", "", "https://qyapi.weixin.qq.com/cgi-bin/webhook/send"):
            self.assertFalse(send_one(dict(self.robot, qywx_key=key), "通知")[0])
        post.assert_not_called()

    @patch("core.notify._post")
    def test_business_error_and_malformed_response(self, post):
        for body in ({"errcode": 93000, "errmsg": "secret-key"}, {}, None, {"errcode": False}):
            post.return_value.json.return_value = body
            ok, reason = send_one(self.robot, "通知")
            self.assertFalse(ok)
            self.assertNotIn("secret-key", reason)
        post.side_effect = requests.HTTPError("url?key=secret-key")
        self.assertNotIn("secret-key", send_one(self.robot, "通知")[1])

    @patch("core.notify._post")
    @patch("core.notify._get")
    def test_token_and_app_response(self, get, post):
        get.return_value.json.return_value = {"errcode": 40013, "errmsg": "secret"}
        ok, error = send_one(self.app, "通知")
        self.assertFalse(ok)
        self.assertIn("40013", error)
        self.assertNotIn("secret", error)
        post.assert_not_called()
        get.return_value.json.return_value = {"errcode": 0, "access_token": "secret"}
        for body in ({"errcode": 60020}, {"errcode": 0, "invaliduser": "a"},
                     {"errcode": 0, "unlicenseduser": "b"}):
            post.return_value.json.return_value = body
            self.assertFalse(send_one(self.app, "通知")[0])
        post.return_value.json.return_value = {"errcode": 0, "invaliduser": ""}
        self.assertTrue(send_one(self.app, "通知")[0])
        self.assertEqual(post.call_args.kwargs["json"]["msgtype"], "textcard")
        self.assertTrue(send_one(dict(self.app, qywx_media_id="m"), "通知")[0])
        self.assertEqual(post.call_args.kwargs["json"]["msgtype"], "mpnews")
