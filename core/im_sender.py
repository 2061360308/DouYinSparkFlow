"""同步版媒体发送器：图片 / 抖音原生表情 / 视频分享。

本模块只依赖已选中的 ``DouyinIM`` 会话，不接入 ``core/tasks.py``。
外部调用方可以直接：

    from core.im_sender import Sticker, send_image, send_sticker, share_video_to_friend
    send_image(im, "media/a.jpg")
    send_sticker(im, Sticker("比心", category="常用", accessible_name="比心", fallback_index=3))
    share_video_to_friend(im, "https://www.douyin.com/video/123", "好友昵称")

结果结构与 ``DouyinIM.type_and_send`` 保持一致：
    ok / delivery_state / safe_to_retry / via / reason
"""

from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from core.douyin_im import SEL_SEND_BTN_READY, _first_visible, _safe_click

if TYPE_CHECKING:
    from core.douyin_im import DouyinIM

logger = logging.getLogger("douyin_im")

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}

IMAGE_INPUTS = (
    'input[type="file"][accept*="image"]',
    'input[type="file"]',
)

STICKER_BUTTONS = (
    'svg.messageMsgInputiconAction',
    'button[aria-label*="表情"]',
    '[role="button"][aria-label*="表情"]',
    '[title*="表情"]',
)
STICKER_PANELS = (
    '.componentsemojiemojiPanel',
    '[class*="emojiPanel"]',
    '[role="dialog"]',
    '[class*="sticker"]',
)

SHARE_ICON = '[data-e2e="video-share-icon-container"]'
SHARE_PANEL_ATTR = "data-im-share-panel"
SHARE_ROW_ATTR = "data-im-share-row"
SHARE_BTN_ATTR = "data-im-share-btn"

# 最新一条己方消息的状态：DOM 计数 + 最后一条是否自己 + 失败/进行中标记 + 图片资源
JS_MEDIA_STATE = """(() => {
  const items = document.querySelectorAll('[data-e2e="msg-item-content"]');
  const last = items[items.length - 1];
  const out = { count: items.length, lastFromMe: null, pending: false, failed: false, imgSrcs: [] };
  if (!last) return out;
  out.lastFromMe = !!last.closest('.MessageBoxContentisFromMe');
  out.lastText = (last.textContent || '').trim().slice(0, 120);
  const scope = last.closest('[class*="MessageBox"], [class*="messageBox"]') || last.parentElement || last;
  const pending = ['.semi-spin', '[class*="im-saas-message-spin"]', '[data-icon="spin"]'];
  const failed = ['[aria-label*="重试"]', '[title*="重试"]', '[class*="ContentSideSendStatusretry"]',
                  '[class*="SendStatusretry"]', '[class*="sendFailed"]', '[class*="SendFailed"]'];
  out.pending = pending.some(sel => !!scope.querySelector(sel));
  out.failed = failed.some(sel => !!scope.querySelector(sel)) || (scope.innerText || '').includes('发送失败');
  out.imgSrcs = [...scope.querySelectorAll('img')].map(img => img.src || '');
  return out;
})()"""

JS_MARK_SHARE_PANEL = """(() => {
  let label = null;
  for (const el of document.querySelectorAll('div,span')) {
    const t = (el.innerText || '').trim();
    if (t.includes('分享给朋友') && el.children.length === 0) { label = el; break; }
  }
  if (!label) return 'no-label';
  let p = label;
  while (p && !p.querySelector('input')) p = p.parentElement;
  if (!p) return 'no-panel';
  p.setAttribute('__PANEL__', '1');
  return 'ok';
})()""".replace("__PANEL__", SHARE_PANEL_ATTR)

JS_MARK_SHARE_ROW = """(name) => {
  const panel = document.querySelector('[__PANEL__="1"]');
  if (!panel) return 'no-panel';
  const isAction = k => /^(发送|分享)$/.test((k.innerText || '').trim()) && k.getClientRects().length;
  const target = name.trim();
  if (!target) return 'missing-name';
  const hits = [...panel.querySelectorAll('div')].filter(row => {
    const children = [...row.children];
    const info = children.find(child => !isAction(child) && child.innerText?.trim());
    return children.some(isAction) && info?.innerText.trim().split('\\n')[0].trim() === target;
  });
  if (!hits.length) return 'not-found';
  if (hits.length !== 1) return 'ambiguous';
  const row = hits[0];
  const btn = [...row.children].find(isAction);
  row.setAttribute('__ROW__', '1');
  if (btn) btn.setAttribute('__BTN__', '1');
  return 'ok';
}""".replace("__PANEL__", SHARE_PANEL_ATTR).replace("__ROW__", SHARE_ROW_ATTR).replace("__BTN__", SHARE_BTN_ATTR)

JS_TOAST = """(() => {
  const el = document.querySelector('[data-e2e="toast"]');
  return el ? (el.innerText || '').trim() : '';
})()"""


@dataclass
class Sticker:
    name: str
    category: str | None = None
    accessible_name: str | None = None
    fallback_index: int | None = None


def _make_result(ok: bool, attempted: bool, via: str = "", reason: str = "") -> dict:
    state = "confirmed" if ok else ("uncertain" if attempted else "not_sent")
    return {
        "ok": bool(ok),
        "delivery_state": state,
        "safe_to_retry": (not ok and not attempted),
        "via": via,
        "reason": reason,
    }


def _css_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _sticker_resource_key(item) -> str:
    try:
        src = item.get_attribute("src")
        if not src:
            image = item.locator("img").first
            if image.count():
                src = image.get_attribute("src")
    except Exception:
        src = ""
    if not src:
        return ""
    return urlsplit(src).path.rsplit("/", 1)[-1]


def _restore_composer(im) -> None:
    page = im.page
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass
    try:
        editor = im.editor()
        if editor is not None:
            editor.click()
            editor.focus()
    except Exception:
        pass


def _wait_media_state(im, sends_before: int, msg_before: dict, resource_key: str, timeout: float) -> dict:
    """等待媒体消息进入终态。

    返回 {ok, via, reason}；HTTP 回执优先，DOM/资源 key 补位。
    """
    deadline = time.time() + timeout
    http = None
    stable_since = None
    last_reason = "等待发送结果超时"
    while time.time() < deadline:
        if http is None:
            for rec in im.mon.sends[sends_before:]:
                if rec.get("ok"):
                    http = rec
                    break
        state = {}
        try:
            state = im.page.evaluate(JS_MEDIA_STATE) or {}
        except Exception:
            state = {}
        if state.get("failed"):
            return {"ok": False, "via": "dom", "reason": "页面提示发送失败/可重试"}
        new_message = (
            int(state.get("count") or 0) > int(msg_before.get("count") or 0)
            and bool(state.get("lastFromMe"))
        )
        resource_ok = True
        if resource_key:
            srcs = state.get("imgSrcs") or []
            resource_ok = any(resource_key in (src or "") for src in srcs) or bool(srcs)
        if http or (new_message and resource_ok and not state.get("pending")):
            if stable_since is None:
                stable_since = time.time()
                im.page.wait_for_timeout(400)
                continue
            if time.time() - stable_since >= 0.4:
                # 稳定窗内再确认一次失败/进行中标记
                try:
                    confirm = im.page.evaluate(JS_MEDIA_STATE) or {}
                except Exception:
                    confirm = {}
                if confirm.get("failed"):
                    return {"ok": False, "via": "dom", "reason": "页面提示发送失败/可重试"}
                if not confirm.get("pending"):
                    return {
                        "ok": True,
                        "via": "http+dom" if http else "dom",
                        "reason": "",
                    }
        else:
            stable_since = None
            if state.get("pending"):
                last_reason = "发送中（页面显示转圈）"
        im.page.wait_for_timeout(200)
    if http:
        return {"ok": True, "via": "http", "reason": ""}
    return {"ok": False, "via": "", "reason": last_reason}


def send_image(im: "DouyinIM", image_path, timeout: float = 20.0) -> dict:
    """在当前已选中的会话发送一张图片。支持 PNG/JPG/JPEG/GIF/WebP。"""
    path = Path(image_path).expanduser()
    if not path.is_file():
        return _make_result(False, False, reason=f"图片不存在：{path}")
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        return _make_result(False, False, reason=f"不支持的图片后缀：{path.suffix}")
    file_input = None
    for selector in IMAGE_INPUTS:
        try:
            loc = im.page.locator(selector).first
            if loc.count():
                file_input = loc
                break
        except Exception:
            continue
    if file_input is None:
        return _make_result(False, False, reason="找不到图片上传控件")
    sends_before, msg_before = im.snapshot_send_state()
    try:
        file_input.set_input_files(str(path))
    except Exception as exc:
        return _make_result(False, False, reason=f"图片写入失败：{exc}")
    # 等上传/预览把发送按钮点亮；最多 10s，避免固定 sleep 不够
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            btn = im.page.locator(SEL_SEND_BTN_READY).first
            if btn.count() and btn.is_visible():
                break
        except Exception:
            pass
        im.page.wait_for_timeout(200)
    im.page.wait_for_timeout(300)

    attempted = True
    try:
        im.trigger_send()
    except Exception as exc:
        return _make_result(False, attempted, reason=f"触发发送失败：{exc}")
    result = _wait_media_state(im, sends_before, msg_before, "", timeout)
    logger.info(
        f"[IMAGE] {path.name} -> {'成功' if result['ok'] else '未确认'}"
        f"（{result.get('via') or '-'}）"
    )
    return _make_result(result["ok"], attempted, via=result.get("via", ""), reason=result.get("reason", ""))


def _find_sticker_item(panel, sticker: Sticker):
    name = sticker.accessible_name or sticker.name
    try:
        candidates = panel.locator(".emojiEmojiItememojiItem").filter(has_text=name)
        count = candidates.count()
        for index in range(count):
            item = candidates.nth(index)
            desc = item.locator(".emojiEmojiItememojiItemDesc")
            try:
                if desc.count() and (desc.first.inner_text() or "").strip() == name:
                    return item
            except Exception:
                continue
    except Exception:
        pass
    selectors = (
        lambda: panel.get_by_role("img", name=name, exact=True),
        lambda: panel.get_by_role("button", name=name, exact=True),
        lambda: panel.locator(f'[aria-label="{_css_escape(name)}"]'),
        lambda: panel.locator(f'[title="{_css_escape(name)}"]'),
        lambda: panel.locator(f'[alt="{_css_escape(name)}"]'),
    )
    for factory in selectors:
        try:
            loc = factory().first
            if loc.count() and loc.is_visible():
                return loc
        except Exception:
            continue
    if sticker.fallback_index is not None:
        try:
            items = panel.locator('[role="button"], img, [aria-label], [title]')
            if items.count() > sticker.fallback_index:
                return items.nth(sticker.fallback_index)
        except Exception:
            pass
    return None


def send_sticker(im: "DouyinIM", sticker: Sticker, timeout: float = 20.0) -> dict:
    """在当前已选中的会话发送一个抖音原生表情。"""
    sends_before, msg_before = im.snapshot_send_state()
    attempted = False
    try:
        button = _first_visible(im.page, STICKER_BUTTONS)
        if button is None:
            return _make_result(False, False, reason="找不到表情按钮")
        if not _safe_click(button):
            return _make_result(False, False, reason="点击表情按钮失败")
        im.page.wait_for_timeout(700)
        panel = _first_visible(im.page, STICKER_PANELS)
        if panel is None:
            return _make_result(False, False, reason="找不到表情面板")

        if sticker.category:
            try:
                category = panel.get_by_text(sticker.category, exact=True)
                if category.count() and category.first.is_visible():
                    _safe_click(category.first)
                    im.page.wait_for_timeout(300)
            except Exception:
                pass

        item = _find_sticker_item(panel, sticker)
        if item is None:
            return _make_result(False, False, reason=f"找不到原生表情：{sticker.name}")
        resource_key = _sticker_resource_key(item)
        attempted = True
        if not _safe_click(item):
            return _make_result(False, True, reason="点击表情失败")
        im.page.wait_for_timeout(300)
        # 部分表情点击后还需要点发送
        try:
            ready = im.page.locator(SEL_SEND_BTN_READY).first
            if ready.count() and ready.is_visible():
                im.trigger_send()
        except Exception:
            pass
        result = _wait_media_state(im, sends_before, msg_before, resource_key, timeout)
        logger.info(
            f"[STICKER] {sticker.name} -> {'成功' if result['ok'] else '未确认'}"
            f"（{result.get('via') or '-'}）"
        )
        return _make_result(result["ok"], attempted, via=result.get("via", ""), reason=result.get("reason", ""))
    finally:
        _restore_composer(im)


def _open_share_panel(page, timeout_ms: int = 20000) -> None:
    last = ""
    for round_no in range(3):
        try:
            icon = page.locator(SHARE_ICON).first
            icon.wait_for(state="visible", timeout=timeout_ms if round_no == 0 else 8000)
            box = icon.bounding_box()
            if box:
                cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                page.mouse.move(cx, cy, steps=6)
                page.wait_for_timeout(400)
                page.mouse.move(cx + 2, cy + 1, steps=3)
            else:
                icon.hover(timeout=8000)
            for _ in range(6):
                page.wait_for_timeout(700)
                state = page.evaluate(JS_MARK_SHARE_PANEL)
                if state == "ok":
                    return
                last = state
            try:
                icon.click(timeout=5000)
                for _ in range(5):
                    page.wait_for_timeout(700)
                    if page.evaluate(JS_MARK_SHARE_PANEL) == "ok":
                        return
            except Exception as exc:
                last = f"点击分享失败({type(exc).__name__})"
            # headless 下真实点击可能被页面吞掉：再用 JS 合成点击兜底
            try:
                icon.evaluate(
                    """el => {
                        for (const t of ['mousedown', 'mouseup', 'click']) {
                            el.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, view: window }));
                        }
                    }"""
                )
                for _ in range(5):
                    page.wait_for_timeout(700)
                    if page.evaluate(JS_MARK_SHARE_PANEL) == "ok":
                        return
            except Exception as exc:
                last = f"JS 点击分享失败({type(exc).__name__})"
        except Exception as exc:
            last = f"分享按钮不可见({type(exc).__name__})"
        if round_no < 2:
            try:
                page.reload(wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(5000)
            except Exception:
                pass
    raise RuntimeError(f"分享浮层没有出现（{last}）")


def _share_to_friend(page, friend: str) -> str:
    panel = page.locator(f'[{SHARE_PANEL_ATTR}="1"]')
    try:
        search = panel.locator("input").first
        search.click(timeout=5000)
        try:
            search.fill(friend)
        except Exception:
            search.evaluate(
                """(el, value) => {
                    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
                    setter.call(el, value);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                }""",
                friend,
            )
        page.wait_for_timeout(1500)
    except Exception as exc:
        logger.warning(f"[VIDEO] 分享面板搜索失败：{exc}")
    state = page.evaluate(JS_MARK_SHARE_ROW, friend)
    if state == "ambiguous":
        raise RuntimeError("分享列表有多个同名好友，已取消发送")
    if state != "ok":
        try:
            search.fill("")
            page.wait_for_timeout(1200)
        except Exception:
            pass
        for _ in range(10):
            state = page.evaluate(JS_MARK_SHARE_ROW, friend)
            if state in ("ok", "ambiguous"):
                break
            try:
                page.evaluate(
                    """() => {
                      const p = document.querySelector('[data-im-share-panel="1"]');
                      const sc = p && [...p.querySelectorAll('*')].find(n => n.scrollHeight > n.clientHeight + 30);
                      if (sc) sc.scrollTop = sc.scrollHeight; else if (p) p.scrollTop = p.scrollHeight;
                    }"""
                )
            except Exception:
                pass
            page.wait_for_timeout(800)
    if state != "ok":
        raise RuntimeError(f"分享面板里找不到好友：{friend}（{state}）")
    btn = page.locator(f'[{SHARE_BTN_ATTR}="1"]').first
    if not btn.count() or not _safe_click(btn):
        raise RuntimeError("点击分享发送按钮失败")
    page.wait_for_timeout(2000)
    toast = ""
    try:
        toast = page.evaluate(JS_TOAST) or ""
    except Exception:
        pass
    if toast and any(word in toast for word in ("分享成功", "已发送", "发送成功", "已分享")):
        return "toast"
    try:
        row_text = page.evaluate(
            f"""() => {{ const r = document.querySelector('[{SHARE_ROW_ATTR}="1"]');
                       const b = document.querySelector('[{SHARE_BTN_ATTR}="1"]');
                       return {{ row: r ? (r.innerText||'').replace(/\\n+/g,' | ') : '',
                                 btn: b ? (b.innerText||'').trim() : '' }}; }}"""
        )
    except Exception:
        row_text = {}
    if row_text.get("btn") in {"已发送", "已分享", "发送成功", "分享成功"}:
        return "button"
    raise RuntimeError(f"分享发送未确认（toast={toast!r}, btn={(row_text or {}).get('btn')!r}）")


VIDEO_SOURCES = {
    "hot": ("热门视频", "https://www.douyin.com/hot"),
    "liked": ("我的喜欢", "https://www.douyin.com/user/self?showTab=like"),
}
VIDEO_LINK = re.compile(
    r"https?://(?:(?:www\.|m\.)?douyin\.com/(?:share/)?video/\d+|v\.douyin\.com/[\w-]+)/?(?:[?#].*)?",
    re.I | re.ASCII,
)


def _random_video(page, source: str, timeout: float) -> str:
    """仅从当前账号选定的来源取样，不回退到推荐视频。"""
    label, url = VIDEO_SOURCES[source]
    if source == "liked":
        # 个人主页上还会出现自己的作品和推荐，优先读取本页实际加载的喜欢列表。
        try:
            with page.expect_response(
                lambda r: urlsplit(r.url).path.rstrip("/") == "/aweme/v1/web/aweme/favorite",
                timeout=int(timeout * 1000),
            ) as response:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
        except PlaywrightTimeoutError:
            # 页面缓存命中时仅在喜欢列表内部查找，不能从整个主页随机选。
            selector = ':is([data-e2e="user-like-list"], [data-e2e="user-favorite-list"]) a[href*="/video/"]:visible'
        else:
            items = response.value.json().get("aweme_list") or []
            ids = {
                str(item.get("aweme_id")) for item in items
                if item.get("video") and not item.get("images")
                and re.fullmatch("[0-9]+", str(item.get("aweme_id")))
            }
            if not ids:
                raise RuntimeError("我的喜欢中没有可分享的视频")
            return "https://www.douyin.com/video/" + random.choice(sorted(ids))
    else:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        selector = 'a[href*="/video/"]:visible'
    links = page.locator(selector)
    try:
        links.first.wait_for(state="visible", timeout=int(timeout * 1000))
    except PlaywrightTimeoutError as exc:
        raise RuntimeError(f"{label}未加载或列表为空") from exc
    candidates = set()
    for index in range(2):
        if index:
            page.mouse.wheel(0, 1600)
        page.wait_for_timeout(1000)
        for href in links.evaluate_all("nodes => nodes.map(node => node.href)"):
            match = re.fullmatch(r"https://www\.douyin\.com/video/([0-9]+)/?(?:[?#].*)?", href)
            if match:
                candidates.add(f"https://www.douyin.com/video/{match[1]}")
    if not candidates:
        raise RuntimeError(f"{label}中没有可分享的视频")
    return random.choice(sorted(candidates))


def share_video_to_friend(
    im: "DouyinIM", video_url: str, friend_name: str, timeout: float = 30.0, *, source: str = ""
) -> dict:
    """在登录账号的独立标签页中选取并分享一条视频。"""
    if not (friend_name or "").strip() or not (video_url or source in VIDEO_SOURCES):
        return _make_result(False, False, reason="缺少视频来源或好友昵称")
    if video_url and not VIDEO_LINK.fullmatch(video_url):
        return _make_result(False, False, reason="无效的抖音视频链接")
    page = None
    attempted = False
    try:
        page = im.page.context.new_page()
        if not video_url:
            video_url = _random_video(page, source, timeout)
        page.goto(video_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(2500)
        if not VIDEO_LINK.fullmatch(page.url) or urlsplit(page.url).hostname == "v.douyin.com":
            raise RuntimeError("未打开抖音视频详情页，已取消分享")
        _open_share_panel(page, int(timeout * 1000))
        attempted = True
        via = _share_to_friend(page, friend_name)
        logger.info(f"[VIDEO] {video_url} -> {friend_name} 成功（{via}）")
        return _make_result(True, attempted, via=via)
    except Exception as exc:
        logger.warning(f"[VIDEO] {video_url} -> {friend_name} 失败：{exc}")
        return _make_result(False, attempted, reason=str(exc))
    finally:
        if page is not None:
            try:
                page.close()
            except Exception:
                pass
