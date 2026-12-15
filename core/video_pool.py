"""视频池：从账号「我的喜欢」和抖音热点榜收集视频，随机挑选并支持按关键词筛选。

采集方式（同步 Playwright，真机验证）：
  1. 我的喜欢  https://www.douyin.com/user/self?showTab=like
  2. 抖音热点榜 https://www.douyin.com/hot

视频函数中直接选择来源（喜欢/热门）并填写可选的筛选关键词，
关键词按视频标题匹配，留空表示不筛选。旧的五类型分类接口保留以兼容历史模板。
"""

from __future__ import annotations

import json
import logging
import random
import re
from typing import Any

logger = logging.getLogger("douyin_im")

LIKES_URL = "https://www.douyin.com/user/self?showTab=like"
HOT_URL = "https://www.douyin.com/hot"

DEFAULT_KEYWORDS: dict[str, list[str]] = {
    "美食介绍": [
        "美食", "探店", "菜谱", "做饭", "烘焙", "早餐", "餐厅", "料理",
        "厨房", "火锅", "烧烤", "甜品", "奶茶", "小吃", "食谱", "厨艺",
    ],
    "旅游攻略": [
        "旅游", "旅行", "攻略", "景点", "自驾", "民宿", "露营", "徒步",
        "citywalk", "周边游", "打卡", "攻略篇", "古镇",
    ],
    "宠物猫狗": [
        "猫", "猫咪", "狗", "狗狗", "喵", "汪", "宠物", "柯基", "布偶",
        "金毛", "橘猫", "撸猫", "萌宠", "铲屎官", "哈士奇",
    ],
    "拍照相关": [
        "拍照", "摄影", "相机", "镜头", "构图", "出片", "调色", "写真",
        "拍照姿势", "修图", "光影", "滤镜", "街拍", "人像",
    ],
    "我的喜欢": [],
}

CATEGORY_ORDER = ["美食介绍", "旅游攻略", "宠物猫狗", "拍照相关", "我的喜欢"]

LEGACY_SOURCES = ("hot", "liked")

_CATEGORY_ALIASES = {
    "food": "美食介绍",
    "travel": "旅游攻略",
    "pet": "宠物猫狗",
    "photo": "拍照相关",
    "likes": "我的喜欢",
    "like": "我的喜欢",
    "liked_videos": "我的喜欢",
}

VIDEO_SOURCE_LABELS = {
    **{name: name for name in CATEGORY_ORDER},
    "hot": "热门视频",
    "liked": "我的喜欢",
}

_LIKES_SCOPE = '[data-e2e="user-like-list"]'

_VIDEO_LINKS_JS = """(scope) => {
  const root = (scope && document.querySelector(scope)) || document;
  if (!root) return [];
  const seen = new Set(), out = [];
  for (const a of root.querySelectorAll('a[href*="/video/"]')) {
    const raw = a.href || a.getAttribute('href') || '';
    const match = String(raw).match(/\\/video\\/(\\d+)/);
    if (!match) continue;
    const url = 'https://www.douyin.com/video/' + match[1];
    if (seen.has(url)) continue;
    seen.add(url);
    const title = (a.innerText || a.textContent || '').trim().replace(/\\n+/g, ' ').slice(0, 160);
    if (!title) continue;
    out.push({ url, title });
  }
  return out;
}"""


def parse_keywords(value: Any) -> list[str]:
    """把字符串/列表规整成去重后的关键词列表（保留原顺序）。"""
    if value is None:
        return []
    if isinstance(value, str):
        items = [item.strip() for item in re.split(r"[,，\n]", value)]
    elif isinstance(value, (list, tuple, set)):
        items = [str(item).strip() for item in value]
    else:
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not item or item in seen:
            continue
        seen.add(item)
        result.append(item[:40])
    return result


def default_categories(enabled: list[str] | None = None) -> dict[str, list[str]]:
    """默认全开；enabled 传类型名列表则只返回这些。"""
    return {
        name: list(DEFAULT_KEYWORDS.get(name, []))
        for name in CATEGORY_ORDER
        if not enabled or name in enabled
    }


def normalize_categories(raw: Any) -> dict[str, list[str]]:
    """把配置里的类型配置规整成 {类型: [关键词]}，始终保留五类。"""
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return default_categories()
        try:
            raw = json.loads(text)
        except (TypeError, ValueError):
            logger.warning("视频池关键词配置不是合法 JSON，已使用默认关键词")
            return default_categories()
    if isinstance(raw, list) and raw:
        chosen = [str(item) for item in raw if str(item) in DEFAULT_KEYWORDS]
        return default_categories(chosen)
    if not isinstance(raw, dict) or not raw:
        return default_categories()

    defaults = default_categories()
    result: dict[str, list[str]] = {}
    for name in CATEGORY_ORDER:
        if name not in raw:
            result[name] = defaults[name]
            continue
        value = raw[name]
        if isinstance(value, dict):
            keywords = value.get("keywords")
        else:
            keywords = value
        result[name] = parse_keywords(keywords)
    return result


def category_for(source: str) -> str | None:
    name = str(source or "").strip()
    if name in CATEGORY_ORDER:
        return name
    return _CATEGORY_ALIASES.get(name)


def is_video_source(source: str) -> bool:
    name = str(source or "").strip()
    return name in LEGACY_SOURCES or category_for(name) is not None


def source_label(source: str) -> str:
    name = str(source or "").strip()
    category = category_for(name)
    return VIDEO_SOURCE_LABELS.get(category or name, name)


def load_categories() -> dict[str, list[str]]:
    """历史分类接口的默认关键词。"""
    return default_categories()


def _wait_ms(timeout: float, fraction: float, cap: int, floor: int = 50) -> int:
    try:
        budget = int(float(timeout or 0) * 1000)
    except (TypeError, ValueError):
        budget = 0
    return max(floor, min(cap, int(budget * fraction)))


def _collect_links(
    page,
    url: str,
    *,
    timeout: float = 30.0,
    scrolls: int = 4,
    scope: str = "",
) -> list[dict[str, str]]:
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(_wait_ms(timeout, 0.2, 6000, floor=100))
    found: dict[str, dict[str, str]] = {}
    scroll_wait = _wait_ms(timeout, 0.04, 1200)
    for _ in range(max(1, int(scrolls or 1))):
        items = page.evaluate(_VIDEO_LINKS_JS, scope) or []
        for item in items:
            if not isinstance(item, dict):
                continue
            link = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            match = re.search(r"/video/(\d+)", link)
            if not match or not title:
                continue
            canonical = f"https://www.douyin.com/video/{match.group(1)}"
            found.setdefault(canonical, {"url": canonical, "title": title[:160]})
        page.mouse.wheel(0, 1600)
        page.wait_for_timeout(scroll_wait)
    return list(found.values())


def collect_likes(page, *, timeout: float = 30.0, scrolls: int = 5) -> list[dict[str, str]]:
    """我的喜欢（当前账号点过赞的视频），只取喜欢列表容器。"""
    return _collect_links(page, LIKES_URL, timeout=timeout, scrolls=scrolls, scope=_LIKES_SCOPE)


def collect_hot(page, *, timeout: float = 30.0, scrolls: int = 2) -> list[dict[str, str]]:
    """抖音热点榜。"""
    return _collect_links(page, HOT_URL, timeout=timeout, scrolls=scrolls)


def classify(
    items: list[dict[str, str]],
    categories: dict[str, list[str]],
    likes: list[dict[str, str]] | None = None,
) -> dict[str, list[dict[str, str]]]:
    """按关键词把视频分到各类型；关键词为空时返回全部（「我的喜欢」返回喜欢列表）。"""
    normalized = normalize_categories(categories)
    out: dict[str, list[dict[str, str]]] = {}
    for name, raw_keywords in normalized.items():
        keywords = [keyword.lower() for keyword in parse_keywords(raw_keywords)]
        if name == "我的喜欢":
            source = list(likes) if likes is not None else list(items)
            if not keywords:
                out[name] = source
                continue
        else:
            source = list(items)
            if not keywords:
                out[name] = source
                continue
        out[name] = [
            item
            for item in source
            if any(keyword in str(item.get("title") or "").lower() for keyword in keywords)
        ]
    return out


def build_pool(
    page,
    categories: dict[str, list[str]] | None = None,
    *,
    include_likes: bool = True,
    include_hot: bool = True,
    likes_scrolls: int = 5,
    hot_scrolls: int = 2,
    exclude: list[str] | None = None,
    shuffle: bool = True,
    timeout: float = 30.0,
) -> dict[str, list[dict[str, str]]]:
    """抓取两个来源 → 合并去重 → 按类型分类 →（可选）打乱顺序。"""
    normalized = normalize_categories(categories if categories is not None else load_categories())
    likes: list[dict[str, str]] = []
    merged: dict[str, dict[str, str]] = {}
    errors: list[str] = []
    if include_likes:
        try:
            likes = collect_likes(page, timeout=timeout, scrolls=likes_scrolls)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"我的喜欢：{exc}")
            logger.warning("收集「我的喜欢」失败：%s", exc)
        for item in likes:
            merged.setdefault(item["url"], item)
    if include_hot:
        try:
            hot = collect_hot(page, timeout=timeout, scrolls=hot_scrolls)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"热点榜：{exc}")
            logger.warning("收集抖音热点榜失败：%s", exc)
        else:
            for item in hot:
                merged.setdefault(item["url"], item)

    banned = set(exclude or [])
    items = [item for item in merged.values() if item["url"] not in banned]
    kept = {item["url"] for item in items}
    likes = [item for item in likes if item["url"] in kept]
    if not items and errors:
        raise RuntimeError("视频池加载失败：" + "；".join(errors))

    pools = classify(items, normalized, likes=likes)
    if shuffle:
        for name in pools:
            random.shuffle(pools[name])
    return pools


def filter_items(items: list[dict[str, str]], keywords: Any) -> list[dict[str, str]]:
    words = [word.lower() for word in parse_keywords(keywords)]
    if not words:
        return list(items)
    return [
        item
        for item in items
        if any(word in str(item.get("title") or "").lower() for word in words)
    ]


def pick_video(
    page,
    source: str,
    *,
    timeout: float = 30.0,
    tags: Any = None,
    categories: dict[str, list[str]] | None = None,
    exclude: list[str] | None = None,
) -> str:
    """按视频类型（或别名）从视频池随机挑选一条链接。"""
    category = category_for(source)
    label = source_label(source)
    if category is None:
        raise RuntimeError(f"未知的视频类型：{label or source}")
    resolved = normalize_categories(categories if categories is not None else load_categories())
    custom_keywords = parse_keywords(tags)
    if custom_keywords:
        resolved[category] = custom_keywords
    pools = build_pool(
        page,
        resolved,
        include_likes=True,
        include_hot=category != "我的喜欢",
        timeout=timeout,
        exclude=exclude,
    )
    items = pools.get(category) or []
    if not items:
        raise RuntimeError(f"{label}中没有匹配的视频")
    return random.choice(items)["url"]


__all__ = [
    "CATEGORY_ORDER",
    "DEFAULT_KEYWORDS",
    "HOT_URL",
    "LEGACY_SOURCES",
    "LIKES_URL",
    "VIDEO_SOURCE_LABELS",
    "build_pool",
    "category_for",
    "classify",
    "collect_hot",
    "collect_likes",
    "default_categories",
    "filter_items",
    "is_video_source",
    "load_categories",
    "normalize_categories",
    "parse_keywords",
    "pick_video",
    "source_label",
]
