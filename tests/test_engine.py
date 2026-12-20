# -*- coding: utf-8 -*-
"""核心引擎测试：全部在临时目录副本上进行，绝不触碰真实数据。"""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from anxin.config import ConfigManager  # noqa: E402
from anxin.logutil import init_logging  # noqa: E402
from anxin.core.engine import LocalProvider, SyncEngine, CancelToken, PrecheckError  # noqa: E402
from anxin.core.manifest import Manifest  # noqa: E402


def make_file(root, rel, content: bytes):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(content)


class EngineTestBase(unittest.TestCase):
    def setUp(self):
        init_logging(os.path.join(tempfile.gettempdir(), "anxin_test_logs"))
        self.tmp = tempfile.mkdtemp(prefix="anxin_test_")
        self.src = os.path.join(self.tmp, "src")
        self.dst = os.path.join(self.tmp, "dst")
        os.makedirs(self.src)
        self.manifest = Manifest(os.path.join(self.tmp, "m.db"))

    def tearDown(self):
        self.manifest.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_task(self, **kw):
        task = {
            "id": "test-task", "name": "测试任务", "type": "local",
            "source": self.src, "target": self.dst,
            "mode": "incremental", "verify_level": "full",
            "filters": {"exclude_patterns": ["*.tmp"]},
            "dry_run": False, "recycle_retention_days": 30,
        }
        task.update(kw)
        return task

    def run_task(self, **kw):
        task = self.make_task(**kw)
        engine = SyncEngine(task, LocalProvider(self.src), self.manifest)
        return engine.run()


class TestBasicSync(EngineTestBase):
    def test_incremental_copy(self):
        make_file(self.src, "a.txt", b"hello")
        make_file(self.src, "sub/b.txt", b"world" * 1000)
        r = self.run_task()
        self.assertEqual(r.status, "success", r.errors)
        self.assertEqual(len(r.copied), 2)
        self.assertTrue(os.path.exists(os.path.join(self.dst, "a.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.dst, "sub", "b.txt")))
        # 内容一致
        with open(os.path.join(self.dst, "sub", "b.txt"), "rb") as f:
            self.assertEqual(f.read(), b"world" * 1000)

    def test_second_run_no_changes(self):
        make_file(self.src, "a.txt", b"hello")
        self.run_task()
        r2 = self.run_task()
        self.assertEqual(len(r2.copied), 0, "无变更不应重复拷贝")
        self.assertEqual(r2.status, "success")

    def test_incremental_picks_up_changes(self):
        make_file(self.src, "a.txt", b"v1")
        self.run_task()
        time.sleep(0.02)
        make_file(self.src, "a.txt", b"v2-changed")
        make_file(self.src, "new.txt", b"new")
        r = self.run_task()
        self.assertEqual(sorted(r.copied), ["a.txt", "new.txt"])

    def test_dry_run_writes_nothing(self):
        make_file(self.src, "a.txt", b"data")
        r = self.run_task(dry_run=True)
        self.assertEqual(r.plan["copy"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.dst, "a.txt")),
                         "试运行不得落盘")

    def test_exclude_pattern(self):
        make_file(self.src, "keep.txt", b"k")
        make_file(self.src, "skip.tmp", b"s")
        r = self.run_task()
        self.assertEqual(r.copied, ["keep.txt"])


class TestMirrorAndRecycle(EngineTestBase):
    def test_mirror_recycles_deleted(self):
        make_file(self.src, "a.txt", b"a")
        make_file(self.src, "b.txt", b"b")
        self.run_task(mode="mirror")
        os.remove(os.path.join(self.src, "b.txt"))
        r = self.run_task(mode="mirror")
        self.assertEqual(r.recycled, ["b.txt"])
        self.assertFalse(os.path.exists(os.path.join(self.dst, "b.txt")))
        # 回收站可找回
        found = []
        for dp, _, fns in os.walk(os.path.join(self.dst, ".Recycle")):
            found.extend(fns)
        self.assertIn("b.txt", found)

    def test_incremental_keeps_extra_target_files(self):
        make_file(self.src, "a.txt", b"a")
        self.run_task()
        make_file(self.dst, "extra.txt", b"extra")  # 目标多出的文件
        r = self.run_task()
        self.assertTrue(os.path.exists(os.path.join(self.dst, "extra.txt")),
                        "增量模式不得删除目标多余文件")


class TestReliability(EngineTestBase):
    def test_tampered_file_rejected(self):
        """复核发现不一致的文件必须被拒绝提交。"""
        make_file(self.src, "a.txt", b"good")
        task = self.make_task(verify_level="full")
        engine = SyncEngine(task, LocalProvider(self.src), self.manifest)
        # 篡改：复核前污染临时区
        orig_verify = engine.verify

        def poison_verify(run_staging):
            victim = os.path.join(run_staging, "a.txt")
            with open(victim, "wb") as f:
                f.write(b"CORRUPTED")
            orig_verify(run_staging)

        engine.verify = poison_verify
        r = engine.run()
        self.assertEqual(r.status, "failed")
        self.assertFalse(os.path.exists(os.path.join(self.dst, "a.txt")),
                         "复核不通过的文件不得进入备份目录")

    def test_precheck_missing_source(self):
        task = self.make_task(source=os.path.join(self.tmp, "nonexistent"))
        engine = SyncEngine(task, LocalProvider(task["source"]), self.manifest)
        with self.assertRaises(PrecheckError):
            engine.precheck()

    def test_cancel(self):
        for i in range(50):
            make_file(self.src, f"f{i}.bin", os.urandom(1024 * 64))
        task = self.make_task()
        token = CancelToken()
        engine = SyncEngine(task, LocalProvider(self.src), self.manifest,
                            token=token)
        orig = LocalProvider.fetch

        def cancel_midway(self_p, rel, dest, tk, pb=None):
            if "f10" in rel:
                token.cancel.set()
            return orig(self_p, rel, dest, tk, pb)

        LocalProvider.fetch = cancel_midway
        try:
            r = engine.run()
        finally:
            LocalProvider.fetch = orig
        self.assertEqual(r.status, "cancelled")

    def test_resume_staging(self):
        """临时区遗留有效文件时断点续传，不重复传输。"""
        content = b"resume-me" * 10000
        make_file(self.src, "big.bin", content)
        task = self.make_task()
        engine = SyncEngine(task, LocalProvider(self.src), self.manifest)
        engine.precheck()
        to_copy, _ = engine.plan()
        run_staging = os.path.join(engine.staging, engine.result.run_id)
        dest = os.path.join(run_staging, "big.bin")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(os.path.join(self.src, "big.bin"), dest)  # 模拟已传完
        engine.transfer(to_copy)
        # manifest 尚未记录，重新 run 应复用临时区文件
        engine.verify(run_staging)
        self.assertTrue(engine.result.verify.ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)
