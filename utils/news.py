"""热点新闻获取：UAPI 热榜接口。

支持 50 个平台，按选择顺序逐个请求并格式化。
"""

from __future__ import annotations

import re

import requests

NEWS_API = "https://uapis.cn/api/v1/misc/hotboard"
DEFAULT_TYPES = ("sina-news",)
DEFAULT_LIMIT = 5
MAX_LIMIT = 10
DEFAULT_TIMEOUT = 12

NEWS_PLATFORMS = {
    "bilibili": "哔哩哔哩",
    "acfun": "A站",
    "weibo": "微博热搜",
    "zhihu": "知乎热榜",
    "zhihu-daily": "知乎日报",
    "douyin": "抖音",
    "xiaohongshu": "小红书",
    "kuaishou": "快手",
    "douban-movie": "豆瓣电影",
    "douban-group": "豆瓣小组",
    "tieba": "百度贴吧",
    "hupu": "虎扑",
    "ngabbs": "NGA论坛",
    "v2ex": "V2EX",
    "52pojie": "吾爱破解",
    "coolapk": "酷安",
    "baidu": "百度热搜",
    "thepaper": "澎湃新闻",
    "toutiao": "今日头条",
    "qq-news": "腾讯新闻",
    "sina": "新浪热搜",
    "sina-news": "新浪新闻",
    "netease-news": "网易新闻",
    "huxiu": "虎嗅",
    "ifanr": "爱范儿",
    "sspai": "少数派",
    "ithome": "IT之家",
    "ithome-xijiayi": "IT之家喜加一",
    "juejin": "掘金",
    "jianshu": "简书",
    "guokr": "果壳",
    "36kr": "36氪",
    "51cto": "51CTO",
    "csdn": "CSDN",
    "nodeseek": "NodeSeek",
    "nodeseek-hot": "NodeSeek 热门",
    "hellogithub": "HelloGitHub",
    "lol": "英雄联盟",
    "genshin": "原神",
    "honkai": "崩坏3",
    "starrail": "星穹铁道",
    "netease-music": "网易云音乐热歌榜",
    "qq-music": "QQ音乐热歌榜",
    "weread": "微信读书",
    "qidian-finish": "起点完本榜",
    "fanqie-finish": "番茄完结榜",
    "jjwxc-finish": "晋江完结榜",
    "weatheralarm": "天气预警",
    "earthquake": "地震速报",
    "history": "历史上的今天",
}


def _timeout_value(timeout) -> float:
    try:
        value = float(timeout)
    except (TypeError, ValueError):
        return float(DEFAULT_TIMEOUT)
    return value if value > 0 else float(DEFAULT_TIMEOUT)


def _limit_value(limit) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        value = DEFAULT_LIMIT
    return max(1, min(MAX_LIMIT, value))


def _normalize_types(types):
    if types is None:
        raw_types = list(DEFAULT_TYPES)
    elif isinstance(types, str):
        raw_types = [part.strip() for part in types.split(",")]
    else:
        try:
            raw_types = list(types)
        except TypeError:
            raw_types = [types]

    normalized = []
    for raw in raw_types:
        code = str(raw or "").strip()
        if not code or code in normalized:
            continue
        if code not in NEWS_PLATFORMS:
            return None, f"[error] 无法获取热点新闻：不支持的平台「{code}」"
        normalized.append(code)
    if not normalized:
        return None, "[error] 无法获取热点新闻：未选择平台"
    return normalized, ""


def _fetch_platform(code: str, count: int, timeout_value: float) -> list[str]:
    response = requests.get(
        NEWS_API,
        params={"type": code},
        timeout=timeout_value,
        headers={"User-Agent": "DouYinSparkFlow/1.0"},
    )
    response.raise_for_status()
    data = response.json() or {}
    raw_items = data.get("list") if isinstance(data, dict) else None
    if not isinstance(raw_items, list):
        return []
    items = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        text = re.sub(r"\s+", " ", str(raw.get("title") or "")).strip()
        if text:
            items.append(text)
    return items[:count]


def request_news(types=None, limit=DEFAULT_LIMIT, timeout=DEFAULT_TIMEOUT) -> str:
    """获取一个或多个平台的热榜标题；失败时返回 [error] 占位文本。"""
    selected_types, error = _normalize_types(types)
    if error:
        return error
    count = _limit_value(limit)
    timeout_value = _timeout_value(timeout)
    sections = []
    succeeded = 0
    for code in selected_types:
        label = NEWS_PLATFORMS[code]
        try:
            items = _fetch_platform(code, count, timeout_value)
        except Exception:
            items = []
        if not items:
            if len(selected_types) > 1:
                sections.append(f"【{label}】\n[error] 获取失败")
            continue
        succeeded += 1
        lines = "\n".join(f"{index}. {item}" for index, item in enumerate(items, 1))
        if len(selected_types) > 1:
            sections.append(f"【{label}】\n{lines}")
        else:
            sections.append(lines)
    if not succeeded:
        return "[error] 无法获取热点新闻"
    return "\n\n".join(sections)
