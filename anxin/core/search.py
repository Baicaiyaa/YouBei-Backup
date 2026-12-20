# -*- coding: utf-8 -*-
"""搜索与深度巡检。

搜索：为备份目录建立 SQLite 索引，支持文件名模糊匹配 + 条件筛选。
巡检：定期对已有备份做哈希抽检/全检，发现静默损坏并从源端修复。
"""
from __future__ import annotations

import os
import random
import sqlite3
import threading
import time

from ..logutil import get_logger
from .manifest import Manifest
from .verify import sha256_file
from .engine import CancelToken

log = get_logger("search")


class FileIndex:
    """轻量文件索引：扫描结果入库，搜索走 SQL，避免每次全盘遍历。"""

    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._local = threading.local()
        self._conn().execute("""
            CREATE TABLE IF NOT EXISTS idx (
                root      TEXT NOT NULL,
                path      TEXT NOT NULL,
                name      TEXT NOT NULL,
                ext       TEXT,
                size      INTEGER,
                mtime     REAL,
                PRIMARY KEY (root, path)
            )""")
        self._conn().execute("CREATE INDEX IF NOT EXISTS idx_name ON idx(name)")
        self._conn().commit()

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.db_path, timeout=30)
            self._local.conn = conn
        return conn

    def rebuild(self, roots: list[str], token: CancelToken | None = None,
                progress=None) -> int:
        """重建指定根目录的索引，返回条目数。"""
        token = token or CancelToken()
        conn = self._conn()
        total = 0
        for root in roots:
            conn.execute("DELETE FROM idx WHERE root=?", (root,))
            batch = []
            for dirpath, dirnames, filenames in os.walk(root):
                token.check()
                dirnames[:] = [d for d in dirnames
                               if d not in (".staging", ".Recycle")]
                for fn in filenames:
                    p = os.path.join(dirpath, fn)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    batch.append((root, p, fn, os.path.splitext(fn)[1].lower(),
                                  st.st_size, st.st_mtime))
                    total += 1
                    if len(batch) >= 1000:
                        conn.executemany("INSERT OR REPLACE INTO idx VALUES(?,?,?,?,?,?)", batch)
                        batch.clear()
                        conn.commit()
                        if progress:
                            progress({"indexed": total})
            if batch:
                conn.executemany("INSERT OR REPLACE INTO idx VALUES(?,?,?,?,?,?)", batch)
                conn.commit()
        log.info("索引重建完成: %d 条", total)
        return total

    def search(self, keyword: str = "", exts: list[str] | None = None,
               min_size: int | None = None, max_size: int | None = None,
               date_from: float | None = None, date_to: float | None = None,
               limit: int = 500) -> list[tuple]:
        sql = "SELECT path,name,size,mtime FROM idx WHERE 1=1"
        args: list = []
        if keyword:
            for part in keyword.split():
                sql += " AND name LIKE ?"
                args.append(f"%{part}%")
        if exts:
            sql += " AND ext IN (%s)" % ",".join("?" * len(exts))
            args.extend(e.lower() if e.startswith(".") else "." + e.lower()
                        for e in exts)
        if min_size is not None:
            sql += " AND size>=?"
            args.append(min_size)
        if max_size is not None:
            sql += " AND size<=?"
            args.append(max_size)
        if date_from is not None:
            sql += " AND mtime>=?"
            args.append(date_from)
        if date_to is not None:
            sql += " AND mtime<=?"
            args.append(date_to)
        sql += " ORDER BY mtime DESC LIMIT ?"
        args.append(limit)
        return self._conn().execute(sql, args).fetchall()


class DeepInspector:
    """深度巡检：按记录的哈希抽检目标盘文件，识别静默损坏。
    损坏文件若源仍在，自动重传修复；否则列入报告提醒。
    """

    def __init__(self, manifest: Manifest):
        self.manifest = manifest

    def inspect(self, task: dict, sample_ratio: float = 0.1,
                token: CancelToken | None = None,
                progress=None) -> dict:
        token = token or CancelToken()
        target = task["target"]
        records = [(rel, sha) for rel, (_, _, sha) in
                   self.manifest.all_files(task["id"]).items() if sha]
        if not records:
            return {"checked": 0, "corrupted": [], "repaired": [],
                    "note": "无哈希记录，跳过（该任务复核强度为 basic）"}
        n = max(1, int(len(records) * sample_ratio))
        sample = random.sample(records, min(n, len(records)))
        corrupted, repaired = [], []
        for i, (rel, sha) in enumerate(sample):
            token.check()
            dst = os.path.join(target, rel)
            try:
                if sha256_file(dst, cancel=token.cancel) != sha:
                    corrupted.append(rel)
                    src = os.path.join(task["source"], rel)
                    if task["type"] == "local" and os.path.exists(src):
                        if sha256_file(src, cancel=token.cancel) == sha:
                            import shutil
                            shutil.copy2(src, dst)
                            repaired.append(rel)
            except (OSError, InterruptedError):
                pass
            if progress and i % 20 == 0:
                progress({"phase": "inspect", "done": i, "total": len(sample)})
        report = {"checked": len(sample), "corrupted": corrupted,
                  "repaired": repaired}
        self.manifest.audit(
            "deep_inspect",
            f"任务 {task['name']}: 抽检 {len(sample)}，损坏 {len(corrupted)}，"
            f"修复 {len(repaired)}", task["id"])
        if corrupted:
            log.warning("深度巡检发现 %d 个损坏文件（已修复 %d 个）: %s",
                        len(corrupted), len(repaired), task["name"])
        return report
