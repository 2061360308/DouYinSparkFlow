"""Docker/web HTTP 控制台。

把桌面端 app 的 Vue 界面和 ``app/web/bridge.py`` 暴露成 HTTP：

    GET  /                    登录表单或注入 bridge shim 的 index.html
    POST /login               验证用户名和密码，签发会话
    POST /logout              注销当前会话
    POST /api/call            {method, payload} -> bridge.call
    GET  /api/poll?since=N    事件增量（登录进度、日志、browser_event 等）
    GET  /api/browser/frame   当前登录会话最新截图（base64 JPEG + viewport）
    POST /api/input           鼠标/键盘事件转发给 Playwright

网页表单登录后使用服务端会话。API 仍接受脚本显式发送的 Basic 凭据。
"""

from __future__ import annotations

import base64
import hmac
import json
import mimetypes
import os
import secrets
import signal
import threading
import time
from collections import deque
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import monotonic
from urllib.parse import parse_qs, urlparse

from app.paths import APP_DIR, FROZEN, resource_dir
from app.web.bridge import Bridge
from app.web.service import make_bridge
from core.emoji import find_default, find_dynamic

CONSOLE_HOST = os.getenv("CONSOLE_HOST", "0.0.0.0")
CONSOLE_PORT = int(os.getenv("CONSOLE_PORT") or "8080")
CONSOLE_USER = os.getenv("CONSOLE_USER", "admin")
CONSOLE_TOKEN = os.getenv("CONSOLE_TOKEN", "").strip()
LOGIN_PAGE = Path(__file__).with_name("login.html")
SESSION_COOKIE = "spark_console_session"
SESSION_TTL = 12 * 60 * 60
UI_INDEX = Path(__file__).resolve().parent / "dist" / "index.html"
if FROZEN and (resource_dir() / "web-console" / "index.html").is_file():
    LOGIN_PAGE = resource_dir() / "web-console" / "login.html"
    UI_INDEX = resource_dir() / "web-console" / "index.html"

_BRIDGE_SHIM = r"""
<script>
(function () {
  var pending = [];
  var pyOn = null;
  function flush() {
    if (!pyOn) return;
    while (pending.length) {
      var m = pending.shift();
      try { pyOn(m.event, m.data); } catch (e) {}
    }
  }
  Object.defineProperty(window, "__pyOn", {
    configurable: true,
    get: function () { return pyOn; },
    set: function (fn) { pyOn = fn; flush(); }
  });
  function checkSession(r) {
    if (r.status === 401) {
      window.location.replace("./login");
      throw new Error("登录已过期");
    }
    return r;
  }
  window.$py = function (method, payload) {
    return fetch("api/call", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ method: method, payload: payload === undefined ? null : payload })
    }).then(checkSession).then(function (r) { return r.json(); });
  };
  var seq = 0;
  function poll() {
    fetch("api/poll?since=" + seq, { cache: "no-store", credentials: "same-origin" })
      .then(checkSession)
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        if (typeof d.seq === "number") seq = d.seq;
        (d.events || []).forEach(function (m) {
          if (pyOn) pyOn(m.event, m.data);
          else pending.push(m);
        });
      })
      .catch(function () {})
      .then(function () { setTimeout(poll, 500); });
  }
  poll();
})();
</script>
"""


class EventBuffer:
    """小环形缓冲：/api/poll 按 seq 返回增量。"""

    def __init__(self, maxlen: int = 1000) -> None:
        self._items: deque = deque(maxlen=maxlen)
        self._seq = 0
        self._lock = threading.Lock()

    def push(self, event, data) -> None:
        with self._lock:
            self._seq += 1
            self._items.append((self._seq, event, data))

    def since(self, seq: int):
        with self._lock:
            items = [(n, e, d) for (n, e, d) in self._items if n > seq]
            return self._seq, items


class ConsoleSessions:
    """单进程内存会话，重启后全部失效。"""

    def __init__(self):
        self._expires = {}
        self._lock = threading.Lock()

    def create(self, previous):
        token = secrets.token_urlsafe(32)
        with self._lock:
            now = monotonic()
            self._expires.pop(previous, None)
            self._expires = {k: v for k, v in self._expires.items() if v > now}
            if len(self._expires) >= 128:
                self._expires.pop(next(iter(self._expires)))
            self._expires[token] = now + SESSION_TTL
        return token

    def valid(self, token):
        with self._lock:
            if self._expires.get(token, 0) > monotonic():
                return True
            self._expires.pop(token, None)
            return False

    def revoke(self, token):
        with self._lock:
            self._expires.pop(token, None)


class ConsoleHandler(BaseHTTPRequestHandler):
    server_version = "DouyinSparkFlowConsole/1.0"
    # 轮询请求复用连接；所有响应都已设置 Content-Length
    protocol_version = "HTTP/1.1"

    # 这些由 serve() 注入到 handler 类上
    bridge: Bridge
    ops: object
    events: EventBuffer
    call_lock: threading.Lock
    sessions: ConsoleSessions

    def log_message(self, fmt, *args):  # noqa: A003 - stdlib signature
        # 不打印每个请求，避免轮询刷屏
        return

    # -- 基础响应 -----------------------------------------------------------
    def _send(self, code: int, body: bytes, content_type: str, *, headers=None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _session_id(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        item = cookies.get(SESSION_COOKIE)
        return item.value if item else ""

    def _cookie(self, token):
        # 省略 Domain 和 Path，限定到当前主机和控制台所在的目录。
        secure = (self.headers.get("X-Forwarded-Proto", "").lower() == "https"
                  or self.headers.get("Origin", "").startswith("https://"))
        return (f"{SESSION_COOKIE}={token}; HttpOnly; SameSite=Strict; "
                f"Max-Age={SESSION_TTL if token else 0}" + ("; Secure" if secure else ""))

    def _login_page(self, code=200, error=""):
        html = LOGIN_PAGE.read_text(encoding="utf-8").replace("<!--login-error-->", error)
        self._send(code, html.encode(), "text/html; charset=utf-8", headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'",
        })

    def _same_origin(self):
        # 新版浏览器提供 Fetch Metadata，旧浏览器和反代部署按外部 Host 校验。
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin"):
            return False
        host = self.headers.get("Host", "").lower()
        origin = self.headers.get("Origin", "").lower()
        proto = self.headers.get("X-Forwarded-Proto", "").lower()
        if proto in ("http", "https"):
            return bool(host) and origin == f"{proto}://{host}"
        return bool(host) and origin in ("http://" + host, "https://" + host)

    def _login(self):
        self.close_connection = True
        if not self._same_origin() or self.headers.get_content_type() != "application/x-www-form-urlencoded":
            self._json(403, {"error": "仅接受同源登录表单"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16384:
                raise ValueError
            form = parse_qs(self.rfile.read(size).decode(), max_num_fields=8, errors="strict")
            username, = form["username"]
            password, = form["password"]
        except (ValueError, KeyError):
            self._login_page(400, "请填写用户名和密码")
            return
        user_ok = hmac.compare_digest(username.encode(), CONSOLE_USER.encode())
        password_ok = hmac.compare_digest(password.encode(), CONSOLE_TOKEN.encode())
        if not (CONSOLE_TOKEN and user_ok and password_ok):
            self._login_page(401, "用户名或密码错误，请重试")
            return
        token = self.sessions.create(self._session_id())
        self._send(303, b"", "text/plain", headers={"Location": "./", "Set-Cookie": self._cookie(token)})

    def _authorized(self) -> bool:
        """兼容显式鉴权的脚本，浏览器不能依赖缓存的 Basic 凭据绕过退出。"""
        if "Origin" in self.headers or "Sec-Fetch-Site" in self.headers:
            return False
        header = self.headers.get("Authorization") or ""
        if not CONSOLE_TOKEN or not header.startswith("Basic "):
            return False
        try:
            raw = base64.b64decode(header[6:].strip(), validate=True)
        except ValueError:
            return False
        expected = f"{CONSOLE_USER}:{CONSOLE_TOKEN}".encode("utf-8")
        return hmac.compare_digest(raw, expected)

    def _require_auth(self) -> bool:
        if self._authorized():
            return True
        if not self.sessions.valid(self._session_id()):
            self.close_connection = True
            self._json(401, {"error": "请登录控制台"})
            return False
        # Cookie 会被浏览器自动携带。拒绝跨站提交及伪装成 JSON 的普通表单。
        if self.command == "POST" and (
            not self._same_origin() or self.headers.get_content_type() != "application/json"
        ):
            self.close_connection = True
            self._json(403, {"error": "仅接受同源 JSON 请求"})
            return False
        return True

    def _query(self) -> dict:
        return parse_qs(urlparse(self.path).query)

    def _body_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    # -- GET ---------------------------------------------------------------
    def do_GET(self):  # noqa: N802 - stdlib
        path = urlparse(self.path).path
        if path in ("/", "/index.html", "/login"):
            if self.sessions.valid(self._session_id()):
                self._serve_index()
            else:
                self._login_page()
            return
        if not self._require_auth():
            return
        if path == "/api/poll":
            since = 0
            try:
                since = int((self._query().get("since") or ["0"])[0])
            except (TypeError, ValueError):
                since = 0
            seq, items = self.events.since(since)
            self._json(200, {
                "seq": seq,
                "events": [{"event": e, "data": d} for (_n, e, d) in items],
            })
        elif path == "/api/browser/frame":
            session = (self._query().get("session") or [""])[0]
            frame = self.ops.request_frame(session) if session else {}
            if not frame or not frame.get("jpeg"):
                self._json(200, {"seq": 0, "width": 0, "height": 0, "image": ""})
                return
            self._json(200, {
                "seq": frame.get("seq", 0),
                "width": frame.get("width", 0),
                "height": frame.get("height", 0),
                "image": base64.b64encode(frame["jpeg"]).decode("ascii"),
            })
        elif path == "/api/emoji":
            query = self._query()
            kind = str((query.get("kind") or ["default"])[0])
            name = str((query.get("name") or [""])[0])
            target = find_dynamic(name) if kind == "dynamic" else find_default(name)
            if target is None:
                self._send(404, b"emoji not found", "text/plain; charset=utf-8")
                return
            self._serve_file(target)
        elif path == "/api/media":
            query = self._query()
            folder = str((query.get("dir") or [""])[0])
            name = str((query.get("name") or [""])[0])
            if folder not in ("message_media", "media_cache") or not name:
                self._send(400, b"bad media request", "text/plain; charset=utf-8")
                return
            base = (APP_DIR / folder).resolve()
            target = (base / Path(name).name).resolve()
            try:
                target.relative_to(base)
            except ValueError:
                self._send(400, b"bad media path", "text/plain; charset=utf-8")
                return
            if not target.is_file():
                self._send(404, b"media not found", "text/plain; charset=utf-8")
                return
            self._serve_file(target)
        else:
            self._send(404, b"not found", "text/plain; charset=utf-8")

    def _serve_file(self, target: Path) -> None:
        try:
            body = target.read_bytes()
        except OSError:
            self._send(404, b"file not found", "text/plain; charset=utf-8")
            return
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self._send(200, body, content_type)

    def _serve_index(self) -> None:
        try:
            html = UI_INDEX.read_text(encoding="utf-8")
        except OSError:
            self._send(500, b"UI not built (app/web/dist/index.html missing)", "text/plain; charset=utf-8")
            return
        if "</head>" in html:
            html = html.replace("</head>", _BRIDGE_SHIM + "</head>", 1)
        else:
            html = _BRIDGE_SHIM + html
        self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")

    # -- POST --------------------------------------------------------------
    def do_POST(self):  # noqa: N802 - stdlib
        path = urlparse(self.path).path
        if path == "/login":
            self._login()
            return
        if not self._require_auth():
            return
        if path == "/logout":
            self.close_connection = True
            self.sessions.revoke(self._session_id())
            self._send(200, b'{"ok":true}', "application/json", headers={"Set-Cookie": self._cookie("")})
            return
        payload = self._body_json()
        if path == "/api/call":
            method = str((payload or {}).get("method") or "")
            args = (payload or {}).get("payload")
            if not method:
                self._json(400, {"error": "method required"})
                return
            with self.call_lock:
                result = self.bridge.call(method, args)
            self._json(200, result)
        elif path == "/api/input":
            session = str((payload or {}).get("session") or "")
            events = (payload or {}).get("events") or []
            if not session:
                self._json(400, {"error": "session required"})
                return
            self._json(200, self.ops.input(session, events))
        elif path == "/api/console/reload-cron":
            with self.call_lock:
                result = self.bridge.call("console_reload_cron", None)
            self._json(200, result)
        else:
            self._send(404, b"not found", "text/plain; charset=utf-8")


def _pump_loop(bridge: Bridge, ops, events: EventBuffer, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            ops.pump()
        except Exception:
            pass
        try:
            for event, data in bridge.drain():
                events.push(event, data)
        except Exception:
            pass
        time.sleep(0.12)


def serve() -> int:
    if not CONSOLE_TOKEN:
        print("[console] CONSOLE_TOKEN 未设置，拒绝启动", flush=True)
        return 2
    if not LOGIN_PAGE.is_file():
        print(f"[console] 找不到登录页面：{LOGIN_PAGE}", flush=True)
        return 2
    if not UI_INDEX.is_file():
        print(f"[console] 找不到前端产物：{UI_INDEX}", flush=True)
        return 2

    bridge = Bridge()
    ops = make_bridge(bridge, web_mode=True)
    events = EventBuffer()
    stop = threading.Event()

    pump = threading.Thread(
        target=_pump_loop, args=(bridge, ops, events, stop), daemon=True, name="console-pump"
    )
    pump.start()

    ConsoleHandler.bridge = bridge
    ConsoleHandler.ops = ops
    ConsoleHandler.sessions = ConsoleSessions()
    ConsoleHandler.events = events
    ConsoleHandler.call_lock = threading.Lock()

    httpd = ThreadingHTTPServer((CONSOLE_HOST, CONSOLE_PORT), ConsoleHandler)
    httpd.daemon_threads = True
    print(f"[console] listening on http://{CONSOLE_HOST}:{CONSOLE_PORT}", flush=True)

    def _shutdown(_signum, _frame):
        stop.set()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    try:
        signal.signal(signal.SIGTERM, _shutdown)
        signal.signal(signal.SIGINT, _shutdown)
    except Exception:
        pass

    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        stop.set()
        try:
            httpd.server_close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(serve())
