# -*- coding: utf-8 -*-
"""v1.1 测试：撤回、步骤级日志、失败归因、配置迁移、任务队列。"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from anxin.config import ConfigManager, _migrate  # noqa: E402
from anxin.logutil import init_logging  # noqa: E402
from anxin.core.manifest import Manifest  # noqa: E402
from anxin.core.engine import (LocalProvider, SyncEngine, undo_run,
                               classify_error)  # noqa: E402


def make_file(root, rel, content: bytes):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(content)


class EngineV11Test(unittest.TestCase):
    def setUp(self):
        init_logging(os.path.join(tempfile.gettempdir(), "anxin_test_logs"))
        self.tmp = tempfile.mkdtemp(prefix="anxin_v11_")
        self.src = os.path.join(self.tmp, "src")
        self.dst = os.path.join(self.tmp, "dst")
        os.makedirs(self.src)
        self.manifest = Manifest(os.path.join(self.tmp, "m.db"))

    def tearDown(self):
        self.manifest.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def task(self, **kw):
        t = {"id": "v11", "name": "v11测试", "type": "local",
             "source": self.src, "target": self.dst,
             "mode": "mirror", "verify_level": "full",
             "filters": {}, "dry_run": False,
             "recycle_retention_days": 30}
        t.update(kw)
        return t

    def backup(self, **kw):
        return SyncEngine(self.task(**kw), LocalProvider(self.src),
                          self.manifest).run()

    def test_step_timeline(self):
        make_file(self.src, "a.txt", b"hello")
        r = self.backup()
        steps = self.manifest.run_steps(r.run_id)
        names = [s[1] for s in steps]
        for expected in ("precheck", "scan", "plan", "transfer", "verify",
                         "commit", "finish"):
            self.assertIn(expected, names)
        # 传输步骤记录了具体文件
        self.assertTrue(any(s[2] == "a.txt" for s in steps))
        # 计划步骤含执行逻辑说明
        plan_detail = next(s[4] for s in steps if s[1] == "plan")
        self.assertIn("新增/变更", plan_detail)

    def test_failure_reason_in_log(self):
        """传输失败时，日志记录具体文件与可理解的失败原因。"""
        make_file(self.src, "missing.txt", b"x")
        task = self.task()
        engine = SyncEngine(task, LocalProvider(self.src), self.manifest)
        orig = LocalProvider.fetch

        def broken(self_p, rel, dest, tk, pb=None):
            raise FileNotFoundError(f"找不到文件: {rel}")

        LocalProvider.fetch = broken
        try:
            r = engine.run()
        finally:
            LocalProvider.fetch = orig
        self.assertEqual(r.status, "failed")
        errors = [s for s in self.manifest.run_steps(r.run_id)
                  if s[3] == "error"]
        self.assertTrue(errors)
        self.assertIn("missing.txt", errors[0][2])
        self.assertIn("源文件不存在", errors[0][4])

    def test_classify_errors(self):
        self.assertIn("权限不足", classify_error(PermissionError("denied")))
        self.assertIn("磁盘空间不足", classify_error(
            OSError(28, "No space left on device")))
        self.assertIn("连接超时", classify_error(TimeoutError("adb timed out")))

    def test_undo_recalls_new_and_recycled(self):
        make_file(self.src, "a.txt", b"a")
        make_file(self.src, "b.txt", b"b")
        r1 = self.backup()
        self.assertEqual(r1.status, "success")
        # 第二次：a.txt 删除（回收），c.txt 新增
        os.remove(os.path.join(self.src, "a.txt"))
        make_file(self.src, "c.txt", b"c")
        r2 = self.backup()
        self.assertEqual(r2.recycled, ["a.txt"])
        self.assertIn("c.txt", r2.copied)
        # 撤回第二次运行
        rep = undo_run(self.task(), self.manifest, r2.run_id)
        self.assertEqual(rep["failed"], [])
        self.assertTrue(os.path.exists(os.path.join(self.dst, "a.txt")),
                        "被回收文件应还原")
        self.assertFalse(os.path.exists(os.path.join(self.dst, "c.txt")),
                         "新增文件应移出")
        self.assertTrue(self.manifest.is_undone(r2.run_id))
        self.assertFalse(self.manifest.is_undone(r1.run_id))
        # 撤回记录写回步骤时间线
        self.assertTrue(any(s[1] == "undo" for s in
                            self.manifest.run_steps(r2.run_id)))

    def test_undo_restores_overwritten_version(self):
        make_file(self.src, "x.txt", b"VERSION-1")
        self.backup()
        make_file(self.src, "x.txt", b"VERSION-2")
        r2 = self.backup(verify_level="full")
        with open(os.path.join(self.dst, "x.txt"), "rb") as f:
            self.assertEqual(f.read(), b"VERSION-2")
        undo_run(self.task(), self.manifest, r2.run_id)
        with open(os.path.join(self.dst, "x.txt"), "rb") as f:
            self.assertEqual(f.read(), b"VERSION-1", "旧版本应完整还原")

    def test_first_run_adopts_existing_same_size(self):
        """首次运行：目标已存在同大小文件 → 采纳，不重复拷贝也不生成覆盖存档。"""
        make_file(self.src, "keep.jpg", b"A" * 5000)
        make_file(self.src, "new.jpg", b"B" * 3000)
        # 目标已有 keep.jpg（模拟旧脚本 era 的存量备份）
        make_file(self.dst, "keep.jpg", b"A" * 5000)
        r = self.backup()
        self.assertEqual(r.status, "success")
        self.assertEqual(r.adopted, ["keep.jpg"])
        self.assertEqual(r.copied, ["new.jpg"])
        # 无覆盖存档
        overwritten = os.path.join(self.dst, ".Recycle",
                                   f"_overwritten_{r.run_id[:8]}")
        self.assertFalse(os.path.exists(overwritten), "采纳文件不应产生覆盖存档")
        # 基准库已记录采纳文件，二次运行不再处理
        r2 = self.backup()
        self.assertEqual(r2.copied, [])
        self.assertEqual(r2.adopted, [])

    def test_source_mtime_recorded_for_non_local_provider(self):
        """回归：手机类源（落盘后本地 mtime 为复制时刻）不得导致重复拷贝。"""
        make_file(self.src, "photo.jpg", b"P" * 8000)

        class PhoneLikeProvider(LocalProvider):
            """模拟 adb pull：不保留源 mtime，本地落盘时间为当前时刻。"""
            is_local = False

            def fetch(self, rel, dest, token, progress_bytes=None):
                orig = LocalProvider.fetch

                def fetch_no_copystat(self_p, rel_, dest_, token_, pb_):
                    token_.check()
                    import shutil as _sh
                    os.makedirs(os.path.dirname(dest_), exist_ok=True)
                    tmp = dest_ + ".tmp"
                    _sh.copyfile(os.path.join(self_p.root, rel_), tmp)
                    os.replace(tmp, dest_)
                    if pb_:
                        pb_(os.path.getsize(dest_))

                fetch_no_copystat(self, rel, dest, token, progress_bytes)

        from anxin.core.engine import SyncEngine
        task = self.task()
        r1 = SyncEngine(task, PhoneLikeProvider(self.src), self.manifest).run()
        self.assertEqual(len(r1.copied), 1)
        # 第二次运行：源未变更 → 不得重复拷贝
        r2 = SyncEngine(task, PhoneLikeProvider(self.src), self.manifest).run()
        self.assertEqual(r2.copied, [], "复跑不应重复拷贝手机类源文件")
        self.assertEqual(r2.adopted, [])

    def test_adb_unavailable_message_mentions_file_transfer_mode(self):
        """断连进入充电模式时，提示必须引导用户切换「传输文件」模式。"""
        from anxin.core import adb as adb_mod
        from anxin.core.engine import PrecheckError
        prov = adb_mod.AdbProvider("/sdcard/DCIM/", adb_path=adb_mod.__file__)
        orig = adb_mod.list_devices
        orig_run = adb_mod._run

        class _CP:
            stdout = b"List of devices attached\n\n"
            stderr = b""
            returncode = 0

        adb_mod.list_devices = lambda _adb: []
        adb_mod._run = lambda *a, **k: _CP()
        try:
            with self.assertRaises(PrecheckError) as ctx:
                prov.exists()
            msg = str(ctx.exception) + ctx.exception.hint
            self.assertIn("传输文件", msg)
            self.assertIn("充电", msg)
        finally:
            adb_mod.list_devices = orig
            adb_mod._run = orig_run

    def test_config_migration(self):
        cfg = {"tasks": [
            {"source": "/sdcard/MIUI/sound_recorder/", "name": "录音",
             "target": r"E:\04_Beifen\录音"},
            {"source": "/sdcard/DCIM/", "name": "相片",
             "target": r"E:\04_Beifen\相片"},
        ]}
        self.assertTrue(_migrate(cfg))
        self.assertEqual(cfg["tasks"][0]["name"], "手机通话录音")
        self.assertEqual(cfg["tasks"][0]["target"], r"E:\04_Beifen\通话录音")
        self.assertEqual(cfg["tasks"][1]["target"], r"E:\04_Beifen\相片备份")
        self.assertFalse(_migrate(cfg))  # 幂等


def setUpModule():
    pass


_APP = None


class QueueTest(unittest.TestCase):
    """服务层队列：同一时间只跑一个，前一个完成自动接续。"""

    def test_queue_drains_sequentially(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QTimer
        from anxin.service import BackupService
        tmp = tempfile.mkdtemp(prefix="anxin_queue_")
        init_logging(os.path.join(tmp, "logs"))
        global _APP
        app = QApplication.instance() or QApplication([])
        _APP = app
        cfg = ConfigManager(os.path.join(tmp, "config", "config.json"))
        tasks = []
        for i in range(3):
            src = os.path.join(tmp, f"src{i}")
            dst = os.path.join(tmp, f"dst{i}")
            os.makedirs(src)
            make_file(src, f"f{i}.txt", b"data" * 1000)
            tasks.append({"id": f"q{i}", "name": f"队列{i}", "type": "local",
                          "source": src, "target": dst, "mode": "incremental",
                          "enabled": True, "dry_run": False,
                          "verify_level": "basic", "filters": {},
                          "recycle_retention_days": 30,
                          "schedule": {"type": "manual"}})
        cfg._cfg["tasks"] = tasks
        cfg.save(backup=False)
        service = BackupService(cfg)
        max_workers = [0]
        finished = []
        service.task_finished.connect(lambda tid, r: finished.append(tid))
        service.task_started.connect(
            lambda tid: max_workers.__setitem__(
                0, max(max_workers[0], len(service.workers))))

        def check():
            max_workers[0] = max(max_workers[0], len(service.workers))
            if len(finished) == 3 or len(ticks[0]) > 100:
                app.quit()
            else:
                ticks[0].append(1)
                QTimer.singleShot(100, check)

        ticks = [[]]
        for i in range(3):
            service.run_task(f"q{i}")
        self.assertEqual(len(service.queue), 2)
        QTimer.singleShot(200, check)
        app.exec()
        service.shutdown()
        self.assertEqual(len(finished), 3, "三个任务应全部完成")
        self.assertEqual(max_workers[0], 1, "同一时间只能有 1 个任务运行")
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
