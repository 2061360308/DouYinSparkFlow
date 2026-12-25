"""core/douyin_im.py
抖音网页版 IM 会话扫描库 —— 传一个 page，内部自己开门、自己滚、自己找人。

三个关键约定
    1. `DouyinIM(page)` 内部立即挂只读监听钩子，然后才 goto 打开聊天页。
       顺序不可颠倒：钩子必须早于导航，否则首屏响应会漏。
    2. `on_ready(cb)` 注册就绪回调。库自己完成「登录校验 + 会话列表就绪」两道门禁，
       终态通过 status 区分，结果对象同一形状（见 ReadyResult）。
    3. `iter_find_and_select(targets)` 从头滚到尾逐个找人。
       yield 出来的那一刻，该会话已经被选中且 conv_id 已校验过 ——
       调用方拿到就能直接输入、发送，不需要再定位。

不做什么
    - 不模拟人类操作。cloakbrowser 以 `humanize=True` 启动时已自带拟人化，
      本库只负责点对地方，不重复加随机延迟。
    - 不自己构造任何请求。全程只读监听，不签名、不重放。
    - 不假设会话列表非虚拟化。列表是虚拟化的（同时渲染约 7-10 个窗口），
      因此采集必须边滚边累积，且到底判定不能用条目数。

本文件是自足的：解析层（选择器 / 页面内表达式 / protobuf 解码 / SSR 抓取 /
只读监听器 / 登录态判定 / 身份算法）全部内联在此
本文件结构：
    一、选择器          二、页面内表达式      三、protobuf 解码
    四、SSR 登录态      五、身份算法          六、只读监听器 ImMonitor
    七、登录态判定      八、DouyinIM 主体
"""

import time
import traceback
import json
import re
import unicodedata
from urllib.parse import unquote

from utils.config import get_config
from utils.logger import setup_logger

# 本模块的日志器。名字固定 "douyin_im"，与 core.tasks 的 "app" 分开，
# 便于单独按 logger 名过滤。级别取自 .env 的 LOG_LEVEL（utils.config 统一读）。
#
# 注意：这里在模块导入时就初始化。utils.config 是纯 env 读取、无网络、无 IO，
# 所以 import 期调用是安全的（它自己的 config 也是这么读的）。
logger = setup_logger("douyin_im", level=get_config().get("logLevel", "Info"))

# 单次调用超过这么多秒就告警（Playwright 默认超时 120s，静默等待期间日志无输出）
SLOW_CALL_SECONDS = 3.0


def _brief(exc) -> str:
    """异常压成一行（Playwright 的异常常带多行 Call log）。"""
    return f"{type(exc).__name__}: {' '.join(str(exc).split())}"


def _slow_warn(label: str, elapsed: float) -> None:
    """慢调用告警。成功返回的慢调用同样要报。"""
    if elapsed >= SLOW_CALL_SECONDS:
        logger.warning(f"[SLOW] {label} 耗时 {elapsed:.1f}s")


CHAT_URL = "https://www.douyin.com/chat"

# 会话项行高（CSS 实测 height:67px），用于按 data-index 估算 scrollTop
ROW_HEIGHT = 67

# 会话列表的独立容器。主容器之外还有折叠组与陌生人组，
# 它们各自是独立滚动容器，主容器扫不到 —— 见 DouyinIM.fold_groups。
SEL_LIST_FOLD = ".conversationFoldConversationListlistWrapper"
SEL_LIST_STRANGER = ".conversationStrangerConversationListlistWrapper"

# ===========================================================================
# 一、选择器（全部来自 HAR 里 pcim 打包产物的 CSS/JS 原文）
# ===========================================================================

SEL_ITEM = '[data-e2e="conversation-item"]'          # 会话项官方挂点
SEL_TITLE = ".conversationConversationItemtitle"     # 会话显示名（备注优先）
SEL_LIST = ".conversationConversationListwrapper"    # 列表滚动容器
SEL_CUR = ".conversationConversationItemcurConversation"  # 当前选中态
SEL_LOGIN_BOX = '[data-e2e="login-container"]'       # 未登录时渲染
SEL_AVATAR = '[data-e2e="user-avatar-card"]'         # 登录后头像卡
SEL_MSG_ITEM = '[data-e2e="msg-item-content"]'
SEL_MSG_FROM_ME = ".MessageBoxContentisFromMe"
SEL_SEND_BTN = ".messageMsgInputpublishBtn"
SEL_SEND_BTN_READY = ".messageMsgInputpublishBtn.messageMsgInputpublishRedBtn"  # 有内容可发

# 输入框：优先 contenteditable 本体（humanize 的"可编辑"检查能过），容器兜底
EDITOR_CANDIDATES = (
    '[data-e2e="msg-input"] .public-DraftEditor-content',
    '.DraftEditor-root [contenteditable="true"]',
    '.messageEditorimChatEditorContainer',
)

# 搜索框 fallback（参考 douyin-auto-fire 的 DouyinChat.open_target）
SEARCH_INPUTS = (
    'input[placeholder*="搜索"]',
    'input[placeholder="搜索"]',
    '[role="textbox"][placeholder*="搜索"]',
    'input[aria-label*="搜索"]',
    '[role="textbox"][aria-label*="搜索"]',
)
SEARCH_ITEM_BOXES = (
    '[class*="SearchPanelitembox"]',
    '[class*="SearchPanelitem-box"]',
    '[class*="SearchPanelitem_box"]',
)
SEARCH_NAME_SELECTORS = (
    '[class*="SearchPanelitemtitle"]',
    '[class*="SearchPanelitemTitle"]',
    '[class*="SearchPanelitem_title"]',
    '[class*="SearchPanelitem-title"]',
    '[class*="SearchPanelitemname"]',
    '[class*="SearchPanelitemName"]',
    '[class*="SearchPanelitem_name"]',
    '[class*="SearchPanelitem-name"]',
)
SEARCH_CHAT_BUTTONS = (
    '[class*="SearchPanelitemchat_btn"]',
)
SEARCH_ROW_SELECTORS = (
    '[data-e2e="conversation-item"]',
    '[class*="conversationConversationItem"]',
    '[class*="conversation-item"]',
    '[class*="ConversationItem"]',
)
SEARCH_ROW_TITLE_SELECTORS = (
    '.conversationConversationItemtitle',
    '[class*="ConversationItemtitle"]',
    '[class*="ConversationItemTitle"]',
    '[class*="conversation-item-title"]',
    '[class*="conversation-item-Title"]',
)

# ===========================================================================
# 二、页面内执行表达式（page.evaluate 直接跑，返回结构化结果）
# ===========================================================================

JS_LOGIN_DOM = """(() => ({
  loginVisible: !!document.querySelector('[data-e2e="login-container"]'),
  avatarCard: !!document.querySelector('[data-e2e="user-avatar-card"]'),
  hasChatRoot: !!document.querySelector('[data-e2e="msg-input"]')
            || !!document.querySelector('.conversationConversationListwrapper'),
  itemCount: document.querySelectorAll('[data-e2e="conversation-item"]').length,
}))()"""

# 采集当前窗口的会话：DOM 字段 + React fiber 里的 conversation 模型。
# 注意：虚拟列表下这里只返回当前窗口那 7-10 项，不是全部好友。
JS_COLLECT = """(() => {
  const ITEM = '[data-e2e="conversation-item"]';

  function convOf(el) {
    const keys = Object.keys(el).filter(k => k.startsWith('__reactProps$') || k.startsWith('__reactFiber$'));
    for (const k of keys) {
      if (k.startsWith('__reactProps$')) {
        const p = el[k];
        if (p && p.conversation && (p.conversation.id || p.conversation.conversationId)) return p.conversation;
        continue;
      }
      let f = el[k], d = 0;
      while (f && d++ < 30) {
        const p = f.memoizedProps;
        if (p && p.conversation && (p.conversation.id || p.conversation.conversationId)) return p.conversation;
        f = f.return;
      }
    }
    return null;
  }
  // 标题里的空格被前端 TextKeepSpaces 换成了 U+00A0（源码明文 replace(/ /g,"\\xa0")），
  // 不还原的话标题会带隐形字符，落库/比较都容易踩坑。
  const clean = s => s == null ? null : String(s).replace(/\\u00a0/g, ' ').replace(/\\s+/g, ' ').trim();
  const txt = (el, s) => { const n = el.querySelector(s); return n ? clean(n.textContent) : null; };
  const has = (el, s) => !!el.querySelector(s);
  const safe = fn => { try { return fn(); } catch (e) { return null; } };

  return [...document.querySelectorAll(ITEM)].map((el, index) => {
    const conv = convOf(el);
    const convId = conv ? (conv.id || conv.conversationId || null) : null;
    // toParticipantUserId / toParticipantSecUserId 是 prototype getter（内部拿 this.ctx 比对自己 uid），
    // 包装一层 try：会话被折叠/退出时 getter 可能抛错，不能让整个采集挂掉。
    const uidRaw = conv ? safe(() => conv.toParticipantUserId ?? null) : null;
    // 虚拟列表 item 容器上的 data-index（库代码 jsx("div",{"data-index":e.index})）。
    // 它是「渲染序号」不是身份，重排/虚拟化会变，只作调试与交叉验证用。
    const holder = el.closest('[data-index]');
    return {
      index,
      dataIndex: holder ? Number(holder.getAttribute('data-index')) : null,
      convId,
      type: conv ? (conv.type ?? null) : null,
      uid: (uidRaw === null || uidRaw === undefined) ? null : String(uidRaw),
      secUid: conv ? safe(() => conv.toParticipantSecUserId ?? null) : null,
      shortId: conv ? (conv.shortId ?? conv.short_id ?? null) : null,
      participantCount: conv ? (conv.participantCount ?? null) : null,
      title: txt(el, '.conversationConversationItemtitle'),
      desc: txt(el, '.ConversationItemDescwrapper'),
      unread: txt(el, '.ConversationItemUnReadCountim-saas-unreadCountBadge'),
      isCurrent: el.matches('.conversationConversationItemcurConversation')
                 || has(el, '.conversationConversationItemcurConversation'),
      isMuted: has(el, '.ConversationItemTagNextToTitlemuteIcon'),
      isOnline: has(el, '.ConversationItemDesconlineStatus'),
      fromFiber: !!conv,
    };
  });
})()"""

# 与实际扫描共用会话身份提取。头像是装饰资源，不应阻塞扫描。
JS_LIST_READY = """(() => {
  const box = document.querySelector('.conversationConversationListwrapper');
  if (!box || box.clientHeight <= 0) return {ready: false, why: 'no-container', count: 0};
  const rows = """ + JS_COLLECT + """;
  const items = document.querySelectorAll('[data-e2e="conversation-item"]');
  const visible = rows.filter(r => {
    const el = items[r.index];
    return box.contains(el) && el.getClientRects().length && el.offsetHeight > 0
           && getComputedStyle(el).visibility === 'visible';
  });
  const usable = visible.filter(r => r.title && r.convId);
  return {ready: usable.length > 0 && usable.length === visible.length,
          count: visible.length, usable: usable.length,
          why: !visible.length ? 'no-item' : 'incomplete-rows'};
})()"""

# 滚动状态。三个量各管各的，别混：
#   atBottom  —— 用户是否滚到底（我们要的）
#   notFilled —— 内容还没填满容器（前端用它决定要不要继续补页，不是到底）
JS_SCROLL_PROBE = """(() => {
  const el = document.querySelector('.conversationConversationListwrapper');
  if (!el) return { found: false };
  return {
    found: true,
    scrollTop: Math.round(el.scrollTop),
    scrollHeight: el.scrollHeight,
    clientHeight: el.clientHeight,
    atBottom: el.scrollTop + el.clientHeight >= el.scrollHeight - 1,
    notFilled: el.scrollHeight <= el.clientHeight + 1,
    count: document.querySelectorAll('[data-e2e="conversation-item"]').length,
  };
})()"""

# 按绝对像素滚动。虚拟列表用 scrollTo 比 scrollBy 可控：
# 外部在 yield 期间可能改变布局，相对位移会累积误差。
JS_SCROLL_TO = """(top) => {
  const el = document.querySelector('.conversationConversationListwrapper');
  if (!el) return false;
  el.scrollTo({ top: top, behavior: 'instant' });
  return true;
}"""

# 记录扫描进度用的最小指纹：只要 data-index 与标题
JS_WINDOW_FINGERPRINT = """(() => {
  const items = [...document.querySelectorAll('[data-e2e="conversation-item"]')];
  const idx = items.map(el => {
    const h = el.closest('[data-index]');
    return h ? Number(h.getAttribute('data-index')) : null;
  }).filter(v => v !== null);
  return { count: items.length, minIndex: idx.length ? Math.min(...idx) : null,
           maxIndex: idx.length ? Math.max(...idx) : null };
})()"""

JS_EDITOR_EMPTY = """(() => {
  const ed = document.querySelector('[data-e2e="msg-input"] .public-DraftEditor-content')
          || document.querySelector('.DraftEditor-root [contenteditable="true"]')
          || document.querySelector('.messageMsgInput [contenteditable="true"]')
          || document.querySelector('[data-e2e="msg-input"] [contenteditable="true"]');
  if (!ed) return null;
  return (ed.textContent || '').trim().length === 0;
})()"""

JS_EDITOR_CLEAR = """(() => {
  const ed = document.querySelector('[data-e2e="msg-input"] .public-DraftEditor-content')
          || document.querySelector('.DraftEditor-root [contenteditable="true"]')
          || document.querySelector('.messageMsgInput [contenteditable="true"]')
          || document.querySelector('[data-e2e="msg-input"] [contenteditable="true"]');
  if (!ed) return false;
  ed.focus();
  const sel = window.getSelection();
  const r = document.createRange();
  r.selectNodeContents(ed);
  sel.removeAllRanges();
  sel.addRange(r);
  document.execCommand('delete');
  return true;
})()"""

JS_CURRENT_CONV = """(() => {
  const rows = """ + JS_COLLECT + """;
  const selected = rows.filter(r => r.isCurrent);
  if (selected.length !== 1) return null;
  const {index, title, convId} = selected[0];
  return {index, title, convId};
})()"""

JS_SEL_DIAG = """((p) => {
  const items = [...document.querySelectorAll('[data-e2e="conversation-item"]')];
  let anyCur = 0, curSample = null;
  for (const e of document.querySelectorAll('*')) {
    const cn = e.className;
    if (typeof cn === 'string' && cn.indexOf('curConversation') >= 0) {
      anyCur++;
      if (!curSample) curSample = e.tagName + '|' + cn.slice(0, 80);
    }
  }
  let fromPoint = null;
  try {
    const px = (p && p.px) || 0, py = (p && p.py) || 0;
    const el = document.elementFromPoint(px, py);
    fromPoint = (el ? el.tagName + '#' + (el.getAttribute('data-e2e') || '') + '|' + String(el.className).slice(0, 60) : 'null') + ' @' + px + ',' + py;
  } catch (e) { fromPoint = 'err:' + e; }
  return {
    viewport: [window.innerWidth, window.innerHeight],
    dpr: window.devicePixelRatio,
    itemCount: items.length,
    curCount: document.querySelectorAll('.conversationConversationItemcurConversation').length,
    anyCurClass: anyCur,
    curSample: curSample,
    listBox: !!document.querySelector('[data-e2e="conversation-list"]'),
    msgInput: !!document.querySelector('[data-e2e="msg-input"]'),
    editor: !!document.querySelector('.public-DraftStyleDefault-block, [contenteditable="true"]'),
    chat: !!document.querySelector('[data-e2e="message-list"], .messageList, [data-e2e="chat-content"]'),
    fromPoint: fromPoint,
    titles: items.slice(0, 8).map(e => (e.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 18)),
  };
})"""

JS_EDITOR_EXISTS = """(() => {
  return !!(document.querySelector('[data-e2e="msg-input"] .public-DraftEditor-content')
         || document.querySelector('.DraftEditor-root [contenteditable="true"]')
         || document.querySelector('.messageMsgInput [contenteditable="true"]')
         || document.querySelector('[data-e2e="msg-input"] [contenteditable="true"]'));
})()"""

# 合成输入：一次只处理一行，由 Python 侧逐行调用、行间留出重渲染时间。
#
# 不能在一个 JS 循环里连插：Draft.js 每收到一次 beforeinput 都会重渲染
# contenteditable，DOM 选区随之失效。连插多行时第 2 行起 execCommand 会静默
# no-op，症状是「只发出去第一行，后面全是空行」。所以这里做成单行原语：
# 每次重新取节点、把光标强制移到末尾、再用 textContent 长度自校验插入是否真的发生。
JS_TYPE_LINE = """((p) => {
  const pick = () => document.querySelector('[data-e2e="msg-input"] .public-DraftEditor-content')
          || document.querySelector('.DraftEditor-root [contenteditable="true"]')
          || document.querySelector('.messageMsgInput [contenteditable="true"]')
          || document.querySelector('[data-e2e="msg-input"] [contenteditable="true"]')
          || document.querySelector('[contenteditable="true"]');
  const caretToEnd = (ed) => {
    ed.focus();
    try {
      const r = document.createRange();
      r.selectNodeContents(ed);
      r.collapse(false);
      const s = window.getSelection();
      s.removeAllRanges();
      s.addRange(r);
    } catch (e) {}
    return ed;
  };
  const softBreak = (ed) => {
    for (const t of ['keydown', 'keyup']) {
      ed.dispatchEvent(new KeyboardEvent(t, {
        key: 'Enter', code: 'Enter', keyCode: 13, which: 13,
        shiftKey: true, bubbles: true, cancelable: true,
      }));
    }
  };
  let ed = pick();
  if (!ed) return { err: 'no-editor' };
  const res = { ins: true, grew: 0, retry: false };
  if (p.text) {
    ed = caretToEnd(ed);
    const before = (ed.textContent || '').length;
    let ok = document.execCommand('insertText', false, p.text);
    let after = (ed.textContent || '').length;
    if (!ok || after <= before) {
      // 选区被重渲染吃掉时再补一次：重取节点 + 重设光标
      const e2 = caretToEnd(pick() || ed);
      ok = document.execCommand('insertText', false, p.text);
      after = (e2.textContent || '').length;
      res.retry = true;
    }
    res.ins = ok;
    res.grew = after - before;
  }
  if (p.enter) softBreak(pick() || ed);
  res.len = ((pick() || ed).textContent || '').length;
  return res;
})"""

JS_CLICK_SEND = """(() => {
  const b = document.querySelector('.messageMsgInputpublishBtn.messageMsgInputpublishRedBtn')
         || document.querySelector('[data-e2e="msg-send"]')
         || document.querySelector('.messageMsgInputpublishBtn');
  if (!b) return null;
  for (const t of ['mousedown', 'mouseup', 'click']) {
    b.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, view: window }));
  }
  return 'js';
})()"""


JS_MSG_STATE = """(() => {
  const items = document.querySelectorAll('[data-e2e="msg-item-content"]');
  const last = items[items.length - 1];
  return {
    count: items.length,
    lastFromMe: last ? !!last.closest('.MessageBoxContentisFromMe') : null,
    lastText: last ? last.innerText.trim() : null,
    pending: !!last?.closest('.MessageBoxContentisFromMe')?.querySelector(
      '.semi-spin,[class*="im-saas-message-spin"],[data-icon="spin"]'),
    failed: !!last?.closest('.MessageBoxContentisFromMe')?.querySelector(
      '[aria-label*="重试"],[title*="重试"],[class*="SendStatusretry"],[class*="sendFailed"]'),
  };
})()"""

# ===========================================================================
# 三、protobuf 最小解码（Python 原生大整数，不存在 JS 的 2^53 精度坑）
# ===========================================================================

JS_CHAT_MESSAGES = """(identity) => {
  const convId = typeof identity === 'string' ? identity : identity.conv_id;
  const selfUid = typeof identity === 'string' ? '' : String(identity.self_uid || '');
  const includeMedia = typeof identity === 'object' && !!identity.include_media;
  // 仅认明确的目标 UID。@所有人（0）、同名文本和缺失的身份都不能触发回复。
  const mentionsMe = msg => {
    if (!selfUid || selfUid === '0') return false;
    const raw = msg.ext?.['s:mentioned_users'];
    const ids = typeof raw === 'string' && raw ? raw.split(',') : msg.mentionedUsers;
    return Array.isArray(ids) && ids.some(id =>
      (typeof id === 'string' || Number.isSafeInteger(id)) && String(id).trim() === selfUid);
  };
  const clean = value => typeof value === 'string' ? value.trim().slice(0, 500) : '';
  const mediaText = (content, el) => {
    if (!includeMedia || !content || typeof content !== 'object') return '';
    const video = content.aweme || content.video || {};
    const card = el.querySelector('a[href*="/video/"], a[href*="/share/video/"]');
    if (content.aweme_id || content.awemeId || content.itemId || content.item_id ||
        video.aweme_id || video.awemeId || card) {
      // 实际分享卡片的描述在 content_title，评论分享在 aweme_title；content_name 是作者。
      const title = clean(content.content_title) || clean(content.aweme_title) ||
                    clean(content.title) || clean(content.desc) || clean(content.aweme_name) ||
                    clean(video.content_title) || clean(video.aweme_title) ||
                    clean(video.title) || clean(video.desc) || (card ? clean(card.textContent) : '');
      return '[对方分享了视频' + (title ? '，标题/描述：' + title : '') + '；未观看视频内容]';
    }
    const emoji = clean(content.emoji);
    const sticker = content.sticker || content.emoticon || {};
    const label = clean(content.display_name) || clean(content.sticker_name) ||
                  clean(sticker.display_name) || clean(sticker.name) || clean(content.alt);
    if (emoji || content.sticker_id || content.stickerId || content.sticker || content.emoticon) {
      return '[对方发送了表情' + (emoji || label ? '：' + (emoji || label) : '') + '；未识别图像内容]';
    }
    // 无名称的表情/图片仍可触发自然回应，不把资源链接交给模型或假装看到了图像。
    if (content.resource_url || content.url || content.url_list || content.image || content.image_url ||
        el.querySelector('img')) {
      const img = el.querySelector('img');
      const alt = label || (img ? clean(img.alt) : '');
      return '[对方发送了表情或图片' + (alt ? '，标签：' + alt : '') + '；未识别图像内容]';
    }
    return '';
  };
  const seen = new Set();
  const result = [];
  for (const el of document.querySelectorAll('[data-e2e="msg-item-content"]')) {
    const key = Object.keys(el).find(k => k.startsWith('__reactFiber'));
    let fiber = key ? el[key] : null;
    let msg = null;
    for (let i = 0; fiber && i < 20; i++, fiber = fiber.return) {
      const m = fiber.memoizedProps && fiber.memoizedProps.message;
      if (m && m.serverId && m.createdAt) { msg = m; break; }
    }
    if (!msg) continue;
    try {
      // 必须有会话身份，避免切换会话时残留的上一屏消息串入上下文。
      if (String(msg.conversationId) !== convId) continue;
      const id = String(msg.serverId);
      if (seen.has(id)) continue;
      seen.add(id);
      const content = typeof msg.content === 'string' ? JSON.parse(msg.content) : msg.content;
      const plainText = content && content.text;
      const text = (typeof plainText === 'string' && plainText.trim()) || mediaText(content, el);
      if (!text) continue;
      const timestamp = new Date(msg.createdAt).getTime() / 1000;
      if (!Number.isFinite(timestamp) || timestamp <= 0) continue;
      // DOM 发送方标记补充模型判断，避免把自己发的消息再次交给 AI。
      const sender = msg.sender;
      // isMyMessage can be true even for incoming messages in Douyin's view model.
      const fromMe = selfUid && typeof sender === 'string' && sender
        ? sender === selfUid : !!el.closest('.MessageBoxContentisFromMe');
      const order = String(msg.orderInConversation ?? msg.indexInConversation ?? '');
      result.push({id, text: text.trim(), created_at: timestamp, from_me: fromMe,
                   mentions_me: mentionsMe(msg),
                   sender_id: typeof sender === 'string' ? sender : '',
                   order: /^\\d+$/.test(order) ? order : ''});
    } catch (_) { /* 未识别的媒体/系统消息跳过 */ }
  }
  return result.sort((a, b) => a.created_at - b.created_at);
}"""

SERVICE_NAMES = {
    100: "SEND_MESSAGE", 301: "GET_BY_CONVERSATION", 605: "PARTICIPANTS_LIST",
    610: "GET_CONVERSATION_INFO_LIST", 1001: "GET_STRANGER_LIST",
    2000: "GET_READ_INDEX", 2002: "MARK_READ", 2038: "BATCH_MARK_READ",
    2043: "GET_MESSAGE_BY_INIT", 2048: "GET_USER_MESSAGE",
}


def _read_varint(buf, p):
    """→ (值, 新位置)。字段越界直接抛，调用方按已解析的部分处理。"""
    r = 0
    s = 0
    while True:
        if p >= len(buf):
            raise ValueError("varint overflow")
        b = buf[p]
        p += 1
        r |= (b & 0x7F) << s
        if not (b & 0x80):
            return r, p
        s += 7
        if s > 70:
            raise ValueError("varint too long")


def scan(buf):
    """解一层 protobuf → [(field, wire, value)]；wire=0 时 value 是 int，wire=2 时是 bytes。"""
    out = []
    p = 0
    n = len(buf)
    while p < n:
        try:
            tag, p = _read_varint(buf, p)
        except ValueError:
            break
        field, wire = tag >> 3, tag & 7
        if field == 0:
            break
        try:
            if wire == 0:
                v, p = _read_varint(buf, p)
                out.append((field, wire, v))
            elif wire == 2:
                ln, p = _read_varint(buf, p)
                if p + ln > n:
                    break
                out.append((field, wire, buf[p:p + ln]))
                p += ln
            elif wire == 5:
                if p + 4 > n:
                    break
                p += 4
                out.append((field, wire, None))
            elif wire == 1:
                if p + 8 > n:
                    break
                p += 8
                out.append((field, wire, None))
            else:
                break
        except ValueError:
            break
    return out


def _pick(fs, tag):
    for f in fs:
        if f[0] == tag:
            return f
    return None


def _pick_all(fs, tag):
    return [f for f in fs if f[0] == tag]


def _as_text(sub):
    if not sub:
        return ""
    s = sub.decode("utf-8", errors="replace")
    return "" if "\ufffd" in s else s


def envelope(buf):
    """
    IM 统一回执信封。实测最外层就是信封：1=cmd 2=seq 3=code 4=status 6=业务体 13=自己uid。
    注意：不要先去下钻 f6 再找 code —— 那样读到的 code 是业务体里的。
    """
    r = {"cmd": None, "name": "", "seq": None, "code": None, "status": "", "body": None}
    try:
        fs = scan(buf)
        f = _pick(fs, 1)
        if f and f[1] == 0:
            r["cmd"] = f[2]
            r["name"] = SERVICE_NAMES.get(f[2], f"CMD_{f[2]}")
        f = _pick(fs, 2)
        if f and f[1] == 0:
            r["seq"] = f[2]
        f = _pick(fs, 3)
        if f and f[1] == 0:
            r["code"] = f[2]
        f = _pick(fs, 4)
        if f and f[1] == 2:
            r["status"] = _as_text(f[2])
        f = _pick(fs, 6)
        if f and f[1] == 2:
            r["body"] = f[2]
    except Exception:
        pass
    return r


def _envelope_code(buf):
    """只读返回码（信封字段 3）。8 = 未登录（官方 ERROR_CODE.ERROR_USER_NOT_LOGIN）。"""
    try:
        fs = scan(buf)
    except Exception:
        return None
    f = _pick(fs, 3)
    if f and f[1] == 0:
        return f[2]
    return None


def decode_send_resp(buf):
    """任务三的验收信号。ok = code==0 且 status=='OK'。"""
    env = envelope(buf)
    message_id = None
    server_uuid = None
    self_uid = None
    try:
        if env["body"]:
            inner = _pick(scan(env["body"]), 100)          # f6 → f100
            body = scan(inner[2]) if inner and inner[1] == 2 else []
            f = _pick(body, 1)                             # f100.f1 = message_id(int64)
            if f and f[1] == 0 and f[2] != 0:
                message_id = str(f[2])
            f = _pick(body, 4)                             # f100.f4 = 服务端 UUID
            s = _as_text(f[2]) if f and f[1] == 2 else ""
            if s and re.fullmatch(r"[0-9a-fA-F-]{30,}", s):
                server_uuid = s
        f = _pick(scan(buf), 13)                           # 外层 f13 = 自己 uid
        if f and f[1] == 0 and f[2] and len(str(f[2])) > 4:
            self_uid = str(f[2])
    except Exception:
        pass
    return {
        "ok": env["code"] == 0 and (env["status"] or "").lower() == "ok",
        "code": env["code"], "status": env["status"], "cmd": env["cmd"],
        "message_id": message_id, "server_uuid": server_uuid, "self_uid": self_uid,
    }


def decode_init_resp(buf):
    """任务一的验收信号。complete = has_more is False。"""
    env = envelope(buf)
    has_more = None
    msg_count = 0
    try:
        if env["body"]:
            b = scan(env["body"])
            wrapped = _pick(b, 2043)                       # 兼容被包一层 <2043> 的形态
            if wrapped and wrapped[1] == 2:
                b = scan(wrapped[2])
            f = _pick(b, 2)
            if f and f[1] == 0:
                has_more = (f[2] == 1)
            msg_count = len(_pick_all(b, 1))
    except Exception:
        pass
    return {
        "complete": has_more is False,
        "has_more": has_more, "msg_count": msg_count, "code": env["code"],
    }


def decode_user_info(raw):
    """data[] → 好友资料。remark_name 字段缺失 = 没设备注。"""
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception:
            return []
    if not isinstance(raw, dict):
        return []
    out = []
    for d in (raw.get("data") or []):
        if not isinstance(d, dict):
            continue
        remark = d.get("remark_name") or ""
        out.append({
            "uid": str(d["uid"]) if d.get("uid") is not None else None,
            "sec_uid": d.get("sec_uid") or None,
            "nickname": d.get("nickname") or "",
            "remark": remark,
            "has_remark": bool(remark),
            "unique_id": d.get("unique_id") or "",
        })
    return out


# ===========================================================================
# 四、SSR 登录态（只能正则扫，SSR 里有裸 $undefined，JSON.parse 必崩）
# ===========================================================================

_VIEWS_FIXERS = (
    lambda s: s,
    lambda s: s.replace('\\"', '"'),
    lambda s: unquote(s),
)


def _take(text, pattern, gate=None):
    m = re.search(pattern, text)
    if not m:
        return None
    v = m.group(1)
    if v in ("$undefined", "undefined", "null"):
        return None
    if gate and not gate(v):
        return None
    return v


def scrape_ssr(html):
    """从 chat 页 SSR HTML 抓登录态。返回 {verdict, user_id, nickname, sec_uid, raw}。"""
    out = {"verdict": "unknown", "user_id": None, "nickname": None, "sec_uid": None, "raw": {}}
    if not html:
        return out
    if isinstance(html, (bytes, bytearray)):
        html = html.decode("utf-8", errors="replace")

    raw = out["raw"]
    for view in _VIEWS_FIXERS:
        try:
            v = view(html)
        except Exception:
            continue
        if not isinstance(v, str) or not v:
            continue

        if not raw.get("odin_user_id"):
            raw["odin_user_id"] = _take(
                v, r'"odin"\s*:\s*"\{\\?"user_id\\?"\s*:\s*\\?"([0-9]{5,25})')
            if not raw["odin_user_id"]:
                od = re.search(r'"odin"\s*:\s*"([^"]{0,400})"', v)
                if od:
                    raw["odin_user_id"] = _take(
                        od.group(1).replace('\\"', '"'), r'"user_id"\s*:\s*"?([0-9]{5,25})')
        if raw.get("is_login") is None:
            raw["is_login"] = _take(v, r'"user"\s*:\s*\{\s*"isLogin"\s*:\s*(true|false)')
        if not raw.get("uid"):
            raw["uid"] = _take(
                v,
                r'"user"\s*:\s*\{\s*"isLogin"\s*:\s*(?:true|false)\s*,\s*"info"\s*:\s*\{\s*"uid"\s*:\s*"([^"]*)"',
                gate=lambda x: bool(re.fullmatch(r"[0-9]{5,25}", x)))
        if not raw.get("sec_uid"):
            raw["sec_uid"] = _take(
                v,
                r'"user"\s*:\s*\{\s*"isLogin"\s*:\s*(?:true|false)\s*,\s*"info"\s*:\s*\{[^}]*?"secUid"\s*:\s*"([^"]+)"')
        if not out["nickname"]:
            out["nickname"] = _take(v, r'"nickname"\s*:\s*"([^"$][^"]{0,60})"')
        if raw.get("not_exist_login_cookie") is None:
            raw["not_exist_login_cookie"] = _take(
                v, r'"not_exist_login_cookie"\s*:\s*(true|false)')

    out["user_id"] = raw.get("odin_user_id") or raw.get("uid")
    out["sec_uid"] = raw.get("sec_uid")
    if out["user_id"] and out["user_id"] != "0":
        out["verdict"] = "logged_in"
    elif raw.get("is_login") == "false" or raw.get("not_exist_login_cookie") == "true":
        out["verdict"] = "logged_out"
    elif not out["user_id"] and raw.get("is_login") is None:
        out["verdict"] = "logged_out"
    return out


# ===========================================================================
# 五、身份算法（会话 id ↔ 对方 uid）与归一化
# ===========================================================================

def _is_group(conv_id, type_, participant_count):
    """
    判断是不是群聊。三种依据，优先级从硬到软：
      ① conv_id 里没有 ":"   → 群/特殊会话（实测群聊 id 是 SDK 分配的纯数字，
         单聊恒为 assembleConvId 产出的 `0:1:<小uid>:<大uid>`）
      ② conv_id 前缀 0:1:    → 单聊
      ③ 成员数 > 2
    都对不上返回 None（未知），不猜。

    注意：`type_` 参数不参与判断 —— 实测 `conv.type` 是长整型会话 id
    （如 7209265235419514xxx），不是类型枚举。签名保留是为了向后兼容。
    """
    s = str(conv_id) if conv_id else ""
    if s:
        if ":" not in s:
            return True
        if s.startswith("0:1:"):
            return False
        if s.startswith("0:2:"):
            return True
    if participant_count and participant_count > 2:
        return True
    return None


def peer_uid_of(conv_id, self_uid):
    """单聊对方 uid：conv_id 形如 `0:1:<uidA>:<uidB>`（数值升序），
    跟自己的 uid 比一下就知道哪个是对方。群聊返回 None。"""
    if not conv_id:
        return None
    p = str(conv_id).split(":")
    if len(p) != 4 or p[1] != "1":
        return None
    return p[3] if str(p[2]) == str(self_uid) else p[2]


def _norm(s):
    """归一化：NFKC + 去 NBSP / 零宽 / 空白 + 小写。

    这是全项目唯一的归一化实现（旧 `utils.norm` 已删除并入此处）。
    `config.py` 读取配置时不再归一化，只由 `tasks.py` 在匹配前统一归一 ——
    两边都归过才谈得上相等。
    """
    if s is None:
        return ""
    v = unicodedata.normalize("NFKC", str(s))
    v = v.replace("\u3000", " ").replace("\xa0", " ")
    v = v.replace("\u200b", "").replace("\ufeff", "")
    return re.sub(r"\s+", "", v).strip().lower()


# 公开别名：供 core/tasks.py 等外部模块导入（_norm 是内部名，留着的调用点太多）
norm = _norm


def _group_name_matches(actual: str, expected: str) -> bool:
    """群名带人数后缀时匹配：``4161(7)`` / ``4161（7）`` ↔ ``4161``。"""
    text = (actual or "").strip()
    m = re.fullmatch(r"(.+?)\s*[（(]\d+[)）]\s*$", text)
    return bool(m and _norm(m.group(1)) == _norm(expected))


def _first_visible(page, selectors):
    for selector in selectors:
        try:
            loc = page.locator(selector).first
            if loc.count() and loc.is_visible():
                return loc
        except Exception:
            continue
    return None


def _safe_click(locator) -> bool:
    """优先真实点击；页面吞 trusted 事件时退回 JS 合成点击。"""
    if locator is None:
        return False
    try:
        if locator.count() and locator.is_visible():
            locator.click(force=True)
            return True
    except Exception:
        pass
    try:
        locator.evaluate("el => el.click()")
        return True
    except Exception:
        return False


def split_message_lines(text):
    """把消息正文断成「要逐行键入」的段列表。两种换行都认。

    链路上有两种 `\\n`，来自不同源头，必须都处理：

    | 形态 | 例子 | 来源 |
    |---|---|---|
    | 字面 `\\` + `n` | `"甲\\n乙"` | `.env` 的 `MESSAGE_TEMPLATE` —— `dotenv` 读出来不做 unescape |
    | 真换行 `U+000A` | `"甲\\n乙"` | 第三方内容（一言 API 正文）、手写 `.env` 的引号多行值 |

    只认字面 `\\n` 会把真换行漏掉（三行挤成一行）；只认真换行会让 `.env` 的
    默认模板整段变成一行。所以先统一、再断。

    三条 replace 的顺序无所谓（实测可交换）：字面 `\\r\\n` 是 `\\`+`r`+`\\`+`n`
    四个字符，里面没有真的 `U+000D`，所以真 CRLF → 真 LF 的规则对字面串不生效；
    反过来，字面 `\\r\\n` → 字面 `\\n` 对真 CRLF 也不生效。
    两条规则作用在互不相交的字符集上，这里按「先字面、后真换行」写只是为了读着顺。

    空段由调用方的 `if line:` 挡掉（不键入），但段间仍会按一次 `Shift+Enter` ——
    因为那确实是两个换行符，视觉上就该空一行。
    """
    return (
        str(text)
        .replace("\\r\\n", "\\n")
        .replace("\r\n", "\n")
        .replace("\\n", "\n")
        .split("\n")
    )


# ---------------------------------------------------------------------------
# 脱敏工具：给自测 / 单测生成「格式合法但非真实」的假身份，
# 避免把真实 uid / 昵称 / 会话 id 写进代码或测试。
# ---------------------------------------------------------------------------

# 固定种子 → 每次运行结果一致，断言可以写死；同时又不是任何真值。
_FAKE_RNG_SEED = 20260919


def fake_uid(rng=None, digits=17):
    """生成形如抖音 uid 的十进制串（真实 uid 为 17 位左右的 int64）。"""
    import random
    r = rng or random.Random(_FAKE_RNG_SEED)
    return str(r.randrange(10 ** (digits - 1), 10 ** digits))


def fake_sec_uid(rng=None, body_len=48):
    """生成形如 `MS4wLjABAAAA…` 的 sec_uid（固定前缀 + 随机 URL-safe 体）。"""
    import random
    import string
    r = rng or random.Random(_FAKE_RNG_SEED)
    alphabet = string.ascii_letters + string.digits + "-_"
    return "MS4wLjABAAAA" + "".join(r.choice(alphabet) for _ in range(body_len))


def fake_conv_id(rng=None, uid_a=None, uid_b=None):
    """生成单聊 conv_id：`0:1:<小uid>:<大uid>`（数值升序，同官方 assembleConvId）。"""
    import random
    r = rng or random.Random(_FAKE_RNG_SEED)
    a = int(uid_a) if uid_a else int(fake_uid(r))
    b = int(uid_b) if uid_b else int(fake_uid(r))
    if b < a:
        a, b = b, a
    return f"0:1:{a}:{b}"


# 自测里用的固定假身份（固定种子派生，写死断言可读）
_FAKE_ME = "10000000000000001"
_FAKE_PEER_A = "10000000000000002"
_FAKE_PEER_B = "10000000000000003"


# ===========================================================================
# 六、监听器：只读旁路，page.on("response") 抓 5 类响应
# ===========================================================================

class ImMonitor:
    """把"网页自己发出去的请求"翻译成三个任务需要的结论。全程只读，不改任何请求。"""

    # 只留真正要用的：登录态、列表完整、好友资料、发送回执、会话基本信息
    ROUTES = (
        ("login", re.compile(r"^https://www\.douyin\.com/(chat|$|\?)")),
        ("send", re.compile(r"imapi\.douyin\.com/v1/message/send")),
        ("init", re.compile(r"/v1/message/get_message_by_init")),
        ("userInfo", re.compile(r"/aweme/v1/web/im/user/info/")),
        ("convInfo", re.compile(r"/v2/conversation/get_info_list")),
    )

    def __init__(self, page):
        self.page = page
        self.login = {"verdict": "unknown", "user_id": None, "nickname": None, "sec_uid": None}
        self.list_rounds = []
        self.list_complete = False
        self.list_has_more = None
        self.peers = {}          # sec_uid|uid → 资料
        self.peer_order = []
        self.sends = []
        self.hits = {}
        self.errors = []
        page.on("response", self._on_response)

    # ---- 内部 ----
    def _on_response(self, resp):
        try:
            url = resp.url
        except Exception:
            return
        route = None
        for rid, rx in self.ROUTES:
            if rx.search(url):
                route = rid
                break
        if route is None:
            return

        try:
            body = resp.body()
        except Exception as e:
            self.errors.append((url, str(e)))
            return
        if not body:
            return

        self.hits[route] = self.hits.get(route, 0) + 1
        try:
            if route == "login":
                self._handle_login(body)
            elif route == "send":
                self._handle_send(body)
            elif route == "init":
                self._handle_init(body)
            elif route == "userInfo":
                self._handle_user_info(body)
            else:
                env = envelope(body)
                logger.debug(f"[CONV] cmd={env['name']} code={env['code']}")
        except Exception as e:
            self.errors.append((url, str(e)))

    def _handle_login(self, body):
        r = scrape_ssr(body)
        if r["verdict"] == "logged_in" or self.login["verdict"] == "unknown":
            self.login = r
        label = {"logged_in": "✅ 已登录", "logged_out": "⛔ 未登录", "unknown": "❓ 未知"}
        logger.info(f"[LOGIN] {label.get(self.login['verdict'])}  user_id={self.login['user_id'] or '-'}"
                    + (f"  nickname={self.login['nickname']}" if self.login["nickname"] else ""))

    def _handle_send(self, body):
        r = decode_send_resp(body)
        r["at"] = time.time()
        self.sends.append(r)
        _msg = (f"[SEND] {'✅ 成功' if r['ok'] else '❌ 失败'}  code={r['code']}  "
                f'status="{r["status"]}"'
                + (f"  message_id={r['message_id']}" if r["message_id"] else ""))
        (logger.info if r["ok"] else logger.warning)(_msg)

    def _handle_init(self, body):
        r = decode_init_resp(body)
        self.list_rounds.append(r)
        self.list_has_more = r["has_more"]
        if r["complete"]:
            self.list_complete = True
        logger.debug(f"[LIST] 第 {len(self.list_rounds)} 轮  messages={r['msg_count']}  "
                     f"has_more={r['has_more']}  → "
                     + ("✅ 列表已加载完整" if r["complete"] else "⏳ 还有下一页"))

    def _handle_user_info(self, body):
        peers = decode_user_info(body)
        added = 0
        for p in peers:
            key = p["sec_uid"] or p["uid"]
            if not key:
                continue
            if key not in self.peers:
                self.peer_order.append(key)
                added += 1
            self.peers[key] = p
        if added:
            logger.debug(f"[PEER] 新增 {added} 人（累计 {len(self.peer_order)}）")
            for k in self.peer_order[-added:]:
                p = self.peers[k]
                logger.debug(
                    f"        {p['nickname'] or '(无昵称)'}"
                    + (f"  备注={p['remark']}" if p["has_remark"] else "  (无备注)")
                    + f"  uid={p['uid']}  抖音号={p['unique_id'] or '-'}")

    # ---- 对外 ----
    def by_sec_uid(self):
        return {p["sec_uid"]: p for p in self.peers.values() if p["sec_uid"]}

    def by_uid(self):
        return {p["uid"]: p for p in self.peers.values() if p["uid"]}

    def snapshot(self):
        peers = [self.peers[k] for k in self.peer_order]
        return {
            "login": dict(self.login),
            "list": {"complete": self.list_complete, "has_more": self.list_has_more,
                     "rounds": len(self.list_rounds)},
            "peers": peers,
            "peer_count": len(peers),
            "with_remark": [p for p in peers if p["has_remark"]],
            "sends": self.sends,
            "hits": dict(self.hits),
        }

    def detach(self):
        try:
            self.page.remove_listener("response", self._on_response)
        except Exception:
            pass


def attach(page):
    """挂监听。必须在 page.goto 之前调用，否则首屏的响应会漏掉。"""
    return ImMonitor(page)


# ===========================================================================
# 七、登录态判定（任务一的输入）
# ===========================================================================

LOGIN_LOGS = {
    "LOGGED_IN": "[LOGIN] ✅ 已登录",
    "NOT_LOGGED_IN": "[LOGIN] ❌ 未登录（没有 sessionid）→ 需要扫码登录",
    "EXPIRED": "[LOGIN] ⚠️ 登录已失效（有 sessionid 但服务端不认）→ 需要重新登录",
    "UNKNOWN": "[LOGIN] ❓ 登录态未知（SSR 与 DOM 都没给出结论）",
}


def check_login(page, mon):
    """
    登录态判定：SSR/监听（权威） → DOM 兜底 → cookie 佐证。
    返回 {state, user_id, nickname, sec_uid, log}；结论行由调用方按级别记日志。
    """
    state, user_id, nickname, sec_uid = "UNKNOWN", None, None, None

    # ① 监听拿到的 SSR（最准）
    li = mon.login if mon else {}
    if li.get("verdict") == "logged_in" and li.get("user_id"):
        state, user_id, nickname, sec_uid = ("LOGGED_IN", li["user_id"],
                                             li.get("nickname"), li.get("sec_uid"))

    # ② 自己再扫一遍页面 HTML（SSR 脚本节点还在 DOM 里）
    if state == "UNKNOWN":
        try:
            html = page.content()
        except Exception:
            html = ""
        s = scrape_ssr(html)
        if s["verdict"] == "logged_in" and s["user_id"]:
            state, user_id, nickname, sec_uid = ("LOGGED_IN", s["user_id"],
                                                 s["nickname"], s["sec_uid"])
        elif s["verdict"] == "logged_out":
            state = "NOT_LOGGED_IN"

    # ③ DOM 兜底
    if state == "UNKNOWN":
        try:
            dom = page.evaluate(JS_LOGIN_DOM)
        except Exception:
            dom = {}
        if dom.get("loginVisible"):
            state = "NOT_LOGGED_IN"
        elif dom.get("avatarCard") or dom.get("hasChatRoot"):
            state = "LOGGED_IN"      # 有聊天根节点，但没拿到 uid
            nickname = nickname or None

    # ④ cookie 佐证：有 sessionid 但判未登录 → 判为"已失效"而不是"未登录"
    if state == "NOT_LOGGED_IN":
        try:
            names = [c.get("name", "") for c in page.context.cookies()]
        except Exception:
            names = []
        if any(n.startswith("sessionid") for n in names):
            state = "EXPIRED"

    line = LOGIN_LOGS.get(state, LOGIN_LOGS["UNKNOWN"])
    if state in ("LOGGED_IN", "EXPIRED") and user_id:
        line += f"  user_id={user_id}"
    if nickname:
        line += f"  nickname={nickname}"

    return {"state": state, "user_id": user_id, "nickname": nickname,
            "sec_uid": sec_uid, "log": line}


# ---------------------------------------------------------------------------
# 就绪状态与结果
# ---------------------------------------------------------------------------

STATUS_READY = "READY"
STATUS_LOGGED_OUT = "LOGGED_OUT"
STATUS_EXPIRED = "EXPIRED"
STATUS_LOGIN_LOST = "LOGIN_LOST"
STATUS_TIMEOUT = "TIMEOUT"
STATUS_ERROR = "ERROR"

READY_STATUSES = (STATUS_READY, STATUS_LOGGED_OUT, STATUS_EXPIRED,
                  STATUS_LOGIN_LOST, STATUS_TIMEOUT, STATUS_ERROR)


class DouyinIM:
    """会话列表扫描器。

    用法::

        im = DouyinIM(page)                       # 挂钩子 + goto + 跑门禁
        res = im.wait_ready()                     # 阻塞等门禁结论
        if res.status != "READY":
            return
        for hit in im.iter_find_and_select(["甲同学", "乙同学"]):
            im.type_and_send(hit, "在吗")          # 此刻会话已选中
        print(im.last_scan)
    """

    def __init__(self, page, url=CHAT_URL, timeout=90.0, max_steps=200,
                 settle_ms=800, ready_timeout=30.0, wait_until="domcontentloaded",
                 auto_goto=True, search_fallback=True):
        self.page = page
        self.url = url
        self.timeout = timeout              # 扫描总预算（秒）
        self.max_steps = max_steps          # 滚动步数硬上限
        self.settle_ms = settle_ms          # 资料静默窗（毫秒）
        self.ready_timeout = ready_timeout  # 门禁等待上限（秒）
        self.search_fallback = bool(search_fallback)  # 主列表找不到时用搜索框兜底

        self._state = None                  # 就绪结果缓存
        self._callbacks = []
        self._login_lost = []
        self._select_failed = []
        self._detached = False
        self.last_scan = None
        self._scan_cache = {}               # conv_id -> hit（跨调用复用）
        self._walk_stat = {"stopped": "not-run", "steps": 0, "seen": {}}

        # ① 先挂钩子，再导航。顺序反了会漏首屏响应。
        self.mon = ImMonitor(page)
        self._watch_login_lost()

        if auto_goto:
            self._goto(wait_until)

        # ② 门禁在构造里就跑起来，on_ready 注册晚了也能立刻拿到结论
        self._state = self._run_preflight()

    # ---------------------------------------------------------------- 内部

    def _goto(self, wait_until):
        try:
            self.page.goto(self.url, wait_until=wait_until)
        except Exception as e:
            logger.warning(f"[IM] ⚠️ 导航异常（继续尝试判定）：{e}")
        # 留一点时间给首屏脚本与弹窗
        try:
            self.page.wait_for_timeout(1200)
        except Exception:
            pass

    def _watch_login_lost(self):
        """运行期掉登录监控：IM 响应 status_code=8 是官方「掉登录」码。

        挂在 response 上而不是轮询，是为了「任意时刻」都能捕获。
        """
        def on_resp(resp):
            try:
                url = resp.url
            except Exception:
                return
            if "imapi.douyin.com" not in url and "/im/" not in url:
                return
            try:
                body = resp.body()
            except Exception:
                return
            if not body or len(body) > 4096:
                return
            code = _envelope_code(body)
            if code == 8:
                self._emit_login_lost(code)
        try:
            self.page.on("response", on_resp)
        except Exception:
            pass
        self._on_resp_login_lost = on_resp

    def _emit_login_lost(self, code):
        logger.error(f"[LOGIN] ⛔ 运行期检测到掉登录（status_code={code}）")
        for cb in list(self._login_lost):
            try:
                cb({"code": code, "at": time.time()})
            except Exception:
                traceback.print_exc()

    def _run_preflight(self):
        """两道门禁：登录态 → 列表就绪。"""
        logger.info("─" * 64)
        logger.info("抖音 IM · 操作前检查")
        logger.info("─" * 64)

        lg = check_login(self.page, self.mon)
        state = lg["state"]
        (logger.info if state in ("LOGGED_IN",) else logger.warning)(lg["log"])
        if state in ("NOT_LOGGED_IN",):
            return self._finish(STATUS_LOGGED_OUT, lg)
        if state in ("EXPIRED",):
            return self._finish(STATUS_EXPIRED, lg)

        ls = self._wait_list_ready(lg)
        if not ls["ready"]:
            return self._finish(STATUS_TIMEOUT, lg, ls)

        return self._finish(STATUS_READY, lg, ls)

    def _wait_list_ready(self, lg):
        """列表就绪：DOM 连续两次采样稳定即可。

        注意与「列表全量」的区别 —— 首屏只渲染一页（约 20-25 条），
        后续靠滚动补。这里只回答「能不能开始滚」。
        """
        t0 = time.time()
        last = None
        result = {"ready": False, "via": None, "count": 0, "net_complete": False}
        dom = {}
        while time.time() - t0 < self.ready_timeout:
            try:
                dom = self.page.evaluate(JS_LIST_READY) or {}
            except Exception:
                dom = {}
            net_complete = bool(self.mon.list_complete)
            if dom.get("ready") or (net_complete and dom.get("usable", 0) > 0):
                now = time.time()
                signature = (dom["count"], dom.get("usable"), dom.get("ready"))
                if last and last["signature"] == signature and now - last["at"] >= 1.2:
                    result = {"ready": True, "via": "dom-stable" if dom.get("ready") else "net+dom",
                              "count": dom["count"], "net_complete": net_complete}
                    break
                if not last or last["signature"] != signature:
                    last = {"signature": signature, "at": now}
            else:
                last = None
            try:
                self._snooze(300, "等列表就绪")
            except Exception:
                time.sleep(0.3)

        if result["ready"]:
            logger.info(f"[LIST] ✅ 会话列表就绪（{result['via']}）"
                        f"  当前渲染 {result['count']} 个会话"
                        f"  has_more={self.mon.list_has_more}")
        else:
            logger.warning(f"[LIST] ⚠️ {self.ready_timeout:.0f}s 内未判定列表就绪"
                           f"  DOM={dom}  net_complete={bool(self.mon.list_complete)}")
        return result

    def _finish(self, status, lg, ls=None):
        self._state = {
            "status": status,
            "user_id": lg.get("user_id"),
            "nickname": lg.get("nickname"),
            "sec_uid": lg.get("sec_uid"),
            "login_state": lg.get("state"),
            "list": ls or {"ready": False, "count": 0},
            "log": lg.get("log"),
        }
        tag = {"READY": "✅ 就绪", "LOGGED_OUT": "⛔ 未登录",
               "EXPIRED": "⚠️ 登录已失效", "LOGIN_LOST": "⛔ 掉登录",
               "TIMEOUT": "⚠️ 超时", "ERROR": "❌ 出错"}.get(status, status)
        (logger.info if status == STATUS_READY else logger.error)(
            f"[IM] {tag}  user_id={self._state['user_id'] or '-'}"
            + (f"  nickname={self._state['nickname']}" if self._state["nickname"] else ""))
        for cb in list(self._callbacks):
            try:
                cb(dict(self._state))
            except Exception:
                traceback.print_exc()
        return self._state

    # ---------------------------------------------------------- 对外：就绪

    def on_ready(self, cb):
        """注册就绪回调。若门禁已经出结果，立刻回调一次（不重复投递）。"""
        self._callbacks.append(cb)
        if self._state is not None:
            try:
                cb(dict(self._state))
            except Exception:
                traceback.print_exc()
        return self

    def on_login_lost(self, cb):
        """注册运行期掉登录回调。"""
        self._login_lost.append(cb)
        return self

    def wait_ready(self):
        """返回就绪结果（构造里已算完，这里只是取）。"""
        return dict(self._state or {})

    @property
    def ready(self):
        return bool(self._state and self._state.get("status") == STATUS_READY)

    @property
    def self_uid(self):
        return (self._state or {}).get("user_id")

    # ---------------------------------------------------- 对外：滚动找人

    def iter_find_and_select(self, targets):
        """从头滚到尾，逐个找出目标并选中。

        yield 出来的那一刻，该会话已被选中且 conv_id 已校验。
        调用方拿到就能直接输入发送，不需要再次定位。

        targets：原始关键词列表（备注 / 昵称 / 抖音号 / uid 皆可，内部会归一化）
        """
        targets = [t for t in (targets or []) if t]
        pending = {_norm(t): t for t in targets}
        found = {}

        logger.info("─" * 64)
        logger.info(f"抖音 IM · 滚动查找 {len(pending)} 个目标")
        logger.info("─" * 64)

        self._select_failed = []

        for new_items in self._walk():
            # 对「已见过但还没归并资料」的项补齐，再统一匹配
            for item in new_items:
                self._join(item)

            # 匹配：备注 > 昵称 > 抖音号 > uid > 标题 > 子串
            for item in new_items:
                key, how = self._match(item, pending)
                if not key:
                    continue
                item["matched_by"] = how
                pending.pop(key, None)
                found[key] = item
                logger.info(f"[SCAN] ✅ 命中 {item['display']}"
                            f"（依据={how}）conv_id={item['conv_id']}")

                ok = self._select_and_verify(item)
                if not ok:
                    logger.warning(f"[SCAN] ⚠️ {item['display']} 选中失败，继续扫描")
                    self._select_failed.append(item)
                    continue

                item["reselect"] = self._make_reselect(item)
                yield item

                if not pending:
                    self._walk_stat["stopped"] = "all-found"
                    logger.info(f"[SCAN] 🎯 {len(found)} 个目标全部找到，提前停止")
                    break
            if self._walk_stat["stopped"] == "all-found":
                break

        # 主列表扫完仍有目标没找到：用搜索框兜底（折叠组/陌生人组/不在列表）
        search_attempted = []
        search_found = []
        if self.search_fallback and pending:
            logger.info(f"[SEARCH] 主列表仍有 {len(pending)} 个目标，尝试搜索框兜底")
            for target in list(pending.values()):
                key = _norm(target)
                if not key:
                    continue
                search_attempted.append(target)
                hit = self.search_and_select(target)
                if not hit:
                    logger.warning(f"[SEARCH] ⚠️ 搜索框也没找到：{target}")
                    continue
                pending.pop(key, None)
                found[key] = hit
                search_found.append(target)
                logger.info(f"[SEARCH] ✅ 搜索命中 {target} conv_id={hit.get('conv_id') or '-'}")
                yield hit

        self._finish_scan(found, list(pending.values()))
        if self.last_scan is not None:
            self.last_scan["search_fallback"] = {
                "attempted": search_attempted,
                "found": search_found,
            }
            if search_attempted:
                note = self.last_scan.get("note") or ""
                self.last_scan["note"] = (note + "；已尝试搜索框兜底").strip("；")

    # ------------------------------------------------------------ 滚动骨架

    def _walk(self):
        """滚动会话列表，逐轮产出「本轮新出现」的会话项（已按 conv_id 去重）。

        滚动的全部复杂度只在这一处：回到顶部、超时、读窗失败重试、到底判定、
        步长守卫、虚拟窗口换页等待、到底后等防抖再比高度。
        虚拟列表下同一条会被重叠窗口反复读到，这里只在首次出现时产出一次。

        调用方想提前停就 break；结束统计一律写进 self._walk_stat。
        """
        probe = self._scroll_probe()
        if not probe.get("found"):
            logger.error("[SCAN] ❌ 找不到会话列表容器")
            self._walk_stat = {"stopped": "no-container", "steps": 0,
                               "seen": dict(self._scan_cache)}
            return

        self._scroll_to(0)                              # 回到顶部，保证从头扫
        self._snooze(400, "回到顶部后停顿")

        seen = dict(self._scan_cache)
        window = []
        steps = 0
        empty_rounds = 0
        failed_windows = 0
        stopped = "exhausted"
        finished = False        # while 自然跑完才算扫全；被外部 break 不算
        t0 = time.time()
        try:
            while steps < self.max_steps:
                if time.time() - t0 > self.timeout:
                    stopped = "timeout"
                    logger.warning(f"[SCAN] ⏱ 扫描超时（{self.timeout:.0f}s）")
                    break

                window = self._read_window()
                if window is None:
                    failed_windows += 1
                    logger.warning(f"[SCAN] ⚠️ 读取窗口失败（{failed_windows}/5）")
                    if failed_windows >= 5:
                        stopped = "read-error"
                        break
                    self._snooze(500, "读窗口失败退避")
                    continue
                failed_windows = 0

                new_items = []
                for item in window:
                    cid = item.get("conv_id")
                    if not cid or cid in seen:
                        continue
                    seen[cid] = item                    # 按 conv_id 去重
                    new_items.append(item)
                if new_items:
                    self._settle()                      # 等 /im/user/info 落定

                yield new_items

                # ---- 推进 ----
                probe = self._scroll_probe()
                if not probe.get("found"):
                    stopped = "container-lost"
                    break

                if probe.get("atBottom"):
                    self._snooze(1000, "到底防抖")    # 跨过前端 1000ms 防抖
                    after = self._scroll_probe()
                    if after.get("scrollHeight", 0) <= probe.get("scrollHeight", 0):
                        logger.info("[SCAN] 🏁 已到底且高度不再增长，扫描结束")
                        stopped = "reach-bottom"
                        break
                    logger.debug("[SCAN] ⬇ 到底后高度增长，继续加载")
                    empty_rounds = 0
                    continue

                step = max(120, int(probe["clientHeight"] * 0.4))
                nxt = min(probe["scrollTop"] + step,
                          max(0, probe["scrollHeight"] - probe["clientHeight"]))
                self._scroll_to(nxt)
                steps += 1
                self._snooze(400, "等虚拟窗口换页")

                moved = self._scroll_probe().get("scrollTop")
                if moved == probe.get("scrollTop"):
                    empty_rounds += 1
                    logger.debug(
                        f"[SCAN] scrollTop 未变化（{moved}），已到底计数 {empty_rounds}/3")
                    if empty_rounds >= 3:
                        stopped = "no-move"
                        break
                else:
                    empty_rounds = 0
                    logger.debug(f"[SCAN] 步 {steps}：scrollTop {probe['scrollTop']} → {moved}"
                                 f"（窗口 {len(window)} 项，累计 {len(seen)}）")
            finished = True     # 只有 while 条件跑干才会走到这，break 不会
        finally:
            # 「stopped 还是初始值」+「while 没跑完」= 调用方提前 break，
            # 不能报 scanned_all —— 那会让 missing 被误读成"确实不存在"。
            if not finished and stopped == "exhausted":
                stopped = "caller-break"
            self._scan_cache = seen
            self._walk_stat = {"stopped": stopped, "steps": steps, "seen": seen}

    def _finish_scan(self, found, missing):
        """统一组装 last_scan（两种扫描共用）。"""
        st = self._walk_stat
        seen = st["seen"]
        stopped = st["stopped"]
        # all-found 是调用方提前 break 时写进去的，同样算「扫全了」
        scanned_all = stopped in ("reach-bottom", "all-found", "no-move", "exhausted")
        self.last_scan = {
            "found": found,
            "missing": missing,
            "select_failed": [c.get("display") for c in self._select_failed],
            "scanned_all": scanned_all,
            "steps": st["steps"],
            "stopped": stopped,
            "visited": len(seen),
            "note": ("未覆盖折叠组/陌生人组" if scanned_all
                     else "扫描未完成，missing 不代表不存在"),
        }
        logger.info(f"[SCAN] 结束：stopped={stopped} 步数={st['steps']} 访问={len(seen)} "
                    f"找到={len(found)} 未找到={len(missing)} scanned_all={scanned_all}")

        # 监听层的响应读取失败此前从不打印，卡顿排查没有线索
        if self.mon.errors:
            logger.warning(
                f"[SCAN] ⚠️ 监听层有 {len(self.mon.errors)} 条响应读取失败（卡顿多半来自这里）："
            )
            for url, err in self.mon.errors[:5]:
                logger.warning(f"        {url} → {err}")
            if len(self.mon.errors) > 5:
                logger.warning(f"        …另有 {len(self.mon.errors) - 5} 条")

    # ------------------------------------------------------------ 搜索框兜底
    def _search_set_input(self, target: str) -> bool:
        search = _first_visible(self.page, SEARCH_INPUTS)
        if search is None:
            logger.warning("[SEARCH] 找不到搜索输入框")
            return False
        try:
            search.click()
        except Exception:
            pass
        try:
            search.fill("")
        except Exception:
            try:
                search.evaluate(
                    "el => { el.value = ''; el.dispatchEvent(new Event('input', { bubbles: true })); }"
                )
            except Exception:
                pass
        self._snooze(600, "搜索框清空")
        try:
            search.fill(target)
        except Exception:
            try:
                search.evaluate(
                    """(el, value) => {
                        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
                        setter.call(el, value);
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                    }""",
                    target,
                )
            except Exception:
                logger.warning("[SEARCH] 搜索框输入失败")
                return False
        self._snooze(1500, "等待搜索结果")
        return True

    def _search_visible_items(self):
        for selector in SEARCH_ITEM_BOXES:
            try:
                loc = self.page.locator(selector)
                count = loc.count()
                if not count:
                    continue
                items = []
                for index in range(count):
                    item = loc.nth(index)
                    try:
                        if item.is_visible():
                            items.append(item)
                    except Exception:
                        continue
                if items:
                    return items
            except Exception:
                continue
        return []

    def _search_name_text(self, item) -> str:
        for selector in SEARCH_NAME_SELECTORS:
            try:
                loc = item.locator(selector).first
                if loc.count() and loc.is_visible():
                    return (loc.inner_text() or "").strip()
            except Exception:
                continue
        try:
            return (item.inner_text() or "").strip()
        except Exception:
            return ""

    def _search_open_item(self, item, target: str) -> bool:
        button = None
        for selector in SEARCH_CHAT_BUTTONS:
            try:
                loc = item.locator(selector).first
                if loc.count() and loc.is_visible():
                    button = loc
                    break
            except Exception:
                continue
        if not _safe_click(button if button is not None else item):
            return False
        self._snooze(900, "等待打开搜索结果")
        if self._editor() is None:
            return False
        cur = self._current_conv() or {}
        title = (cur.get("title") or "").strip()
        if not title:
            return True
        if _norm(title) == _norm(target) or _group_name_matches(title, target):
            return True
        return bool(_norm(target) and _norm(target) in _norm(title))

    def _search_hit(self, target: str) -> dict:
        cur = self._current_conv() or {}
        hit = {
            "conv_id": cur.get("convId"),
            "display": target,
            "title": target,
            "remark": None,
            "nickname": None,
            "douyin_id": "",
            "uid": cur.get("uid"),
            "sec_uid": cur.get("secUid"),
            "is_group": None,
            "matched_by": "search",
        }

        def reselect():
            return bool(self.search_and_select(target))

        hit["reselect"] = reselect
        return hit

    def search_and_select(self, target: str):
        """主列表找不到时，用搜索框查找并打开目标。成功返回 hit，失败返回 None。"""
        target = (target or "").strip()
        if not target:
            return None
        try:
            if not self._search_set_input(target):
                return None
            items = self._search_visible_items()
            # 第一阶段：精确好友名优先于「同名群(7)」
            for item in items:
                name = self._search_name_text(item)
                if name and _norm(name) == _norm(target):
                    if self._search_open_item(item, target):
                        logger.info(f"[SEARCH] ✅ 精确命中 {name}")
                        return self._search_hit(target)
            # 第二阶段：群名带人数后缀
            for item in items:
                name = self._search_name_text(item)
                if name and _group_name_matches(name, target):
                    if self._search_open_item(item, target):
                        logger.info(f"[SEARCH] ✅ 群后缀命中 {name}")
                        return self._search_hit(target)
            # 回退：会话列表行按精确标题/群后缀
            for selector in SEARCH_ROW_SELECTORS:
                try:
                    rows = self.page.locator(selector)
                    for index in range(rows.count()):
                        row = rows.nth(index)
                        try:
                            if not row.is_visible():
                                continue
                        except Exception:
                            continue
                        title_loc = _first_visible(row, SEARCH_ROW_TITLE_SELECTORS)
                        title = (
                            title_loc.inner_text() if title_loc is not None else row.inner_text()
                        ) or ""
                        if _norm(title) == _norm(target) or _group_name_matches(title, target):
                            if _safe_click(row):
                                self._snooze(700, "等待打开会话")
                                if self._editor() is not None:
                                    logger.info(f"[SEARCH] ✅ 会话行命中 {title.strip()}")
                                    return self._search_hit(target)
                except Exception:
                    continue
            return None
        finally:
            try:
                search = _first_visible(self.page, SEARCH_INPUTS)
                if search is not None:
                    search.fill("")
            except Exception:
                pass

    def iter_conversations(self):
        """从头滚到尾，逐个产出全部会话（任务二：采集会话）。

        yield 的项已 `_join` 过监听资料，字段与 `iter_find_and_select` 的命中项一致：
        display / remark / nickname / douyin_id / uid / sec_uid / conv_id /
        is_group / unread / is_muted / data_index。

        按 conv_id 去重，虚拟列表的重叠窗口不会重复产出。
        结束后查 `last_scan`：`scanned_all=False` 表示没扫完，结果只是「已扫到的」。
        """
        self._select_failed = []
        logger.info("─" * 64)
        logger.info("抖音 IM · 枚举全部会话")
        logger.info("─" * 64)

        for new_items in self._walk():
            for item in new_items:
                self._join(item)
                yield item

        self._finish_scan({}, [])

    def _read_window(self):
        t0 = time.monotonic()
        try:
            rows = self.page.evaluate(JS_COLLECT) or []
        except Exception as e:
            # 补上「等了多久」和「为什么失败」—— 原本调用方只说「读取窗口失败（n/5）」
            logger.warning(
                f"[SCAN] ⚠️ 读窗口失败（耗时 {time.monotonic() - t0:.1f}s）：{_brief(e)}"
            )
            return None
        _slow_warn("读窗口(JS_COLLECT)", time.monotonic() - t0)
        out = []
        for r in rows:
            out.append({
                "conv_id": r.get("convId"),
                "title": r.get("title"),
                "nickname": None,
                "remark": None,
                "douyin_id": "",
                "uid": r.get("uid"),
                "sec_uid": r.get("secUid"),
                "short_id": r.get("shortId"),
                "is_group": _is_group(r.get("convId"), r.get("type"),
                                     r.get("participantCount")),
                "unread": r.get("unread"),
                "is_muted": r.get("isMuted"),
                "is_current": r.get("isCurrent"),
                "data_index": r.get("dataIndex"),
                "dom_index": r.get("index"),
                "from_fiber": r.get("fromFiber"),
                "display": r.get("title"),
                "matched_by": None,
            })
            # 单聊缺 uid 时从 conv_id 拆
            if out[-1]["uid"] is None and out[-1]["conv_id"]:
                out[-1]["uid"] = self._peer_uid_of(out[-1]["conv_id"])
        return out

    def _peer_uid_of(self, conv_id):
        """单聊 conv_id = 0:1:<uidA>:<uidB>，取不是自己的那个。"""
        me = self.self_uid
        if not conv_id or not me:
            return None
        return peer_uid_of(conv_id, me)

    def _join(self, item):
        """把监听拿到的 /im/user/info 资料合并进会话项（按 sec_uid → uid）。"""
        peer = None
        if item.get("sec_uid"):
            peer = self.mon.by_sec_uid().get(item["sec_uid"])
        if peer is None and item.get("uid"):
            peer = self.mon.by_uid().get(item["uid"])
        if peer:
            item["nickname"] = peer.get("nickname") or None
            item["remark"] = peer.get("remark") or None
            item["douyin_id"] = peer.get("unique_id") or ""
            item["sec_uid"] = item.get("sec_uid") or peer.get("sec_uid")
            item["uid"] = item.get("uid") or peer.get("uid")
        item["display"] = item.get("remark") or item.get("nickname") or item.get("title")
        return item

    def _settle(self):
        """等资料静默窗：最后一次 /im/user/info 之后 settle_ms 内无新增，视为落定。"""
        if not self.settle_ms:
            return
        deadline = time.time() + self.settle_ms / 1000.0
        last_count = len(self.mon.peer_order)
        quiet_since = time.time()
        while time.time() < deadline:
            self._snooze(120, "资料静默窗")
            now_count = len(self.mon.peer_order)
            if now_count != last_count:
                last_count = now_count
                quiet_since = time.time()
            if (time.time() - quiet_since) * 1000 >= self.settle_ms:
                return

    def _match(self, item, pending):
        """匹配目标。优先级：备注 > 昵称 > 抖音号 > uid/sec_uid > 标题 > 子串。"""
        order = ("remark", "nickname", "douyin_id", "uid", "sec_uid", "title")
        for field in order:
            val = item.get(field)
            if not val:
                continue
            n = _norm(val)
            if n and n in pending:
                return n, field
        # 子串兜底：目标出现在显示名里
        joined = " ".join(_norm(item.get(f) or "") for f in
                          ("display", "title", "nickname", "remark"))
        for n, raw in pending.items():
            if n and n in joined:
                return n, "fuzzy"
        return None, None

    def _snooze(self, ms: int, label: str = "等待") -> None:
        """带计时的等待（异常照常抛出，行为与直接调用一致）。"""
        t0 = time.monotonic()
        try:
            self.page.wait_for_timeout(ms)
        finally:
            _slow_warn(f"{label} {ms}ms", time.monotonic() - t0)

    def _scroll_probe(self):
        t0 = time.monotonic()
        try:
            result = self.page.evaluate(JS_SCROLL_PROBE) or {"found": False}
        except Exception as e:
            logger.warning(
                f"[SCAN] ⚠️ 读滚动状态失败（耗时 {time.monotonic() - t0:.1f}s）：{_brief(e)}"
            )
            return {"found": False}
        _slow_warn("读滚动状态", time.monotonic() - t0)
        return result

    def _scroll_to(self, top):
        t0 = time.monotonic()
        try:
            result = self.page.evaluate(JS_SCROLL_TO, top)
        except Exception as e:
            # 调用方丢掉了返回值，这里是唯一能留痕的地方
            logger.warning(
                f"[SCAN] ⚠️ 滚动到 {top} 失败（耗时 {time.monotonic() - t0:.1f}s）：{_brief(e)}"
            )
            return False
        _slow_warn(f"滚动到 {top}", time.monotonic() - t0)
        return result

    # ---------------------------------------------------- 对外：选中/输入

    MODES = ("focusmouse", "cdp", "jsclick")

    def _select_and_verify(self, item, attempts=None):
        """选中并校验 conv_id。虚拟化下 nth 会漂，所以每轮都重新定位。

        请求可能来自预加载或上一次点击，仅以选中行的会话 ID 为准。
        """
        want = item.get("conv_id")
        if not want:
            return False
        modes = (("jstitle", "jsclick", "elclick") if self._input_mode() == "synth"
                 else ("mouse", "elclick", "jstitle"))
        if attempts is not None:
            modes = modes[:attempts]

        # 只统计请求数用于诊断，不解析可能来自预加载的响应体。
        probe = {"n": 0}

        def _on_resp(resp):
            try:
                u = resp.url
            except Exception:
                return
            if "get_by_conversation" not in u:
                return
            probe["n"] += 1

        self.page.on("response", _on_resp)
        try:
            for i, mode in enumerate(modes, 1):
                t0 = time.time()
                if (self._current_conv() or {}).get("convId") == want:
                    return True
                idx = self._dom_index_of(want)
                if idx is None:
                    self._scroll_to((item.get("data_index") or 0) * ROW_HEIGHT)
                    self.page.wait_for_timeout(1200)
                    idx = self._dom_index_of(want)
                    if idx is None:
                        logger.warning(f"[SEL] 第 {i} 次[{mode}]：定位不到 conv_id={want}")
                        continue
                box_info = None
                try:
                    box_info = self._mouse_select(idx, mode)
                except Exception as e:
                    logger.warning(f"[SEL] 第 {i} 次[{mode}] 点击异常：{_brief(e)}")
                    continue

                cur = None
                for _ in range(12):          # 最多 ~2.4s，出现即退出
                    cur = self._current_conv()
                    if cur and cur.get("convId") == want:
                        logger.info(f"[SEL] ✅ 成功 方式={mode}  conv_id={want}")
                        return True
                    self.page.wait_for_timeout(200)

                try:
                    diag = self.page.evaluate(JS_SEL_DIAG, {
                        "px": (box_info or {}).get("x", -1),
                        "py": (box_info or {}).get("y", -1),
                    })
                except Exception as e:
                    diag = f"diag失败 {_brief(e)}"
                logger.warning(f"[SEL] 第 {i} 次[{mode}] 未确认  目标={want}  耗时={time.time()-t0:.1f}s")
                logger.warning(f"[SEL]   点击={box_info}")
                logger.warning(f"[SEL]   当前={cur}")
                logger.warning(f"[SEL]   页面={diag}")
        finally:
            try:
                self.page.remove_listener("response", _on_resp)
            except Exception:
                pass
        logger.warning(f"[SEL] ❌ 放弃 conv_id={want}（{len(modes)} 种方式都未确认，301={probe['n']}）")
        return False

    def _dom_index_of(self, conv_id):
        """在当前窗口内查 conv_id 对应的 DOM 下标。"""
        try:
            rows = self.page.evaluate(JS_COLLECT) or []
        except Exception:
            return None
        for r in rows:
            if r.get("convId") == conv_id:
                return r.get("index")
        return None

    JS_INPUT_HOOK = """(() => {
      if (window.__imevHooked) return 'already-installed';
      window.__imevHooked = true;
      window.__imev = [];
      for (const t of ['pointerdown', 'pointerup', 'mousedown', 'mouseup', 'click']) {
        document.addEventListener(t, e => {
          try {
            const tgt = e.target;
            const item = tgt && tgt.closest ? tgt.closest('[data-e2e="conversation-item"]') : null;
            const all = document.querySelectorAll('[data-e2e="conversation-item"]');
            window.__imev.push({
              t: t, trusted: e.isTrusted,
              tag: tgt ? tgt.tagName : null,
              cls: tgt ? String(tgt.className).slice(0, 60) : null,
              itemIdx: item ? [...all].indexOf(item) : -1,
              xy: [Math.round(e.clientX), Math.round(e.clientY)],
              prevented: e.defaultPrevented,
            });
          } catch (err) { window.__imev.push({t: t, err: String(err)}); }
        }, true);
      }
      return 'hooked:' + String(!!window.__imevHooked);
    })()"""

    def _mouse_select(self, index, mode="mouse"):
        """按指定方式选中第 index 个会话。"""
        try:
            hook_state = self.page.evaluate(self.JS_INPUT_HOOK)
            logger.warning(f"[SEL][HOOK] 安装={hook_state}")
        except Exception as e:
            logger.warning(f"[SEL][HOOK] 安装失败：{_brief(e)}")

        handle = self.page.evaluate_handle(
            "(i) => document.querySelectorAll('[data-e2e=\"conversation-item\"]')[i]", index)
        el = handle.as_element()
        if el is None:
            raise RuntimeError(f"下标 #{index} 上没有会话元素")
        el.scroll_into_view_if_needed(timeout=3000)
        box = el.bounding_box()
        if not box:
            raise RuntimeError(f"下标 #{index} 的元素不可见")
        x = box["x"] + box["width"] / 2
        y = box["y"] + min(box["height"] / 2, 26)

        if mode == "elclick":
            el.click(timeout=3000)
        elif mode == "focusmouse":
            try:
                self.page.bring_to_front()
            except Exception as e:
                logger.warning(f"[SEL] bring_to_front 失败：{_brief(e)}")
            self.page.mouse.move(x, y)
            self.page.mouse.down()
            self.page.mouse.up()
        elif mode in ("jsclick", "jstitle"):
            el.evaluate("""(row, useTitle) => {
              const title = row.querySelector('.conversationConversationItemtitle');
              const target = useTitle && title ? title : row;
              for (const type of ['mousedown', 'mouseup', 'click']) {
                target.dispatchEvent(new MouseEvent(type, {bubbles:true, cancelable:true, view:window}));
              }
            }""", mode == "jstitle")
        elif mode == "cdp":
            cdp = self.page.context.new_cdp_session(self.page)
            try:
                for typ, buttons in (("mouseMoved", 0), ("mousePressed", 1), ("mouseReleased", 0)):
                    cdp.send("Input.dispatchMouseEvent", {
                        "type": typ, "x": x, "y": y, "button": "left",
                        "buttons": buttons, "clickCount": 1,
                    })
            finally:
                try:
                    cdp.detach()
                except Exception:
                    pass
        else:
            self.page.mouse.move(x, y)
            self.page.mouse.down()
            self.page.mouse.up()

        self.page.wait_for_timeout(400)
        probe = None
        return {"x": x, "y": y, "box": dict(box), "mode": mode}

    def _input_mode(self):
        """探测真实输入事件能否送达页面。

        抖音在某些环境（本次是 Linux 容器 / 无头）下会在 document 捕获阶段拦截
        所有 trusted 输入事件：CDP 的 mouse/keyboard 无任何回显，页面 0 事件。
        探测一次即可决定后续走 real 还是 synth（JS 合成事件）。
        """
        mode = getattr(self, "_input_mode_cache", None)
        if mode:
            return mode
        try:
            self.page.evaluate(self.JS_INPUT_HOOK)
            self.page.evaluate("() => { window.__imev = []; }")
            self.page.mouse.move(2, 2)
            self.page.wait_for_timeout(300)
            ev = self.page.evaluate("() => (window.__imev || []).splice(0)") or []
            mode = "real" if ev else "synth"
        except Exception:
            mode = "synth"
        self._input_mode_cache = mode
        logger.warning(f"[IM] 输入模式探测结果 = {mode}"
                       + ("（真实输入被页面吞掉，改用 JS 合成事件）" if mode == "synth" else ""))
        return mode

    def _js_click_send(self):
        try:
            return self.page.evaluate(JS_CLICK_SEND)
        except Exception:
            return None

    def _current_conv(self):
        try:
            return self.page.evaluate(JS_CURRENT_CONV)
        except Exception as e:
            logger.warning(f"[SEL] _current_conv 异常：{_brief(e)}")
            return None

    def _make_reselect(self, item):
        """给外部一个「重新选中」的抓手：发送失败重试时用。"""
        def reselect():
            return self._select_and_verify(item)
        return reselect

    # ---------------------------------------------------- 对外：输入发送

    def type_and_send(self, hit, text, wait_receipt=True, timeout=20.0, log_content=True):
        """Return delivery_state and safe_to_retry as well as the legacy ok field.

        Once a send action starts, missing receipts or browser errors do not
        prove non-delivery. Only failures before that boundary may be retried.
        """
        if not hit:
            raise ValueError("hit is None")
        if not text:
            raise ValueError("text is empty")
        send_attempted = False

        def before_send():
            nonlocal send_attempted
            send_attempted = True

        try:
            result = self._type_and_send(hit, text, wait_receipt, timeout, before_send, log_content)
        except Exception as exc:
            result = {
                "ok": False,
                "conv_id": hit.get("conv_id"),
                "display": hit.get("display"),
                "reason": f"发送异常：{_brief(exc)}",
            }
        confirmed = bool(result.get("ok") and wait_receipt)
        result["ok"] = confirmed
        if confirmed:
            result["delivery_state"] = "confirmed"
        elif result.get("rejected"):
            result["delivery_state"] = "failed"
        else:
            result["delivery_state"] = "uncertain" if send_attempted else "not_sent"
        result["safe_to_retry"] = not confirmed and not send_attempted
        if result["delivery_state"] == "uncertain":
            result.setdefault("reason", "已尝试发送但结果无法确认；为避免重复，不自动重试")
        return result

    def _type_and_send(self, hit, text, wait_receipt, timeout, before_send, log_content):
        """给「已选中」的会话输入并发送。

        输入走真实键盘事件（Draft.js 依赖 beforeinput/keydown 序列更新 EditorState，
        直接改 DOM 或只派发 input 事件都不可靠）。拟人节奏由 cloakbrowser humanize 负责，
        这里不重复加延迟。

        返回 {ok, via, message_id, code, status, conv_id, display, reason}
        """
        if not hit:
            raise ValueError("hit is None")
        if not text:
            raise ValueError("text is empty")

        # ① 草稿残留自查：上一条没清干净会导致两条消息串发
        try:
            empty = self.page.evaluate(JS_EDITOR_EMPTY)
        except Exception:
            empty = None
        if empty is False:
            logger.debug("[SEND] ⚠️ 输入框已有内容（草稿残留），先清空")
            try:
                self.page.evaluate(JS_EDITOR_CLEAR)
                self.page.wait_for_timeout(200)
            except Exception:
                pass

        # ② 输入。用 contenteditable 本体，humanize 的「可编辑」检查能过
        # 两种换行都认（口径见 split_message_lines 的文档）
        lines = split_message_lines(text)
        if log_content and text != "\n".join(lines):
            logger.debug(f"[SEND] 换行归一：{text!r} → {lines!r}")
        if self._input_mode() == "synth":
            ready = False
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                try:
                    if self.page.evaluate(JS_EDITOR_EXISTS):
                        ready = True
                        break
                except Exception:
                    pass
                self.page.wait_for_timeout(200)
            logger.debug(f"[SEND] 编辑器就绪={ready}")
            # 逐行调用、行间留 250ms：Draft.js 每收一次 beforeinput 都会重渲染
            # contenteditable 并丢掉 DOM 选区，在一个 JS 循环里连插会让第 2 行起
            # 静默 no-op（症状：只有第一行 + 后面全空行）。详见 JS_TYPE_LINE 的注释。
            steps = []
            for i, line in enumerate(lines):
                steps.append(self.page.evaluate(JS_TYPE_LINE, {
                    "text": line,
                    "enter": i != len(lines) - 1,
                }))
                self.page.wait_for_timeout(250)
            try:
                empty_now = self.page.evaluate(JS_EDITOR_EMPTY)
            except Exception:
                empty_now = None
            typed = sum(int(s.get("grew", 0)) for s in steps if isinstance(s, dict))
            want_len = sum(len(l) for l in lines)
            logger.debug(f"[SEND] 合成输入={steps}  已键入={typed}/{want_len}  输入框为空={empty_now}")
            if typed < want_len:
                logger.warning(f"[SEND] ⚠️ 合成输入缺行：已键入 {typed} 字，应为 {want_len} 字"
                               + (f"（lines={lines}）" if log_content else ""))
                if typed == 0:
                    raise RuntimeError("合成输入一行都没进去，拒绝发送空消息")
                if not log_content:
                    raise RuntimeError("AI 回复输入不完整，已取消发送")
        else:
            editor = self._editor()
            if editor is None:
                raise RuntimeError("找不到聊天输入框")
            editor.click()
            for i, line in enumerate(lines):
                if line:
                    self.page.keyboard.type(line)
                if i != len(lines) - 1:
                    self.page.keyboard.press("Shift+Enter")

        msg_before = dict(self._msg_state())
        conv_id = hit.get("conv_id")
        if wait_receipt and conv_id:
            msg_before["conv_id"] = conv_id
            try:
                ids = {m["id"] for m in self.read_chat_messages(conv_id)}
                msg_before.update(ids=ids, started=time.time())
            except Exception:
                logger.debug("[SEND] 无法获取发送前消息快照，跳过历史记录确认")
        sends_before = len(self.mon.sends)

        # ③ 发送：按钮优先（有内容时变红可点），退化到回车
        before_send()
        how = self._js_click_send() if self._input_mode() == 'synth' else self._click_send()
        logger.debug(f"[SEND] 发送方式={how}  conv_id={hit.get('conv_id')}")

        if not wait_receipt:
            return {"ok": True, "via": how, "conv_id": hit.get("conv_id"),
                    "display": hit.get("display")}

        rc = self._wait_receipt(sends_before, msg_before, text, timeout)
        if rc["http"]:
            h = rc["http"]
            (logger.info if h["ok"] else logger.warning)(
                f"[SEND] {'✅' if h['ok'] else '❌'} HTTP 回执 code={h['code']} "
                f'status="{h["status"]}" message_id={h["message_id"] or "-"}')
        if rc["dom"]:
            logger.debug(f"[SEND] ✅ DOM 确认：消息数 {msg_before.get('count', '?')} "
                         f"→ {rc['dom']['count']}，message_id={rc['dom'].get('message_id') or '-'}")
        if rc["http"] and not rc["ok"]:
            return {"ok": False, "rejected": True, "conv_id": conv_id,
                    "reason": f"服务端发送失败，code={rc['http']['code']}"}
        if not rc["ok"]:
            logger.warning(f"[SEND] ⚠️ {timeout:.0f}s 内没拿到回执（可能走 WS 通道，或发送被拦）")
        return {
            "ok": rc["ok"],
            "via": ("http+dom" if rc["http"] and rc["dom"] else
                    "http" if rc["http"] else "dom" if rc["dom"] else None),
            "message_id": (rc["http"] or rc["dom"] or {}).get("message_id"),
            "code": (rc["http"] or {}).get("code"),
            "status": (rc["http"] or {}).get("status"),
            "conv_id": hit.get("conv_id"),
            "display": hit.get("display"),
        }

    def select_conversation(self, conv_id):
        """按固定会话 ID 选择，供陪聊轮询使用，绝不按模糊昵称发送。"""
        if str((self._current_conv() or {}).get("convId")) == str(conv_id):
            return True
        for item in self._read_window() or []:
            if item.get("conv_id") == conv_id:
                return self._select_and_verify(item)
        for rows in self._walk():
            # _walk only yields previously unseen conversations; polling also
            # needs the visible window when all conversations are cached.
            for item in self._read_window() or rows:
                if str(item.get("conv_id")) == str(conv_id):
                    return self._select_and_verify(item)
        return False

    def read_chat_messages(self, conv_id, include_media=False):
        """读取当前渲染消息；陪聊可启用媒体摘要，默认保持文字导出范围。"""
        if str((self._current_conv() or {}).get("convId")) != str(conv_id):
            return []
        return self.page.evaluate(JS_CHAT_MESSAGES, {"conv_id": str(conv_id),
                                  "self_uid": str(self.self_uid or ""),
                                  "include_media": include_media}) or []

    def _editor(self):
        for sel in ('[data-e2e="msg-input"] .public-DraftEditor-content',
                    '.DraftEditor-root [contenteditable="true"]',
                    '.messageEditorimChatEditorContainer'):
            try:
                loc = self.page.locator(sel).first
                if loc.count() > 0 and loc.is_visible():
                    return loc
            except Exception:
                continue
        return None

    def _msg_state(self):
        try:
            return self.page.evaluate(JS_MSG_STATE) or {}
        except Exception:
            return {}

    def _click_send(self):
        ready = False
        try:
            btn = self.page.locator(SEL_SEND_BTN_READY).first
            ready = btn.count() > 0 and btn.is_visible()
        except Exception:
            pass
        if ready:
            # A failed click may already have reached the page. Do not follow
            # it with Enter, which could submit the same message twice.
            btn.click()
            return "button"
        self.page.keyboard.press("Enter")
        return "enter"

    def _wait_receipt(self, sends_before, msg_before, text, timeout):
        """优先使用明确的服务端响应，WS 发送也可从会话中核对新增消息。"""
        start = next_check = time.monotonic()
        expected = "\n".join(split_message_lines(text or "")).strip()
        conv_id = msg_before.get("conv_id")
        while time.monotonic() - start < timeout:
            receipts = self.mon.sends[sends_before:]
            for rec in receipts:
                if not rec.get("ok") and (rec.get("code") not in (None, 0) or rec.get("status")):
                    return {"ok": False, "http": rec, "dom": None}
            for rec in receipts:
                if rec.get("ok"):
                    return {"ok": True, "http": rec, "dom": None}

            now = time.monotonic()
            if now >= next_check:
                next_check = now + 0.5
                st = self._msg_state()
                if conv_id and expected and "ids" in msg_before:
                    # 虚拟列表长度可能固定，最后一条也可能已经是对方的回复。
                    try:
                        messages = self.read_chat_messages(conv_id)
                    except Exception:
                        messages = []
                    for m in messages:
                        mid = m["id"]
                        if (m["from_me"] and mid.isdecimal() and int(mid) > 0
                                and mid not in msg_before["ids"]
                                and m["created_at"] >= int(msg_before["started"])
                                and m["text"].replace("\r\n", "\n").strip() == expected):
                            return {"ok": True, "http": None,
                                    "dom": {"count": st.get("count"), "message_id": mid}}

                # 没有模型数据的旧页面仍允许完整文字匹配，排除发送中和失败气泡。
                if (now - start >= 2 and "count" in msg_before
                        and st.get("count", 0) > msg_before["count"] and st.get("lastFromMe")
                        and not st.get("pending") and not st.get("failed")
                        and (not expected or (st.get("lastText") or "").strip() == expected)
                        and (not conv_id or (self._current_conv() or {}).get("convId") == conv_id)):
                    return {"ok": True, "http": None, "dom": st}
            self.page.wait_for_timeout(150)
        return {"ok": False, "http": None, "dom": None}

    # -------------------------------------------------------------- 其它

    # -- 供 core/im_sender.py 使用的同步公共接口 ---------------------------
    def snapshot_send_state(self):
        """返回发送前快照：(HTTP 回执条数, DOM 消息状态)。"""
        return len(self.mon.sends), self._msg_state()

    def trigger_send(self):
        """按当前输入模式点击发送（真实点击或 JS 合成）。"""
        return self._js_click_send() if self._input_mode() == "synth" else self._click_send()

    def wait_receipt(self, sends_before, msg_before, text="", timeout=20.0):
        """公开的发送回执等待（HTTP 权威 + DOM 兜底）。"""
        return self._wait_receipt(sends_before, msg_before, text, timeout)

    def current_conversation(self):
        return self._current_conv() or {}

    def editor(self):
        return self._editor()

    def send_image(self, image_path, timeout=20.0):
        from core.im_sender import send_image

        return send_image(self, image_path, timeout=timeout)

    def send_sticker(self, sticker, timeout=20.0):
        from core.im_sender import send_sticker

        return send_sticker(self, sticker, timeout=timeout)

    def share_video_to_friend(self, video_url, friend_name, timeout=30.0, *, source="", tags=None):
        from core.im_sender import share_video_to_friend

        return share_video_to_friend(
            self, video_url, friend_name, timeout=timeout, source=source, tags=tags
        )

    def fold_groups(self):
        """折叠组 / 陌生人组是独立容器，主容器扫不到。这里列出它们的条目数，
        供调用方判断「找不到」是否可能因为目标被折叠。"""
        out = {}
        for name, sel in (("fold", SEL_LIST_FOLD), ("stranger", SEL_LIST_STRANGER)):
            try:
                out[name] = self.page.evaluate(
                    "(s) => document.querySelectorAll(s).length", sel)
            except Exception:
                out[name] = None
        return out

    def detach(self):
        """摘钩子。"""
        if self._detached:
            return
        try:
            self.mon.detach()
        except Exception:
            pass
        try:
            self.page.remove_listener("response", self._on_resp_login_lost)
        except Exception:
            pass
        self._detached = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.detach()
        return False
