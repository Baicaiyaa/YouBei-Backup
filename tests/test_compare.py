# -*- coding: utf-8 -*-
"""v4.3 测试：备份前对比（只读差异）、增量 vs 全量镜像语义、逐文件取消跳过。"""
import os
import shutil
import tempfile
import time
import unittest


def _write(path, data: bytes, mtime: float | None = None) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    if mtime is not None:
        os.utime(path, (mtime, mtime))


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="anxin_compare_")
        self.src = os.path.join(self.tmp, "src")
        self.dst = os.path.join(self.tmp, "dst")
        os.makedirs(self.src)
        self.db = os.path.join(self.tmp, "m.db")
        from anxin.core.manifest import Manifest
        self.manifest = Manifest(self.db)

    def tearDown(self):
        try:
            self.manifest.close()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _task(self, mode="incremental", tid="cmp1"):
        return {
            "id": tid, "name": "对比测试", "type": "local",
            "source": self.src, "target": self.dst, "mode": mode,
            "enabled": True, "dry_run": False, "verify_level": "basic",
            "recycle_retention_days": 30,
            "filters": {"exclude_patterns": [], "exclude_hidden": False},
            "schedule": {"type": "manual"},
        }

    def _run(self, task):
        from anxin.core.engine import SyncEngine, LocalProvider
        eng = SyncEngine(task, LocalProvider(self.src), self.manifest)
        return eng.run()

    def _baseline(self):
        _write(os.path.join(self.src, "a.txt"), b"AAA")
        _write(os.path.join(self.src, "b.txt"), b"BBB")
        _write(os.path.join(self.src, "c.txt"), b"CCC")
        r = self._run(self._task())
        self.assertEqual(r.status, "success")
        self.assertEqual(set(os.listdir(self.dst)) - {".staging", ".Recycle"},
                         {"a.txt", "b.txt", "c.txt"})
        # 源端变化：修改 a（大小变化）、删除 c、新增 new.txt
        _write(os.path.join(self.src, "a.txt"), b"AAAAAA")
        os.remove(os.path.join(self.src, "c.txt"))
        _write(os.path.join(self.src, "new.txt"), b"NEWFILE")

    def test_compare_counts_incremental_vs_engine(self):
        from anxin.core.compare import compare_task
        self._baseline()
        res = compare_task(self._task("incremental"), self.manifest)
        s = res["summary"]
        self.assertEqual(s["new"], 1)
        self.assertEqual(s["modified"], 1)
        self.assertEqual(s["same"], 1)          # b.txt
        self.assertEqual(s["kept"], 1)          # c.txt 源端删除 → 增量保留不删
        self.assertEqual(s["remove"], 0)
        self.assertTrue(s["has_changes"])
        actions = {e["rel"]: e["action"] for e in res["entries"]}
        self.assertEqual(actions.get("a.txt"), "modified")
        self.assertEqual(actions.get("new.txt"), "new")
        self.assertEqual(actions.get("c.txt"), "kept")
        self.assertNotIn("b.txt", actions)       # 未变化不进明细
        # 摘要文案
        from anxin.core.compare import summary_text
        txt = summary_text(s)
        self.assertIn("增量备份（只增不删）", txt)
        self.assertIn("新增 1", txt)
        self.assertIn("修改 1", txt)
        # 与引擎计划数量一致（不实际执行，仅核对 plan）
        r2 = self._run(self._task("incremental"))
        self.assertEqual(r2.status, "success")
        self.assertEqual(r2.plan["copy"], s["new"] + s["modified"])
        # 执行后再次对比：全部一致、无变化
        res2 = compare_task(self._task("incremental"), self.manifest)
        self.assertFalse(res2["summary"]["has_changes"])
        self.assertEqual(res2["summary"]["same"], 3)  # a,b,new（c 仍在目标，源无）
        self.assertEqual(res2["summary"]["kept"], 1)  # c 仍保留

    def test_mirror_marks_extra_as_remove(self):
        from anxin.core.compare import compare_task, summary_text
        self._baseline()
        res = compare_task(self._task("mirror"), self.manifest)
        s = res["summary"]
        self.assertEqual(s["remove"], 1)        # c.txt 源端已删除 → 全量镜像将回收
        self.assertEqual(s["kept"], 0)
        actions = {e["rel"]: e["action"] for e in res["entries"]}
        self.assertEqual(actions.get("c.txt"), "remove")
        self.assertIn("回收", actions and next(
            e["reason"] for e in res["entries"] if e["rel"] == "c.txt"))
        self.assertIn("全量镜像（完全一致）", summary_text(s))

    def test_engine_manual_skip_copy(self):
        _write(os.path.join(self.src, "a.txt"), b"AAA")
        _write(os.path.join(self.src, "b.txt"), b"BBB")
        _write(os.path.join(self.src, "c.txt"), b"CCC")
        from anxin.core.engine import SyncEngine, LocalProvider
        task = self._task("incremental", tid="skip1")
        eng = SyncEngine(task, LocalProvider(self.src), self.manifest,
                         skip_rels={"b.txt"})
        r = eng.run()
        self.assertEqual(r.status, "success")
        self.assertNotIn("b.txt", r.copied)
        self.assertEqual(r.plan["manual_skipped"], 1)
        self.assertTrue(os.path.isfile(os.path.join(self.dst, "a.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.dst, "b.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.dst, "c.txt")))

    def test_engine_manual_skip_keeps_mirror_file(self):
        _write(os.path.join(self.src, "a.txt"), b"AAA")
        _write(os.path.join(self.src, "c.txt"), b"CCC")
        self._run(self._task("mirror", tid="mskip"))
        os.remove(os.path.join(self.src, "c.txt"))
        from anxin.core.engine import SyncEngine, LocalProvider
        eng = SyncEngine(self._task("mirror", tid="mskip"),
                         LocalProvider(self.src), self.manifest,
                         skip_rels={"c.txt"})
        r = eng.run()
        self.assertEqual(r.status, "success")
        # 手动跳过的删除文件保留在目标，不进回收站
        self.assertTrue(os.path.isfile(os.path.join(self.dst, "c.txt")))
        self.assertEqual(r.recycled, [])

    def test_backup_worker_passes_skip_rels(self):
        _write(os.path.join(self.src, "a.txt"), b"AAA")
        _write(os.path.join(self.src, "b.txt"), b"BBB")
        from anxin.service import BackupWorker
        task = self._task("incremental", tid="wskip")
        got = []
        w = BackupWorker(task, self.manifest, None, skip_rels={"b.txt"})
        w.finished.connect(lambda r: got.append(r))
        w.run()   # 同步执行（不启线程）
        self.assertEqual(len(got), 1)
        self.assertNotIn("b.txt", got[0].copied)
        self.assertTrue(os.path.isfile(os.path.join(self.dst, "a.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.dst, "b.txt")))


class CompareDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="anxin_cmp_ui_")
        self.src = os.path.join(self.tmp, "src")
        self.dst = os.path.join(self.tmp, "dst")
        os.makedirs(self.src)
        os.makedirs(self.dst)
        self.cfg_path = os.path.join(self.tmp, "cfg", "config.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _spin(self, cond, timeout=8.0):
        t0 = time.time()
        while not cond() and time.time() - t0 < timeout:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertTrue(cond(), "等待对比线程超时")

    def test_dialog_scan_uncheck_and_accept(self):
        from anxin.config import ConfigManager
        from anxin.service import BackupService
        from anxin.ui.compare_dialog import CompareDialog, MAX_ROWS
        from PySide6.QtCore import Qt
        _write(os.path.join(self.src, "a.txt"), b"AAA")
        _write(os.path.join(self.src, "b.txt"), b"BBB")
        cfg = ConfigManager(self.cfg_path)
        cfg._cfg["realtime_blur"] = False
        cfg._cfg["tasks"] = [
            {"id": "cd1", "name": "有变化任务", "type": "local",
             "source": self.src, "target": self.dst, "mode": "incremental",
             "enabled": True, "dry_run": True, "verify_level": "basic",
             "recycle_retention_days": 30,
             "filters": {"exclude_patterns": [], "exclude_hidden": False},
             "schedule": {"type": "manual"}},
            {"id": "cd2", "name": "无变化任务", "type": "local",
             "source": self.src + "_empty", "target": self.dst + "_e",
             "mode": "incremental", "enabled": True, "dry_run": True,
             "verify_level": "basic", "recycle_retention_days": 30,
             "filters": {}, "schedule": {"type": "manual"}},
        ]
        os.makedirs(self.src + "_empty")
        os.makedirs(self.dst + "_e")
        cfg.save(backup=False)
        svc = BackupService(cfg)
        try:
            dlg = CompareDialog(svc, ["cd1", "cd2"])
            dlg.start_scan()
            self.assertEqual(dlg.task_combo.count(), 2)
            self._spin(lambda: bool(dlg._results))
            self.assertFalse(dlg.error_lbl.isVisibleTo(dlg))
            self.assertIn("增量备份（只增不删）", dlg.summary_lbl.text())
            # 明细两行（a、b 都是新增），可勾选列应可复选框
            self.assertEqual(dlg.table.rowCount(), 2)
            self.assertIn("已勾选 2/2", dlg.summary_lbl.text())
            self.assertTrue(dlg.start_btn.isEnabled())
            self.assertIn("开始备份", dlg.start_btn.text())
            # 取消勾选第一项（a.txt）→ 应进入跳过集合
            item = dlg.table.item(0, 0)
            item.setCheckState(Qt.Unchecked)
            self.assertIn("已勾选 1/2", dlg.summary_lbl.text())
            run_ids, skips = dlg._recompute()
            self.assertEqual(run_ids, ["cd1"])          # 无变化任务不执行
            self.assertEqual(skips, {"cd1": {"a.txt"}})
            # 全部取消 → 任务不执行，按钮禁用
            dlg.table.item(1, 0).setCheckState(Qt.Unchecked)
            dlg._refresh_buttons()
            self.assertFalse(dlg.start_btn.isEnabled())
            self.assertIn("无需备份", dlg.start_btn.text())
            # 重新勾回一项后确认
            dlg.table.item(0, 0).setCheckState(Qt.Checked)
            dlg._refresh_buttons()
            self.assertTrue(dlg.start_btn.isEnabled())
            dlg._accept_run()
            self.assertEqual(dlg.result(), dlg.DialogCode.Accepted)
            self.assertEqual(dlg.run_ids, ["cd1"])
            self.assertEqual(dlg.skip_by_task, {"cd1": {"b.txt"}})
            dlg.close()
        finally:
            svc.shutdown()

    def test_dialog_error_task_excluded(self):
        from anxin.config import ConfigManager
        from anxin.service import BackupService
        from anxin.ui.compare_dialog import CompareDialog
        cfg = ConfigManager(self.cfg_path)
        cfg._cfg["realtime_blur"] = False
        cfg._cfg["tasks"] = [
            {"id": "bad1", "name": "路径不存在任务", "type": "local",
             "source": os.path.join(self.tmp, "no_such_dir"),
             "target": self.dst, "mode": "incremental", "enabled": True,
             "dry_run": True, "verify_level": "basic",
             "recycle_retention_days": 30, "filters": {},
             "schedule": {"type": "manual"}},
        ]
        cfg.save(backup=False)
        svc = BackupService(cfg)
        try:
            dlg = CompareDialog(svc, ["bad1"])
            dlg.start_scan()
            self._spin(lambda: bool(dlg._results))
            self.assertTrue(dlg.error_lbl.isVisibleTo(dlg))
            self.assertIn("源目录不存在", dlg.error_lbl.text())
            self.assertFalse(dlg.start_btn.isEnabled())
            self.assertEqual(dlg._recompute()[0], [])
            dlg.close()
        finally:
            svc.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
