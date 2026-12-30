"""Exercise the Docker console over loopback without real account data."""
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import requests

from app.paths import browser_binary
from app.web import http_host


class ConsoleLoginTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(http_host, "CONSOLE_USER", "测试账号"))
        self.enterContext(patch.object(http_host, "CONSOLE_TOKEN", "密:码 +&="))
        self.credentials = {"username": "测试账号", "password": "密:码 +&="}

        class Handler(http_host.ConsoleHandler):
            sessions = http_host.ConsoleSessions()
            events = http_host.EventBuffer()
            bridge = Mock()
            ops = Mock()
            call_lock = threading.Lock()

        self.handler = Handler
        self.server = http_host.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.client = self.enterContext(requests.Session())
        self.client.trust_env = False
        self.client.headers["Origin"] = self.url

    def login(self, **kwargs):
        return self.client.post(self.url + "/login", data=self.credentials,
                                allow_redirects=False, timeout=3, **kwargs)

    def test_native_form_and_protected_resources(self):
        for path in ("/", "/index.html", "/login"):
            response = self.client.get(self.url + path, timeout=3)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("WWW-Authenticate", response.headers)
            self.assertIn('autocomplete="username"', response.text)
            self.assertIn('autocomplete="current-password"', response.text)
            self.assertIn('method="post"', response.text)
            self.assertNotIn(self.credentials["password"], response.text)
            self.assertNotIn("window.$py", response.text)
        for endpoint in ("poll", "browser/frame?session=test", "emoji", "media"):
            response = self.client.get(self.url + "/api/" + endpoint, timeout=3)
            self.assertEqual(response.status_code, 401)
            self.assertNotIn("WWW-Authenticate", response.headers)
        for endpoint in ("input", "call", "console/reload-cron"):
            response = self.client.post(self.url + "/api/" + endpoint, json={}, timeout=3)
            self.assertEqual(response.status_code, 401)
        self.handler.bridge.call.assert_not_called()
        self.handler.ops.request_frame.assert_not_called()

    def test_wrong_password_and_cross_site_requests(self):
        response = self.client.post(self.url + "/login", data=dict(self.credentials, password="wrong"), timeout=3)
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("WWW-Authenticate", response.headers)
        self.assertIn("用户名或密码错误", response.text)
        self.assertEqual(self.login(headers={"Origin": "https://other.example"}).status_code, 403)
        self.assertFalse(self.client.cookies)
        self.assertEqual(self.login().status_code, 303)
        response = self.client.post(self.url + "/api/call", data='{"method":"test"}', timeout=3)
        self.assertEqual(response.status_code, 403)
        response = self.client.post(self.url + "/api/call", json={"method": "test"},
                                    headers={"Origin": "https://other.example"}, timeout=3)
        self.assertEqual(response.status_code, 403)
        self.handler.bridge.call.assert_not_called()

    def test_session_logout_and_no_replay(self):
        response = self.login()
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["Location"], "./")
        cookie = response.headers["Set-Cookie"]
        for attribute in ("HttpOnly", "SameSite=Strict", "Max-Age="):
            self.assertIn(attribute, cookie)
        self.assertNotIn("Secure", cookie)
        old = self.client.cookies.copy()
        self.assertEqual(self.client.get(self.url + "/api/poll", timeout=3).status_code, 200)
        self.handler.bridge.call.return_value = {"ok": True}
        res = self.client.post(self.url + "/api/call", json={"method": "test"}, timeout=3)
        self.assertEqual(res.json(), {"ok": True})
        self.assertEqual(self.client.post(self.url + "/logout", json={}, timeout=3).status_code, 200)
        self.assertFalse(self.client.cookies)
        self.client.cookies.update(old)
        self.assertEqual(self.client.get(self.url + "/api/poll", timeout=3).status_code, 401)

    def test_https_and_expiry(self):
        self.assertEqual(self.login(headers={"X-Forwarded-Proto": "https"}).status_code, 403)
        response = self.login(headers={"X-Forwarded-Proto": "https", "Host": "example.org:8443",
                                       "Origin": "https://example.org:8443"})
        self.assertIn("Secure", response.headers["Set-Cookie"])
        self.client.cookies.clear()
        self.assertEqual(self.login().status_code, 303)
        with patch.object(http_host, "monotonic", return_value=10**12):
            self.assertEqual(self.client.get(self.url + "/api/poll", timeout=3).status_code, 401)

    def test_relogin_invalidates_previous_cookie_and_malformed_forms_fail(self):
        self.assertEqual(self.login().status_code, 303)
        old = self.client.cookies.copy()
        self.assertEqual(self.login().status_code, 303)
        self.assertNotEqual(old, self.client.cookies)
        self.client.cookies.clear()
        self.client.cookies.update(old)
        self.assertEqual(self.client.get(self.url + "/api/poll", timeout=3).status_code, 401)
        for data in ({"username": "test"}, {"username": "a" * 17000, "password": "b"}):
            self.assertEqual(self.client.post(self.url + "/login", data=data, timeout=3).status_code, 400)

    @unittest.skipUnless(browser_binary().is_file(), "缺少 Chromium")
    def test_browser_login_and_session_expiry(self):
        from pathlib import Path
        from playwright.sync_api import sync_playwright

        tmp = self.enterContext(tempfile.TemporaryDirectory())
        index = Path(tmp) / "index.html"
        index.write_text("<html><head></head><body>控制台已加载</body></html>", encoding="utf-8")
        self.enterContext(patch.object(http_host, "UI_INDEX", index))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=str(browser_binary()), headless=True)
            try:
                page = browser.new_page(viewport={"width": 375, "height": 720})
                page.set_default_timeout(5000)
                page.goto(self.url)
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= 375"))
                page.get_by_label("用户名").fill(self.credentials["username"])
                page.get_by_label("密码").fill(self.credentials["password"])
                page.get_by_role("button", name="登录").click()
                page.get_by_text("控制台已加载").wait_for()
                self.assertEqual(page.evaluate("document.cookie"), "")
                page.context.clear_cookies()
                page.get_by_label("密码").wait_for()
                self.assertTrue(page.url.endswith("/login"))
            finally:
                browser.close()

    def test_explicit_basic_api_client_still_works(self):
        self.client.headers.pop("Origin")
        with patch.object(http_host, "CONSOLE_USER", "admin"), patch.object(http_host, "CONSOLE_TOKEN", "token"):
            response = self.client.get(self.url + "/api/poll", auth=("admin", "token"), timeout=3)
            self.assertEqual(response.status_code, 200)
            response = self.client.get(self.url + "/api/poll", auth=("admin", "token"),
                                       headers={"Sec-Fetch-Site": "same-origin"}, timeout=3)
            self.assertEqual(response.status_code, 401)
