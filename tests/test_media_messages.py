"""真实 Chromium 解析媒体消息；发送及 AI 服务均使用本地假实现。"""
import json
import threading
import time
import unittest
from unittest.mock import MagicMock, patch
from pathlib import Path
from types import SimpleNamespace

from app.config.models import Account, Config
from app.paths import browser_binary
from core.ai.config import AIConfig
from core.ai.engine import ReplyEngine
from core.ai.runner import run_account
from core.douyin_im import DouyinIM, JS_CHAT_MESSAGES, JS_EDITOR_EMPTY
from core.im_sender import (
    JS_MARK_SHARE_PANEL, JS_MARK_SHARE_ROW, JS_WATCH_SHARE, Sticker,
    _random_video, _share_to_friend, send_image, send_sticker, share_video_to_friend,
)


@unittest.skipUnless(browser_binary().is_file(), '缺少 Chromium')
class ChromiumCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=str(browser_binary()), headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()


class HeadlessConversationTests(ChromiumCase):
    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.set_content("""
            <div class="conversationConversationListwrapper">
              <div data-e2e="conversation-item" id="row"><img>
                <span class="conversationConversationItemtitle"
                      onclick="this.classList.add('conversationConversationItemcurConversation')">好友</span>
              </div>
              <div data-e2e="conversation-item" style="height: 20px"></div>
            </div>
            <script>
              row.__reactProps$test = {conversation:{id:'target'}};
              Object.defineProperty(document.querySelector('img'), 'complete', {value:false});
            </script>
        """)
        self.im = object.__new__(DouyinIM)
        self.im.page = self.page
        self.im.mon = SimpleNamespace(list_complete=True, list_has_more=False)
        self.im.ready_timeout = 2.5
        self.im._input_mode_cache = "synth"

    def test_final_page_with_placeholder_and_unloaded_avatar(self):
        self.assertEqual(self.im._wait_list_ready(None)["via"], "net+dom")

    def test_placeholder_before_last_page_waits(self):
        self.im.mon.list_complete = False
        self.im.ready_timeout = 1.6
        self.assertFalse(self.im._wait_list_ready(None)["ready"])

    def test_network_alone_cannot_confirm_list(self):
        self.page.evaluate("row.hidden=true")
        self.im.ready_timeout = 1.6
        self.assertFalse(self.im._wait_list_ready(None)["ready"])

    def test_react_props_on_row_with_nested_active_title(self):
        self.assertTrue(self.im._select_and_verify({"conv_id": "target"}, attempts=1))
        self.assertEqual(self.im.current_conversation()["convId"], "target")
        self.page.evaluate("row.className='conversationConversationItemcurConversation'")
        self.assertEqual(self.im.current_conversation()["convId"], "target")

    def test_fixed_window_receipt_uses_original_conversation_and_server_id(self):
        self.im._state = {"user_id": "me"}
        self.page.evaluate("""() => {
          row.classList.add('conversationConversationItemcurConversation');
          window.message = document.createElement('div');
          message.dataset.e2e = 'msg-item-content';
          document.body.append(message);
          message.__reactFiber$test = {memoizedProps: {message: {
            serverId: "123", createdAt: Date.now(), conversationId: "target",
            sender: "me", content: {text: "你好🔥"}
          }}};
        }""")
        before = {"count": 1, "conv_id": "target", "started": time.time() - 1, "ids": {"122"}}
        self.im.mon.sends = []
        result = self.im._wait_receipt(0, before, "你好🔥", 0.5)
        self.assertEqual(result["dom"]["message_id"], "123")
        self.page.evaluate("message.__reactFiber$test.memoizedProps.message.conversationId = 'other'")
        self.assertFalse(self.im._wait_receipt(0, before, "你好🔥", 0.2)["ok"])

    def test_empty_editor_uses_same_selectors_as_typing(self):
        self.page.set_content('<div data-e2e="msg-input"><div contenteditable="true">你好</div></div>')
        self.assertIs(self.page.evaluate(JS_EDITOR_EMPTY), False)


class MediaDeliveryTests(ChromiumCase):
    def setUp(self):
        from cloakbrowser.human import HumanConfig, patch_context

        self.context = self.browser.new_context()
        patch_context(self.context, HumanConfig(mistype_chance=0))
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.im = SimpleNamespace(page=self.page, mon=SimpleNamespace(sends=[]),
                                  snapshot_send_state=lambda: (0, {"count": 0}), editor=lambda: None)

    def share_fixture(self, outcome, names=("小明二", "小明"), source="", link=None):
        clicks = []
        self.context.expose_function("recordClick", lambda name: clicks.append(name))
        # 只有路由模拟页面，绝不向抖音发出请求。
        def serve(route):
            url = route.request.url
            if url.endswith("/hot"):
                return route.fulfill(content_type="text/html", body='<a href="/video/123">hot</a>')
            if "showTab=like" in url:
                return route.fulfill(content_type="text/html", body='<script>fetch("/aweme/v1/web/aweme/favorite/")</script>')
            if "favorite/" in url:
                return route.fulfill(json={"aweme_list": [{"aweme_id": "123", "video": {"duration": 5}}]})
            if "v.douyin.com" in url:
                return route.fulfill(status=302, headers={"Location":"https://www.douyin.com/video/123"})
            if "/video/123" not in url:
                return route.abort()
            html = """<meta charset="utf-8">
              <div hidden><span>分享给朋友</span><input></div>
              <button hidden data-e2e="video-share-icon-container">隐藏</button>
              <button data-e2e="video-share-icon-container" onmouseenter="panel.hidden=false">分享</button>
              <div data-e2e="toast">分享成功</div>
              <section id="panel" hidden><span>分享给朋友</span><input placeholder="搜索">
              <div id="rows"></div></section>
              <script>
                document.querySelector('#panel input').oninput = () => setTimeout(() => {
                  rows.replaceChildren();
                  for (const name of NAMES) {
                    const item = document.createElement('li');
                    item.innerHTML = '<div><span>' + name + '</span><small>583</small></div>' +
                      '<div><button><span>分享</span></button></div>';
                    rows.append(item);
                    item.querySelector('button').onclick = function() {
                      recordClick(name);
                      OUTCOME
                    }
                  }
                }, 300);
              </script>"""
            route.fulfill(content_type="text/html", body=html.replace("NAMES", json.dumps(names)).replace("OUTCOME", outcome))
        self.context.route("**/*", serve)
        url = link or ("" if source else "https://www.douyin.com/video/123")
        result = share_video_to_friend(self.im, url, "小明", timeout=1.5, source=source)
        self.assertEqual(self.context.pages, [self.page])
        return result, clicks

    def test_short_link_and_transient_toast(self):
        result, clicks = self.share_fixture("""
          panel.remove();
          const toast = document.createElement('div');
          toast.setAttribute('role','alert');
          toast.innerText = '分享成功';
          document.body.append(toast);
          setTimeout(() => toast.remove(), 60);
        """, link="https://v.douyin.com/test/")
        self.assertTrue(result["ok"], result)
        self.assertEqual(clicks, ["小明"])

    def test_hot_video_button_replaced(self):
        result, clicks = self.share_fixture("this.outerHTML = '<span>已分享</span>'", source="hot")
        self.assertTrue(result["ok"], result)
        self.assertEqual(clicks, ["小明"])

    def test_cached_likes_exclude_other_lists(self):
        self.context.route("**/*", lambda route: route.fulfill(content_type="text/html", body="""
            <a href="/video/111">推荐</a>
            <div data-e2e="user-favorite-list"><a href="/video/222">收藏</a></div>
            <div data-e2e="user-like-list"><a href="/video/333">喜欢</a></div>
        """))
        with patch("core.im_sender.random.choice", side_effect=lambda values: values[0]) as choose:
            self.assertEqual(_random_video(self.page, "liked", 0.8), "https://www.douyin.com/video/333")
            choose.assert_called_once_with(["https://www.douyin.com/video/333"])

    def test_liked_no_receipt_no_duplicate(self):
        result, clicks = self.share_fixture("panel.remove()", source="liked")
        self.assertEqual(result["delivery_state"], "uncertain", result)
        self.assertFalse(result["safe_to_retry"])
        self.assertEqual(clicks, ["小明"])

    def test_search_and_recommendation_repeat_same_recipient(self):
        # 网页会把搜索结果插在「分享给朋友」标题前，标题后仍留有推荐列表。
        self.page.set_content("""
            <section data-im-share-panel="1">
              <input value="小明" placeholder="搜索" data-im-share-search="1">
              <div id="results"><div>
                <div><img src="data:,avatar"></div>
                <div><div><span><span>小明</span></span><div>12</div></div></div>
                <div onclick="this.innerText='捎句话'">分享</div>
              </div></div>
              <span>分享给朋友</span>
              <div id="suggestions"><div>
                <div><img src="data:,avatar"></div>
                <div><div><span>小明</span><div>12</div></div></div>
                <div>分享</div>
              </div></div>
            </section>
        """)
        self.assertEqual(self.page.evaluate(JS_MARK_SHARE_PANEL), "ok")
        self.assertEqual(self.page.evaluate(JS_MARK_SHARE_ROW, "小明"), "ok")
        self.assertEqual(self.page.locator('#results [data-im-share-btn]').count(), 1)
        self.assertEqual(self.page.locator('#suggestions [data-im-share-btn]').count(), 0)
        self.assertTrue(self.page.evaluate(JS_WATCH_SHARE))
        self.assertEqual(_share_to_friend(self.page, timeout=2), "button")
        self.assertEqual(self.page.locator('#suggestions').inner_text().splitlines()[-1], "分享")

    def test_recommendations_never_resolve_ambiguous_or_missing_search(self):
        row = "<div><span>小明</span><button>分享</button></div>"
        for count, expected in [(0, "not-found"), (2, "ambiguous")]:
            self.page.set_content(f"""
                <section><input value="小明">
                <div>{row * count}</div>
                <span>分享给朋友</span>
                <div>{row}</div></section>
            """)
            self.assertEqual(self.page.evaluate(JS_MARK_SHARE_PANEL), "ok")
            self.assertEqual(self.page.evaluate(JS_MARK_SHARE_ROW, "小明"), expected)
            self.assertEqual(self.page.locator("[data-im-share-btn]").count(), 0)

    def test_duplicate_names_not_attempted(self):
        result, clicks = self.share_fixture("", names=("小明", "小明"))
        self.assertEqual(result["delivery_state"], "not_sent")
        self.assertIn("同名", result["reason"])
        self.assertEqual(clicks, [])

    def test_sticker_swallowed_real_click_and_synthetic_send_once(self):
        for mode in ("real", "synth"):
            with self.subTest(mode=mode):
                self.im._input_mode = lambda: mode
                self.page.set_content("""
                    <button title="表情" onclick="if (!event.isTrusted) panel.hidden=false">表情</button>
                    <div class="componentsemojiemojiPanel" id="panel" hidden>
                      <div class="emojiEmojiItememojiItem" onclick="if(!event.isTrusted) sent++">
                        <div class="emojiEmojiItememojiItemDesc">续火花</div>
                      </div>
                    </div><script>window.sent=0</script>
                """)
                result = send_sticker(self.im, Sticker("续火花"), timeout=0.2)
                self.assertEqual(self.page.evaluate("sent"), 1)
                self.assertEqual(result["delivery_state"], "uncertain")
                self.assertFalse(result["safe_to_retry"])

    def test_delayed_sticker_panel_close_clicks_once(self):
        self.page.set_content("""
            <button title="表情" onclick="panel.hidden=false">表情</button>
            <div class="componentsemojiemojiPanel" id="panel" hidden>
              <div class="emojiEmojiItememojiItem">
                <button data-apm-action="EmojiItem" onclick="send()">表情图</button>
                <div class="emojiEmojiItememojiItemDesc">续火花</div>
              </div>
            </div>
            <script>
              window.clicks = 0;
              function send() {
                clicks++;
                setTimeout(() => {
                  panel.hidden = true;
                  document.body.insertAdjacentHTML('beforeend',
                    '<div class="MessageBoxContentisFromMe"><div data-e2e="msg-item-content"><img></div></div>');
                }, 850);
              }
            </script>
        """)
        result = send_sticker(self.im, Sticker("续火花"), timeout=3)
        self.assertEqual(self.page.evaluate("clicks"), 1)
        self.assertTrue(result["ok"], result)

    def test_closed_sticker_panel_alone_does_not_confirm(self):
        self.page.set_content("""
            <button title="表情" onclick="panel.hidden=false">表情</button>
            <div class="componentsemojiemojiPanel" id="panel" hidden>
              <div class="emojiEmojiItememojiItem" onclick="panel.hidden=true">
                <div class="emojiEmojiItememojiItemDesc">续火花</div>
              </div>
            </div>
        """)
        result = send_sticker(self.im, Sticker("续火花"), timeout=1)
        self.assertEqual(result["delivery_state"], "uncertain", result)
        self.assertFalse(result["safe_to_retry"])

    def test_image_only_clicks_confirmation_in_visible_modal(self):
        self.page.set_content("""
            <input type="file" accept="image/*" onchange="modal.hidden=false">
            <button data-apm-action="发送" onclick="wrong++">聊天发送</button>
            <div class="MsgInputSendFileModalbox" id="modal" hidden>
              <button data-apm-action="发送" onclick="send()">发送</button>
            </div>
            <script>
              window.wrong = 0;
              window.clicks = 0;
              function send() {
                clicks++;
                modal.remove();
                document.body.insertAdjacentHTML('beforeend',
                  '<div class="MessageBoxContentisFromMe"><div data-e2e="msg-item-content"><img></div></div>');
              }
            </script>
        """)
        result = send_image(self.im, Path(__file__).resolve().parents[1] / "app/logo.png", timeout=2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.page.evaluate("[clicks,wrong]"), [1, 0])

    def test_image_without_preview_does_not_press_enter(self):
        self.page.set_content('<input type="file" accept="image/*">')
        result = send_image(self.im, Path(__file__).resolve().parents[1] / "app/logo.png", timeout=0.25)
        self.assertFalse(result["ok"])
        self.assertIn("未就绪", result["reason"])


class MediaMessageTests(ChromiumCase):
    def read(self, fixtures, include_media=True):
        page = self.browser.new_page()
        try:
            page.goto('data:text/html,<div id="messages"></div>')
            page.evaluate('''rows => {for (const [i, r] of rows.entries()) {
              const el = document.createElement('div'); el.dataset.e2e='msg-item-content';
              el.innerHTML = r.html || '';
              el.__reactFiberTest = {memoizedProps:{message:{
                serverId:r.id || String(i+1), conversationId:r.conv || 'a',
                createdAt:new Date((101+i)*1000), orderInConversation:String(i+1),
                sender:r.own?'self':'friend', isMyMessage:true,
                mentionedUsers:r.mentionedUsers, ext:r.ext,
                content:r.raw || JSON.stringify(r.content)
              }}};
              document.querySelector('#messages').append(el);
            }}''', fixtures)
            return page.evaluate(JS_CHAT_MESSAGES, {'conv_id':'a', 'self_uid':'self', 'include_media':include_media})
        finally:
            page.close()

    def test_group_mentions_require_exact_uid_not_display_text(self):
        rows = self.read([
            {'content': {'text': '@同名用户'}},
            {'content': {'text': '大家好'}, 'ext': {'s:mentioned_users': '0'}},
            {'content': {'text': '你好'}, 'mentionedUsers': ['self-other']},
            {'content': {'text': '你好'}, 'ext': {'s:mentioned_users': 'other,self'}},
            {'content': {'text': '你好'}, 'mentionedUsers': ['self']},
        ])
        self.assertEqual([r['mentions_me'] for r in rows], [False, False, False, True, True])

    def test_video_share_requires_one_exact_recipient(self):
        page = self.browser.new_page()
        try:
            for action in ("分享", "发送"):
                def row(name):
                    return f"<div><span>{name}<br>583</span><button>{action}</button></div>"

                for names, result in [
                    (["好友二"], "not-found"),
                    (["<span>好友</span>二"], "not-found"),
                    (["<span>好</span>友"], "ok"),
                    (["其他人<br>好友"], "not-found"),
                    (["好友", "好友"], "ambiguous"),
                    (["好友二", "好友"], "ok"),
                ]:
                    rows = "".join(row(name) for name in names)
                    page.set_content(f'<div data-im-share-panel="1">{rows}</div>')
                    self.assertEqual(page.evaluate(JS_MARK_SHARE_ROW, "好友"), result)
                    buttons = page.locator('[data-im-share-btn="1"]')
                    self.assertEqual(buttons.count(), int(result == "ok"))
        finally:
            page.close()

    def test_emoji_sticker_and_video_have_readable_bounded_summaries(self):
        rows = self.read([
            {'content':{'text':'😂👍'}},
            {'content':{'sticker_id':'123','display_name':'开心','resource_url':'https://example.invalid/secret'}},
            {'content':{'aweme_id':'456','title':'猫咪日常'}},
            {'content':{'emoji':'🥰'}},
            {'content':{'resource_url':'https://example.invalid/image'}},
            {'content':{'itemId':'789','desc':'x'*2000}},
        ])
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]['text'], '😂👍')
        self.assertIn('开心', rows[1]['text'])
        self.assertIn('猫咪日常', rows[2]['text'])
        self.assertIn('未观看视频内容', rows[2]['text'])
        self.assertIn('🥰', rows[3]['text'])
        self.assertIn('表情或图片', rows[4]['text'])
        self.assertLess(len(rows[5]['text']), 550)
        self.assertNotIn('https://', json.dumps(rows))

    def test_dom_labels_nested_cards_unknown_and_text_only_export(self):
        fixtures = [
            {'content':{'sticker':{'name':'比心'}}},
            {'content':{'video':{'aweme_id':'123','desc':'分享美食'}}},
            {'content':{},'html':'<img alt="微笑" src="data:,">'},
            {'content':{},'html':'<a href="https://www.douyin.com/video/123">旅行记录</a>'},
            {'content':{'notice':'系统通知'}},
            {'raw':'invalid json'},
            {'content':{'text':'正常文字'}},
            {'content':{'text':'错会话'},'conv':'b'},
        ]
        rows = self.read(fixtures)
        self.assertEqual([r['id'] for r in rows], ['1','2','3','4','7'])
        for row, label in zip(rows, ['比心','分享美食','微笑','旅行记录','正常文字']):
            self.assertIn(label, row['text'])
        self.assertEqual([r['id'] for r in self.read(fixtures, False)], ['7'])

    def test_actual_share_card_title_fields_and_author_is_not_title(self):
        rows = self.read([
            {'content':{'itemId':'123','content_title':'今天的旅行记录','content_name':'作者名字'}},
            {'content':{'itemId':'456','aweme_title':'分享评论的视频标题','comment':'一条评论'}},
            {'content':{'itemId':'789','content_title':'','content_name':'不能当标题的作者'}},
            {'content':{'video':{'aweme_id':'10','content_title':'嵌套的分享标题'}}},
        ])
        self.assertIn('标题/描述：今天的旅行记录', rows[0]['text'])
        self.assertIn('标题/描述：分享评论的视频标题', rows[1]['text'])
        self.assertNotIn('标题/描述', rows[2]['text'])
        self.assertNotIn('不能当标题的作者', rows[2]['text'])
        self.assertIn('标题/描述：嵌套的分享标题', rows[3]['text'])
        for r in rows:
            self.assertIn('未观看视频内容', r['text'])

    def test_media_keeps_history_direction_dedup_group_and_manual_reply_rules(self):
        fixtures = [{'id':'old','content':{'sticker_id':'old'}},
                    {'id':'sticker','content':{'emoji':'😂'}},
                    {'id':'video','content':{'awemeId':'video'}},
                    {'id':'video','content':{'awemeId':'video'}}]
        rows = self.read(fixtures)
        self.assertEqual([r['id'] for r in rows], ['old','sticker','video'])
        engine = ReplyEngine(AIConfig(cooldown=0), started_at=100)
        engine.seed('a', rows[:1])
        pending = engine.prepare('a', rows, now=110, is_group=True)
        self.assertEqual(pending.ids, ('sticker','video'))
        self.assertIn('[成员1]', pending.text)
        self.assertIn('不要声称看过视频', engine.messages(pending)[0]['content'])
        engine.commit(pending, '回复', now=110)
        self.assertIsNone(engine.prepare('a', rows, now=111))
        own = self.read(fixtures + [{'content':{'sticker_id':'own'},'own':True}])
        self.assertTrue(own[-1]['from_me'])
        fresh = ReplyEngine(AIConfig(cooldown=0), started_at=100)
        fresh.seed('a', rows[:1])
        self.assertIsNone(fresh.prepare('a', own, now=111))

    def test_runner_requests_media_in_seed_poll_and_presend_then_sends(self):
        for content in ({'text':'😂👍'}, {'sticker_id':'123'}, {'aweme_id':'456','title':'猫咪'}):
            with self.subTest(content=content):
                rows = self.read([{'content':content}])
                for row in rows:
                    row['created_at'] = time.time()+1
                stop = threading.Event()
                config = Config(ai_chat=AIConfig(cooldown=0))
                account = Account(username='测试', cookies='[]', ai_targets=['好友'])
                hit = {'conv_id':'a','display':'好友','title':'好友','is_group':False}
                im = MagicMock(ready=True, last_scan={'scanned_all':True})
                im.wait_ready.return_value = {'status':'READY'}
                im.iter_conversations.return_value = [hit]
                im.read_chat_messages.side_effect = [[], rows, rows]
                provider = MagicMock()
                provider.reply.return_value = '收到啦'
                def send(*args, **kwargs):
                    stop.set()
                    return {'ok':True}
                im.type_and_send.side_effect = send
                with patch('cloakbrowser.launch'), patch('core.ai.runner.DouyinIM', return_value=im), \
                     patch('core.ai.runner.create_provider', return_value=provider):
                    run_account(account, config.ai_chat, config, stop, lambda *_:None)
                im.type_and_send.assert_called_once_with(hit, '收到啦', log_content=False)
                self.assertEqual(provider.reply.call_args.args[0][-1]['content'], rows[0]['text'])
                self.assertEqual(im.read_chat_messages.call_count, 3)
                for call in im.read_chat_messages.call_args_list:
                    self.assertEqual(call.kwargs, {'include_media':True})
