# -*- coding: utf-8 -*-
"""v3.0 测试：恢复中心、历史版本、回收站、大小过滤、镜像映射迁移。"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from anxin.logutil import init_logging  # noqa: E402
from anxin.core.manifest import Manifest  # noqa: E402
from anxin.core.engine import LocalProvider, SyncEngine  # noqa: E402
from anxin.core.restore import (list_backup_files, list_overwritten_versions,
                                list_recycled, restore_items, _safe_rel)  # noqa: E402
from anxin.core.verify import sha256_file  # noqa: E402


def make_file(root, rel, content: bytes):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(content)
    return p


class RestoreTest(unittest.TestCase):
    def setUp(self):
        init_logging(os.path.join(tempfile.gettempdir(), "anxin_test_logs"))
        self.tmp = tempfile.mkdtemp(prefix="anxin_v30_")
        self.src = os.path.join(self.tmp, "src")
        self.dst = os.path.join(self.tmp, "dst")
        os.makedirs(self.src)
        self.manifest = Manifest(os.path.join(self.tmp, "m.db"))
        self.task = {"id": "t30", "name": "恢复测试", "type": "local",
                     "source": self.src, "target": self.dst, "mode": "mirror",
                     "verify_level": "full", "dry_run": False,
                     "filters": {}, "recycle_retention_days": 30}

    def tearDown(self):
        self.manifest.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def backup(self, task=None, src=None):
        t = dict(self.task, **(task or {}))
        provider = LocalProvider(src or self.src)
        return SyncEngine(t, provider, self.manifest).run()

    def test_list_and_restore_to_original(self):
        make_file(self.src, "docs/a.txt", b"AAA" * 100)
        make_file(self.src, "pic.jpg", b"JPG")
        self.backup()
        listed = list_backup_files(self.task, "a.txt")
        self.assertEqual(len(listed), 1)
        # 目标丢失文件 → 从缺失文件还原应记为失败
        os.remove(os.path.join(self.dst, "docs", "a.txt"))
        rep = restore_items(self.task, [{"src": os.path.join(self.dst, "docs", "a.txt"),
                                         "rel": "docs/a.txt"}])
        self.assertEqual(rep["restored"], 0)
        self.assertEqual(len(rep["failed"]), 1)
        # 用独立来源模拟“从备份还原到原位置”（原位置有旧内容 → 先存档）
        bk = make_file(self.tmp, os.path.join("bk", "a.txt"), b"BACKUPVER")
        make_file(self.dst, "docs/a.txt", b"OLD-LOCAL")
        rep2 = restore_items(self.task, [{"src": bk, "rel": "docs/a.txt"}],
                             dest_root=None)
        self.assertEqual(rep2["restored"], 1)
        self.assertEqual(rep2["verified"], 1)
        self.assertEqual(rep2["replaced_backup"], 1)  # 原同名文件被存档
        with open(os.path.join(self.dst, "docs", "a.txt"), "rb") as f:
            self.assertEqual(f.read(), b"BACKUPVER")
        # 同路径（当前备份→原位置）应为无操作成功
        same = restore_items(self.task, [{"src": os.path.join(self.dst, "docs", "a.txt"),
                                          "rel": "docs/a.txt"}], dest_root=None)
        self.assertEqual(same["restored"], 1)

    def test_restore_to_custom_dir(self):
        make_file(self.src, "sub/b.bin", b"BBB" * 50)
        self.backup()
        out = os.path.join(self.tmp, "recovered")
        rep = restore_items(self.task, [{"src": os.path.join(self.dst, "sub", "b.bin"),
                                         "rel": "sub/b.bin"}], dest_root=out)
        self.assertEqual(rep["restored"], 1)
        self.assertTrue(os.path.exists(os.path.join(out, "sub", "b.bin")))

    def test_path_traversal_rejected(self):
        with self.assertRaises(ValueError):
            _safe_rel("../../evil.txt")
        rep = restore_items(self.task, [{"src": __file__, "rel": "../evil.txt"}],
                            dest_root=os.path.join(self.tmp, "x"))
        self.assertEqual(len(rep["failed"]), 1)

    def test_versions_and_recycle_lists(self):
        make_file(self.src, "v.txt", b"VERSION-1")
        make_file(self.src, "del.txt", b"DEL")
        self.backup()
        # 覆盖 v.txt、删除 del.txt
        make_file(self.src, "v.txt", b"VERSION-2")
        os.remove(os.path.join(self.src, "del.txt"))
        self.backup()
        vers = list_overwritten_versions(self.task)
        self.assertTrue(any(v["rel"] == "v.txt" for v in vers))
        rec = list_recycled(self.task)
        self.assertTrue(any(r["rel"] == "del.txt" for r in rec))
        # 从历史版本还原 VERSION-1 到独立目录
        v = next(x for x in vers if x["rel"] == "v.txt")
        out = os.path.join(self.tmp, "ver_out")
        rep = restore_items(self.task, [{"src": v["stash"], "rel": "v.txt"}],
                            dest_root=out)
        self.assertEqual(rep["restored"], 1)
        with open(os.path.join(out, "v.txt"), "rb") as f:
            self.assertEqual(f.read(), b"VERSION-1")
        # 从回收站还原被删文件
        r = next(x for x in rec if x["rel"] == "del.txt")
        rep2 = restore_items(self.task, [{"src": r["stash"], "rel": "del.txt"}],
                             dest_root=os.path.join(self.tmp, "rec_out"))
        self.assertEqual(rep2["restored"], 1)

    def test_size_filter(self):
        make_file(self.src, "small.bin", b"s" * 100)
        make_file(self.src, "big.bin", b"b" * 5000)
        r = self.backup(task={"filters": {"exclude_patterns": ["*.tmp"]}})
        self.assertEqual(len(r.copied), 2)
        # 新建目标：只备份 >=1KB 的文件
        dst2 = os.path.join(self.tmp, "dst2")
        task = dict(self.task, id="t30b", target=dst2,
                    filters={"exclude_patterns": [], "min_size": 1024})
        r2 = SyncEngine(task, LocalProvider(self.src), self.manifest).run()
        self.assertEqual(r2.copied, ["big.bin"])


class MirrorMappingTest(unittest.TestCase):
    def test_default_tasks_real_names(self):
        from anxin.config import default_tasks, MIRROR_PAIRS
        tasks = default_tasks()
        mirrors = [t for t in tasks if t["type"] == "local"]
        self.assertEqual(len(mirrors), 7)
        for t, (e, f) in zip(mirrors, MIRROR_PAIRS):
            self.assertEqual(t["source"], f"E:\\{e}")
            self.assertEqual(t["target"], f"F:\\{f}")
            self.assertEqual(t["name"], f"镜像备份 {e}（E→F）")
            self.assertIn("sync.ffs_db*", t["filters"]["exclude_patterns"])

    def test_migrate_short_names(self):
        from anxin.config import _migrate
        cfg = {"tasks": [{"type": "local", "name": "镜像备份 04（E→F）",
                          "source": "E:\\04", "target": "F:\\04",
                          "enabled": False, "filters": {}}]}
        self.assertTrue(_migrate(cfg))
        t = cfg["tasks"][0]
        self.assertEqual(t["source"], "E:\\04_Beifen")
        self.assertEqual(t["target"], "F:\\04_Beifen")
        self.assertEqual(t["name"], "镜像备份 04_Beifen（E→F）")
        self.assertFalse(_migrate(cfg))


if __name__ == "__main__":
    unittest.main(verbosity=2)
