"""消息模板构建：Jinja2 原生语法 + 消息收集器。

核心约定：
- 普通文本 -> 文本消息
- ``text(...)`` / ``image(...)`` / ``video(...)`` -> 消息函数，返回内部 marker
- 其余 Jinja2 表达式/过滤器/{% if %} 用于条件、日期、一言、文本处理
- 渲染后按 marker 切分，普通文本段自动成为文本消息

兼容旧入口：``build_message()`` 仍只返回文本消息。
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import secrets
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import requests
from jinja2 import ChainableUndefined, nodes
from jinja2.ext import Extension
from jinja2.sandbox import SandboxedEnvironment

from app import paths
from utils.config import get_config
from utils.hitokoto import request_hitokoto
from utils.logger import setup_logger
from utils.news import request_news
from utils.weather import request_weather

logger = setup_logger("msg_builder", level=get_config().get("logLevel", "Info"))

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
CONTENT_TYPE_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}
DISALLOWED_FILTERS = {
    "attr",
    "pprint",
    "tojson",
    "safe",
    "e",
    "escape",
    "forceescape",
    "urlize",
    "xmlattr",
    "filesizeformat",
    "random",
}
MAX_RANGE = 1000
DEFAULT_MAX_MESSAGES = 5
MAX_MESSAGES_UPPER = 20
NETWORK_FUNCTIONS = {"hitokoto", "news", "weather"}

LUNAR_MONTHS = (
    "",
    "正月",
    "二月",
    "三月",
    "四月",
    "五月",
    "六月",
    "七月",
    "八月",
    "九月",
    "十月",
    "冬月",
    "腊月",
)
_LUNAR_DIGITS = "一二三四五六七八九十"
_WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")


@dataclass
class TemplateMessage:
    kind: str  # text | image | video | sticker
    content: str = ""
    path: str = ""
    url: str = ""
    video_type: str = ""
    tags: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)


class MessageCollector:
    """按上限收集消息；达到上限后消息函数不再产生实际动作。"""

    def __init__(self, max_messages: int) -> None:
        self.max_messages = max_messages
        self.messages: list[TemplateMessage] = []
        self.diagnostics: list[str] = []
        self.nonce = secrets.token_hex(8)
        self._warned = False

    def diagnostic(self, message: str) -> None:
        text = str(message or "").strip()
        if text:
            self.diagnostics.append(text)

    def can_add(self) -> bool:
        if len(self.messages) < self.max_messages:
            return True
        if not self._warned:
            self._warned = True
            logger.warning(f"[MSG] 消息数超过上限 {self.max_messages}，后续消息已跳过")
        return False

    def add(self, message: TemplateMessage) -> str:
        if not self.can_add():
            return ""
        index = len(self.messages)
        self.messages.append(message)
        return f"\x00MSG:{index}:{self.nonce}\x00"

    def message_at(self, index: int):
        if 0 <= index < len(self.messages):
            return self.messages[index]
        return None


def _safe_range(*args):
    try:
        values = range(*args)
    except Exception:
        logger.warning(f"[MSG] range 参数无效：{args}")
        return []
    if len(values) > MAX_RANGE:
        logger.warning(f"[MSG] range 长度超过 {MAX_RANGE}，已截断")
        values = range(values.start, values.start + values.step * MAX_RANGE, values.step)
    return list(values)


def _lunar_day_cn(day: int) -> str:
    if day <= 10:
        return "初" + ("十" if day == 10 else _LUNAR_DIGITS[day - 1])
    if day < 20:
        return "十" + _LUNAR_DIGITS[day - 11]
    if day == 20:
        return "二十"
    if day < 30:
        return "廿" + _LUNAR_DIGITS[day - 21]
    return "三十"


def _lunar_string(dt: datetime, style: str) -> str:
    try:
        from lunardate import LunarDate

        lunar = LunarDate.from_solar_date(dt.year, dt.month, dt.day)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[MSG] 农历转换失败：{type(exc).__name__}: {exc}")
        return "农历不可用"
    leap = getattr(lunar, "is_leap_month", None)
    if leap is None:
        leap = getattr(lunar, "isLeapMonth", False)
    leap = bool(leap)
    month = int(lunar.month)
    day = int(lunar.day)
    year = int(lunar.year)
    month_cn = LUNAR_MONTHS[month] if 0 < month < len(LUNAR_MONTHS) else f"{month}月"
    chinese = f"农历{'闰' if leap else ''}{month_cn}{_lunar_day_cn(day)}"
    numeric = f"农历{year}-{'闰' if leap else ''}{month:02d}-{day:02d}"
    style = (style or "chinese").strip().lower()
    if style == "numeric":
        return numeric
    if style == "both":
        return f"{chinese}（{numeric}）"
    return chinese


def _now_impl(now_base=None, kind="date", format=None, tz=None,
              lunar_style="chinese", offset_days=0) -> str:
    tz_name = str(tz or os.getenv("TZ") or "").strip()
    tzinfo = None
    if tz_name:
        try:
            from zoneinfo import ZoneInfo

            tzinfo = ZoneInfo(tz_name)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[MSG] 时区无效 {tz_name}：{type(exc).__name__}，使用本机时区")
    base = now_base or datetime.now()
    if tzinfo is not None:
        base = base.astimezone(tzinfo) if base.tzinfo else base.replace(tzinfo=tzinfo)
    try:
        offset = int(offset_days or 0)
    except (TypeError, ValueError):
        offset = 0
    dt = base + timedelta(days=offset)
    kind = str(kind or "date").strip().lower()

    if kind == "lunar":
        return _lunar_string(dt, lunar_style)
    if kind == "weekday":
        if format:
            return dt.strftime(str(format))
        return _WEEKDAYS[dt.weekday()]
    defaults = {
        "date": "%Y-%m-%d",
        "time": "%H:%M:%S",
        "datetime": "%Y-%m-%d %H:%M:%S",
    }
    if kind in defaults:
        return dt.strftime(str(format or defaults[kind]))
    if kind == "year":
        return str(dt.year)
    if kind == "month":
        return str(dt.month)
    if kind == "day":
        return str(dt.day)
    if kind == "hour":
        return str(dt.hour)
    if kind == "minute":
        return str(dt.minute)
    if kind == "second":
        return str(dt.second)
    if kind == "timestamp":
        return str(int(dt.timestamp()))
    logger.warning(f"[MSG] now 不支持的类型 {kind}，回退 date")
    return dt.strftime(str(format or defaults["date"]))


def _hitokoto_impl(types=None, timeout=10) -> str:
    try:
        return request_hitokoto(types=types, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[MSG] 一言获取失败：{type(exc).__name__}: {exc}")
        return "[error] 无法获取一言内容"


def _news_impl(types=None, limit=5, timeout=12) -> str:
    try:
        return request_news(types=types, limit=limit, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[MSG] 热点新闻获取失败：{type(exc).__name__}: {exc}")
        return "[error] 无法获取热点新闻"


def _weather_impl(city="", timeout=12) -> str:
    try:
        return request_weather(city=city, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[MSG] 天气获取失败：{type(exc).__name__}: {exc}")
        return "[error] 无法获取天气"


def _cache_dir() -> Path:
    target = paths.APP_DIR / "media_cache"
    target.mkdir(parents=True, exist_ok=True)
    return target


def _cached_image(key: str) -> Path | None:
    try:
        cache_dir = _cache_dir()
    except OSError as exc:
        logger.warning(f"[MSG] 图片缓存目录不可用：{exc}")
        return None
    for suffix in IMAGE_SUFFIXES:
        candidate = cache_dir / f"{key}{suffix}"
        try:
            if candidate.is_file() and candidate.stat().st_size > 0:
                return candidate
        except OSError:
            continue
    return None


def _download_image(url: str, timeout=None, max_bytes=None) -> Path | None:
    key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    cached = _cached_image(key)
    if cached is not None:
        return cached

    try:
        timeout_value = float(timeout if timeout is not None else os.getenv("IMAGE_DOWNLOAD_TIMEOUT", "10"))
    except (TypeError, ValueError):
        timeout_value = 10.0
    try:
        max_value = int(max_bytes if max_bytes is not None else os.getenv("IMAGE_MAX_BYTES", "10485760"))
    except (TypeError, ValueError):
        max_value = 10 * 1024 * 1024
    max_value = max(1, max_value)

    try:
        cache_dir = _cache_dir()
    except OSError as exc:
        logger.warning(f"[MSG] 图片缓存目录不可用：{exc}")
        return None
    tmp_path = None
    try:
        with requests.get(
            url,
            stream=True,
            timeout=timeout_value,
            headers={"User-Agent": "DouyinSparkFlow/1.0"},
        ) as response:
            response.raise_for_status()
            content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            suffix = CONTENT_TYPE_EXT.get(content_type)
            if not suffix:
                url_suffix = Path(urlparse(url).path).suffix.lower()
                if url_suffix in IMAGE_SUFFIXES:
                    suffix = ".jpg" if url_suffix == ".jpeg" else url_suffix
            if not suffix:
                logger.warning(f"[MSG] 网图类型不支持：{url}（Content-Type={content_type or '-'}）")
                return None

            length = response.headers.get("Content-Length")
            if length:
                try:
                    if int(length) > max_value:
                        logger.warning(f"[MSG] 网图超过大小上限：{url}")
                        return None
                except ValueError:
                    pass

            fd, tmp_name = tempfile.mkstemp(prefix=".img_", dir=cache_dir)
            tmp_path = tmp_name
            total = 0
            with os.fdopen(fd, "wb") as fh:
                for chunk in response.iter_content(64 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_value:
                        raise ValueError("exceeds max bytes")
                    fh.write(chunk)
                fh.flush()
                os.fsync(fh.fileno())
            final = cache_dir / f"{key}{suffix}"
            os.replace(tmp_name, final)
            logger.info(f"[MSG] 网图已缓存：{url} -> {final.name}")
            return final
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[MSG] 网图下载失败：{url}（{type(exc).__name__}: {exc}）")
        if tmp_path:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                pass
        return None


def _resolve_local_image(raw: str) -> Path | None:
    path = Path(raw).expanduser()
    if path.is_absolute():
        candidates = [path]
    else:
        candidates = [paths.APP_DIR / path, paths.ROOT_DIR / path]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate.resolve()
        except OSError:
            continue
    return None


def _parse_data_image(raw: str) -> tuple[str, str, str]:
    header, separator, payload = raw.partition(",")
    if not separator:
        raise ValueError("图片 data URL 缺少逗号分隔")
    meta_parts = [part.strip().lower() for part in header[5:].split(";")]
    mime = meta_parts[0] if meta_parts else ""
    if "base64" not in meta_parts[1:]:
        raise ValueError("图片 data URL 仅支持 base64 编码")
    suffix = CONTENT_TYPE_EXT.get(mime)
    if not suffix:
        raise ValueError(f"图片类型不支持：{mime or '-'}")
    return mime, suffix, "".join(payload.split())


def _text_impl(collector: MessageCollector, content="", strip=True) -> str:
    text = "" if content is None else str(content)
    if strip:
        text = text.strip()
    if not text:
        collector.diagnostic("文本内容为空")
        return ""
    return collector.add(TemplateMessage(kind="text", content=text))


def _image_impl(
    collector: MessageCollector,
    path="",
    alt="",
    timeout=None,
    max_bytes=None,
    download=True,
) -> str:
    if not collector.can_add():
        return ""
    raw = "" if path is None else str(path).strip()
    if not raw:
        logger.warning("[MSG] image 缺少 path")
        collector.diagnostic("图片路径为空")
        return ""
    if raw.lower().startswith("data:"):
        try:
            _mime, suffix, encoded = _parse_data_image(raw)
        except ValueError as exc:
            logger.warning(f"[MSG] {exc}")
            collector.diagnostic(str(exc))
            return ""
        try:
            max_value = int(max_bytes if max_bytes is not None else os.getenv("IMAGE_MAX_BYTES", "10485760"))
        except (TypeError, ValueError):
            max_value = 10 * 1024 * 1024
        max_value = max(1, max_value)
        if len(encoded) > max_value * 4 // 3 + 4:
            logger.warning(f"[MSG] 图片超过大小上限（{max_value} 字节）")
            collector.diagnostic(f"图片超过大小上限（{max_value} 字节）")
            return ""
        try:
            data = base64.b64decode(encoded, validate=True)
        except Exception:
            logger.warning("[MSG] 图片 data URL 的 base64 内容无效")
            collector.diagnostic("图片 data URL 的 base64 内容无效")
            return ""
        if not data:
            logger.warning("[MSG] 图片内容为空")
            collector.diagnostic("图片内容为空")
            return ""
        if len(data) > max_value:
            logger.warning(f"[MSG] 图片超过大小上限（{max_value} 字节）")
            collector.diagnostic(f"图片超过大小上限（{max_value} 字节）")
            return ""
        if not download:
            return collector.add(
                TemplateMessage(
                    kind="image",
                    url=raw,
                    meta={"alt": str(alt or ""), "source": "内联图片"},
                )
            )
        key = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
        cached = _cached_image(key)
        if cached is not None:
            return collector.add(
                TemplateMessage(
                    kind="image",
                    path=str(cached),
                    meta={"alt": str(alt or ""), "source": "内联图片"},
                )
            )
        try:
            cache_dir = _cache_dir()
        except OSError as exc:
            logger.warning(f"[MSG] 图片缓存目录不可用：{exc}")
            collector.diagnostic(f"图片缓存目录不可用：{exc}")
            return ""
        tmp_path = None
        try:
            fd, tmp_name = tempfile.mkstemp(prefix=".img_", dir=cache_dir)
            tmp_path = tmp_name
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            final = cache_dir / f"{key}{suffix}"
            os.replace(tmp_name, final)
            tmp_path = None
            return collector.add(
                TemplateMessage(
                    kind="image",
                    path=str(final),
                    meta={"alt": str(alt or ""), "source": "内联图片"},
                )
            )
        except OSError as exc:
            logger.warning(f"[MSG] 图片缓存写入失败：{exc}")
            collector.diagnostic(f"图片缓存写入失败：{exc}")
            return ""
        finally:
            if tmp_path:
                try:
                    Path(tmp_path).unlink(missing_ok=True)
                except OSError:
                    pass
    parsed = urlparse(raw)
    if parsed.scheme.lower() in ("http", "https"):
        if not download:
            return collector.add(
                TemplateMessage(
                    kind="image",
                    url=raw,
                    meta={"alt": str(alt or ""), "source": raw, "remote": True},
                )
            )
        local = _download_image(raw, timeout=timeout, max_bytes=max_bytes)
        if local is None:
            collector.diagnostic(f"图片下载失败：{raw}")
            return ""
        return collector.add(
            TemplateMessage(kind="image", path=str(local), meta={"alt": str(alt or ""), "source": raw})
        )
    local = _resolve_local_image(raw)
    if local is None:
        logger.warning(f"[MSG] 图片不存在：{raw}")
        collector.diagnostic(f"图片不存在：{raw}")
        return ""
    if local.suffix.lower() not in IMAGE_SUFFIXES:
        logger.warning(f"[MSG] 图片后缀不支持：{local.suffix}")
        collector.diagnostic(f"图片后缀不支持：{local.suffix}")
        return ""
    return collector.add(
        TemplateMessage(kind="image", path=str(local), meta={"alt": str(alt or ""), "source": raw})
    )


def _video_impl(collector: MessageCollector, url="", type="", tags=None, count=1) -> str:
    if not collector.can_add():
        return ""
    video_url = "" if url is None else str(url).strip()
    video_type = "" if type is None else str(type).strip()
    if isinstance(tags, str):
        tag_list = [item.strip() for item in re.split(r"[,，]", tags) if item.strip()]
    elif isinstance(tags, (list, tuple, set)):
        tag_list = [str(item).strip() for item in tags if str(item).strip()]
    else:
        tag_list = []
    if not video_url and not video_type and not tag_list:
        logger.warning("[MSG] video 至少需要 url 或 type/tags")
        collector.diagnostic("video 至少需要 url 或 type/tags")
        return ""
    try:
        count_value = max(1, min(10, int(count or 1)))
    except (TypeError, ValueError):
        count_value = 1
    return collector.add(
        TemplateMessage(
            kind="video",
            url=video_url,
            video_type=video_type,
            tags=tag_list,
            meta={"count": count_value},
        )
    )


def _sticker_impl(
    collector: MessageCollector,
    name="",
    category="",
    accessible_name="",
    fallback_index=None,
) -> str:
    if not collector.can_add():
        return ""
    sticker_name = "" if name is None else str(name).strip()
    if not sticker_name:
        logger.warning("[MSG] sticker 缺少 name")
        collector.diagnostic("sticker 缺少 name")
        return ""
    try:
        fallback = None if fallback_index is None else int(fallback_index)
    except (TypeError, ValueError):
        fallback = None
    return collector.add(
        TemplateMessage(
            kind="sticker",
            content=sticker_name,
            meta={
                "category": str(category or ""),
                "accessible_name": str(accessible_name or sticker_name),
                "fallback_index": fallback,
            },
        )
    )


def _split_filter(value, sep=None, maxsplit=-1):
    return str(value if value is not None else "").split(sep, maxsplit)


def _match_filter(value, pattern, full=False, flags=0):
    text = str(value if value is not None else "")
    try:
        return bool(re.fullmatch(pattern, text, flags) if full else re.search(pattern, text, flags))
    except re.error as exc:
        logger.warning(f"[MSG] 正则无效 {pattern!r}：{exc}")
        return False


def _regex_replace_filter(value, pattern, repl="", count=0):
    text = str(value if value is not None else "")
    try:
        return re.sub(pattern, repl, text, count=count)
    except re.error as exc:
        logger.warning(f"[MSG] 正则无效 {pattern!r}：{exc}")
        return text


class _TextNewlines(Extension):
    """只归一化模板正文里的转义换行，Jinja 字符串由解析器自身处理。"""

    def filter_stream(self, stream):
        for token in stream:
            if token.type == "data":
                value = re.sub(r"\\r\\n|\\[rn]", "\n", token.value)
                token = token._replace(value=value)
            yield token


def _make_env(
    collector: MessageCollector,
    now_base=None,
    download_images=True,
    hitokoto_value=None,
    news_value=None,
    weather_value=None,
) -> SandboxedEnvironment:
    env = SandboxedEnvironment(undefined=ChainableUndefined, autoescape=False, extensions=[_TextNewlines])
    env.globals.pop("lipsum", None)
    env.globals["range"] = _safe_range

    def now_fn(*args, **kwargs):
        if args:
            if "kind" in kwargs or "type" in kwargs:
                raise TypeError("now() 的 type 只能传一次")
            kwargs["kind"] = args[0]
        if "type" in kwargs:
            kwargs["kind"] = kwargs.pop("type")
        try:
            return _now_impl(now_base=now_base, **kwargs)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[MSG] now() 失败：{type(exc).__name__}: {exc}")
            return ""

    def hitokoto_fn(*args, **kwargs):
        if hitokoto_value is not None:
            return str(hitokoto_value)
        if args:
            if "types" in kwargs:
                raise TypeError("hitokoto() 的 types 只能传一次")
            kwargs["types"] = args[0]
        return _hitokoto_impl(**kwargs)

    def news_fn(*args, **kwargs):
        if news_value is not None:
            return str(news_value)
        if args:
            if len(args) > 1:
                raise TypeError("news() 只接受一个位置参数 types")
            if "types" in kwargs:
                raise TypeError("news() 的 types 只能传一次")
            kwargs["types"] = args[0]
        return _news_impl(**kwargs)

    def weather_fn(*args, **kwargs):
        if weather_value is not None:
            return str(weather_value)
        if args:
            if len(args) > 1:
                raise TypeError("weather() 只接受一个位置参数 city")
            if "city" in kwargs:
                raise TypeError("weather() 的 city 只能传一次")
            kwargs["city"] = args[0]
        return _weather_impl(**kwargs)

    def text_fn(content="", strip=True):
        try:
            return _text_impl(collector, content, strip)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[MSG] text() 失败：{type(exc).__name__}: {exc}")
            collector.diagnostic(f"文本渲染失败：{exc}")
            return ""

    def image_fn(path="", alt="", timeout=None, max_bytes=None):
        try:
            return _image_impl(
                collector, path, alt, timeout, max_bytes, download=download_images
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[MSG] image() 失败：{type(exc).__name__}: {exc}")
            collector.diagnostic(f"图片处理失败：{exc}")
            return ""

    def video_fn(url="", type="", tags=None, count=1):
        try:
            return _video_impl(collector, url, type, tags, count)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[MSG] video() 失败：{type(exc).__name__}: {exc}")
            collector.diagnostic(f"视频处理失败：{exc}")
            return ""

    def sticker_fn(
        name="",
        category="",
        accessible_name="",
        fallback_index=None,
    ):
        try:
            return _sticker_impl(
                collector, name, category, accessible_name, fallback_index
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[MSG] sticker() 失败：{type(exc).__name__}: {exc}")
            collector.diagnostic(f"贴纸处理失败：{exc}")
            return ""

    env.globals["now"] = now_fn
    env.globals["hitokoto"] = hitokoto_fn
    env.globals["news"] = news_fn
    env.globals["weather"] = weather_fn
    env.globals["text"] = text_fn
    env.globals["image"] = image_fn
    env.globals["video"] = video_fn
    env.globals["sticker"] = sticker_fn

    for name in DISALLOWED_FILTERS:
        env.filters.pop(name, None)
    env.filters["split"] = _split_filter
    env.filters["match"] = _match_filter
    env.filters["regex_replace"] = _regex_replace_filter
    return env


def _split_rendered(rendered: str, collector: MessageCollector) -> list[TemplateMessage]:
    marker_re = re.compile(r"\x00MSG:(\d+):" + re.escape(collector.nonce) + r"\x00")
    parts = marker_re.split(rendered)
    ordered: list[TemplateMessage] = []
    for index in range(0, len(parts), 2):
        text = parts[index]
        if text.strip():
            ordered.append(TemplateMessage(kind="text", content=text.strip()))
        if index + 1 < len(parts):
            try:
                message_index = int(parts[index + 1])
            except ValueError:
                continue
            message = collector.message_at(message_index)
            if message is not None:
                ordered.append(message)
    return ordered


def render_expression_text(
    expr,
    context=None,
    now=None,
    hitokoto_value=None,
    news_value=None,
    weather_value=None,
) -> str:
    collector = MessageCollector(1)
    env = _make_env(
        collector,
        now_base=now,
        download_images=False,
        hitokoto_value=hitokoto_value,
        news_value=news_value,
        weather_value=weather_value,
    )
    ctx = dict(context or {})
    try:
        rendered = env.from_string("{{ (" + str(expr) + ") }}").render(**ctx)
    except Exception:
        return ""
    marker_re = re.compile(r"\x00MSG:\d+:" + re.escape(collector.nonce) + r"\x00")
    return marker_re.sub("", rendered)


def expression_requires_network(expr) -> bool:
    collector = MessageCollector(1)
    env = _make_env(collector)
    try:
        ast = env.parse("{{ (" + str(expr) + ") }}")
    except Exception:
        return False
    for call in ast.find_all(nodes.Call):
        if isinstance(call.node, nodes.Name) and call.node.name in NETWORK_FUNCTIONS:
            return True
    return False


def _max_messages(max_messages=None) -> int:
    if max_messages is None:
        try:
            max_messages = int(os.getenv("MESSAGE_MAX_COUNT", str(DEFAULT_MAX_MESSAGES)))
        except (TypeError, ValueError):
            max_messages = DEFAULT_MAX_MESSAGES
    return max(1, min(MAX_MESSAGES_UPPER, int(max_messages)))


def _fallback_messages(
    template: str,
    max_messages: int,
    hitokoto_value=None,
) -> list[TemplateMessage]:
    text = re.sub(r"\{%.*?%\}", "", template, flags=re.S)
    text = re.sub(r"\{\{.*?\}\}", "", text, flags=re.S)
    value = _hitokoto_impl() if hitokoto_value is None else str(hitokoto_value)
    text = text.replace("[API]", value)
    text = text.strip()
    if not text:
        text = "续火花"
    return [TemplateMessage(kind="text", content=text)][:max_messages]


def build_messages(
    template=None,
    context=None,
    now=None,
    max_messages=None,
    download_images=True,
    hitokoto_value=None,
    news_value=None,
    weather_value=None,
    diagnostics=None,
) -> list[TemplateMessage]:
    """渲染模板为消息列表。

    template 为空时使用配置的 MESSAGE_TEMPLATE。
    context 可提供 friend/remark/nickname/uid/unique_id 等变量。
    now 可注入固定时间，便于测试。
    """
    config = get_config()
    original = template if template is not None else config.get("messageTemplate", "续火花")
    original = str(original or "")
    source = original.replace("[API]", "{{ hitokoto() }}")
    limit = _max_messages(max_messages)
    collector = MessageCollector(limit)
    env = _make_env(
        collector,
        now_base=now,
        download_images=download_images,
        hitokoto_value=hitokoto_value,
        news_value=news_value,
        weather_value=weather_value,
    )
    ctx = dict(context or {})
    try:
        rendered = env.from_string(source).render(**ctx)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[MSG] 模板解析失败，回退纯文本：{type(exc).__name__}: {exc}")
        if diagnostics is not None:
            diagnostics.append(f"模板解析失败：{type(exc).__name__}: {exc}")
        return _fallback_messages(original, limit, hitokoto_value=hitokoto_value)
    messages = _split_rendered(rendered, collector)
    if len(messages) > limit:
        logger.warning(f"[MSG] 消息数超过上限 {limit}，已截取前 {limit} 条")
        messages = messages[:limit]
    if diagnostics is not None:
        diagnostics.extend(collector.diagnostics)
    return messages


def build_message() -> str:
    """兼容旧入口：只返回文本消息；图片/视频会被忽略并告警。"""
    messages = build_messages()
    text_parts = [message.content for message in messages if message.kind == "text" and message.content]
    media = [message for message in messages if message.kind != "text"]
    if media:
        logger.warning(f"[MSG] build_message 忽略 {len(media)} 条图片/视频消息")
    return "\n".join(text_parts).strip()


def build_message_with_openai() -> str:
    """通过 OpenAI 接口生成不超过 20 字的续火花消息。"""
    from openai import OpenAI

    config = get_config()
    openai_config = config.get("openai", {})
    api_key = os.getenv("OPENAI_API_KEY", openai_config.get("api_key", ""))
    model = openai_config.get("model", "MiniMax-M2.7")

    if not api_key:
        return build_message()

    client = OpenAI(api_key=api_key)
    response = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "system",
                "content": "你是一个擅长写续火花消息的助手。用户需要你生成一段不超过20字的续火花消息，内容要温馨、有趣、适合发给聊天对象。请直接输出消息内容，不要加引号或其他修饰。",
            },
            {"role": "user", "content": "生成一段续火花消息，直接输出内容不要思考过程"},
        ],
        extra_body={"reasoning_split": True},
    )
    print(response)
    return response.choices[0].message.content.strip()
