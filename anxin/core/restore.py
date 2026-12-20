# -*- coding: utf-8 -*-
"""恢复中心后端：列出备份内容、历史版本（覆盖前旧版）、回收站文件，并还原。"""
from __future__ import annotations

import os
import shutil
import time

from ..logutil import get_logger
from .engine import CancelToken, RECYCLE_DIR

log = get_logger("restore")

TMP = ".restore_tmp"


def _walk(target: str, skip_internal: bool = True, progress=None):
    """遍历目标备份目录，跳过内部目录（.staging/.Recycle）。"""
    for dirpath, dirnames, filenames in os.walk(target):
        if skip_internal:
            dirnames[:] = [d for d in dirnames
                           if d not in (".staging", RECYCLE_DIR)]
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            try:
                st = os.stat(p)
            except OSError:
                continue
            yield os.path.relpath(p, target), st.st_size, st.st_mtime


def list_backup_files(task: dict, keyword: str = "", limit: int = 1000,
                      progress=None) -> list[tuple[str, int, float]]:
    """列出某个任务当前备份目录中的文件（可按文件名关键字过滤）。"""
    target = task["target"]
    if not os.path.isdir(target):
        return []
    kw = [k.lower() for k in keyword.split() if k.strip()]
    out: list[tuple[str, int, float]] = []
    for rel, size, mtime in _walk(target, progress=progress):
        if kw and not all(k in rel.lower() for k in kw):
            continue
        out.append((rel, size, mtime))
        if len(out) >= limit:
            break
    out.sort(key=lambda x: -x[2])
    return out


def list_overwritten_versions(task: dict, keyword: str = "",
                              limit: int = 1000) -> list[dict]:
    """历史版本：每次覆盖前存档到 .Recycle/_overwritten_<runid8>/ 的旧文件。
    返回 [{rel, run_id, stash, size, mtime}]，按时间倒序。"""
    target = task["target"]
    recy = os.path.join(target, RECYCLE_DIR)
    if not os.path.isdir(recy):
        return []
    kw = [k.lower() for k in keyword.split() if k.strip()]
    out: list[dict] = []
    for d in os.listdir(recy):
        if not d.startswith("_overwritten_"):
            continue
        run8 = d[len("_overwritten_"):]
        root = os.path.join(recy, d)
        for dirpath, _, filenames in os.walk(root):
            for fn in filenames:
                p = os.path.join(dirpath, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                rel = os.path.relpath(p, root)
                if kw and not all(k in rel.lower() for k in kw):
                    continue
                out.append({"rel": rel, "run_id": run8, "stash": p,
                            "size": st.st_size, "mtime": st.st_mtime})
    out.sort(key=lambda x: -x["mtime"])
    return out[:limit]


def list_recycled(task: dict, keyword: str = "",
                  limit: int = 1000) -> list[dict]:
    """回收站文件：镜像同步时源端已删除、保留在 .Recycle/<日期>_<runid8>/ 的文件。"""
    target = task["target"]
    recy = os.path.join(target, RECYCLE_DIR)
    if not os.path.isdir(recy):
        return []
    kw = [k.lower() for k in keyword.split() if k.strip()]
    out: list[dict] = []
    for d in os.listdir(recy):
        if d.startswith("_overwritten_") or d.startswith("_undo_") \
                or d.startswith("_pre_restore_"):
            continue
        root = os.path.join(recy, d)
        if not os.path.isdir(root):
            continue
        for dirpath, _, filenames in os.walk(root):
            for fn in filenames:
                p = os.path.join(dirpath, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                rel = os.path.relpath(p, root)
                if kw and not all(k in rel.lower() for k in kw):
                    continue
                out.append({"rel": rel, "stash": p, "bucket": d,
                            "size": st.st_size, "mtime": st.st_mtime})
    out.sort(key=lambda x: -x["mtime"])
    return out[:limit]


def _safe_rel(rel: str) -> str:
    """防止路径穿越（如 ../../）。"""
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or not parts:
        raise ValueError(f"非法相对路径: {rel}")
    return os.path.join(*parts)


def restore_items(task: dict, items: list[dict], dest_root: str | None = None,
                  token: CancelToken | None = None,
                  progress=None) -> dict:
    """还原文件列表。items: [{src: 备份中的文件绝对路径, rel: 相对路径}]。
    dest_root 为空 → 还原到任务目标目录的原位置（即“恢复被删/被改的文件”）；
    dest_root 指定 → 还原到该目录（保持相对路径结构）。
    目标已存在时先把现有文件存档到 .Recycle/_pre_restore_<ts>/（可找回）。
    返回 {restored, replaced_backup, failed:[{path,reason}], verify:...}
    """
    token = token or CancelToken()
    target = task["target"]
    dest_root = dest_root or target
    stamp = time.strftime("%Y%m%d_%H%M%S")
    pre_dir = os.path.join(target, RECYCLE_DIR, f"_pre_restore_{stamp}")
    restored = 0
    replaced = 0
    failed: list[dict] = []
    verified = 0
    for i, it in enumerate(items):
        token.check()
        src, rel = it["src"], it["rel"]
        try:
            rp = _safe_rel(rel)
            dst = os.path.join(dest_root, rp)
            if os.path.exists(src) and os.path.exists(dst) and \
                    os.path.normcase(os.path.abspath(src)) == \
                    os.path.normcase(os.path.abspath(dst)):
                restored += 1  # 源与目标为同一文件：无需操作，视为已还原
                verified += 1
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.exists(dst):
                pre = os.path.join(pre_dir, rp)
                os.makedirs(os.path.dirname(pre), exist_ok=True)
                os.replace(dst, pre)
                replaced += 1
            tmp = dst + TMP
            shutil.copy2(src, tmp)
            # 还原后校验：大小 + 哈希
            from .verify import sha256_file
            if os.path.getsize(tmp) != os.path.getsize(src) or \
                    sha256_file(tmp) != sha256_file(src):
                os.remove(tmp)
                raise IOError("还原后校验不一致")
            os.replace(tmp, dst)
            verified += 1
            restored += 1
        except Exception as e:  # noqa: BLE001
            from .errcodes import code_for_exception, tag
            failed.append({"path": rel, "reason": tag(code_for_exception(e), str(e))})
        if progress:
            progress({"done": i + 1, "total": len(items)})
    log.info("恢复完成: 成功 %d，替换前存档 %d，失败 %d",
             restored, replaced, len(failed))
    return {"restored": restored, "replaced_backup": replaced,
            "failed": failed, "verified": verified, "pre_restore_dir": pre_dir}
