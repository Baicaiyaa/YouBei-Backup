# -*- coding: utf-8 -*-
"""v4.1 测试：错误代码体系、诊断报告导出、统一矢量图标、关于弹窗链接。"""
import json
import os
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def make_file(root, rel, content: bytes):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(content)
    return p


class ErrCodeTest(unittest.TestCase):
    def test_code_mapping(self):
        from anxin.core.errcodes import code_for_exception, tag, extract_codes
        self.assertEqual(code_for_exception(FileNotFoundError("x")), "AX-1001")
        self.assertEqual(code_for_exception(PermissionError("x")), "AX-1002")
        self.assertEqual(code_for_exception(OSError(28, "no space")), "AX-1003")
        self.assertEqual(code_for_exception(TimeoutError("timed out")), "AX-1009")
        self.assertEqual(code_for_exception(IOError("adb pull 失败: cable")), "AX-1005")
        self.assertEqual(code_for_exception(ValueError("x")), "AX-9999")
        msg = tag("AX-1002", "权限不足")
        self.assertIn("[错误代码 AX-1002]", msg)
        self.assertEqual(extract_codes([msg, "另一处 AX-1005 问题", msg]),
                         ["AX-1002", "AX-1005"])

    def test_classify_error_has_code(self):
        from anxin.core.engine import classify_error
        self.assertIn("源文件不存在", classify_error(FileNotFoundError("x")))
        self.assertIn("AX-1001", classify_error(FileNotFoundError("x")))
        self.assertIn("AX-1005", classify_error(IOError("adb pull 失败: xxx")))


class ReportTest(unittest.TestCase):
    def setUp(self):
        from anxin.logutil import init_logging
        init_logging(os.path.join(tempfile.gettempdir(), "anxin_test_logs"))
        self.tmp = tempfile.mkdtemp(prefix="anxin_rep_")
        self.src = os.path.join(self.tmp, "src")
        self.dst = os.path.join(self.tmp, "dst")
        os.makedirs(self.src)
        from anxin.config import ConfigManager
        self.cfg = ConfigManager(os.path.join(self.tmp, "config", "config.json"))
        self.cfg._cfg["webhook_url"] = "https://sctapi.ftqq.com/secret123.send?token=abc"
        self.cfg._cfg["tasks"] = [{
            "id": "rep1", "name": "报告测试任务", "type": "local",
            "source": self.src, "target": self.dst, "mode": "incremental",
            "enabled": True, "dry_run": False, "verify_level": "full",
            "filters": {}, "schedule": {"type": "manual"},
            "recycle_retention_days": 30}]
        self.cfg.save(backup=False)
        from anxin.core.manifest import Manifest
        self.manifest = Manifest(os.path.join(self.tmp, "m.db"))

    def tearDown(self):
        self.manifest.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_failing(self):
        """构造一次带错误代码的失败运行（adb pull 异常）。"""
        from anxin.core.engine import LocalProvider, SyncEngine, CancelToken
        make_file(self.src, "bad.bin", b"data")
        task = self.cfg.tasks[0]

        class Broken(LocalProvider):
            def fetch(self, rel, dest, token, progress_bytes=None):
                raise IOError("adb pull 失败: device offline")

        r = SyncEngine(task, Broken(self.src), self.manifest).run()
        self.assertEqual(r.status, "failed")
        return r

    def test_report_contains_analysis_and_export(self):
        from anxin.core.report import build_report, render_text, export_report
        r = self._run_failing()
        rep = build_report(self.cfg, self.manifest)
        codes = rep["codes"]
        self.assertIn("AX-1005", codes)
        issue = next(i for i in rep["issues"] if i["code"] == "AX-1005")
        self.assertIn("手机传输中断", issue["title"])
        self.assertTrue(issue["fix"])
        # webhook 脱敏
        self.assertNotIn("secret123", json.dumps(rep["config"], ensure_ascii=False))
        text = render_text(rep)
        for kw in ("问题诊断报告", "运行环境", "运行记录", "问题原因分析与处理建议",
                   "AX-1005", "处理建议", "如何反馈给作者"):
            self.assertIn(kw, text)
        self.assertIn("报告测试任务", text)
        base = os.path.join(self.tmp, "out", "diag")
        txt_p, json_p = export_report(self.cfg, self.manifest, base)
        self.assertTrue(os.path.exists(txt_p) and txt_p.endswith(".txt"))
        self.assertTrue(os.path.exists(json_p) and json_p.endswith(".json"))
        data = json.load(open(json_p, encoding="utf-8"))
        self.assertEqual(data["author"], "白菜呀")
        self.assertTrue(data["runs"])
        # 单次运行导出
        txt2, _ = export_report(self.cfg, self.manifest,
                                os.path.join(self.tmp, "one.txt"), run_id=r.run_id)
        self.assertIn("步骤时间线", open(txt2, encoding="utf-8").read())


class IconAndAboutTest(unittest.TestCase):
    def test_vector_icons_all_pages(self):
        from PySide6.QtWidgets import QApplication
        global _APP
        app = QApplication.instance() or QApplication([])
        _APP = app
        from PySide6.QtCore import QSize
        from anxin.ui.icons import nav_icon, brand_pixmap
        for name in ("dashboard", "tasks", "restore", "logs", "dedup",
                     "search", "repair", "settings"):
            ic = nav_icon(name, "#5d6b80", "#007aff", 20)
            self.assertFalse(ic.isNull(), name)
            self.assertFalse(ic.pixmap(QSize(20, 20)).isNull(), name)
        self.assertFalse(brand_pixmap(40).isNull())

    def test_about_dialog_links(self):
        from PySide6.QtWidgets import QApplication
        global _APP
        app = QApplication.instance() or QApplication([])
        _APP = app
        from anxin.ui.about import AboutDialog
        dlg = AboutDialog()
        # 三个链接均可打开（URL 有效性由常量测试保证）
        from anxin import AUTHOR_BILI_URL, AUTHOR_NETEASE_URL, AUTHOR_QQ_URL
        for url in (AUTHOR_BILI_URL, AUTHOR_NETEASE_URL, AUTHOR_QQ_URL):
            self.assertTrue(url.startswith("https://"))
        dlg.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
