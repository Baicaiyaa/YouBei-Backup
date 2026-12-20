# -*- coding: utf-8 -*-
"""重复文件检测：大小分组 → 部分哈希 → 全量哈希 三级筛选，兼顾速度与准确。
所有删除操作默认进系统回收站，且必须经用户确认（由 UI 层执行）。
"""
from __future__ import annotations

import os
from collections import defaultdict

from ..logutil import get_logger
from .verify import sha256_file
from .engine import CancelToken

log = get_logger("dedup")

PARTIAL_SIZE = 64 * 1024  # 部分哈希取前 64KB


def _partial_hash(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read(PARTIAL_SIZE))
    return h.hexdigest()


def _send_to_recycle_bin(paths: list[str]) -> list[str]:
    """移入 Windows 回收站，返回失败列表。"""
    failed = []
    try:
        from win32com.shell import shell, shellcon  # type: ignore
        for p in paths:
            try:
                shell.SHFileOperation(
                    (0, shellcon.FO_DELETE, p + "\0\0", None,
                     shellcon.FOF_ALLOWUNDO | shellcon.FOF_NOCONFIRMATION
                     | shellcon.FOF_SILENT, None, None))
            except Exception:
                failed.append(p)
    except ImportError:
        # 无 pywin32 时退回永久删除（调用方需已获用户确认）
        for p in paths:
            try:
                os.remove(p)
            except OSError:
                failed.append(p)
    return failed


def find_duplicates(root: str, token: CancelToken | None = None,
                    progress=None, min_size: int = 1024) -> list[dict]:
    """扫描目录，返回重复组列表：
    [{hash, size, files: [path...], waste: 可回收字节数}]
    """
    token = token or CancelToken()
    by_size: dict[int, list[str]] = defaultdict(list)
    for dirpath, dirnames, filenames in os.walk(root):
        token.check()
        dirnames[:] = [d for d in dirnames if d not in (".staging", ".Recycle")]
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            try:
                size = os.path.getsize(p)
            except OSError:
                continue
            if size >= min_size:
                by_size[size].append(p)
        if progress:
            progress({"phase": "scan", "dir": dirpath})

    # 大小相同的才可能是重复
    candidates = [ps for ps in by_size.values() if len(ps) > 1]
    groups: list[dict] = []
    checked = 0
    for paths in candidates:
        token.check()
        # 二级：部分哈希
        by_partial: dict[str, list[str]] = defaultdict(list)
        for p in paths:
            try:
                by_partial[_partial_hash(p)].append(p)
            except OSError:
                pass
        for sub in by_partial.values():
            if len(sub) < 2:
                continue
            # 三级：全量哈希
            by_full: dict[str, list[str]] = defaultdict(list)
            for p in sub:
                token.check()
                try:
                    by_full[sha256_file(p, cancel=token.cancel)].append(p)
                except (OSError, InterruptedError):
                    pass
            for h, files in by_full.items():
                if len(files) > 1:
                    size = os.path.getsize(files[0])
                    groups.append({
                        "hash": h, "size": size, "files": sorted(files),
                        "waste": size * (len(files) - 1),
                    })
        checked += 1
        if progress and checked % 10 == 0:
            progress({"phase": "hash", "groups": len(groups)})
    groups.sort(key=lambda g: -g["waste"])
    log.info("查重完成: %d 组重复，可释放 %.1fMB",
             len(groups), sum(g["waste"] for g in groups) / 1024**2)
    return groups


def delete_files(paths: list[str]) -> list[str]:
    """删除文件（优先进回收站）。调用前必须已获得用户明确确认。
    返回失败路径列表。"""
    failed = _send_to_recycle_bin(paths)
    if failed:
        log.warning("删除失败 %d 个: %s", len(failed), failed[:3])
    return failed
