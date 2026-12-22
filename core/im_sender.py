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

import hashlib
import logging
import os
import random
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from app import paths
from core import video_pool
from core.douyin_im import ImMonitor, SEL_SEND_BTN_READY, _first_visible

if TYPE_CHECKING:
    from core.douyin_im import DouyinIM

logger = logging.getLogger("douyin_im")

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}

IMAGE_INPUTS = (
    'input[type="file"][accept*="image"]',
    'input[type="file"]',
)

# 选择文件后弹出的「发送给 XX」确认弹窗（图片/文件通用），需点里面的“发送”按钮才真正发出
FILE_SEND_MODAL = '.MsgInputSendFileModalbox'
FILE_SEND_CONFIRM_BTNS = (
    '.MsgInputSendFileModalbtnSure',
    'button[data-apm-action="发送"]',
    '[class*="SendFileModal"] [class*="btnSure"]',
)
FILE_SEND_CANCEL_BTNS = (
    '.MsgInputSendFileModalbtnCancle',
    'button[data-apm-action="取消"]',
)

STICKER_BUTTONS = (
    'button[aria-label*="表情"]',
    '[role="button"][aria-label*="表情"]',
    '[title*="表情"]',
    'svg.messageMsgInputiconAction',
)
STICKER_PANELS = (
    # 真实面板容器：<div class="componentsemojiemojiPanel"><div class="componentsemojitabPanel">…表情项…
    '.componentsemojiemojiPanel',
    '.componentsemojitabPanel',
    '[class*="componentsemoji"]',
    '[class*="emojitab"]',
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
  out.imgSrcs = [...last.querySelectorAll('img')].map(img => img.src || '');
  return out;
})()"""

JS_MARK_SHARE_PANEL = r"""(() => {
  const visible = el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
  document.querySelectorAll('[__PANEL__],[data-im-share-search],[data-im-share-heading]').forEach(el => {
    el.removeAttribute('__PANEL__');
    el.removeAttribute('data-im-share-search');
    el.removeAttribute('data-im-share-heading');
  });
  for (const label of document.querySelectorAll('div,span,p,h2,h3')) {
    if (label.children.length || !visible(label) ||
        !/分享给(朋友|好友)/.test(label.textContent.trim())) continue;
    for (let p = label.parentElement; p && p !== document.body; p = p.parentElement) {
      const search = [...p.querySelectorAll('input:not([type=hidden])')].find(visible);
      if (!search) continue;
      // 不向上扩展到包含视频播放器或站点搜索栏的页面根节点。
      if (p.querySelector('video, [data-e2e="video-share-icon-container"]') && !p.matches('[role=dialog]')) break;
      p.setAttribute('__PANEL__', '1');
      search.setAttribute('data-im-share-search', '1');
      label.setAttribute('data-im-share-heading', '1');
      return 'ok';
    }
  }
  return 'no-panel';
})()""".replace("__PANEL__", SHARE_PANEL_ATTR)

JS_MARK_SHARE_ROW = r"""(name) => {
  document.querySelectorAll('[__ROW__],[__BTN__]').forEach(el => {
    el.removeAttribute('__ROW__');
    el.removeAttribute('__BTN__');
  });
  const panel = document.querySelector('[__PANEL__="1"]');
  if (!panel) return 'no-panel';
  const clean = s => (s || '').replace(/[\u200b\ufeff]/g, '').trim();
  const target = clean(name);
  if (!target) return 'missing-name';
  const visible = el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
  const action = el => /^(发送|分享)$/.test(clean(el.innerText)) && visible(el);
  const actions = [...panel.querySelectorAll('div,span,button,a,[role=button]')]
    .filter(el => action(el) && ![...el.children].some(action));
  // 搜索框 → 搜索结果 → 分享给朋友 → 推荐好友。推荐区可能重复显示同一人。
  // 标题在输入框上方的旧版浮层不分区，仍需在整个浮层内唯一匹配。
  const search = panel.querySelector('[data-im-share-search="1"]');
  const heading = panel.querySelector('[data-im-share-heading="1"]');
  const precedes = (a, b) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
  const searching = search && heading && clean(search.value) === target && precedes(search, heading);
  const hits = [];
  for (const leaf of actions) {
    if (searching && !(precedes(search, leaf) && precedes(leaf, heading))) continue;
    const btn = leaf.closest('button,[role=button]') || leaf;
    if (!panel.contains(btn) || btn.matches(':disabled,[aria-disabled=true]')) continue;
    for (let row = btn.parentElement; row && row !== panel; row = row.parentElement) {
      if (actions.some(other => other !== leaf && row.contains(other))) break;
      // 只比对完整昵称。搜索高亮的子串、第二行的账号和计数都不能单独命中。
      const info = [...row.children].find(el =>
        !el.contains(btn) && visible(el) && clean(el.innerText));
      if (!info) continue;
      const copy = info.cloneNode(true);
      copy.querySelectorAll('small,[aria-hidden=true]').forEach(el => el.remove());
      const firstLine = clean(info.innerText.split('\n')[0]);
      if (firstLine === target || clean(copy.textContent) === target) hits.push({row, btn});
      break;
    }
  }
  if (!hits.length) return 'not-found';
  if (hits.length !== 1) return 'ambiguous';
  hits[0].row.setAttribute('__ROW__', '1');
  hits[0].btn.setAttribute('__BTN__', '1');
  return 'ok';
}""".replace("__PANEL__", SHARE_PANEL_ATTR).replace("__ROW__", SHARE_ROW_ATTR).replace("__BTN__", SHARE_BTN_ATTR)

# 在点击前记录已有提示。即便浮层关闭或 React 替换按钮，也能读到短暂的新提示。
JS_WATCH_SHARE = r"""() => {
  const selector = '[data-e2e="toast"],[role=alert],[role=status],.semi-toast-content';
  const snapshot = () => [...document.querySelectorAll(selector)]
    .filter(el => el.getClientRects().length).map(el => [el, el.innerText.trim()]);
  let before = null;
  const row = document.querySelector('[data-im-share-row="1"]');
  const btn = document.querySelector('[data-im-share-btn="1"]');
  if (!row || !btn || !row.contains(btn)) return false;
  const done = () => [...row.querySelectorAll('button,span,div,[role=button]')].some(el =>
    el.getClientRects().length && /^(已发送|已分享|发送成功|分享成功|捎句话)$/.test(el.innerText.trim()));
  let alreadyDone = false;
  btn.addEventListener('click', () => {
    before = new Map(snapshot());
    alreadyDone = done();
  }, {capture:true, once:true});
  const observer = new MutationObserver(() => {
    if (!before || window.__imShareResult === 'failed') return;
    for (const [el, text] of snapshot()) {
      if (before.get(el) === text) continue;
      if (/失败|无法发送|无法分享|过于频繁|未发送|未分享/.test(text)) {
        window.__imShareResult = 'failed';
        return;
      }
      else if (/分享成功|发送成功|已分享|已发送/.test(text)) window.__imShareResult = 'toast';
    }
    if (!window.__imShareResult && row.isConnected && !alreadyDone && done())
      window.__imShareResult = 'button';
  });
  window.__imShareResult = '';
  observer.observe(document.body, {subtree:true, childList:true, characterData:true});
  return true;
}"""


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


def _norm_label(value) -> str:
    """去掉空白与零宽字符后比对表情名（desc 里可能带隐藏字符）。"""
    return re.sub(r"[\u200b\u200c\u200d\ufeff\s]+", "", str(value or ""))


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


def _wait_media_state(im, sends_before: int, msg_before: dict, timeout: float) -> dict:
    """HTTP 回执或稳定的新媒体气泡才算成功，关闭面板不代表送达。"""
    deadline = time.monotonic() + timeout
    stable_since = None
    reason = "未收到媒体发送回执"
    while time.monotonic() < deadline:
        try:
            state = im.page.evaluate(JS_MEDIA_STATE) or {}
        except Exception:
            state = {}
        receipts = im.mon.sends[sends_before:]
        new_media = (
            int(state.get("count") or 0) > int(msg_before.get("count") or 0)
            and state.get("lastFromMe") and state.get("imgSrcs")
        )
        if any(not rec.get("ok") for rec in receipts) or (new_media and state.get("failed")):
            return {"ok": False, "reason": "媒体发送失败"}
        if receipts and not state.get("pending"):
            return {"ok": True, "via": "http"}
        if new_media and not state.get("pending"):
            if stable_since is None:
                stable_since = time.monotonic()
            elif time.monotonic() - stable_since >= 0.6:
                return {"ok": True, "via": "dom"}
        else:
            stable_since = None
        if state.get("pending"):
            reason = "媒体消息仍在发送中"
        im.page.wait_for_timeout(150)
    return {"ok": False, "reason": reason}


def _visible_controls(page, selector):
    # humanize 动作只支持标准 CSS 和末尾 nth，不能把 :visible 交给 click/hover。
    controls = page.locator(selector)
    return [control for control in controls.all() if control.is_visible()]


WEBP_JPEG_CACHE_VERSION = b"webp-jpeg-v1"


def _is_webp_file(path: Path) -> bool:
    if path.suffix.lower() == ".webp":
        return True
    try:
        with path.open("rb") as fh:
            header = fh.read(12)
    except OSError:
        return False
    return header[:4] == b"RIFF" and header[8:12] == b"WEBP"


def _source_digest(path: Path) -> str:
    digest = hashlib.sha256(WEBP_JPEG_CACHE_VERSION)
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _webp_jpeg_cache_dir() -> Path:
    target = paths.APP_DIR / "media_cache" / "webp_jpeg"
    target.mkdir(parents=True, exist_ok=True)
    return target


def _write_jpeg(source: str | Path, target: str | Path) -> None:
    from PIL import Image, ImageOps

    with Image.open(source) as image:
        try:
            image.seek(0)
        except EOFError:
            pass
        frame = ImageOps.exif_transpose(image)
        if frame.mode == "RGB":
            rgb = frame
        elif frame.mode in ("RGBA", "LA") or "transparency" in frame.info:
            rgba = frame.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.getchannel("A"))
            rgb = background
        else:
            rgb = frame.convert("RGB")
        rgb.save(target, format="JPEG", quality=90, optimize=True)


def webp_to_jpeg(image_path) -> Path:
    """把 WebP 转成 JPEG 并缓存；同一内容再次发送时直接复用缓存。"""
    source = Path(image_path).expanduser()
    cache_dir = _webp_jpeg_cache_dir()
    digest = _source_digest(source)
    cached = cache_dir / f"{digest}.jpg"
    try:
        if cached.is_file() and cached.stat().st_size > 0:
            logger.debug(f"[IMAGE] 复用 WebP 转换缓存：{source.name} -> {cached.name}")
            return cached
    except OSError:
        pass
    fd, temp_name = tempfile.mkstemp(prefix=".webp_jpeg_", suffix=".jpg", dir=cache_dir)
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        _write_jpeg(source, temp_path)
        if temp_path.stat().st_size <= 0:
            raise ValueError("转换后的 JPEG 为空")
        try:
            os.replace(temp_path, cached)
        except OSError:
            if cached.is_file() and cached.stat().st_size > 0:
                temp_path.unlink(missing_ok=True)
                return cached
            raise
        logger.info(f"[IMAGE] WebP 已转为 JPEG 并缓存：{source.name} -> {cached.name}")
        return cached
    except Exception:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def send_image(im: "DouyinIM", image_path, timeout: float = 20.0) -> dict:
    """在当前已选中的会话发送一张图片。支持 PNG/JPG/JPEG/GIF/WebP，WebP 会先转 JPEG。"""
    path = Path(image_path).expanduser()
    if not path.is_file():
        return _make_result(False, False, reason=f"图片不存在：{path}")
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        return _make_result(False, False, reason=f"不支持的图片后缀：{path.suffix}")
    if _is_webp_file(path):
        source_path = path
        try:
            path = webp_to_jpeg(path)
        except Exception as exc:
            logger.warning(f"[IMAGE] WebP 转 JPEG 失败：{source_path}（{type(exc).__name__}: {exc}）")
            return _make_result(False, False, reason=f"WebP 转 JPEG 失败：{exc}")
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

    # 选择文件后抖音可能弹出「发送给 XX」确认弹窗（.MsgInputSendFileModalbox），
    # 必须点弹窗里的「发送」按钮才真正发出；也可能直接走预览+发送按钮。
    # 两者谁先出现就走谁，避免无谓固定等待。
    modal = False
    ready = False
    deadline = time.monotonic() + min(timeout, 10)
    while time.monotonic() < deadline:
        if im.mon.sends[sends_before:]:
            break
        try:
            if _visible_controls(im.page, FILE_SEND_MODAL):
                modal = True
                break
        except Exception:
            pass
        try:
            if len(_visible_controls(im.page, SEL_SEND_BTN_READY)) == 1:
                ready = True
                break
        except Exception:
            pass
        im.page.wait_for_timeout(150)
    # 再给弹窗一点呈现时间：若发送按钮已就绪但弹窗稍后出现，优先按弹窗处理
    if ready and not modal:
        for _ in range(6):
            try:
                if _visible_controls(im.page, FILE_SEND_MODAL):
                    modal = True
                    break
            except Exception:
                pass
            im.page.wait_for_timeout(100)

    if im.mon.sends[sends_before:]:
        result = _wait_media_state(im, sends_before, msg_before, timeout)
        return _make_result(result["ok"], True, via=result.get("via", ""), reason=result.get("reason", ""))
    if not (modal or ready):
        return _make_result(False, True, reason="图片预览未就绪，未触发发送")
    try:
        if modal:
            def modal_button(selectors):
                for selector in selectors:
                    buttons = _visible_controls(im.page, f"{FILE_SEND_MODAL} {selector}")
                    if len(buttons) == 1 and buttons[0].is_enabled():
                        return buttons[0]
                return None

            confirm = modal_button(FILE_SEND_CONFIRM_BTNS)
            while confirm is None and time.monotonic() < deadline:
                im.page.wait_for_timeout(100)
                confirm = modal_button(FILE_SEND_CONFIRM_BTNS)
            if confirm is None:
                cancel = modal_button(FILE_SEND_CANCEL_BTNS)
                if cancel is not None:
                    cancel.click(timeout=1500)
                return _make_result(False, True, reason="图片确认弹窗没有可用的发送按钮")
            confirm.click(timeout=3000)
        else:
            buttons = _visible_controls(im.page, SEL_SEND_BTN_READY)
            if len(buttons) != 1:
                return _make_result(False, True, reason="图片发送按钮已失效")
            buttons[0].click(timeout=3000)
        result = _wait_media_state(im, sends_before, msg_before, timeout)
    except Exception as exc:
        return _make_result(False, True, reason=f"图片发送未确认：{exc}")
    logger.info(
        f"[IMAGE] {path.name} -> {'成功' if result['ok'] else '未确认'}"
        f"（{result.get('via') or '-'}）"
    )
    return _make_result(result["ok"], True, via=result.get("via", ""), reason=result.get("reason", ""))


def _find_sticker_item(panel, sticker: Sticker, page=None):
    name = sticker.accessible_name or sticker.name
    # 真实 DOM：
    #   <div class="emojiEmojiItememojiItem" tabindex="0" ...>   ← 可点击项
    #     <div class="emojiEmojiItemimgBox"><img .../></div>
    #     <div class="emojiEmojiItememojiItemDesc">续火花</div>  ← 名字在这里
    # 先锁定完整表情项，再从项内选一个点击目标。
    # 面板 scoping 可能命中错误容器（class 不符），所以额外在整页兜底搜索。
    scopes = []
    if panel is not None:
        scopes.append(panel)
    if page is not None:
        scopes.append(page)

    for scope in scopes:
        try:
            candidates = scope.locator(".emojiEmojiItememojiItem")
            count = candidates.count()
            for index in range(count):
                item = candidates.nth(index)
                desc = item.locator(".emojiEmojiItememojiItemDesc")
                try:
                    if item.is_visible() and desc.count() and _norm_label(desc.first.inner_text()) == _norm_label(name):
                        return item
                except Exception:
                    continue
        except Exception:
            continue

    # 退路：按 aria/title/alt 文本匹配，但命中内部 img 时上溯到外层可点击项。
    for scope in scopes:
        if scope is page:
            continue  # 不要把聊天记录里同名的图片或按钮作为发送目标
        selectors = (
            lambda: scope.get_by_role("img", name=name, exact=True),
            lambda: scope.get_by_role("button", name=name, exact=True),
            lambda: scope.locator(f'[aria-label="{_css_escape(name)}"]'),
            lambda: scope.locator(f'[title="{_css_escape(name)}"]'),
            lambda: scope.locator(f'[alt="{_css_escape(name)}"]'),
        )
        for factory in selectors:
            try:
                loc = factory().first
                if loc.count() and loc.is_visible():
                    return _climb_to_sticker_item(loc)
            except Exception:
                continue

    if sticker.fallback_index is not None and sticker.fallback_index >= 0:
        for scope in scopes:
            try:
                items = scope.locator(".emojiEmojiItememojiItem")
                if items.count() > sticker.fallback_index and items.nth(sticker.fallback_index).is_visible():
                    return _climb_to_sticker_item(items.nth(sticker.fallback_index))
            except Exception:
                continue
    return None


def _climb_to_sticker_item(locator):
    """把命中的内部节点（如 img）上溯到外层可点击的 emojiEmojiItememojiItem。

    找不到外层时，退回 closest 了 data-popupid / tabindex 的祖先；都没有则原样返回。
    """
    try:
        outer = locator.locator(
            "xpath=ancestor-or-self::*[contains(@class,'emojiEmojiItememojiItem')][1]"
        )
        if outer.count():
            return outer.first
    except Exception:
        pass
    try:
        outer = locator.locator(
            "xpath=ancestor-or-self::*[@data-popupid or @tabindex][1]"
        )
        if outer.count():
            return outer.first
    except Exception:
        pass
    try:
        outer = locator.locator("xpath=ancestor::*[contains(@data-apm-action,'EmojiItem')][1]")
        if outer.count():
            return outer.first
    except Exception:
        pass
    return locator


def _open_stickers(page, synth: bool) -> bool:
    """只重试打开面板。真实点击未抛错也可能被吞，以可见内容为准。"""
    visible = page.locator(".emojiEmojiItememojiItem:visible, .componentsemojiemojiPanel:visible")
    if visible.count():
        return synth
    for selector in STICKER_BUTTONS:
        button = _first_visible(page, (selector,))
        if button is None:
            continue
        for synthetic in ([True] if synth else [False, True]):
            if visible.count():
                return synthetic
            try:
                if synthetic:
                    button.dispatch_event("click", timeout=3000)
                else:
                    button.click(timeout=3000)
                visible.first.wait_for(state="visible", timeout=3000)
                return synthetic
            except Exception:
                continue
    raise RuntimeError("未找到可用表情按钮或点击后面板未打开")


def _click_sticker_item(item, synth: bool) -> None:
    """点击一次即可发送。优先点击表情图，允许事件冒泡到外层项。"""
    target = item.evaluate_handle("""el =>
        el.querySelector('[data-apm-action="EmojiItem"]') || el.querySelector('img') || el
    """).as_element()
    if target is None:
        raise RuntimeError("表情项已失效")
    try:
        if synth:
            target.dispatch_event("click")
        else:
            target.click(timeout=3000)
    finally:
        target.dispose()


def send_sticker(im: "DouyinIM", sticker: Sticker, timeout: float = 20.0) -> dict:
    """在当前已选中的会话发送一个抖音原生表情。"""
    sends_before, msg_before = im.snapshot_send_state()
    attempted = False
    try:
        synth = _open_stickers(im.page, getattr(im, "_input_mode", lambda: "real")() == "synth")
        panel = _first_visible(im.page, STICKER_PANELS)
        # 面板 selector 可能随抖音改版变化；找不到也不直接失败，
        # 改为整页搜索表情项（表情项类名更稳定）。
        try:
            total_items = im.page.locator(".emojiEmojiItememojiItem").count()
        except Exception:
            total_items = -1
        logger.info(
            f"[STICKER] 合成点击={synth} 面板={'命中' if panel is not None else '未命中'} "
            f"页面表情项数={total_items} 目标={sticker.name}"
        )
        if panel is not None and sticker.category:
            try:
                category = panel.get_by_text(sticker.category, exact=True)
                if category.count() and category.first.is_visible():
                    if synth:
                        category.first.dispatch_event("click", timeout=3000)
                    else:
                        category.first.click(timeout=3000)
                    im.page.wait_for_timeout(300)
            except Exception:
                pass

        # 面板外壳可能先于内容渲染，避免在空面板中立即判定查找失败。
        try:
            im.page.locator(".emojiEmojiItememojiItem:visible").first.wait_for(
                state="visible", timeout=2500)
        except Exception:
            pass  # 仍允许通过面板内的无障碍名称定位
        item = _find_sticker_item(panel, sticker, page=im.page)
        if item is None:
            # 打印所有候选描述，便于改正版后定位名字是否对得上
            try:
                names = im.page.locator(".emojiEmojiItememojiItemDesc").all_inner_texts()
            except Exception:
                names = []
            logger.warning(f"[STICKER] 找不到原生表情：{sticker.name}；面板里现有：{names}")
            return _make_result(False, False, reason=f"找不到原生表情：{sticker.name}")
        attempted = True
        _click_sticker_item(item, synth)
        result = _wait_media_state(im, sends_before, msg_before, timeout)
        logger.info(
            f"[STICKER] {sticker.name} -> {'成功' if result['ok'] else '未确认'}"
            f"（{result.get('via') or '-'}）"
        )
        return _make_result(result["ok"], attempted, via=result.get("via", ""), reason=result.get("reason", ""))
    except Exception as exc:
        return _make_result(False, attempted, reason=f"表情发送未确认：{exc}")
    finally:
        _restore_composer(im)


def _open_share_panel(page, timeout_ms: int = 20000) -> None:
    """只操作当前可见的视频，避免命中预加载的上一条或下一条。"""
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        icons = _visible_controls(page, SHARE_ICON)
        if len(icons) == 1:
            icon = icons[0]
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("没有唯一可见的视频分享入口，请检查视频状态和登录状态")
        page.wait_for_timeout(150)
    icon.hover(timeout=timeout_ms)
    for action in ("hover", "click"):
        if action == "click":
            icon.click(timeout=3000)
        until = time.monotonic() + (3 if action == "hover" else 6)
        while time.monotonic() < until:
            if page.evaluate(JS_MARK_SHARE_PANEL) == "ok":
                return
            page.wait_for_timeout(150)
    raise RuntimeError("视频分享浮层未出现或没有可见的好友搜索框")


def _find_share_recipient(page, friend: str) -> None:
    search = page.locator('[data-im-share-search="1"]')
    try:
        search.fill(friend, timeout=4000)
    except PlaywrightTimeoutError:
        if not search.is_visible():
            raise RuntimeError("分享浮层的好友搜索框已关闭")
    if search.input_value(timeout=1500).strip() != friend:
        # 受控输入框未接受中文输入时，通知页面更新搜索条件。
        search.evaluate("""(el, name) => {
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, name);
            el.dispatchEvent(new Event('input', {bubbles:true}));
        }""", friend)
    # 等待防抖搜索及异步列表替换。只认连续两次唯一精确匹配的结果。
    matched = False
    page.wait_for_timeout(550)
    for _ in range(24):
        if page.evaluate(JS_MARK_SHARE_PANEL) != "ok":
            raise RuntimeError("搜索时分享浮层已关闭")
        state = page.evaluate(JS_MARK_SHARE_ROW, friend)
        if state == "ambiguous":
            raise RuntimeError("分享列表有多个同名好友，已取消发送")
        if state == "ok" and matched:
            if search.input_value(timeout=1500).strip() != friend:
                raise RuntimeError("分享搜索内容已改变，已取消发送")
            return
        matched = state == "ok"
        page.wait_for_timeout(200)
    raise RuntimeError("分享面板没有唯一匹配的好友，已取消发送")


def _share_to_friend(page, timeout: float = 8.0) -> str:
    """最终动作只允许点击一次。点击后即使未收到回执也不能再次提交。"""
    monitor = ImMonitor(page)
    try:
        page.locator(f'[{SHARE_BTN_ATTR}="1"]').click(timeout=3000)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = page.evaluate("() => window.__imShareResult")
            if result == "failed" or any(not rec.get("ok") for rec in monitor.sends):
                raise RuntimeError("抖音提示分享失败")
            if monitor.sends:
                return "http"
            if result in ("button", "toast"):
                return result
            page.wait_for_timeout(150)
        raise RuntimeError("点击分享后未收到发送回执，避免重复发送")
    finally:
        monitor.detach()


VIDEO_SOURCES = {
    "hot": ("热门视频", "https://www.douyin.com/hot"),
    "liked": ("我的喜欢", "https://www.douyin.com/user/self?showTab=like"),
}
VIDEO_LINK = re.compile(
    r"https?://(?:(?:www\.|m\.)?douyin\.com/(?:share/)?video/\d+|v\.douyin\.com/[\w-]+)/?(?:[?#].*)?",
    re.I | re.ASCII,
)


def _video_id(url: str) -> str:
    if not VIDEO_LINK.fullmatch(url):
        return ""
    match = re.search(r"/video/([0-9]+)", urlsplit(url).path)
    return match[1] if match else ""


def _random_video(page, source: str, timeout: float, *, tags=None, categories=None) -> str:
    """仅从当前账号选定的来源取样，不回退到推荐视频。"""
    source_name = str(source or "").strip()
    tag_list = video_pool.parse_keywords(tags)
    if source_name not in VIDEO_SOURCES:
        return video_pool.pick_video(
            page,
            source_name,
            timeout=timeout,
            tags=tag_list or None,
            categories=categories,
        )
    if tag_list:
        if source_name == "liked":
            label = "我的喜欢"
            items = video_pool.collect_likes(page, timeout=timeout, scrolls=5)
        else:
            label = "热门视频"
            items = video_pool.collect_hot(page, timeout=timeout, scrolls=2)
        matches = video_pool.filter_items(items, tag_list)
        if not matches:
            raise RuntimeError(f"{label}中没有匹配的视频")
        return random.choice(matches)["url"]
    label, url = VIDEO_SOURCES[source_name]
    if source_name == "liked":
        # 个人主页上还会出现自己的作品和推荐，优先读取本页实际加载的喜欢列表。
        try:
            with page.expect_response(
                lambda r: urlsplit(r.url).path.rstrip("/") == "/aweme/v1/web/aweme/favorite",
                timeout=int(timeout * 1000),
            ) as response:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
        except PlaywrightTimeoutError:
            # 页面缓存命中时仅在喜欢列表内部查找，不能从整个主页随机选。
            selector = '[data-e2e="user-like-list"] a[href*="/video/"]:visible'
        else:
            items = response.value.json().get("aweme_list") or []
            ids = {
                str(item.get("aweme_id")) for item in items
                if isinstance(item, dict) and item.get("video") and not item.get("images")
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
    im: "DouyinIM",
    video_url: str,
    friend_name: str,
    timeout: float = 30.0,
    *,
    source: str = "",
    tags=None,
) -> dict:
    """在登录账号的独立标签页中选取并分享一条视频。"""
    supported = source in VIDEO_SOURCES or video_pool.is_video_source(source)
    if not (friend_name or "").strip() or not (video_url or supported):
        return _make_result(False, False, reason="缺少视频来源或好友昵称")
    if video_url and not VIDEO_LINK.fullmatch(video_url):
        return _make_result(False, False, reason="无效的抖音视频链接")
    page = None
    attempted = False
    try:
        page = im.page.context.new_page()
        if not video_url:
            video_url = _random_video(page, source, timeout, tags=tags)
        page.goto(video_url, wait_until="domcontentloaded", timeout=60000)
        requested_id = _video_id(video_url)
        if not requested_id and not _video_id(page.url):
            page.wait_for_url(lambda url: bool(_video_id(url)), timeout=int(timeout * 1000))
        opened_id = _video_id(page.url)
        if not opened_id or (requested_id and requested_id != opened_id):
            raise RuntimeError("未打开指定的抖音视频详情页，已取消分享")
        _open_share_panel(page, int(timeout * 1000))
        _find_share_recipient(page, friend_name.strip())
        if _video_id(page.url) != opened_id:
            raise RuntimeError("视频已切换，已取消分享")
        if not page.evaluate(JS_WATCH_SHARE):
            raise RuntimeError("分享按钮已失效，已取消发送")
        attempted = True
        via = _share_to_friend(page, min(timeout, 8.0))
        logger.info(f"[VIDEO] 视频 {opened_id} 分享成功（{via}）")
        return _make_result(True, attempted, via=via)
    except Exception as exc:
        label = video_pool.source_label(source) if source else "指定视频"
        logger.warning(f"[VIDEO] {label} 分享失败：{exc}")
        return _make_result(False, attempted, reason=str(exc))
    finally:
        if page is not None:
            try:
                page.close()
            except Exception:
                pass
