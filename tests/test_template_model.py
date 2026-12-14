import unittest
from datetime import datetime, timezone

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

    def test_preview_image_does_not_download_network_image(self):
        result = preview_template(template='{{ image(path="https://example.com/a.png") }}')
        self.assertEqual(result["messages"][0]["kind"], "image")
        self.assertEqual(result["messages"][0]["url"], "https://example.com/a.png")
        self.assertEqual(result["messages"][0]["path"], "")

    def test_preview_hitokoto_text_avoids_network(self):
        result = preview_template(template="[API]", hitokoto_text="缓存一言")
        self.assertEqual(result["messages"][0]["text"], "缓存一言")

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
        matched = preview_template(
            blocks=blocks,
            context={"account_unique_id": "acc-a"},
            apply_conditions=True,
        )
        self.assertEqual(len(matched["messages"]), 1)
        self.assertIn("指定账号", matched["messages"][0]["condition_summary"])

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


if __name__ == "__main__":
    unittest.main()
