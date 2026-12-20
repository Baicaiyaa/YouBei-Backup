# -*- coding: utf-8 -*-
"""复核基准库（Manifest）：SQLite 记录每个任务已备份文件的指纹，
支撑增量判断、二次复核与深度巡检，即使源不在身边也能校验备份完整性。
"""
from __future__ import annotations

import os
import sqlite3
import threading
import time

from ..logutil import get_logger

log = get_logger("manifest")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    task_id     TEXT NOT NULL,
    rel_path    TEXT NOT NULL,
    size        INTEGER NOT NULL,
    mtime       REAL NOT NULL,
    sha256      TEXT,
    backed_at   REAL NOT NULL,
    PRIMARY KEY (task_id, rel_path)
);
CREATE INDEX IF NOT EXISTS idx_task ON files(task_id);

CREATE TABLE IF NOT EXISTS runs (
    run_id      TEXT PRIMARY KEY,
    task_id     TEXT NOT NULL,
    started_at  REAL NOT NULL,
    finished_at REAL,
    status      TEXT NOT NULL,          -- running/success/failed/cancelled
    mode        TEXT,
    files_total INTEGER DEFAULT 0,
    files_done  INTEGER DEFAULT 0,
    bytes_done  INTEGER DEFAULT 0,
    verify_summary TEXT,
    error       TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_task ON runs(task_id);

CREATE TABLE IF NOT EXISTS audit (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        REAL NOT NULL,
    task_id   TEXT,
    action    TEXT NOT NULL,            -- delete/recycle/restore/config...
    detail    TEXT
);

-- 步骤级执行日志：每个阶段、每个文件的开始/完成/失败
CREATE TABLE IF NOT EXISTS run_steps (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id    TEXT NOT NULL,
    ts        REAL NOT NULL,
    step      TEXT NOT NULL,            -- precheck/scan/plan/transfer/verify/commit/recycle/finish
    file      TEXT,
    level     TEXT NOT NULL DEFAULT 'info',  -- info/warn/error
    detail    TEXT
);
CREATE INDEX IF NOT EXISTS idx_steps_run ON run_steps(run_id);

-- 逐文件动作记录：支撑"撤回此任务"
CREATE TABLE IF NOT EXISTS run_files (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      TEXT NOT NULL,
    rel_path    TEXT NOT NULL,
    action      TEXT NOT NULL,          -- new/overwrite/recycle
    stash_path  TEXT,                   -- overwrite: 旧版本存档位置；recycle: 回收站位置
    undone      INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_runfiles_run ON run_files(run_id);
"""


class Manifest:
    """线程安全的 SQLite 基准库。带自动修复与重建能力。"""

    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._local = threading.local()
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.db_path, timeout=30)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = conn
        return conn

    def _init_db(self) -> None:
        try:
            self._conn().executescript(_SCHEMA)
            self._conn().commit()
        except sqlite3.DatabaseError as e:
            log.error("基准库损坏: %s，备份后重建", e)
            bad = self.db_path + f".corrupt_{int(time.time())}"
            try:
                self._close_all()
                os.replace(self.db_path, bad)
            except OSError:
                pass
            self._local.conn = None
            self._conn().executescript(_SCHEMA)
            self._conn().commit()
            log.info("基准库已重建（旧库保留于 %s）", bad)

    def _close_all(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn:
            try:
                conn.close()
            except sqlite3.Error:
                pass
            self._local.conn = None

    # ---------- 文件指纹 ----------
    def upsert_file(self, task_id: str, rel_path: str, size: int,
                    mtime: float, sha256: str | None) -> None:
        self._conn().execute(
            "INSERT OR REPLACE INTO files(task_id,rel_path,size,mtime,sha256,backed_at)"
            " VALUES(?,?,?,?,?,?)",
            (task_id, rel_path, size, mtime, sha256, time.time()))

    def remove_file(self, task_id: str, rel_path: str) -> None:
        self._conn().execute(
            "DELETE FROM files WHERE task_id=? AND rel_path=?", (task_id, rel_path))

    def get_file(self, task_id: str, rel_path: str) -> tuple | None:
        cur = self._conn().execute(
            "SELECT size,mtime,sha256 FROM files WHERE task_id=? AND rel_path=?",
            (task_id, rel_path))
        return cur.fetchone()

    def all_files(self, task_id: str) -> dict[str, tuple]:
        cur = self._conn().execute(
            "SELECT rel_path,size,mtime,sha256 FROM files WHERE task_id=?", (task_id,))
        return {r[0]: (r[1], r[2], r[3]) for r in cur.fetchall()}

    def commit(self) -> None:
        self._conn().commit()

    # ---------- 运行记录 ----------
    def run_start(self, run_id: str, task_id: str, mode: str) -> None:
        self._conn().execute(
            "INSERT INTO runs(run_id,task_id,started_at,status,mode) VALUES(?,?,?,?,?)",
            (run_id, task_id, time.time(), "running", mode))
        self.commit()

    def run_finish(self, run_id: str, status: str, files_total: int, files_done: int,
                   bytes_done: int, verify_summary: str = "", error: str = "") -> None:
        self._conn().execute(
            "UPDATE runs SET finished_at=?,status=?,files_total=?,files_done=?,"
            "bytes_done=?,verify_summary=?,error=? WHERE run_id=?",
            (time.time(), status, files_total, files_done, bytes_done,
             verify_summary, error, run_id))
        self.commit()

    def recent_runs(self, task_id: str | None = None, limit: int = 50) -> list[tuple]:
        if task_id:
            cur = self._conn().execute(
                "SELECT * FROM runs WHERE task_id=? ORDER BY started_at DESC LIMIT ?",
                (task_id, limit))
        else:
            cur = self._conn().execute(
                "SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,))
        return cur.fetchall()

    def unfinished_runs(self) -> list[tuple]:
        cur = self._conn().execute(
            "SELECT run_id,task_id FROM runs WHERE status='running'")
        return cur.fetchall()

    # ---------- 步骤日志 ----------
    def log_step(self, run_id: str, step: str, file: str | None = None,
                 level: str = "info", detail: str = "") -> None:
        self._conn().execute(
            "INSERT INTO run_steps(run_id,ts,step,file,level,detail)"
            " VALUES(?,?,?,?,?,?)",
            (run_id, time.time(), step, file, level, detail))
        self.commit()

    def run_steps(self, run_id: str) -> list[tuple]:
        cur = self._conn().execute(
            "SELECT ts,step,file,level,detail FROM run_steps"
            " WHERE run_id=? ORDER BY id", (run_id,))
        return cur.fetchall()

    # ---------- 逐文件动作（撤回） ----------
    def record_run_file(self, run_id: str, rel_path: str, action: str,
                        stash_path: str | None = None) -> None:
        self._conn().execute(
            "INSERT INTO run_files(run_id,rel_path,action,stash_path)"
            " VALUES(?,?,?,?)", (run_id, rel_path, action, stash_path))

    def run_files(self, run_id: str) -> list[tuple]:
        """返回 [(rel_path, action, stash_path, undone)]，按记录顺序。"""
        cur = self._conn().execute(
            "SELECT rel_path,action,stash_path,undone FROM run_files"
            " WHERE run_id=? ORDER BY id", (run_id,))
        return cur.fetchall()

    def mark_undone(self, run_id: str) -> None:
        self._conn().execute(
            "UPDATE run_files SET undone=1 WHERE run_id=?", (run_id,))
        self.commit()

    def is_undone(self, run_id: str) -> bool:
        cur = self._conn().execute(
            "SELECT COUNT(*) FROM run_files WHERE run_id=? AND undone=0",
            (run_id,))
        total = cur.fetchone()[0]
        if total == 0:
            cur = self._conn().execute(
                "SELECT COUNT(*) FROM run_files WHERE run_id=?", (run_id,))
            has = cur.fetchone()[0]
            return has > 0  # 有记录且全部已撤回
        return False

    # ---------- 审计 ----------
    def audit(self, action: str, detail: str, task_id: str | None = None) -> None:
        self._conn().execute(
            "INSERT INTO audit(ts,task_id,action,detail) VALUES(?,?,?,?)",
            (time.time(), task_id, action, detail))
        self.commit()

    def stats(self) -> dict:
        """全局统计：累计备份量、成功/失败次数、最近成功时间。"""
        cur = self._conn().execute(
            "SELECT COALESCE(SUM(bytes_done),0),"
            " SUM(CASE WHEN status='success' THEN 1 ELSE 0 END),"
            " SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END),"
            " MAX(CASE WHEN status='success' THEN finished_at END)"
            " FROM runs")
        total_bytes, ok, fail, last_ok = cur.fetchone()
        return {"total_bytes": total_bytes or 0, "success": ok or 0,
                "failed": fail or 0, "last_success": last_ok}

    def close(self) -> None:
        self._close_all()
