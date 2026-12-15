import base64
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.msg_builder import build_message, build_messages

NOW = datetime(2026, 12, 13, 10, 30, 0, tzinfo=timezone.utc)


class _FakeResponse:
    def __init__(self, content_type="image/png", data=b"\x89PNG-test"):
        self.headers = {
            "Content-Type": content_type,
            "Content-Length": str(len(data)),
        }
        self._data = data

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size=1):
        yield self._data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class PlainTextTests(unittest.TestCase):
    def test_plain_text_is_one_message_with_newlines(self):
        messages = build_messages("第一行\n第二行")
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].kind, "text")
        self.assertEqual(messages[0].content, "第一行\n第二行")

    def test_literal_newlines_leave_quoted_args_intact(self):
        messages = build_messages(r'{{ text("C:\\new\\report") }}\r\n{{ video(type="hot") }}\n{{ text("后续") }}')
        self.assertEqual([m.kind for m in messages], ["text", "video", "text"])
        self.assertEqual(messages[0].content, r"C:\new\report")
        self.assertEqual(build_messages(r"一\r\n二\n三\r四")[0].content, "一\n二\n三\n四")

    def test_inline_expression_does_not_split_text(self):
        messages = build_messages(
            "今天{{ now('weekday', tz='UTC') }}",
            now=NOW,
        )
        self.assertEqual(len(messages), 1)
        self.assertIn("今天星期", messages[0].content)


class MessageFunctionTests(unittest.TestCase):
    def test_text_function_and_video_function(self):
        messages = build_messages(
            '{{ text("单独文本") }}'
            '{{ video(type="hot", tags="美食,探店") }}',
            now=NOW,
        )
        self.assertEqual([m.kind for m in messages], ["text", "video"])
        self.assertEqual(messages[0].content, "单独文本")
        self.assertEqual(messages[1].video_type, "hot")
        self.assertEqual(messages[1].tags, ["美食", "探店"])

    def test_sticker_function(self):
        messages = build_messages('{{ sticker("续火花", category="常用") }}', now=NOW)
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].kind, "sticker")
        self.assertEqual(messages[0].content, "续火花")
        self.assertEqual(messages[0].meta["category"], "常用")

    def test_if_condition_controls_messages(self):
        template = '{% if friend == "张三" %}{{ text("专属") }}{% endif %}'
        self.assertEqual(build_messages(template, context={"friend": "张三"})[0].content, "专属")
        self.assertEqual(build_messages(template, context={"friend": "李四"}), [])

    def test_local_image_missing_is_skipped_and_text_merges(self):
        messages = build_messages('前{{ image(path="missing.png") }}后')
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].content, "前后")

    def test_local_image_existing_is_added(self):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(b"png")
            path = fh.name
        try:
            safe_path = path.replace("\\", "/")
            messages = build_messages(f'{{{{ image(path="{safe_path}") }}}}')
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0].kind, "image")
            self.assertTrue(messages[0].path.endswith(".png"))
        finally:
            Path(path).unlink(missing_ok=True)


class FilterAndDateTests(unittest.TestCase):
    def test_split_join_match_regex_replace(self):
        messages = build_messages(
            '{{ "A,B,C"|split(",")|join("-") }}'
            '|{{ "abc"|match("^a") }}'
            '|{{ "abc"|regex_replace("b", "X") }}'
        )
        self.assertEqual(messages[0].content, "A-B-C|True|aXc")

    def test_now_formats(self):
        messages = build_messages(
            "{{ now('date', tz='UTC') }}|{{ now('date', tz='UTC', offset_days=-1) }}|"
            "{{ now('lunar', tz='UTC', lunar_style='numeric') }}",
            now=NOW,
        )
        self.assertEqual(messages[0].content, "2026-12-13|2026-12-12|农历2026-11-05")


class LimitAndFallbackTests(unittest.TestCase):
    def test_message_count_limit(self):
        template = "{% for i in range(10) %}{{ text(i) }}{% endfor %}"
        messages = build_messages(template, max_messages=5)
        self.assertEqual(len(messages), 5)
        self.assertEqual([m.content for m in messages], ["0", "1", "2", "3", "4"])

    def test_syntax_error_falls_back_to_text(self):
        messages = build_messages("{% if broken %}")
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].kind, "text")
        self.assertTrue(messages[0].content)

    @patch("core.msg_builder.request_hitokoto", return_value="一言")
    def test_legacy_api_placeholder(self, _mock):
        messages = build_messages("[API]")
        self.assertEqual(messages[0].content, "一言")

    @patch("core.msg_builder.request_hitokoto", side_effect=AssertionError("不应请求网络"))
    def test_preview_hitokoto_is_injected_without_network(self, _mock):
        messages = build_messages("[API]", hitokoto_value="缓存一言")
        self.assertEqual(messages[0].content, "缓存一言")

    @patch("core.msg_builder.get_config", return_value={"messageTemplate": "你好"})
    def test_build_message_returns_text_only(self, _mock):
        text = build_message()
        self.assertEqual(text, "你好")
        self.assertNotIn("<img", text)


class ImageDownloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_network_image_download_and_cache(self):
        with patch("core.msg_builder._cache_dir", return_value=self.cache), patch(
            "core.msg_builder.requests.get", return_value=_FakeResponse()
        ) as getter:
            messages = build_messages('{{ image(path="https://example.com/a.png") }}')
            self.assertEqual(messages[0].kind, "image")
            self.assertTrue(messages[0].path.startswith(str(self.cache)))
            self.assertEqual(getter.call_count, 1)

            again = build_messages('{{ image(path="https://example.com/a.png") }}')
            self.assertEqual(again[0].kind, "image")
            self.assertEqual(getter.call_count, 1)

    def test_network_image_failure_skips(self):
        with patch("core.msg_builder._cache_dir", return_value=self.cache), patch(
            "core.msg_builder.requests.get",
            return_value=_FakeResponse(content_type="text/plain"),
        ):
            messages = build_messages('前{{ image(path="https://example.com/a.bin") }}后')
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0].content, "前后")

    def _data_url(self, data=b"\x89PNG-test", mime="image/png"):
        return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")

    def test_data_url_image_preview_keeps_url_without_file(self):
        data_url = self._data_url()
        messages = build_messages(
            f'{{{{ image(path="{data_url}") }}}}',
            download_images=False,
        )
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].kind, "image")
        self.assertEqual(messages[0].url, data_url)
        self.assertEqual(messages[0].path, "")

    def test_data_url_image_download_writes_cache(self):
        data = b"\x89PNG-data-url-test"
        data_url = self._data_url(data)
        with patch("core.msg_builder._cache_dir", return_value=self.cache):
            messages = build_messages(f'{{{{ image(path="{data_url}") }}}}')
            self.assertEqual(len(messages), 1)
            path = Path(messages[0].path)
            self.assertEqual(path.parent, self.cache)
            self.assertEqual(path.suffix, ".png")
            self.assertEqual(path.read_bytes(), data)

            again = build_messages(f'{{{{ image(path="{data_url}") }}}}')
            self.assertEqual(again[0].path, str(path))

    def test_data_url_image_invalid_base64_is_skipped_with_diagnostic(self):
        diagnostics = []
        messages = build_messages(
            '{{ image(path="data:image/png;base64,not-valid***") }}',
            download_images=False,
            diagnostics=diagnostics,
        )
        self.assertEqual(messages, [])
        self.assertIn("图片 data URL 的 base64 内容无效", diagnostics)

    def test_data_url_image_unsupported_type_is_skipped(self):
        diagnostics = []
        messages = build_messages(
            '{{ image(path="data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=") }}',
            download_images=False,
            diagnostics=diagnostics,
        )
        self.assertEqual(messages, [])
        self.assertIn("图片类型不支持：image/svg+xml", diagnostics)

    def test_data_url_image_over_limit_is_skipped(self):
        diagnostics = []
        data_url = self._data_url(b"12345")
        messages = build_messages(
            f'{{{{ image(path="{data_url}", max_bytes=4) }}}}',
            download_images=False,
            diagnostics=diagnostics,
        )
        self.assertEqual(messages, [])
        self.assertIn("图片超过大小上限（4 字节）", diagnostics)


class HitokotoRequestTests(unittest.TestCase):
    def _request(self, types=None):
        from utils.hitokoto import request_hitokoto

        response = MagicMock()
        response.json.return_value = {
            "hitokoto": "测试一言",
            "from": "来源",
            "from_who": "作者",
        }
        with patch("utils.hitokoto.requests.get", return_value=response) as getter:
            text = request_hitokoto(types=types)
        return text, getter.call_args

    def test_default_types_do_not_filter(self):
        text, call = self._request()
        self.assertEqual(text, "测试一言 —— 来源 (作者)")
        self.assertIsNone(call.kwargs["params"])

    def test_types_list_maps_to_codes(self):
        _text, call = self._request(["文学", "诗词"])
        self.assertEqual(call.kwargs["params"], [("c", "d"), ("c", "i")])

    def test_types_string_is_split(self):
        _text, call = self._request("动画,文学")
        self.assertEqual(call.kwargs["params"], [("c", "a"), ("c", "d")])


if __name__ == "__main__":
    unittest.main()
