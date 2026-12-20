# -*- coding: utf-8 -*-
"""v4.2 测试：通知合批——整批任务结束只弹一次（全部完成 / 需要处理）。"""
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


class ToastBatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from anxin.logutil import init_logging
        init_logging(os.path.join(tempfile.gettempdir(), "anxin_test_logs"))
        self.tmp = tempfile.mkdtemp(prefix="anxin_toast_")
        self.calls = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        import anxin.service as svc_mod
        svc_mod.windows_toast = self._orig_toast

    def _build(self, tasks):
        from anxin.config import ConfigManager
        import anxin.service as svc_mod
        self._orig_toast = svc_mod.windows_toast
        cfg = ConfigManager(os.path.join(self.tmp, "cfg", "config.json"))
        cfg._cfg["tasks"] = tasks
        cfg._cfg["notify_windows"] = True
        cfg._cfg["webhook_url"] = ""
        cfg.save(backup=False)
        svc_mod.windows_toast = lambda title, text: self.calls.append((title, text))
        from anxin.service import BackupService
        svc = BackupService(cfg)
        return cfg, svc

    def _wait_idle(self, svc, timeout_s=20):
        from PySide6.QtCore import QEventLoop, QTimer
        deadline = [None]

        def poll():
            if not svc.workers and not svc.queue:
                loop.quit()
        loop = QEventLoop()
        t = QTimer()
        t.timeout.connect(poll)
        t.start(50)

        def guard():
            t.stop()
            loop.quit()
        QTimer.singleShot(timeout_s * 1000, guard)
        loop.exec()
        t.stop()

    def _task(self, tid, name, src, dst):
        return {"id": tid, "name": name, "type": "local", "source": src,
                "target": dst, "mode": "incremental", "enabled": True,
                "dry_run": False, "verify_level": "basic", "filters": {},
                "recycle_retention_days": 30, "schedule": {"type": "manual"}}

    def test_batch_success_notifies_once(self):
        tasks = []
        for i in range(2):
            src = os.path.join(self.tmp, f"src{i}")
            dst = os.path.join(self.tmp, f"dst{i}")
            make_file(src, f"f{i}.txt", b"data" * 200)
            tasks.append(self._task(f"nt{i}", f"批量任务{i}", src, dst))
        cfg, svc = self._build(tasks)
        svc.run_task("nt0")
        svc.run_task("nt1")            # 第二个排队
        self.assertEqual(len(svc.queue), 1)
        self._wait_idle(svc)
        self.assertEqual(len(self.calls), 1, f"应只弹一次，实际 {self.calls}")
        title, text = self.calls[0]
        self.assertIn("全部完成", title)
        self.assertIn("2 个任务全部完成", text)
        svc.shutdown()

    def test_batch_failure_notifies_once_with_problem(self):
        good_src = os.path.join(self.tmp, "g")
        make_file(good_src, "a.txt", b"x")
        tasks = [
            self._task("nf0", "正常任务", good_src, os.path.join(self.tmp, "dg")),
            self._task("nf1", "坏任务", os.path.join(self.tmp, "不存在"),
                       os.path.join(self.tmp, "db")),
        ]
        cfg, svc = self._build(tasks)
        svc.run_task("nf0")
        svc.run_task("nf1")
        self._wait_idle(svc)
        self.assertEqual(len(self.calls), 1, f"应只弹一次，实际 {self.calls}")
        title, text = self.calls[0]
        self.assertIn("需要处理", title)
        self.assertIn("1 个任务失败", text)
        self.assertIn("坏任务", text)
        svc.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
