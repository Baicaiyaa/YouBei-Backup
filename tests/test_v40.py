# -*- coding: utf-8 -*-
"""v4.1 测试：皮肤/自定义主题色派生、作者信息固化、预览缩略图。"""
import os
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


_APP = None


class SkinTest(unittest.TestCase):
    def tearDown(self):
        from anxin.ui.theme import set_custom_accent
        set_custom_accent(None)

    def test_five_skins(self):
        from anxin.ui.theme import SKINS, palette, qss
        self.assertEqual(len(SKINS), 5)
        for key, *_ in SKINS:
            pal = palette(key)
            for k in ("bg", "bg2", "bg3", "accent", "card", "tint",
                      "blob1", "blob2", "blob3", "blob4", "text"):
                self.assertIn(k, pal, f"{key} 缺少 {k}")
            self.assertIn("#", qss(key) or "#")

    def test_custom_accent_derives(self):
        from anxin.ui.theme import palette, set_custom_accent
        base = palette("mist")["accent"]
        set_custom_accent("#8b5cf6")
        pal = palette("mist")
        self.assertEqual(pal["accent"], "#8b5cf6")
        self.assertNotEqual(pal["accent_hover"], "#8b5cf6")
        self.assertIn("139,92,246", pal["accent_soft"])
        self.assertIn("139,92,246", pal["blob1"])
        set_custom_accent(None)
        self.assertEqual(palette("mist")["accent"], base)

    def test_author_constants(self):
        from anxin import (AUTHOR, AUTHOR_BILI_URL, AUTHOR_BILI_UID,
                           AUTHOR_NETEASE_URL, AUTHOR_NETEASE_ID,
                           AUTHOR_QQ, AUTHOR_QQ_URL)
        self.assertEqual(AUTHOR, "白菜呀")
        self.assertEqual(AUTHOR_BILI_UID, "93394105")
        self.assertEqual(AUTHOR_BILI_URL, "https://space.bilibili.com/93394105")
        self.assertEqual(AUTHOR_NETEASE_ID, "571732039")
        self.assertIn("571732039", AUTHOR_NETEASE_URL)
        self.assertEqual(AUTHOR_QQ, "978572374")
        self.assertIn("978572374", AUTHOR_QQ_URL)


class PreviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="anxin_prev_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_badge_and_thumbnail(self):
        from PySide6.QtWidgets import QApplication
        global _APP
        app = QApplication.instance() or QApplication([])
        _APP = app
        from PySide6.QtGui import QImage, QColor
        from anxin.ui.preview import badge_icon, file_icon, thumbnail_pixmap, is_image
        # 生成一张真实 PNG 并可缩略
        img_path = os.path.join(self.tmp, "photo.png")
        img = QImage(200, 120, QImage.Format_RGB32)
        img.fill(QColor("#ff8800"))
        self.assertTrue(img.save(img_path))
        self.assertTrue(is_image(img_path))
        pm = thumbnail_pixmap(img_path, 42)
        self.assertIsNotNone(pm)
        self.assertLessEqual(pm.width(), 42)
        self.assertFalse(badge_icon("x.mp4", 40).isNull())
        self.assertFalse(file_icon("x.txt", 32).isNull())
        self.assertFalse(file_icon(self.tmp, 32, is_dir=True).isNull())
        app.processEvents()


class ConfigV41Test(unittest.TestCase):
    def test_defaults_have_blur_and_custom_fields(self):
        from anxin.config import DEFAULT_CONFIG
        for k in ("realtime_blur", "blur_strength", "dialog_blur",
                  "dialog_blur_strength", "custom_accent", "author"):
            self.assertIn(k, DEFAULT_CONFIG)


if __name__ == "__main__":
    unittest.main(verbosity=2)
