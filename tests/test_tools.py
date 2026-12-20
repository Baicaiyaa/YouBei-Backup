# -*- coding: utf-8 -*-
"""查重 / 搜索索引 / 深度巡检 测试。"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from anxin.core.dedup import find_duplicates  # noqa: E402
from anxin.core.search import FileIndex, DeepInspector  # noqa: E402
from anxin.core.manifest import Manifest  # noqa: E402
from anxin.core.engine import LocalProvider, SyncEngine  # noqa: E402
from anxin.core.verify import sha256_file  # noqa: E402


def make_file(root, rel, content: bytes):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(content)


class TestDedup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="anxin_dedup_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_find_duplicates(self):
        make_file(self.tmp, "a/x.bin", b"dup" * 1000)
        make_file(self.tmp, "b/y.bin", b"dup" * 1000)
        make_file(self.tmp, "c/z.bin", b"unique")
        groups = find_duplicates(self.tmp)
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]["files"]), 2)
        self.assertEqual(groups[0]["waste"], 3000)

    def test_no_duplicates(self):
        make_file(self.tmp, "a.bin", b"1" * 2048)
        make_file(self.tmp, "b.bin", b"2" * 2048)
        self.assertEqual(find_duplicates(self.tmp), [])


class TestFileIndex(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="anxin_idx_")
        self.db = os.path.join(self.tmp, "idx.db")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_search(self):
        root = os.path.join(self.tmp, "data")
        make_file(root, "photo_2024.jpg", b"a" * 5000)
        make_file(root, "photo_2025.jpg", b"b" * 6000)
        make_file(root, "doc.txt", b"text")
        idx = FileIndex(self.db)
        n = idx.rebuild([root])
        self.assertEqual(n, 3)
        hits = idx.search("photo")
        self.assertEqual(len(hits), 2)
        hits = idx.search("photo", exts=["jpg"], min_size=5500)
        self.assertEqual(len(hits), 1)
        self.assertIn("photo_2025.jpg", hits[0][0])


class TestDeepInspection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="anxin_insp_")
        self.src = os.path.join(self.tmp, "src")
        self.dst = os.path.join(self.tmp, "dst")
        os.makedirs(self.src)
        self.manifest = Manifest(os.path.join(self.tmp, "m.db"))

    def tearDown(self):
        self.manifest.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _backup(self):
        task = {"id": "t1", "name": "巡检测试", "type": "local",
                "source": self.src, "target": self.dst,
                "mode": "incremental", "verify_level": "full",
                "filters": {}, "dry_run": False,
                "recycle_retention_days": 30}
        return SyncEngine(task, LocalProvider(self.src), self.manifest).run(), task

    def test_detect_and_repair(self):
        make_file(self.src, "good.txt", b"good-content" * 100)
        r, task = self._backup()
        self.assertEqual(r.status, "success")
        # 模拟静默损坏：直接改目标文件（mtime/size 不变场景靠哈希发现）
        victim = os.path.join(self.dst, "good.txt")
        with open(victim, "r+b") as f:
            f.write(b"X")
        insp = DeepInspector(self.manifest)
        report = insp.inspect(task, sample_ratio=1.0)
        self.assertEqual(report["corrupted"], ["good.txt"])
        self.assertEqual(report["repaired"], ["good.txt"])
        # 修复后与源一致
        self.assertEqual(sha256_file(victim), sha256_file(
            os.path.join(self.src, "good.txt")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
