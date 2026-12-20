# -*- coding: utf-8 -*-
"""校验工具：分块哈希、文件比对、复核报告。"""
from __future__ import annotations

import hashlib
import os
import random

from ..logutil import get_logger

log = get_logger("verify")

CHUNK = 4 * 1024 * 1024  # 4MB 分块读取


def sha256_file(path: str, cancel=None) -> str:
    """计算文件 SHA-256，分块读取以控制内存。支持取消。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            if cancel is not None and cancel.is_set():
                raise InterruptedError("哈希计算被取消")
            chunk = f.read(CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def quick_signature(path: str) -> tuple[int, float]:
    """快速签名：大小 + 修改时间。用于增量判断的第一道筛选。"""
    st = os.stat(path)
    return st.st_size, st.st_mtime


def files_identical(src: str, dst: str, use_hash: bool = True) -> bool:
    """判断两文件是否一致：先比大小，再按需比哈希。"""
    try:
        s1, s2 = os.stat(src), os.stat(dst)
    except OSError:
        return False
    if s1.st_size != s2.st_size:
        return False
    if not use_hash:
        return abs(s1.st_mtime - s2.st_mtime) < 2  # FAT 时间精度容错
    return sha256_file(src) == sha256_file(dst)


class VerifyReport:
    """一次复核的结构化结果。"""

    LEVELS = {"basic": "数量+大小", "sample": "抽样哈希", "full": "全量哈希"}

    def __init__(self, level: str = "basic"):
        self.level = level
        self.total = 0
        self.passed = 0
        self.failed: list[dict] = []  # [{path, reason}]
        self.hash_checked = 0

    @property
    def ok(self) -> bool:
        return not self.failed

    def add_pass(self) -> None:
        self.total += 1
        self.passed += 1

    def add_fail(self, path: str, reason: str) -> None:
        self.total += 1
        self.failed.append({"path": path, "reason": reason})

    def summary(self) -> str:
        status = "通过" if self.ok else f"发现 {len(self.failed)} 个不一致"
        return (f"复核[{self.LEVELS.get(self.level, self.level)}]："
                f"共 {self.total} 个文件，{self.passed} 个通过，{status}"
                f"（哈希校验 {self.hash_checked} 个）")


def select_verify_files(files: list, level: str, sample_ratio: float = 0.1) -> list:
    """按复核强度挑选需要做哈希校验的文件子集。"""
    if level == "full":
        return list(files)
    if level == "sample":
        n = max(1, int(len(files) * sample_ratio))
        return random.sample(files, min(n, len(files)))
    return []
