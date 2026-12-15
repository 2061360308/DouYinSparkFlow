import base64
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from core.template_model import (
    parse_template,
    preview_template,
    serialize_blocks,
)


class TemplateModelTests(unittest.TestCase):
    def test_adjacent_functions_and_video_sources_survive_mode_switch(self):
        segments = [{"type": "expr", "value": key} for key in ("nickname", "uid")]
        blocks = [
            {"type": "text", "segments": segments},
            {"type": "video", "video_type": "hot"},
            {"type": "video", "video_type": "liked"},
            {"type": "video", "url": "https://www.douyin.com/video/1"},
        ]
        template = serialize_blocks(blocks)
        parsed = parse_template(template)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["blocks"][0]["segments"], segments)
        result = preview_template(template=template, context={"nickname": "好友", "uid": "123"})
        text, hot, liked, fixed = result["messages"]
        self.assertEqual(text["text"], "好友123")
        self.assertEqual([hot["video_type"], liked["video_type"]], ["hot", "liked"])
        self.assertEqual(fixed["url"], blocks[-1]["url"])

    def test_round_trip_standard_blocks(self):
        blocks = [
            {
                "id": "b1",
                "type": "text",
                "segments": [
                    {"type": "text", "value": "今日火花[盖瑞] "},
                    {"type": "expr", "value": 'now("date")'},
                ],
                "conditions": [{"field": "friend", "op": "in", "values": ["盖瑞"]}],
                "condition_mode": "all",
            },
            {
                "id": "b2",
                "type": "image",
                "path": "https://example.com/a.png",
                "alt": "图",
                "conditions": [],
                "condition_mode": "all",
            },
            {
                "id": "b3",
                "type": "video",
                "url": "https://www.douyin.com/video/1",
                "video_type": "热门",
                "tags": ["美食", "探店"],
                "count": 2,
                "conditions": [],
                "condition_mode": "all",
            },
            {
                "id": "b4",
                "type": "sticker",
                "name": "续火花",
                "category": "",
                "conditions": [],
                "condition_mode": "all",
            },
        ]
        template = serialize_blocks(blocks)
        parsed = parse_template(template)
        self.assertTrue(parsed["ok"], parsed.get("error"))
        self.assertEqual([item["type"] for item in parsed["blocks"]], ["text", "image", "video", "sticker"])
        self.assertEqual(parsed["blocks"][0]["conditions"][0]["field"], "friend")
        self.assertEqual(parsed["blocks"][2]["tags"], ["美食", "探店"])
        self.assertEqual(parsed["blocks"][3]["name"], "续火花")

    def test_plain_text_and_legacy_api(self):
        parsed = parse_template("[盖瑞]今日火花\n[API]")
        self.assertTrue(parsed["ok"])
        self.assertEqual(len(parsed["blocks"]), 1)
        segments = parsed["blocks"][0]["segments"]
        self.assertTrue(any(item.get("value") == "hitokoto()" for item in segments))
        self.assertIn("[盖瑞]", "".join(item.get("value", "") for item in segments))

    def test_preview_ignores_conditions_and_keeps_condition_summary(self):
        blocks = [
            {
                "id": "b1",
                "type": "text",
                "segments": [{"type": "text", "value": "只给盖瑞"}],
                "conditions": [{"field": "friend", "op": "in", "values": ["盖瑞"]}],
                "condition_mode": "all",
            },
            {
                "id": "b2",
                "type": "text",
                "segments": [{"type": "text", "value": "所有人都能看到"}],
                "conditions": [],
                "condition_mode": "all",
            },
        ]
        result = preview_template(
            blocks=blocks,
            context={"friend": "其他人"},
            now=datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc),
        )
        self.assertEqual([item["text"] for item in result["messages"]], ["只给盖瑞", "所有人都能看到"])
        self.assertIn("好友", result["messages"][0]["condition_summary"])
        self.assertEqual(result["messages"][1]["condition_summary"], "")

    def test_advanced_loop_stays_previewable_with_warning(self):
        result = preview_template(template="{% for i in range(2) %}{{ text(i) }}{% endfor %}")
        self.assertFalse(result["standard"])
        self.assertTrue(result["warnings"])
        self.assertEqual(len(result["messages"]), 2)

    def test_preview_render_failure_returns_placeholder_and_warning_item(self):
        blocks = [
            {"id": "bad", "type": "image", "path": ""},
            {"id": "ok", "type": "text", "segments": [{"type": "text", "value": "正常消息"}]},
        ]
        result = preview_template(blocks=blocks)
        self.assertEqual(result["warnings"], ["第 1 条消息：图片消息缺少 path"])
        self.assertEqual(len(result["warning_items"]), 1)
        warning = result["warning_items"][0]
        self.assertEqual(warning["id"], "block-0")
        self.assertEqual(warning["title"], "第 1 条消息")
        self.assertEqual(warning["detail"], "图片消息缺少 path")
        self.assertEqual(warning["block_index"], 0)
        self.assertEqual(warning["block_id"], "bad")
        placeholder, text = result["messages"]
        self.assertEqual(placeholder["kind"], "warning")
        self.assertEqual(placeholder["warning_id"], "block-0")
        self.assertEqual(placeholder["block_index"], 0)
        self.assertEqual(placeholder["block_id"], "bad")
        self.assertEqual(text["text"], "正常消息")

    def test_preview_empty_render_returns_placeholder_with_real_reason(self):
        blocks = [{"id": "empty", "type": "image", "path": "missing-preview-image.png"}]
        result = preview_template(blocks=blocks)
        self.assertEqual(result["messages"][0]["kind"], "warning")
        self.assertEqual(result["messages"][0]["warning_title"], "第 1 条消息")
        self.assertEqual(result["warning_items"][0]["id"], "block-0")
        self.assertEqual(result["warning_items"][0]["kind"], "empty")
        self.assertEqual(result["warning_items"][0]["detail"], "图片不存在：missing-preview-image.png")
        self.assertEqual(result["warnings"], ["第 1 条消息无法渲染"])

    def test_preview_data_url_image_is_renderable(self):
        data_url = "data:image/webp;base64," + base64.b64encode(b"RIFF-test").decode("ascii")
        blocks = [{"id": "pasted", "type": "image", "path": data_url}]
        result = preview_template(blocks=blocks)
        self.assertEqual(result["warnings"], [])
        message = result["messages"][0]
        self.assertEqual(message["kind"], "image")
        self.assertEqual(message["url"], data_url)
        self.assertEqual(message["path"], "")

    def test_preview_invalid_data_url_image_returns_warning(self):
        blocks = [{"id": "bad", "type": "image", "path": "data:image/png;base64,not-valid***"}]
        result = preview_template(blocks=blocks)
        self.assertEqual(result["messages"][0]["kind"], "warning")
        self.assertEqual(result["warning_items"][0]["detail"], "图片 data URL 的 base64 内容无效")

    def test_preview_image_does_not_download_network_image(self):
        result = preview_template(template='{{ image(path="https://example.com/a.png") }}')
        self.assertEqual(result["messages"][0]["kind"], "image")
        self.assertEqual(result["messages"][0]["url"], "https://example.com/a.png")
        self.assertEqual(result["messages"][0]["path"], "")

    def test_preview_hitokoto_text_avoids_network(self):
        result = preview_template(template="[API]", hitokoto_text="缓存一言")
        self.assertEqual(result["messages"][0]["text"], "缓存一言")

    def test_preview_news_and_weather_text_avoid_network(self):
        with patch(
            "core.msg_builder.request_news",
            side_effect=AssertionError("不应请求新闻"),
        ), patch(
            "core.msg_builder.request_weather",
            side_effect=AssertionError("不应请求天气"),
        ):
            result = preview_template(
                template='{{ news(limit=2) }}\n{{ weather("北京") }}',
                news_text="1. 缓存新闻",
                weather_text="北京：晴",
            )
        self.assertEqual(result["messages"][0]["text"], "1. 缓存新闻\n北京：晴")
        expr_parts = [part for part in result["messages"][0]["parts"] if part["type"] == "expr"]
        self.assertEqual([part["expr"] for part in expr_parts], ["news(limit=2)", 'weather("北京")'])
        self.assertEqual([part["text"] for part in expr_parts], ["1. 缓存新闻", "北京：晴"])
        self.assertTrue(all(part.get("network") for part in expr_parts))

    def test_account_condition_filters_preview(self):
        blocks = [
            {
                "id": "b1",
                "type": "text",
                "segments": [{"type": "text", "value": "账号专属"}],
                "conditions": [
                    {"field": "account_unique_id", "op": "in", "values": ["acc-a"]}
                ],
                "condition_mode": "all",
            }
        ]
        all_messages = preview_template(blocks=blocks, context={"account_unique_id": "acc-b"})
        self.assertEqual(len(all_messages["messages"]), 1)
        filtered = preview_template(
            blocks=blocks,
            context={"account_unique_id": "acc-b"},
            apply_conditions=True,
        )
        self.assertEqual(filtered["messages"], [])
        self.assertEqual(filtered["warnings"], [])
        matched = preview_template(
            blocks=blocks,
            context={"account_unique_id": "acc-a"},
            apply_conditions=True,
        )
        self.assertEqual(len(matched["messages"]), 1)
        self.assertIn("指定账号", matched["messages"][0]["condition_summary"])

    def test_preview_text_message_includes_function_parts(self):
        template = '今日{{ friend }} 日期{{ now("date") }} 一言{{ hitokoto() }}'
        result = preview_template(
            template=template,
            context={"friend": "小明"},
            now=datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc),
            hitokoto_text="测试一言",
        )
        message = result["messages"][0]
        self.assertEqual(message["text"], "今日小明 日期2026-12-15 一言测试一言")
        expr_parts = [part for part in message["parts"] if part["type"] == "expr"]
        self.assertEqual([part["expr"] for part in expr_parts], ["friend", 'now("date")', "hitokoto()"])
        self.assertEqual([part["text"] for part in expr_parts], ["小明", "2026-12-15", "测试一言"])
        self.assertEqual([bool(part.get("network")) for part in expr_parts], [False, False, True])
        self.assertEqual(
            "".join(part["text"] for part in message["parts"]),
            message["text"],
        )

    def test_expression_network_detection(self):
        from core.msg_builder import expression_requires_network

        self.assertTrue(expression_requires_network("hitokoto()"))
        self.assertTrue(expression_requires_network('hitokoto(types=["a"]) | upper'))
        self.assertTrue(expression_requires_network("news()"))
        self.assertTrue(expression_requires_network('weather("北京")'))
        self.assertFalse(expression_requires_network("friend"))
        self.assertFalse(expression_requires_network('"hitokoto()"'))

    def test_account_condition_round_trip(self):
        template = '{% if account_unique_id in ["acc-a"] %}{{ text("x") }}{% endif %}'
        parsed = parse_template(template)
        self.assertTrue(parsed["ok"], parsed.get("error"))
        self.assertEqual(parsed["blocks"][0]["conditions"][0]["field"], "account_unique_id")

    def test_condition_variants(self):
        cases = [
            ('{% if friend not in ["A"] %}{{ text("x") }}{% endif %}', "not_in"),
            ('{% if "同学" in friend %}{{ text("x") }}{% endif %}', "contains"),
            ('{% if friend | match("^A") %}{{ text("x") }}{% endif %}', "regex"),
            ('{% if now("weekday") in ["星期一"] %}{{ text("x") }}{% endif %}', "in"),
        ]
        for template, expected_op in cases:
            parsed = parse_template(template)
            self.assertTrue(parsed["ok"], template)
            self.assertEqual(parsed["blocks"][0]["conditions"][0]["op"], expected_op)

    def test_default_function_template_keeps_content(self):
        from app.config.models import DEFAULT_MESSAGE_TEMPLATE

        self.assertIn("{{ text(", DEFAULT_MESSAGE_TEMPLATE)
        self.assertIn("hitokoto()", DEFAULT_MESSAGE_TEMPLATE)
        self.assertNotIn("[API]", DEFAULT_MESSAGE_TEMPLATE)
        parsed = parse_template(DEFAULT_MESSAGE_TEMPLATE)
        self.assertTrue(parsed["ok"], parsed.get("error"))
        result = preview_template(template=DEFAULT_MESSAGE_TEMPLATE, hitokoto_text="一言")
        self.assertEqual(
            result["messages"][0]["text"],
            "[盖瑞]今日火花[加一]\n—— [右边] 每日一言 [左边] ——\n一言",
        )
        expr_values = [
            part.get("expr")
            for part in result["messages"][0].get("parts", [])
            if part.get("type") == "expr"
        ]
        self.assertIn("hitokoto()", expr_values)


if __name__ == "__main__":
    unittest.main()
