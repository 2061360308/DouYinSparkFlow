import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from core.im_sender import send_image, webp_to_jpeg


class FakePage:
    def __init__(self, sends):
        self.sends = sends
        self.uploads = []

    def locator(self, _selector):
        page = self

        class FileInput:
            def __init__(self):
                self.first = self

            def count(self):
                return 1

            def set_input_files(self, path):
                page.uploads.append(Path(path))
                page.sends.append({"ok": True})

        return FileInput()

    def evaluate(self, _script):
        return {"count": 0, "lastFromMe": False, "pending": False, "failed": False, "imgSrcs": []}

    def wait_for_timeout(self, _ms):
        pass


class ImageConversionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        patcher = mock.patch("core.im_sender.paths.APP_DIR", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_webp(self, path, color=(255, 0, 0, 128), mode="RGBA"):
        Image.new(mode, (4, 4), color).save(path, "WEBP")
        return path

    def test_webp_converts_to_jpeg_and_reuses_cache(self):
        source = self.make_webp(self.root / "emoji.webp")
        converted = webp_to_jpeg(source)
        self.assertEqual(converted.parent, self.root / "media_cache" / "webp_jpeg")
        self.assertEqual(converted.suffix, ".jpg")
        with Image.open(converted) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.mode, "RGB")
            self.assertEqual(image.size, (4, 4))
        self.assertTrue(source.is_file())

        converted.write_bytes(b"cached-jpeg")
        self.assertEqual(webp_to_jpeg(source), converted)
        self.assertEqual(converted.read_bytes(), b"cached-jpeg")

    def test_transparent_webp_is_flattened_on_white(self):
        source = self.make_webp(self.root / "transparent.webp", color=(255, 0, 0, 0))
        converted = webp_to_jpeg(source)
        with Image.open(converted) as image:
            self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))

    def test_send_image_uploads_converted_jpeg_and_caches_it(self):
        source = self.make_webp(self.root / "photo.webp")
        sends = []
        page = FakePage(sends)
        im = SimpleNamespace(
            page=page,
            mon=SimpleNamespace(sends=sends),
            snapshot_send_state=lambda: (len(sends), {"count": 0}),
        )
        result = send_image(im, source, timeout=1)
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(page.uploads), 1)
        uploaded = page.uploads[0]
        self.assertEqual(uploaded.suffix, ".jpg")
        self.assertNotEqual(uploaded, source)
        self.assertEqual(uploaded.parent, self.root / "media_cache" / "webp_jpeg")
        self.assertTrue(uploaded.is_file())
        with Image.open(uploaded) as image:
            self.assertEqual(image.format, "JPEG")

    def test_non_webp_image_is_sent_in_place(self):
        source = self.root / "plain.png"
        Image.new("RGB", (2, 2), (0, 255, 0)).save(source, "PNG")
        sends = []
        page = FakePage(sends)
        im = SimpleNamespace(
            page=page,
            mon=SimpleNamespace(sends=sends),
            snapshot_send_state=lambda: (len(sends), {"count": 0}),
        )
        result = send_image(im, source, timeout=1)
        self.assertTrue(result["ok"], result)
        self.assertEqual(page.uploads, [source])

    def test_invalid_webp_returns_error_without_upload(self):
        source = self.root / "broken.webp"
        source.write_bytes(b"not-a-webp")
        sends = []
        page = FakePage(sends)
        im = SimpleNamespace(
            page=page,
            mon=SimpleNamespace(sends=sends),
            snapshot_send_state=lambda: (len(sends), {"count": 0}),
        )
        result = send_image(im, source, timeout=1)
        self.assertFalse(result["ok"])
        self.assertEqual(result["delivery_state"], "not_sent")
        self.assertIn("WebP 转 JPEG 失败", result["reason"])
        self.assertEqual(page.uploads, [])


if __name__ == "__main__":
    unittest.main()
