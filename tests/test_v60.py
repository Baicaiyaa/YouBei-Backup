# -*- coding: utf-8 -*-
"""v4.2 测试：首次使用门禁（网易云关注 + QQ 好友确认 / 兑换码 / 作者免检 / 只检一次）与无图标侧栏。"""
import json
import os
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class LicenseCodeTest(unittest.TestCase):
    def test_generate_and_verify(self):
        from anxin.core.license import generate_code, verify_code, normalize_code
        codes = [generate_code() for _ in range(30)]
        for c in codes:
            self.assertRegex(c, r"^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")
            self.assertTrue(verify_code(c), c)
            # 小写 + 无横杠 + 多余空格 都应通过
            self.assertTrue(verify_code(c.replace("-", " ").lower()))
            self.assertTrue(verify_code("  " + normalize_code(c) + "  "))
        # 篡改任一字符应失败
        bad = codes[0][:-1] + ("A" if codes[0][-1] != "A" else "B")
        self.assertFalse(verify_code(bad))
        for junk in ("", "abc", "ABCD-EFGH-JKLM", "AAAA-AAAA-AAAA", None):
            self.assertFalse(verify_code(junk))
        # 格式不合法（含 I/O/0/1 等易混字符）应失败
        self.assertFalse(verify_code("AAAA-AAAA-AAAO"))


class FirstRunGateLogicTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="anxin_gate_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _cfg_path(self):
        return os.path.join(self.tmp, "cfg", "config.json")

    def test_fresh_install_locked_and_once_only(self):
        from anxin.config import ConfigManager, _migrate
        cfg = ConfigManager(self._cfg_path())
        self.assertFalse(cfg.get("license", {}).get("unlocked"))
        # 解锁一次后持久化，重新加载仍解锁（只检一次）
        cfg.set("license", {"unlocked": True, "method": "follow",
                            "detail": "", "at": ""})
        cfg2 = ConfigManager(self._cfg_path())
        self.assertTrue(cfg2.get("license", {}).get("unlocked"))
        self.assertFalse(_migrate(dict(cfg2._cfg)))

    def test_existing_user_auto_unlocked(self):
        from anxin.config import ConfigManager
        p = self._cfg_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"version": 4, "tasks": []}, f)  # 旧版配置：没有 license 字段
        cfg = ConfigManager(p)
        lic = cfg.get("license", {})
        self.assertTrue(lic.get("unlocked"))
        self.assertEqual(lic.get("method"), "existing")

    def test_author_env_bypass(self):
        from anxin.config import ConfigManager
        import main as app_main

        class _L:
            def info(self, *a, **k):
                pass

        cfg = ConfigManager(self._cfg_path())
        self.assertFalse(cfg.get("license", {}).get("unlocked"))
        os.environ["ANXIN_AUTHOR"] = "1"
        try:
            ok = app_main.ensure_first_run_license(cfg, _L())
        finally:
            os.environ.pop("ANXIN_AUTHOR", None)
        self.assertTrue(ok)
        self.assertEqual(cfg.get("license", {}).get("method"), "author")


class GateDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="anxin_gate_ui_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _cfg(self):
        from anxin.config import ConfigManager
        return ConfigManager(os.path.join(self.tmp, "cfg", "config.json"))

    def test_follow_requires_both_checks(self):
        from anxin.ui.gate import FirstRunGateDialog
        cfg = self._cfg()
        dlg = FirstRunGateDialog(cfg)
        self.assertFalse(dlg.ok_btn.isEnabled())
        # QQ 仅展示反馈入口，不参与解锁（没有勾选框）
        self.assertFalse(hasattr(dlg, "chk_qq"))
        dlg.chk_netease.setChecked(True)
        self.assertTrue(dlg.ok_btn.isEnabled())
        # 逗趣确认框：先演“其实还没关注”→ 不解锁
        dlg.confirm_hook = lambda: False
        dlg._confirm_follow()
        self.assertFalse(cfg.get("license", {}).get("unlocked"))
        self.assertNotEqual(dlg.result(), 1)
        # 再演“真的关注啦”→ 解锁成功
        dlg.confirm_hook = lambda: True
        dlg._confirm_follow()
        self.assertEqual(cfg.get("license", {}).get("method"), "follow")
        self.assertTrue(cfg.get("license", {}).get("unlocked"))
        self.assertEqual(dlg.result(), 1)  # accepted
        dlg.close()

    def test_code_unlock(self):
        from anxin.core.license import generate_code
        from anxin.ui.gate import FirstRunGateDialog
        cfg = self._cfg()
        dlg = FirstRunGateDialog(cfg)
        dlg.code_edit.setText("ZZZZ-ZZZZ-ZZZZ")
        dlg._verify_code()
        self.assertFalse(cfg.get("license", {}).get("unlocked"))
        self.assertIn("无效", dlg.msg_lbl.text())
        good = generate_code()
        dlg.code_edit.setText(good.lower())
        dlg._verify_code()
        self.assertTrue(cfg.get("license", {}).get("unlocked"))
        self.assertEqual(cfg.get("license", {}).get("method"), "code")
        dlg.close()


class PinkyAndShareTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_pinky_dialog_exists_and_rejects_on_go_follow(self):
        from anxin.ui.gate import PinkyPromiseDialog
        d = PinkyPromiseDialog()
        # 点“还没呢，这就去” → 打开网易云主页并关闭，返回 Rejected（不直接解锁）
        d._go_follow()
        self.assertNotEqual(d.result(), 1)
        d.close()

    def test_share_mode_only_two_examples(self):
        from anxin import share_mode
        from anxin.config import default_tasks, example_tasks
        old = share_mode.SHARE
        try:
            share_mode.SHARE = True
            ex = default_tasks()
            self.assertEqual(len(ex), 2)
            for t in ex:
                self.assertIn("示例", t["name"])
                self.assertFalse(t["enabled"])
                self.assertTrue(t["dry_run"])
            # 不能泄露任何个人真实路径
            blob = json.dumps(ex, ensure_ascii=False)
            for forbidden in ("04_Beifen", "01_Music", "Beifen_phone", "633941", "93394"):
                self.assertNotIn(forbidden, blob)
            self.assertEqual(len(example_tasks()), 2)
            share_mode.SHARE = False
            real = default_tasks()
            self.assertEqual(len(real), 12)
        finally:
            share_mode.SHARE = old

    def test_report_uses_new_brand(self):
        from anxin.core.report import render_text, build_report
        import tempfile, shutil
        from anxin.config import ConfigManager
        from anxin.core.manifest import Manifest
        tmp = tempfile.mkdtemp(prefix="anxin_brand_")
        try:
            cfg = ConfigManager(os.path.join(tmp, "config", "config.json"))
            mf = Manifest(os.path.join(tmp, "m.db"))
            txt = render_text(build_report(cfg, mf))
            self.assertIn("有备", txt)
            mf.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class DynamicDrivesTest(unittest.TestCase):
    """换电脑 / 换盘符 / 不同备份目录：仪表盘与修复向导按当前任务动态显示。"""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        global _APP
        cls.app = QApplication.instance() or QApplication([])
        _APP = cls.app

    def test_dashboard_drives_follow_tasks(self):
        from anxin.ui.pages import DashboardPage
        tasks = [{"type": "local", "source": "D:////a", "target": "G:////aa", "enabled": True},
                 {"type": "local", "source": "C:////b", "target": "G:////bb", "enabled": True},
                 {"type": "adb", "source": "/sdcard/DCIM/", "target": "H:////phone", "enabled": True}]
        self.assertEqual(DashboardPage._target_drives(tasks), ["G:", "H:"])
        self.assertEqual(DashboardPage._drive_label("D:////a"), "D:")
        # 无任务时不报错、不出现固定 E/F
        self.assertEqual(DashboardPage._target_drives([]), [])

    def test_dashboard_widget_no_hardcoded_ef(self):
        import tempfile, shutil
        from anxin.logutil import init_logging
        from anxin.config import ConfigManager
        from anxin.service import BackupService
        from anxin.ui.main_window import MainWindow
        init_logging(os.path.join(tempfile.gettempdir(), "anxin_test_logs"))
        tmp = tempfile.mkdtemp(prefix="anxin_dyn_")
        try:
            cfg = ConfigManager(os.path.join(tmp, "cfg", "config.json"))
            cfg.set("realtime_blur", False)
            # 换成“别的电脑”的任务：C/D 盘
            tmp_src = os.path.join(tmp, "src_out")
            tmp_dst = os.path.join(tmp, "dst_out")
            os.makedirs(tmp_src)
            cfg._cfg["tasks"] = [
                {"id": "dyn1", "name": "自定义任务", "type": "local",
                 "source": tmp_src, "target": tmp_dst, "mode": "incremental",
                 "enabled": True, "dry_run": True, "verify_level": "basic",
                 "filters": {}, "schedule": {"type": "manual"},
                 "recycle_retention_days": 30},
                {"id": "dyn2", "name": "手机任务", "type": "adb",
                 "source": "/sdcard/DCIM/", "target": tmp_dst, "mode": "incremental",
                 "enabled": True, "dry_run": True, "verify_level": "basic",
                 "filters": {}, "schedule": {"type": "manual"},
                 "recycle_retention_days": 30},
            ]
            cfg.save(backup=False)
            svc = BackupService(cfg)
            win = MainWindow(svc)
            dash = win.dashboard()
            drv = os.path.splitdrive(tmp_dst)[0].upper()
            self.assertEqual(list(dash.gauges.keys()), [drv])
            self.assertNotIn("E 盘", dash.pc_btn.text())
            self.assertNotIn("F 盘", dash.pc_btn.text())
            self.assertIn(drv, dash.pc_btn.text())
            self.assertIn("手机备份", dash.phone_btn.text())
            svc.shutdown()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_repair_diagnose_follows_target_drive(self):
        import tempfile, shutil
        from anxin.core import repair
        tmp = tempfile.mkdtemp(prefix="anxin_rep_")
        try:
            drv = os.path.splitdrive(tmp)[0].upper()
            res = repair.diagnose([{"id": "r1", "name": "自定义", "type": "local",
                                    "source": tmp, "target": tmp}])
            space = [r for r in res if r["id"].startswith("space_") and r["id"] != "space_none"]
            self.assertEqual([r["id"] for r in space], [f"space_{drv}"])
            self.assertIn(drv, space[0]["name"])
            self.assertIn("预警阈值", space[0]["detail"])
            # 无任务时会给出说明而非固定 E/F
            res2 = repair.diagnose([])
            self.assertTrue(any(r["id"] == "space_none" for r in res2))
            self.assertFalse(any(r["id"] in ("space_E:", "space_F:") for r in res2))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_adaptive_threshold_other_drives(self):
        from anxin.config import drive_alert_threshold, SPACE_ALERT_THRESHOLDS
        # 已配置盘沿用配置
        self.assertEqual(drive_alert_threshold("e:", 1 << 50), SPACE_ALERT_THRESHOLDS["E:"])
        # 其他盘按容量自适应，不再套用 E/F 的值
        small = drive_alert_threshold("C:", 100 * 1024**3)
        large = drive_alert_threshold("Z:", 2000 * 1024**3)
        self.assertGreaterEqual(small, 2 * 1024**3)
        self.assertLessEqual(large, 20 * 1024**3)
        self.assertNotIn(small, (SPACE_ALERT_THRESHOLDS["E:"], SPACE_ALERT_THRESHOLDS["F:"]))


class SidebarNoIconTest(unittest.TestCase):
    def test_nav_text_only(self):
        from PySide6.QtWidgets import QApplication
        global _APP
        app = QApplication.instance() or QApplication([])
        _APP = app
        from anxin.logutil import init_logging
        init_logging(os.path.join(tempfile.gettempdir(), "anxin_test_logs"))
        from anxin.config import ConfigManager
        from anxin.service import BackupService
        from anxin.ui.main_window import MainWindow
        tmp = tempfile.mkdtemp(prefix="anxin_nav_")
        cfg = ConfigManager(os.path.join(tmp, "cfg", "config.json"))
        cfg._cfg["realtime_blur"] = False
        cfg.save(backup=False)
        svc = BackupService(cfg)
        win = MainWindow(svc)
        for btn in win.nav_btns:
            self.assertTrue(btn.icon().isNull(), "侧栏导航不应再有图标")
            self.assertNotIn("<", btn.text())
        svc.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
