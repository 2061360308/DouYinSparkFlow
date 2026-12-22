import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from core.douyin_im import DouyinIM


class ConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.im = object.__new__(DouyinIM)
        self.im.page = Mock()
        self.im.mon = SimpleNamespace(sends=[])
        self.im._current_conv = Mock(return_value={"convId": "target"})
        self.im._msg_state = Mock(return_value={"count": 2, "lastFromMe": False})
        self.im.page.wait_for_timeout.side_effect = lambda ms: time.sleep(0.01)
        self.message = {"id": "1234", "text": "你好🔥", "from_me": True, "created_at": time.time()}
        self.before = {"count": 2, "conv_id": "target", "ids": {"1233"}, "started": time.time() - 0.1}

    def test_fixed_window_with_incoming_message_after_sent_text(self):
        self.im.read_chat_messages = Mock(return_value=[
            self.message, dict(self.message, id="1235", from_me=False)])
        result = self.im._wait_receipt(0, self.before, "你好🔥", 0.1)
        self.assertTrue(result["ok"])
        self.im.read_chat_messages.assert_called_with("target")

    def test_old_pending_incoming_or_different_messages_do_not_confirm(self):
        self.im.read_chat_messages = Mock(return_value=[
            dict(self.message, **diff) for diff in (
                {"id": "1233"}, {"id": "0"}, {"from_me": False},
                {"created_at": time.time() - 600}, {"text": "你好🔥！"})])
        self.assertFalse(self.im._wait_receipt(0, self.before, "你好🔥", 0.1)["ok"])

    def test_negative_http_wins_over_optimistic_bubble(self):
        self.im.mon.sends.append({"ok": False, "code": 9})
        self.im._msg_state.return_value = {"count": 3, "lastFromMe": True, "lastText": "你好🔥"}
        self.assertFalse(self.im._wait_receipt(0, self.before, "你好🔥", 0.1)["ok"])

    def test_no_selection_by_missing_id_or_unrelated_network_activity(self):
        self.im._input_mode = lambda: "synth"
        self.im._dom_index_of = lambda want: 0
        self.im._current_conv.return_value = {"convId": None}
        self.im._mouse_select = Mock()
        self.assertFalse(self.im._select_and_verify({"conv_id": "target"}, attempts=1))
        self.im._current_conv.return_value = {"convId": "other"}
        response = Mock(url="https://example.org/get_by_conversation")
        response.body.return_value = b"target"
        self.im._mouse_select.side_effect = lambda *args: self.im.page.on.call_args.args[1](response)
        self.assertFalse(self.im._select_and_verify({"conv_id": "target"}, attempts=1))
