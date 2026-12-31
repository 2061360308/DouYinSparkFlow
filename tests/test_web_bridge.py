"""app 网页界面：桥（bridge）与业务层（service）的单元测试。

桥测试不依赖浏览器；service 测试把 .env 与 local.json 都指到临时目录，
绝不碰仓库里真实的配置。
"""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

# 默认关闭真实系统任务注册（不同发现方式下 tests/__init__.py 未必生效）
os.environ.setdefault("SCHEDULER_BACKEND", "noop")
os.environ.setdefault("APP_SCHEDULE_AUTOREGISTER", "0")

from app.config import profile_store, settings
from app.errors import AppError
from app.web.bridge import Bridge
from app.web.service import Service


class BridgeTests(unittest.TestCase):
    def test_desktop_binding_requires_original_main_frame(self):
        from app.web.host import _bind_ui

        url = "file:///Applications/Test.app/index.html"
        page = mock.Mock(url=url)
        bridge = mock.Mock()
        trusted = _bind_ui(page, bridge, url)
        dispatch = page.expose_binding.call_args.args[1]
        self.assertIn("error", dispatch({"frame": mock.Mock()}, "ping"))
        page.url = "https://example.invalid/"
        self.assertFalse(trusted())
        self.assertIn("error", dispatch({"frame": page.main_frame}, "ping"))
        bridge.call.assert_not_called()
        page.url = url + "#summary"
        dispatch({"frame": page.main_frame}, "ping")
        bridge.call.assert_called_once_with("ping", None)

    def test_call_dispatches_to_registered_handler(self):
        bridge = Bridge()
        bridge.register_all(add=lambda p: {"sum": p["a"] + p["b"]})
        result = bridge.call("add", {"a": 1, "b": 2})
        self.assertEqual(result, {"sum": 3})

    def test_unknown_method_returns_error(self):
        bridge = Bridge()
        result = bridge.call("nope", None)
        self.assertIn("error", result)
        self.assertIn("nope", result["error"])

    def test_handler_exception_wrapped(self):
        bridge = Bridge()

        def boom(_payload):
            raise RuntimeError("炸了")

        bridge.register_all(boom=boom)
        result = bridge.call("boom", None)
        self.assertIn("RuntimeError", result["error"])
        self.assertIn("炸了", result["error"])

    def test_non_json_safe_return_rejected(self):
        bridge = Bridge()
        bridge.register_all(bad=lambda _p: {"data": object()})
        result = bridge.call("bad", None)
        self.assertIn("error", result)

    def test_emit_and_drain(self):
        bridge = Bridge()
        bridge.emit("progress", {"done": 1})
        bridge.emit("done", {"ok": True})
        self.assertEqual(
            bridge.drain(),
            [("progress", {"done": 1}), ("done", {"ok": True})],
        )
        self.assertEqual(bridge.drain(), [])

    def test_emit_is_thread_safe(self):
        bridge = Bridge()
        threads = [
            threading.Thread(target=lambda: [bridge.emit("tick", i) for i in range(50)])
            for _ in range(4)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(bridge.drain()), 200)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env_file = self.root / ".env"
        # 把 local.json 指到临时目录，别写进仓库
        self._settings_backup = settings.SETTINGS_FILE
        settings.SETTINGS_FILE = self.root / "local.json"
        # profiles.json 同样指到临时目录，避免测试污染真实账号
        self._profiles_backup = profile_store.INDEX_FILE
        profile_store.INDEX_FILE = self.root / "profiles.json"
        self.service = Service(self.env_file)

    def tearDown(self):
        settings.SETTINGS_FILE = self._settings_backup
        profile_store.INDEX_FILE = self._profiles_backup
        self.tmp.cleanup()

    def test_get_config_returns_defaults_when_no_env(self):
        data = self.service.get_config()
        self.assertEqual(data["config"]["run_time"], "09:00:00")
        self.assertEqual(data["config"]["accounts"], [])
        self.assertEqual(data["env_path"], str(self.env_file))
        self.assertIn("tz_options", data["options"])
        self.assertNotIn("hitokoto_types", data["config"])
        self.assertNotIn("hitokoto_options", data["options"])

    def test_save_then_load_roundtrip(self):
        payload = {
            "config": {
                "proxy_address": "http://127.0.0.1:7890",
                "run_time": "10:20:30",
                "tz": "Asia/Tokyo",
                "message_template": "第一行\n第二行",
                "browser_action_timeout": 30,
                "im_scan_timeout": 300,
                "im_ready_timeout": 50,
                "friend_list_wait_time": 5,
                "im_max_steps": 100,
                "task_retry_times": 3,
                "log_level": "Info",
                "accounts": [
                    {
                        "username": "盖瑞",
                        "unique_id": "abc_123",
                        "cookies": "[{\"name\":\"sessionid\"}]",
                        "targets": ["托尼"],
                        "profile_folder": "",
                        "fingerprint": "",
                    }
                ],
            },
            "proxy": {"enabled": True, "tunnel": "wss://x:443?path=/ws", "user": "u", "password": "p"},
        }
        result = self.service.save_config(payload)
        self.assertIn("saved_at", result)

        reloaded = Service(self.env_file).get_config()
        config = reloaded["config"]
        self.assertEqual(config["run_time"], "10:20:30")
        self.assertEqual(config["message_template"], "第一行\n第二行")
        self.assertEqual(config["accounts"][0]["unique_id"], "abc_123")
        self.assertEqual(config["accounts"][0]["cookies"], '[{"name":"sessionid"}]')
        # 写盘后键名是 COOKIES_ABC_123
        env_text = self.env_file.read_text(encoding="utf-8")
        self.assertIn("COOKIES_ABC_123", env_text)
        # 代理进了 local.json，不污染 .env
        self.assertNotIn("tunnel", env_text)
        self.assertEqual(settings.proxy_config()["user"], "u")

    def test_get_config_reflects_fresh_conversations(self):
        """拉完会话列表后 get_config 要返回新名单（浏览器线程直接写 profiles.json）。"""
        self.service.save_config(
            {
                "config": {
                    "run_time": "09:00:00",
                    "tz": "Asia/Shanghai",
                    "message_template": "x",
                    "accounts": [
                        {"username": "a", "unique_id": "AAA", "cookies": "[1]", "targets": []}
                    ],
                }
            }
        )
        profile_store.bind("AAA", "pabc", fingerprint="12345")
        profile_store.set_conversations("AAA", ["甲", "乙"], folder="pabc")

        data = self.service.get_config()
        self.assertEqual(data["config"]["accounts"][0]["conversations"], ["甲", "乙"])

    def test_orphan_after_account_removed(self):
        payload = {
            "config": {
                "run_time": "09:00:00",
                "tz": "Asia/Shanghai",
                "message_template": "x",
                "accounts": [
                    {"username": "a", "unique_id": "AAA", "cookies": "[1]", "targets": ["t"]}
                ],
            }
        }
        self.service.save_config(payload)
        # 换掉抖音号 → 旧 COOKIES_AAA 变成孤儿
        payload2 = {
            "config": {
                "run_time": "09:00:00",
                "tz": "Asia/Shanghai",
                "message_template": "x",
                "accounts": [
                    {"username": "a", "unique_id": "BBB", "cookies": "[1]", "targets": ["t"]}
                ],
            }
        }
        data = self.service.save_config(payload2)
        self.assertIn("COOKIES_AAA", data["orphans"])
        cleaned = self.service.clean_orphans()
        self.assertEqual(cleaned["removed"], 1)

    def test_open_external_url_requires_url(self):
        with self.assertRaises(AppError):
            self.service.open_external_url({})

    def test_open_external_url_opens_system_browser(self):
        from unittest import mock

        with mock.patch("webbrowser.open", return_value=True) as open_url:
            result = self.service.open_external_url({"url": "https://example.com"})
        self.assertTrue(result["ok"])
        open_url.assert_called_once_with("https://example.com")

    def _save_template_test_account(self, cookies='[{"name":"sessionid","value":"x","sameSite":"Lax"}]'):
        self.service.save_config({
            "config": {
                "accounts": [{
                    "username": "盖瑞",
                    "unique_id": "abc_123",
                    "cookies": cookies,
                    "targets": ["旧好友"],
                    "fingerprint": "fp1",
                }],
            },
        })

    def test_message_template_preview_injects_news_and_weather_placeholders(self):
        with mock.patch(
            "utils.news.requests.get",
            side_effect=AssertionError("不应请求新闻"),
        ), mock.patch(
            "utils.weather.requests.get",
            side_effect=AssertionError("不应请求天气"),
        ):
            result = self.service.message_template_preview({
                "template": '{{ news(limit=2) }}\n{{ weather("北京") }}',
            })
        text = result["messages"][0]["text"]
        self.assertIn("正在加载热点新闻", text)
        self.assertIn("正在加载天气", text)
        parts = result["messages"][0]["parts"]
        self.assertTrue(all(part.get("network") for part in parts if part["type"] == "expr"))

    def test_message_template_test_send_validates_input(self):
        self._save_template_test_account()
        with self.assertRaisesRegex(AppError, "请选择账号"):
            self.service.message_template_test_send({"friend": "托尼", "template": "x"})
        with self.assertRaisesRegex(AppError, "请选择好友"):
            self.service.message_template_test_send({"unique_id": "abc_123", "template": "x"})
        with self.assertRaisesRegex(AppError, "消息模板为空"):
            self.service.message_template_test_send({
                "unique_id": "abc_123", "friend": "托尼", "template": "  ",
            })
        with self.assertRaisesRegex(AppError, "未找到账号"):
            self.service.message_template_test_send({
                "unique_id": "nobody", "friend": "托尼", "template": "x",
            })
        self._save_template_test_account(cookies="not-json")
        with self.assertRaisesRegex(AppError, "Cookies 不是合法 JSON"):
            self.service.message_template_test_send({
                "unique_id": "abc_123", "friend": "托尼", "template": "x",
            })

    def test_message_template_test_send_runs_selected_friend_with_current_template(self):
        self._save_template_test_account()
        done = threading.Event()
        events = []
        self.service.test_send_event = lambda payload: (events.append(payload), done.set())
        browser = mock.MagicMock()
        result_value = {
            "ok": True, "sent_ok": 1, "sent_fail": 0,
            "sent_uncertain": 0, "missing": [],
        }
        with mock.patch("core.tasks.get_browser", return_value=browser) as get_browser, \
             mock.patch("core.tasks.do_user_task", return_value=result_value) as do_task:
            res = self.service.message_template_test_send({
                "unique_id": "abc_123", "friend": "托尼", "template": "当前模板",
            })
            self.assertTrue(res["started"])
            self.assertTrue(done.wait(5))
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["ok"])
        self.assertIn("测试消息已发送给「托尼」", events[0]["message"])
        self.assertEqual(events[0]["username"], "盖瑞")
        self.assertEqual(events[0]["friend"], "托尼")
        get_browser.assert_called_once_with("fp1")
        browser.close.assert_called_once()
        args, kwargs = do_task.call_args
        self.assertIs(args[0], browser)
        self.assertEqual(args[1], "盖瑞")
        self.assertEqual(args[2], [{"name": "sessionid", "value": "x"}])
        self.assertEqual(args[3], ["托尼"])
        self.assertEqual(kwargs["unique_id"], "abc_123")
        self.assertEqual(kwargs["fingerprint"], "fp1")
        self.assertEqual(kwargs["message_template"], "当前模板")

    def test_message_template_test_send_reports_missing_friend_and_blocks_concurrency(self):
        self._save_template_test_account()
        entered = threading.Event()
        release = threading.Event()
        done = threading.Event()
        events = []
        self.service.test_send_event = lambda payload: (events.append(payload), done.set())

        def slow_task(*_args, **_kwargs):
            entered.set()
            release.wait(5)
            return {
                "ok": True, "sent_ok": 0, "sent_fail": 0,
                "sent_uncertain": 0, "missing": ["托尼"],
            }

        with mock.patch("core.tasks.get_browser", return_value=mock.MagicMock()), \
             mock.patch("core.tasks.do_user_task", side_effect=slow_task):
            first = self.service.message_template_test_send({
                "unique_id": "abc_123", "friend": "托尼", "template": "x",
            })
            self.assertTrue(first["started"])
            self.assertTrue(entered.wait(5))
            with self.assertRaisesRegex(AppError, "已有测试发送任务"):
                self.service.message_template_test_send({
                    "unique_id": "abc_123", "friend": "托尼", "template": "x",
                })
            release.set()
            self.assertTrue(done.wait(5))
        self.assertFalse(events[0]["ok"])
        self.assertIn("未找到好友", events[0]["message"])


if __name__ == "__main__":
    unittest.main()