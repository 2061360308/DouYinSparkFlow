import json
import unittest
from unittest.mock import patch

from core import video_pool


class KeywordTests(unittest.TestCase):
    def test_parse_keywords_trims_and_deduplicates(self):
        self.assertEqual(video_pool.parse_keywords(" 猫, 猫，狗\n宠物 "), ["猫", "狗", "宠物"])
        self.assertEqual(video_pool.parse_keywords(None), [])

    def test_filter_items_matches_any_keyword_case_insensitively(self):
        items = [
            {"url": "https://www.douyin.com/video/1", "title": "成都美食探店"},
            {"url": "https://www.douyin.com/video/2", "title": "CityWalk 路线"},
            {"url": "https://www.douyin.com/video/3", "title": "猫咪日常"},
        ]
        self.assertEqual(
            [item["url"] for item in video_pool.filter_items(items, "美食, citywalk")],
            [items[0]["url"], items[1]["url"]],
        )
        self.assertEqual(video_pool.filter_items(items, []), items)

    def test_defaults_cover_five_categories(self):
        categories = video_pool.default_categories()
        self.assertEqual(list(categories), video_pool.CATEGORY_ORDER)
        self.assertEqual(list(categories), ["美食介绍", "旅游攻略", "宠物猫狗", "拍照相关", "我的喜欢"])
        self.assertIn("美食", categories["美食介绍"])
        self.assertIn("citywalk", categories["旅游攻略"])
        self.assertEqual(categories["我的喜欢"], [])

    def test_normalize_keeps_cleared_category_and_deduplicates(self):
        raw = {
            "美食介绍": [" 探店 ", "探店", "", "火锅"],
            "旅游攻略": [],
        }
        result = video_pool.normalize_categories(raw)
        self.assertEqual(list(result), video_pool.CATEGORY_ORDER)
        self.assertEqual(result["美食介绍"], ["探店", "火锅"])
        self.assertEqual(result["旅游攻略"], [])
        self.assertEqual(result["拍照相关"], video_pool.DEFAULT_KEYWORDS["拍照相关"])

    def test_normalize_accepts_json_and_falls_back_on_invalid(self):
        result = video_pool.normalize_categories(json.dumps({"宠物猫狗": ["猫"]}))
        self.assertEqual(result["宠物猫狗"], ["猫"])
        self.assertEqual(video_pool.normalize_categories("{bad"), video_pool.default_categories())


class PoolTests(unittest.TestCase):
    def test_classify_uses_likes_for_liked_category(self):
        items = [
            {"url": "https://www.douyin.com/video/1", "title": "成都美食探店"},
            {"url": "https://www.douyin.com/video/2", "title": "猫咪日常"},
        ]
        likes = [items[1]]
        categories = video_pool.default_categories()
        categories["美食介绍"] = ["美食"]
        categories["宠物猫狗"] = ["猫"]
        categories["旅游攻略"] = []
        pools = video_pool.classify(items, categories, likes=likes)
        self.assertEqual([item["url"] for item in pools["美食介绍"]], [items[0]["url"]])
        self.assertEqual([item["url"] for item in pools["宠物猫狗"]], [items[1]["url"]])
        self.assertEqual(pools["我的喜欢"], likes)
        # 关键词留空表示不过滤
        self.assertEqual(pools["旅游攻略"], items)

    def test_build_pool_merges_dedups_and_excludes(self):
        likes = [
            {"url": "https://www.douyin.com/video/1", "title": "成都美食探店"},
            {"url": "https://www.douyin.com/video/2", "title": "猫咪日常"},
        ]
        hot = [
            {"url": "https://www.douyin.com/video/1", "title": "重复"},
            {"url": "https://www.douyin.com/video/3", "title": "旅行攻略"},
        ]
        categories = video_pool.default_categories()
        with patch("core.video_pool.collect_likes", return_value=likes), patch(
            "core.video_pool.collect_hot", return_value=hot
        ):
            pools = video_pool.build_pool(
                object(),
                categories,
                exclude=["https://www.douyin.com/video/2"],
                shuffle=False,
            )
        self.assertEqual([item["url"] for item in pools["美食介绍"]], ["https://www.douyin.com/video/1"])
        self.assertEqual([item["url"] for item in pools["旅游攻略"]], ["https://www.douyin.com/video/3"])
        self.assertEqual(pools["我的喜欢"], [likes[0]])
        self.assertNotIn("https://www.douyin.com/video/2", [item["url"] for item in pools["宠物猫狗"]])

    def test_pick_video_for_my_likes_does_not_fetch_hot(self):
        category = video_pool.default_categories()
        category["我的喜欢"] = ["猫"]
        pools = {
            "美食介绍": [],
            "旅游攻略": [],
            "宠物猫狗": [],
            "拍照相关": [],
            "我的喜欢": [{"url": "https://www.douyin.com/video/9", "title": "猫"}],
        }
        with patch("core.video_pool.build_pool", return_value=pools) as build, patch(
            "core.video_pool.random.choice", side_effect=lambda rows: rows[0]
        ):
            url = video_pool.pick_video(object(), "我的喜欢", categories=category)
        self.assertEqual(url, "https://www.douyin.com/video/9")
        self.assertFalse(build.call_args.kwargs["include_hot"])

    def test_pick_video_tags_override_category_keywords(self):
        seen = {}

        def fake_build(page, categories, **kwargs):
            seen.update(categories)
            return {"美食介绍": [{"url": "https://www.douyin.com/video/8", "title": "火锅"}]}

        with patch("core.video_pool.build_pool", side_effect=fake_build), patch(
            "core.video_pool.random.choice", side_effect=lambda rows: rows[0]
        ):
            url = video_pool.pick_video(object(), "美食介绍", tags="火锅,探店")
        self.assertEqual(url, "https://www.douyin.com/video/8")
        self.assertEqual(seen["美食介绍"], ["火锅", "探店"])

    def test_unknown_source_raises(self):
        with self.assertRaises(RuntimeError):
            video_pool.pick_video(object(), "不存在", categories=video_pool.default_categories())
        self.assertFalse(video_pool.is_video_source("不存在"))
        self.assertTrue(video_pool.is_video_source("hot"))
        self.assertTrue(video_pool.is_video_source("拍照相关"))


if __name__ == "__main__":
    unittest.main()
