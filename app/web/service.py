"""网页界面背后的业务层。

拆成三块，`Service` 是门面把它们拼起来，对外保持原有方法名：
    ConfigService   配置读写（.env ↔ Config）+ 账号档案挂载
    ScheduleService 运行模式与系统任务注册
    DesktopActions  打开目录 / URL
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import threading
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from app import events
from app.config import env_store, notify_spec, profile_store, settings
from app.config.models import (
    LOG_LEVEL_OPTIONS,
    TZ_OPTIONS,
    Account,
    Config,
    validate,
)
from app.errors import AppError
from core.ai.config import AIConfig
from core.emoji import find_dynamic, list_default, list_dynamic
from app.paths import APP_DIR, ENV_FILE
from app.util import open_in_system
from utils.logger import LOG_FILE as TASK_LOG, setup_logger

# 数值型配置的取值范围（界面渲染与保存时的 clamp 共用）
RANGES = {
    "browser_action_timeout": (5, 300),
    "im_scan_timeout": (10, 1800),
    "im_ready_timeout": (5, 300),
    "friend_list_wait_time": (1, 120),
    "im_max_steps": (10, 2000),
    "task_retry_times": (1, 5),
}


# ---------------------------------------------------------------------------
# 配置读写
# ---------------------------------------------------------------------------
class ConfigService:
    def __init__(self, env_path=None) -> None:
        self.env_path = Path(env_path) if env_path else ENV_FILE
        self.config = Config()
        self.notes: list = []
        self.profile_index: dict = {}
        self.issues: list = []
        self.orphans: list = []
        self.reload()

    # -- 装载 ---------------------------------------------------------------
    def reload(self) -> None:
        self.config, self.notes = env_store.load_config(self.env_path)
        profile_index, _ = profile_store.load_with_notes()
        self.profile_index = profile_index
        self._attach_profile_folders()
        self.issues = validate(self.config)
        self.orphans = env_store.orphan_cookie_keys(self.config, self.env_path)

    def _attach_profile_folders(self) -> None:
        """把 .env 里的账号与 profiles.json 里的配置目录、指纹对应起来。

        指纹的权威来源是 profiles.json，找不到才回退用 .env 里的值；
        缺失指纹就现在分配并写回（指纹必须固定，拖到打开浏览器时才分配会漂移）。
        """
        for account in self.config.accounts:
            unique_id = account.unique_id.strip()
            from_env = account.fingerprint.strip()
            account.profile_folder = (
                profile_store.folder_for(self.profile_index, unique_id) if unique_id else ""
            )
            if account.profile_folder:
                account.fingerprint = profile_store.ensure_fingerprint(
                    unique_id, account.profile_folder, fallback=from_env
                )
        if self.config.accounts:
            self.profile_index = profile_store.load()

    # -- 读 -> 页面 ---------------------------------------------------------
    def refresh_profiles(self) -> None:
        """重新读 profiles.json。

        会话列表是浏览器线程直接落盘的（profile_store.set_conversations），
        这里的内存缓存不会自动跟着变；不重读的话，拉完会话再 get_config
        拿到的还是旧名单，目标好友下拉就不会刷新。
        """
        self.profile_index = profile_store.load()

    def to_payload(self) -> dict:
        """页面启动/保存后调用的全量数据源（不含运行模式，那部分由门面补）。"""
        self.refresh_profiles()
        env_map = self.config.to_env_map()
        import json
        ai_preview = self.config.ai_chat.to_dict()
        for provider in ai_preview["providers"]:
            if provider["api_key"]:
                provider["api_key"] = "<API Key 已隐藏>"
        env_map["AI_CHAT"] = json.dumps(ai_preview, ensure_ascii=False, separators=(",", ":"))
        return {
            "config": self._config_to_dict(),
            "options": {
                "tz_options": list(TZ_OPTIONS),
                "log_level_options": list(LOG_LEVEL_OPTIONS),
                "ranges": {key: list(value) for key, value in RANGES.items()},
                "notify_types": [dict(item) for item in notify_spec.NOTIFY_TYPES],
            },
            "proxy": settings.proxy_config(),
            "notes": list(self.notes),
            "issues": [list(item) for item in self.issues],
            "orphans": list(self.orphans),
            "env_map": env_map,
            "env_path": str(self.env_path),
        }

    def _config_to_dict(self) -> dict:
        config = self.config
        return {
            "ai_chat": config.ai_chat.to_dict(),
            "proxy_address": config.proxy_address,
            "run_time": config.run_time,
            "tz": config.tz,
            "message_template": config.message_template,
            "browser_action_timeout": int(config.browser_action_timeout),
            "im_scan_timeout": int(config.im_scan_timeout),
            "im_ready_timeout": int(config.im_ready_timeout),
            "friend_list_wait_time": int(config.friend_list_wait_time),
            "im_max_steps": int(config.im_max_steps),
            "task_retry_times": int(config.task_retry_times),
            "log_level": config.log_level or "Info",
            "notifications": [dict(item) for item in config.notifications],
            "accounts": [
                {
                    "username": account.username,
                    "unique_id": account.unique_id,
                    "cookies": account.cookies,
                    "targets": list(account.targets),
                    "ai_targets": list(account.ai_targets),
                    "profile_folder": account.profile_folder,
                    "fingerprint": account.fingerprint,
                    # 会话名单在 profiles.json（拉取会话列表的结果），
                    # 供前端渲染勾选目标好友的列表
                    "conversations": profile_store.conversations_for(
                        self.profile_index, account.unique_id
                    ),
                    "conversations_at": profile_store.conversations_at_for(
                        self.profile_index, account.unique_id
                    ),
                }
                for account in config.accounts
            ],
        }

    # -- 写 -> 页面 ---------------------------------------------------------
    def save(self, payload) -> dict:
        """页面把整份表单（config + proxy）交回来，就地写盘（不含调度联动）。"""
        if not isinstance(payload, dict):
            raise AppError("save_config 需要 config/proxy 对象")
        config = self._dict_to_config(payload.get("config") or {})

        try:
            notes, _orphans = env_store.save_config(config, self.env_path)
        except PermissionError:
            raise AppError("配置未保存：.env 被其他程序占用或没有写入权限，请关闭占用它的程序后重试。原文件已保留。") from None
        try:
            settings.save_proxy(payload.get("proxy") or {})
        except Exception as exc:
            notes.append(f"本地设置保存失败：{type(exc).__name__}: {exc}")

        self.config = config
        self.notes = notes
        self._attach_profile_folders()
        self.issues = validate(config)
        self.orphans = env_store.orphan_cookie_keys(config, self.env_path)
        return {
            "notes": list(notes),
            "orphans": list(self.orphans),
            "issues": [list(item) for item in self.issues],
            "saved_at": datetime.now().strftime("%H:%M:%S"),
        }

    def _dict_to_config(self, data: dict) -> Config:
        def clamp(value, low, high, fallback):
            try:
                number = int(value)
            except (TypeError, ValueError):
                return fallback
            return max(low, min(high, number))

        accounts: list = []
        for raw in data.get("accounts") or []:
            raw = raw if isinstance(raw, dict) else {}
            targets = raw.get("targets") or []
            accounts.append(
                Account(
                    username=str(raw.get("username") or ""),
                    unique_id=str(raw.get("unique_id") or "").strip(),
                    cookies=str(raw.get("cookies") or ""),
                    targets=[str(t) for t in targets if str(t).strip()],
                    ai_targets=[str(t) for t in (raw.get("ai_targets") if isinstance(raw.get("ai_targets"), list) else []) if str(t).strip()],
                    fingerprint=str(raw.get("fingerprint") or "").strip(),
                )
            )
        notifications: list = []
        for raw in data.get("notifications") or []:
            if not isinstance(raw, dict):
                continue
            type_id = str(raw.get("type") or "").strip()
            spec = notify_spec.spec_for(type_id)
            if not spec:
                continue
            item = {"type": type_id, "enabled": bool(raw.get("enabled", True))}
            for field in spec.get("fields", []):
                key = field["key"]
                value = raw.get(key)
                if field.get("type") == "bool":
                    item[key] = bool(value)
                else:
                    item[key] = "" if value is None else str(value)
            notifications.append(item)
        return Config(
            ai_chat=AIConfig.from_value(data.get("ai_chat") or self.config.ai_chat.to_dict()),
            proxy_address=str(data.get("proxy_address") or ""),
            run_time=str(data.get("run_time") or "09:00:00") or "09:00:00",
            tz=str(data.get("tz") or "Asia/Shanghai") or "Asia/Shanghai",
            message_template=str(data.get("message_template") or ""),
            browser_action_timeout=clamp(
                data.get("browser_action_timeout"),
                *RANGES["browser_action_timeout"],
                self.config.browser_action_timeout,
            ),
            im_scan_timeout=clamp(
                data.get("im_scan_timeout"), *RANGES["im_scan_timeout"], self.config.im_scan_timeout
            ),
            im_ready_timeout=clamp(
                data.get("im_ready_timeout"), *RANGES["im_ready_timeout"], self.config.im_ready_timeout
            ),
            friend_list_wait_time=clamp(
                data.get("friend_list_wait_time"),
                *RANGES["friend_list_wait_time"],
                self.config.friend_list_wait_time,
            ),
            im_max_steps=clamp(
                data.get("im_max_steps"), *RANGES["im_max_steps"], self.config.im_max_steps
            ),
            task_retry_times=clamp(
                data.get("task_retry_times"),
                *RANGES["task_retry_times"],
                self.config.task_retry_times,
            ),
            log_level=str(data.get("log_level") or "Info") or "Info",
            notifications=notifications,
            accounts=accounts,
        )

    # -- 附加 ---------------------------------------------------------------
    def clean_orphans(self) -> dict:
        """删除 .env 里不再被任何账户引用的 COOKIES_*。"""
        removed = env_store.unset_keys(self.orphans, self.env_path)
        self.orphans = []
        self.reload()
        return {"removed": removed}

    def ping(self) -> dict:
        return {"pong": True, "time": datetime.now().strftime("%H:%M:%S")}


# ---------------------------------------------------------------------------
# 运行模式
# ---------------------------------------------------------------------------
class ScheduleService:
    def __init__(self, config_service: ConfigService) -> None:
        self._config = config_service

    def status(self) -> dict:
        """当前模式与系统任务注册状态；任何异常都退回「未注册」的中性结果。"""
        try:
            from app.scheduler import api

            return api.get_status()
        except Exception as exc:
            return {
                "mode": "",
                "mode_label": "",
                "installed": False,
                "available": False,
                "unavailable_reason": f"{type(exc).__name__}: {exc}",
                "modes": [],
                "mode_labels": {},
            }

    def set_mode(self, payload) -> dict:
        """切换运行模式：常驻定时 / 开机执行 / 生成配置。

        - 常驻定时、开机执行：本机跑，自动关闭隧道。
        - 生成配置：需要可用的隧道配置，校验通过才切换；不注册任务。
        注册失败或隧道校验失败会抛 AppError，前端据此保持原模式。
        """
        from app.scheduler import api

        payload = payload or {}
        mode = str(payload.get("mode") or "").strip()
        if mode not in api.MODES:
            raise AppError(f"未知模式：{mode!r}")

        previous = settings.proxy_config()
        if mode == api.MODE_CONFIG:
            proxy = payload.get("proxy") or previous
            ok, why = settings.proxy_ready(proxy)
            if not ok:
                raise AppError("「生成配置」模式需要可用的隧道：" + why)
            run_time = None
        else:
            proxy = {**previous, "enabled": False}
            run_time = self._config.config.run_time

        if proxy != previous:
            settings.save_proxy(proxy)
        try:
            status = api.set_mode(mode, run_time=run_time)
        except Exception:
            if proxy != previous:
                settings.save_proxy(previous)
            raise

        return {"ok": True, "schedule": status, "proxy": settings.proxy_config()}

    def cancel(self) -> dict:
        """移除系统注册（任务 + 启动脚本），但保留当前模式，便于「重新注册」。"""
        from app.scheduler import api

        return api.cancel()

    def resync_scheduled(self, run_time: str) -> list:
        """保存配置后：若当前是「常驻定时」，按新的执行时间重新注册。返回提示列表。"""
        notes: list = []
        try:
            from app.scheduler import api

            status = api.get_status()
            if (status.get("mode") == api.MODE_SCHEDULED
                    and status.get("installed")
                    and status.get("backend") != "noop"
                    and status.get("run_time") != api.normalize_time(run_time)):
                api.set_mode(api.MODE_SCHEDULED, run_time=run_time)
        except Exception as exc:
            notes.append(f"定时任务更新失败：{type(exc).__name__}: {exc}")
        return notes


# ---------------------------------------------------------------------------
# 打开目录 / URL
# ---------------------------------------------------------------------------
class DesktopActions:
    def __init__(self, web_mode: bool = False) -> None:
        # web（Docker）模式没有桌面，目录/外链由前端处理，这里只返回路径
        self.web_mode = web_mode

    def open_env_dir(self, env_path) -> dict:
        target = Path(env_path).parent
        target.mkdir(parents=True, exist_ok=True)
        if self.web_mode:
            return {"path": str(target), "web": True}
        return {"path": open_in_system(target)}

    def open_external_url(self, payload) -> dict:
        url = str((payload or {}).get("url") or "").strip()
        if not url:
            raise AppError("open_external_url 需要 url")
        if self.web_mode:
            return {"ok": True, "url": url, "web": True}
        import webbrowser

        try:
            opened = webbrowser.open(url)
        except Exception as exc:
            raise AppError(f"打开浏览器失败：{type(exc).__name__}: {exc}") from exc
        return {"ok": bool(opened), "url": url}


# ---------------------------------------------------------------------------
# 执行日志
# ---------------------------------------------------------------------------
def _read_day_log(day: str) -> str:
    """从任务日志（app.log 及其轮转备份）里筛出该日期的行。"""
    base = Path(TASK_LOG)
    candidates = [base] + [base.with_name(f"{base.name}.{i}") for i in range(1, 4)]
    lines: list = []
    for path in candidates:
        if not path.is_file():
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if line.startswith(day):
                        lines.append(line.rstrip("\n"))
        except OSError:
            continue
    return "\n".join(lines)


_CONSOLE_HISTORY = Path(TASK_LOG).parent / "run-history.json"


def _read_console_history() -> dict:
    """Docker/web 模式下由 run-task.sh 写入的每日执行结果。"""
    try:
        raw = json.loads(_CONSOLE_HISTORY.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


class LogService:
    """执行日志：按天历史（热力图） + 某天的任务日志。"""

    def __init__(self, web_mode: bool = False) -> None:
        self.web_mode = web_mode

    def history(self, _payload=None) -> dict:
        try:
            from app.scheduler import api

            return {"days": api.history()}
        except Exception as exc:
            return {"days": {}, "error": f"{type(exc).__name__}: {exc}"}

    def day_log(self, payload) -> dict:
        day = str((payload or {}).get("date") or "").strip()
        if not day:
            raise AppError("schedule_day_log 需要 date")
        return {"date": day, "text": _read_day_log(day)}

    def open_log_dir(self, _payload=None) -> dict:
        target = Path(TASK_LOG).parent
        target.mkdir(parents=True, exist_ok=True)
        if self.web_mode:
            return {"path": str(target), "web": True}
        return {"path": open_in_system(target)}


# ---------------------------------------------------------------------------
# 门面
# ---------------------------------------------------------------------------
def _parse_now(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


class Service:
    """把上面三块拼起来，对外保持原有方法名（host / 测试都用它）。

    web_mode=True 时运行在 Docker HTTP 控制台：
    - 登录浏览器走 headless；
    - 桌面目录/外链操作只返回路径，不做系统调用；
    - 执行状态/历史改为容器 cron 与 run-history.json。
    """

    def __init__(self, env_path=None, web_mode: bool = False) -> None:
        self.web_mode = web_mode
        self.config_service = ConfigService(env_path)
        self.schedule = ScheduleService(self.config_service)
        self.desktop = DesktopActions(web_mode)
        self.logs = LogService(web_mode)
        self.env_path = self.config_service.env_path
        self._preview_expr_cache: dict[str, tuple[str, float]] = {}
        self._test_send_lock = threading.Lock()
        self._test_send_thread = None
        self.test_send_event = None

    @property
    def config(self) -> Config:
        return self.config_service.config

    def reload(self) -> None:
        self.config_service.reload()

    def get_config(self, _payload=None) -> dict:
        data = self.config_service.to_payload()
        data["schedule"] = self.schedule_status()
        return data

    # -- 消息模板 / 表情 / 媒体 -------------------------------------------
    def message_template_parse(self, payload) -> dict:
        from core.template_model import parse_template

        return parse_template(str((payload or {}).get("template") or ""))

    def message_template_serialize(self, payload) -> dict:
        from core.template_model import serialize_blocks

        return {"template": serialize_blocks((payload or {}).get("blocks") or [])}

    def message_template_preview(self, payload) -> dict:
        from core.template_model import preview_template

        payload = payload or {}
        result = preview_template(
            template=str(payload.get("template") or ""),
            blocks=payload.get("blocks"),
            context=payload.get("context") or {},
            now=_parse_now(payload.get("now")),
            hitokoto_text=self._preview_hitokoto(),
            news_text=self._preview_news(),
            weather_text=self._preview_weather(),
            apply_conditions=bool(payload.get("apply_conditions")),
        )
        for message in result.get("messages") or []:
            if message.get("kind") == "image":
                if message.get("path"):
                    message["preview_url"] = self._media_url(message["path"])
                elif message.get("url"):
                    message["preview_url"] = message["url"]
            elif message.get("kind") == "sticker":
                path = find_dynamic(message.get("name") or "")
                if path is not None:
                    message["asset_path"] = str(path)
                    message["preview_url"] = self._emoji_file_url(path, "dynamic")
        return result

    def preview_function_value(self, payload) -> dict:
        from core.msg_builder import render_expression_text

        payload = payload or {}
        expr = str(payload.get("expr") or "").strip()
        if not expr:
            return {"text": ""}
        context = payload.get("context") or {}
        now_value = str(payload.get("now") or "").strip()
        cache_key = json.dumps(
            {"expr": expr, "context": context, "now": now_value},
            ensure_ascii=False,
            sort_keys=True,
        )
        cached = self._preview_expr_cache.get(cache_key)
        now = time.monotonic()
        if cached and now - cached[1] < 300:
            return {"text": cached[0], "cached": True}
        text = render_expression_text(
            expr,
            context=context,
            now=_parse_now(now_value),
        )
        if text and not text.startswith("[error]"):
            self._preview_expr_cache[cache_key] = (text, now)
        return {"text": text, "cached": False}

    def _preview_hitokoto(self) -> str:
        return "正在加载一言…"

    def _preview_news(self) -> str:
        return "正在加载热点新闻…"

    def _preview_weather(self) -> str:
        return "正在加载天气…"

    def emoji_catalog(self, payload=None) -> dict:
        kind = str((payload or {}).get("kind") or "").strip()

        def rows(items):
            return [
                {
                    "name": item.name,
                    "file": item.path.name,
                    "url": self._emoji_file_url(item.path, item.kind),
                }
                for item in items
            ]

        result = {}
        if kind in ("", "default"):
            result["default"] = rows(list_default())
        if kind in ("", "dynamic"):
            result["dynamic"] = rows(list_dynamic())
        return result

    def save_message_media(self, payload) -> dict:
        payload = payload or {}
        image_suffixes = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
        filename = str(payload.get("filename") or "image.png")
        suffix = Path(filename).suffix.lower()
        if suffix == ".jpeg":
            suffix = ".jpg"
        if suffix not in image_suffixes:
            raise AppError("只支持 PNG/JPG/GIF/WebP 图片")
        raw = str(payload.get("content") or "").strip()
        if raw.startswith("data:") and "," in raw:
            raw = raw.split(",", 1)[1]
        if not raw:
            raise AppError("图片内容为空")
        try:
            data = base64.b64decode(raw, validate=True)
        except Exception:
            raise AppError("图片内容不是有效的 base64") from None
        if len(data) > 10 * 1024 * 1024:
            raise AppError("图片不能超过 10MB")
        folder = APP_DIR / "message_media"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{uuid.uuid4().hex}{suffix}"
        target.write_bytes(data)
        return {
            "path": str(target),
            "name": target.name,
            "size": len(data),
            "url": self._media_url(target),
        }

    def _emoji_file_url(self, path, kind: str) -> str:
        if self.web_mode:
            return f"/api/emoji?kind={quote(str(kind))}&name={quote(Path(path).stem)}"
        return Path(path).resolve().as_uri()

    def _media_url(self, path) -> str:
        target = Path(path).expanduser()
        if self.web_mode:
            try:
                relative = target.resolve().relative_to(APP_DIR.resolve())
            except ValueError:
                return target.resolve().as_uri()
            if relative.parts and relative.parts[0] in ("message_media", "media_cache"):
                return (
                    f"/api/media?dir={quote(relative.parts[0])}"
                    f"&name={quote(relative.name)}"
                )
            return target.resolve().as_uri()
        return target.resolve().as_uri()

    def save_config(self, payload) -> dict:
        result = self.config_service.save(payload)
        if self.web_mode:
            # 容器里保存后立即把新的 CRON_* 写进 cron；本地调试没有该脚本，跳过
            if Path("/app/docker/apply-config.sh").is_file():
                reload = self.console_reload_cron()
                if not reload.get("ok"):
                    detail = reload.get("error") or reload.get("stderr") or reload.get("code")
                    result.setdefault("notes", []).append(f"容器定时重载失败：{detail}")
        else:
            result["notes"].extend(
                self.schedule.resync_scheduled(self.config_service.config.run_time)
            )
        return result

    def clean_orphans(self, _payload=None) -> dict:
        return self.config_service.clean_orphans()

    def open_env_dir(self, _payload=None) -> dict:
        return self.desktop.open_env_dir(self.env_path)

    def open_external_url(self, payload) -> dict:
        return self.desktop.open_external_url(payload)

    def notify_test(self, payload) -> dict:
        """用页面当前填的参数发一条测试通知（不落盘）。"""
        from core import notify as notify_mod

        item = (payload or {}).get("notification") or {}
        ok, message = notify_mod.send_one(
            item, "这是一条测试通知：DouYinSparkFlow 通知配置成功。"
        )
        if not ok:
            raise AppError(message)
        return {"ok": True}

    # -- 消息模板测试发送 ---------------------------------------------------
    def message_template_test_send(self, payload) -> dict:
        """用当前模板内容向指定账号下的单个好友立即发起一次后台发送。"""
        payload = payload or {}
        unique_id = str(payload.get("unique_id") or "").strip()
        friend = str(payload.get("friend") or "").strip()
        if not unique_id:
            raise AppError("请选择账号")
        if not friend:
            raise AppError("请选择好友")

        template = payload.get("template")
        if template is None:
            template = self.config.message_template
        template = str(template)
        if not template.strip():
            raise AppError("当前消息模板为空，无法测试发送")

        account = next(
            (
                item
                for item in self.config.accounts
                if str(item.unique_id or "").strip().casefold() == unique_id.casefold()
            ),
            None,
        )
        if account is None:
            raise AppError(f"未找到账号「{unique_id}」，请先保存账号配置")
        raw_cookies = str(account.cookies or "").strip()
        try:
            cookies = json.loads(raw_cookies)
        except Exception:
            raise AppError("该账号 Cookies 不是合法 JSON，请先刷新登录信息") from None
        if not isinstance(cookies, list) or not cookies:
            raise AppError("该账号没有可用的 Cookies，请先刷新登录信息")
        cookie_items = [dict(item) for item in cookies if isinstance(item, dict)]
        if not cookie_items:
            raise AppError("该账号没有可用的 Cookies，请先刷新登录信息")

        from utils.config import sanitize_cookies

        cookie_items = sanitize_cookies(cookie_items)
        username = str(account.username or unique_id)
        snapshot = {
            "username": username,
            "unique_id": str(account.unique_id or unique_id).strip(),
            "fingerprint": str(account.fingerprint or "").strip(),
            "cookies": cookie_items,
        }
        with self._test_send_lock:
            if self._test_send_thread is not None and self._test_send_thread.is_alive():
                raise AppError("已有测试发送任务正在执行，请等待完成")
            thread = threading.Thread(
                target=self._run_test_send,
                args=(snapshot, friend, template),
                daemon=True,
                name=f"test-send-{snapshot['unique_id']}",
            )
            self._test_send_thread = thread
            thread.start()
        return {
            "started": True,
            "username": username,
            "unique_id": snapshot["unique_id"],
            "friend": friend,
            "message": f"开始向「{friend}」测试发送",
        }

    def _run_test_send(self, account: dict, friend: str, template: str) -> None:
        from core import tasks

        logger = setup_logger(level=self.config.log_level or "Info")
        browser = None
        payload = {
            "ok": False,
            "username": account.get("username") or account.get("unique_id") or "",
            "unique_id": account.get("unique_id") or "",
            "friend": friend,
            "message": "",
        }
        try:
            browser = tasks.get_browser(account.get("fingerprint") or None)
            if browser is None:
                raise RuntimeError("浏览器启动失败")
            result = tasks.do_user_task(
                browser,
                account.get("username") or account.get("unique_id") or "",
                account.get("cookies") or [],
                [friend],
                unique_id=account.get("unique_id") or "",
                fingerprint=account.get("fingerprint") or "",
                message_template=template,
            )
            result = result or {}
            if result.get("ok"):
                if int(result.get("sent_ok") or 0) > 0:
                    payload["ok"] = True
                    payload["message"] = f"测试消息已发送给「{friend}」"
                elif int(result.get("sent_uncertain") or 0) > 0:
                    payload["message"] = f"测试发送结果待确认：{friend}，请检查聊天记录"
                else:
                    missing = result.get("missing") or []
                    if missing:
                        payload["message"] = f"未找到好友：{'、'.join(str(x) for x in missing)}"
                    elif int(result.get("sent_fail") or 0) > 0:
                        payload["message"] = f"测试消息发送失败：{friend}"
                    else:
                        payload["message"] = (
                            f"测试发送未确认成功：{result.get('reason') or friend}"
                        )
            else:
                payload["message"] = f"测试发送失败：{result.get('reason') or '任务失败'}"
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"测试发送异常：{traceback.format_exc()}")
            payload["message"] = f"测试发送失败：{type(exc).__name__}: {exc}"
        finally:
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    logger.warning(traceback.format_exc())
        callback = self.test_send_event
        if callback is not None:
            try:
                callback(payload)
            except Exception:
                logger.warning(traceback.format_exc())

    # -- Docker/web 控制台状态 ---------------------------------------------
    def console_status(self, _payload=None) -> dict:
        from datetime import date, datetime, timedelta
        from dotenv import dotenv_values

        values = {}
        try:
            values = {
                k: v for k, v in dotenv_values(str(self.env_path)).items() if v is not None
            }
        except Exception:
            values = {}

        def as_int(key, default):
            try:
                return int(str(values.get(key, default)).strip() or default)
            except (TypeError, ValueError):
                return default

        hour = max(0, min(23, as_int("CRON_HOUR", 9)))
        minute = max(0, min(59, as_int("CRON_MINUTE", 0)))
        second = max(0, min(59, as_int("CRON_SECOND", 0)))
        tz_name = str(values.get("TZ") or "UTC")

        history = _read_console_history()
        today = date.today()
        yesterday = today - timedelta(days=1)

        # 容器 cron 真实状态
        in_docker = Path("/app/docker/apply-config.sh").is_file()
        cron_file = Path("/etc/cron.d/douyin-spark-flow")
        file_exists = cron_file.is_file()
        cron_running = None
        try:
            proc = subprocess.run(
                ["pgrep", "-x", "cron"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            cron_running = proc.returncode == 0
        except Exception:
            cron_running = None

        if not in_docker:
            detail = "本地调试未启用容器 cron"
        elif not file_exists:
            detail = "cron 配置文件不存在"
        elif cron_running is False:
            detail = "cron 进程未运行"
        elif cron_running is None:
            detail = "无法检测 cron 进程"
        else:
            detail = "容器内 cron 已启用"

        installed = file_exists and (cron_running is not False)

        # 下次执行时间（按 .env 的 TZ）
        try:
            from zoneinfo import ZoneInfo

            tzinfo = ZoneInfo(tz_name)
        except Exception:
            tzinfo = None
        try:
            now = datetime.now(tzinfo) if tzinfo else datetime.now()
            target = now.replace(hour=hour, minute=minute, second=second, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
            next_run = target.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            next_run = ""

        return {
            "mode": "docker",
            "mode_label": "容器定时",
            "backend": "cron",
            "available": in_docker,
            "installed": installed,
            "cron_file_exists": file_exists,
            "cron_running": cron_running,
            "detail": detail,
            "next_run": next_run,
            "run_time": f"{hour:02d}:{minute:02d}",
            "run_second": second,
            "tz": tz_name,
            "run": {
                "today": history.get(today.isoformat()),
                "yesterday": history.get(yesterday.isoformat()),
            },
            "modes": [],
            "mode_labels": {},
        }

    def console_reload_cron(self, _payload=None) -> dict:
        """重生成容器 cron/env。只执行固定脚本，不接受任意命令。"""
        script = Path("/app/docker/apply-config.sh")
        if not script.is_file():
            return {"ok": False, "error": f"脚本不存在：{script}"}
        try:
            proc = subprocess.run(
                ["bash", str(script)],
                capture_output=True,
                text=True,
                timeout=20,
            )
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return {
            "ok": proc.returncode == 0,
            "code": proc.returncode,
            "stdout": (proc.stdout or "")[-2000:],
            "stderr": (proc.stderr or "")[-2000:],
        }

    def schedule_status(self, _payload=None) -> dict:
        return self.console_status() if self.web_mode else self.schedule.status()

    def schedule_set_mode(self, payload) -> dict:
        if self.web_mode:
            return {"ok": True, "schedule": self.console_status()}
        return self.schedule.set_mode(payload)

    def schedule_cancel(self, _payload=None) -> dict:
        if self.web_mode:
            return self.console_status()
        return self.schedule.cancel()

    def schedule_history(self, _payload=None) -> dict:
        if self.web_mode:
            return {"days": _read_console_history()}
        return self.logs.history()

    def schedule_day_log(self, payload) -> dict:
        return self.logs.day_log(payload)

    def open_log_dir(self, _payload=None) -> dict:
        return self.logs.open_log_dir()

    def ping(self, _payload=None) -> dict:
        return self.config_service.ping()


def make_bridge(bridge, worker_factory=None, web_mode: bool = False) -> "AccountOperator":
    """把 Service 与浏览器账号操作注册进桥。返回 AccountOperator（宿主主循环要 pump 它）。"""
    from app.browser.sessions import AccountOperator

    env_override = os.getenv("CONSOLE_ENV_FILE", "").strip() or None
    service = Service(env_path=env_override, web_mode=web_mode)
    service.test_send_event = lambda payload: bridge.emit(events.MESSAGE_TEST_SEND, payload)
    ops = AccountOperator(bridge, worker_factory=worker_factory, login_headless=web_mode)
    from app.ai_chat import ChatController
    ops.ai_chat = ChatController()
    bridge.register_all(
        ping=service.ping,
        get_config=service.get_config,
        save_config=service.save_config,
        clean_orphans=service.clean_orphans,
        open_env_dir=service.open_env_dir,
        open_external_url=service.open_external_url,
        notify_test=service.notify_test,
        schedule_status=service.schedule_status,
        schedule_set_mode=service.schedule_set_mode,
        schedule_cancel=service.schedule_cancel,
        schedule_history=service.schedule_history,
        schedule_day_log=service.schedule_day_log,
        open_log_dir=service.open_log_dir,
        message_template_parse=service.message_template_parse,
        message_template_serialize=service.message_template_serialize,
        message_template_preview=service.message_template_preview,
        message_template_test_send=service.message_template_test_send,
        emoji_catalog=service.emoji_catalog,
        preview_function_value=service.preview_function_value,
        save_message_media=service.save_message_media,
        account_login_start=ops.login_start,
        account_conversations_start=ops.conversations_start,
        account_chat_export_start=ops.chat_export_start,
        account_chat_export_stop=ops.chat_export_stop,
        chat_exports_open=ops.chat_exports_open,
        account_open_browser=ops.open_browser,
        account_probe=ops.probe,
        account_grab=ops.grab,
        account_close_window=ops.close_window,
        account_shutdown=ops.shutdown,
        ai_chat_status=ops.ai_chat.status,
        ai_chat_start=lambda _p: ops.ai_chat.start(service.config),
        ai_chat_stop=ops.ai_chat.stop,
        ai_chat_test=ops.ai_chat.test,
    )
    if web_mode:
        bridge.register_all(
            console_status=service.console_status,
            console_reload_cron=service.console_reload_cron,
        )
    return ops
