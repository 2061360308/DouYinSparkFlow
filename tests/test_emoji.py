import unittest

from core.emoji import (
    DEFAULT_DIR,
    DYNAMIC_DIR,
    IMAGE_SUFFIXES,
    default_names,
    dynamic_names,
    find_default,
    find_dynamic,
    list_default,
    list_dynamic,
)


class EmojiCatalogTests(unittest.TestCase):
    def test_default_catalog(self):
        items = list_default()
        self.assertEqual(len(items), 464)
        self.assertEqual(len({item.name.casefold() for item in items}), len(items))
        self.assertEqual(default_names(), [item.name for item in items])

    def test_dynamic_catalog(self):
        items = list_dynamic()
        self.assertEqual(len(items), 24)
        self.assertEqual(dynamic_names(), [item.name for item in items])
        self.assertTrue(any(item.suffix == ".webp" for item in items))

    def test_file_names_and_paths(self):
        for item in [*list_default(), *list_dynamic()]:
            self.assertEqual(item.path.name, f"{item.name}{item.path.suffix}")
            self.assertTrue(item.path.is_file())
            self.assertIn(item.suffix, IMAGE_SUFFIXES)
            self.assertIn(item.kind, {"default", "dynamic"})
        self.assertTrue(DEFAULT_DIR.is_dir())
        self.assertTrue(DYNAMIC_DIR.is_dir())

    def test_default_lookup(self):
        for name in ("盖瑞", "[盖瑞]", "加一", "右边", "左边"):
            path = find_default(name)
            self.assertIsNotNone(path, name)
            self.assertTrue(path.is_file())

        self.assertIsNone(find_default("不存在的表情"))
        self.assertIsNone(find_default(""))

    def test_default_lookup_is_case_insensitive(self):
        self.assertEqual(find_default("ok"), find_default("OK"))

    def test_dynamic_lookup(self):
        for name in ("续火花", "比心", "雷神"):
            path = find_dynamic(name)
            self.assertIsNotNone(path, name)
            self.assertTrue(path.is_file())

        self.assertIsNone(find_dynamic("不存在的动态表情"))


if __name__ == "__main__":
    unittest.main()
