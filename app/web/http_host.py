"""Docker/web HTTP 控制台。

把桌面端 app 的 Vue 界面和 ``app/web/bridge.py`` 暴露成 HTTP：

    GET  /                    注入 bridge shim 的 index.html
    POST /api/call            {method, payload} -> bridge.call
    GET  /api/poll?since=N    事件增量（登录进度、日志、browser_event 等）
    GET  /api/browser/frame   当前登录会话最新截图（base64 JPEG + viewport）
    POST /api/input           鼠标/键盘事件转发给 Playwright

鉴权使用 Basic Auth（用户名 CONSOLE_USER，密码 CONSOLE_TOKEN）。
浏览器首次访问会被原生弹窗要求输入用户名/密码。
"""

from __future__ import annotations

import base64
import hmac
import json
import mimetypes
import os
import signal
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app.paths import APP_DIR
from app.web.bridge import Bridge
from app.web.service import make_bridge
from core.emoji import find_default, find_dynamic

CONSOLE_HOST = os.getenv("CONSOLE_HOST", "0.0.0.0")
CONSOLE_PORT = int(os.getenv("CONSOLE_PORT") or "8080")
CONSOLE_USER = os.getenv("CONSOLE_USER", "admin")
CONSOLE_TOKEN = os.getenv("CONSOLE_TOKEN", "").strip()
REALM = "DouYinSparkFlow Console"
UI_INDEX = Path(__file__).resolve().parent / "dist" / "index.html"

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
  window.$py = function (method, payload) {
    return fetch("api/call", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ method: method, payload: payload === undefined ? null : payload })
    }).then(function (r) { return r.json(); });
  };
  var seq = 0;
  function poll() {
    fetch("api/poll?since=" + seq, { cache: "no-store", credentials: "same-origin" })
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


class ConsoleHandler(BaseHTTPRequestHandler):
    server_version = "DouyinSparkFlowConsole/1.0"
    # 轮询请求复用连接；所有响应都已设置 Content-Length
    protocol_version = "HTTP/1.1"

    # 这些由 serve() 注入到 handler 类上
    bridge: Bridge
    ops: object
    events: EventBuffer
    call_lock: threading.Lock

    def log_message(self, fmt, *args):  # noqa: A003 - stdlib signature
        # 不打印每个请求，避免轮询刷屏
        return

    # -- 基础响应 -----------------------------------------------------------
    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _unauthorized(self) -> None:
        body = b"authentication required"
        self.send_response(401)
        self.send_header("WWW-Authenticate", f'Basic realm="{REALM}", charset="UTF-8"')
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization") or ""
        if not header.startswith("Basic "):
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
        self._unauthorized()
        return False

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
        if not self._require_auth():
            return
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._serve_index()
        elif path == "/api/poll":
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
        if not self._require_auth():
            return
        path = urlparse(self.path).path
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
