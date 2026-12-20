# -*- coding: utf-8 -*-
"""备份前对比（只读）：对比源目录与基准库，列出本次「会新增 / 会修改 / 首次采纳 /
未变化 / 将回收（全量镜像）/ 源端已删除但保留（增量）」的文件与数据量。

判定规则与引擎计划完全一致（大小 + 修改时间，FAT/手机端保留 2 秒时间容差），
本模块只读取，不创建目录、不写任何文件、不改基准库。
"""
from __future__ import annotations

import os

from .engine import CancelToken, LocalProvider

# 动作 → 中文标签（供界面与日志统一使用）
ACTION_LABELS = {
    "new": "新增",
    "modified": "修改",
    "same": "未变化",
    "adopt": "采纳已有",
    "remove": "将回收",
    "kept": "保留不删",
}
# 需要用户确认执行的动作（可逐项取消）
ACTIONABLE = ("new", "modified", "remove")
_SORT_ORDER = {"new": 0, "modified": 1, "remove": 2, "adopt": 3, "kept": 4}


def make_provider(task: dict):
    """按任务类型创建只读文件源（与执行引擎一致）。"""
    if task.get("type") == "adb":
        from .adb import AdbProvider
        return AdbProvider(task["source"], serial=task.get("serial") or None)
    return LocalProvider(task["source"])


def time_changed(old_mtime: float, mtime: float) -> bool:
    """修改时间是否变化：FAT/手机类偶数整秒时间保留 2 秒容差，NTFS 精确比较。"""
    fat_like = float(old_mtime).is_integer() and int(old_mtime) % 2 == 0
    return abs(old_mtime - mtime) > 2 if fat_like else old_mtime != mtime


def compare_task(task: dict, manifest, token: CancelToken | None = None,
                 progress=None) -> dict:
    """只读对比单个任务。返回 {"summary": {...}, "entries": [...]}。

    entries 仅包含需要关注的动作（不含未变化文件）；summary 含全部计数。
    """
    token = token or CancelToken()
    provider = make_provider(task)
    filters = task.get("filters", {})
    src = provider.list_files(filters, token, progress)
    token.check()
    # 源根校验：本地源必须存在；手机源在 exists() 内触发设备/授权/路径明确提示
    if getattr(provider, "is_local", False):
        if not provider.exists():
            raise FileNotFoundError(f"源目录不存在：{task.get('source')}")
    else:
        provider.exists()
    old = manifest.all_files(task["id"])
    mode = task.get("mode", "incremental")
    target = os.path.abspath(task["target"])
    retention = int(task.get("recycle_retention_days", 30))

    entries: list[dict] = []
    counts = {"new": 0, "modified": 0, "same": 0, "adopt": 0,
              "remove": 0, "kept": 0}
    bytes_new = 0

    for rel, (size, mtime) in src.items():
        token.check()
        rec = old.get(rel)
        if rec is None:
            # 首次记录：目标已有同名同大小文件 → 采纳（不重复拷贝）
            dst = os.path.join(target, rel)
            adopted = False
            try:
                adopted = os.path.isfile(dst) and os.path.getsize(dst) == size
            except OSError:
                adopted = False
            if adopted:
                counts["adopt"] += 1
                entries.append({
                    "rel": rel, "action": "adopt", "size": size,
                    "old_size": None,
                    "reason": "目标已有同名同大小文件，首次采纳（不重复拷贝）",
                })
            else:
                counts["new"] += 1
                bytes_new += size
                entries.append({
                    "rel": rel, "action": "new", "size": size,
                    "old_size": None, "reason": "新增文件，将备份",
                })
        else:
            old_size, old_mtime, _ = rec
            if old_size != size:
                counts["modified"] += 1
                bytes_new += size
                entries.append({
                    "rel": rel, "action": "modified", "size": size,
                    "old_size": old_size,
                    "reason": f"大小变化（{old_size} → {size} 字节），"
                              "将覆盖并保留旧版本",
                })
            elif time_changed(old_mtime, mtime):
                counts["modified"] += 1
                bytes_new += size
                entries.append({
                    "rel": rel, "action": "modified", "size": size,
                    "old_size": old_size,
                    "reason": "修改时间变化，将覆盖并保留旧版本",
                })
            else:
                counts["same"] += 1

    for rel, (old_size, _old_mtime, _sha) in old.items():
        if rel in src:
            continue
        if mode == "mirror":
            counts["remove"] += 1
            entries.append({
                "rel": rel, "action": "remove", "size": old_size,
                "old_size": None,
                "reason": f"源端已删除 → 全量镜像将移入回收站（保留 {retention} 天可找回）",
            })
        else:
            counts["kept"] += 1
            entries.append({
                "rel": rel, "action": "kept", "size": old_size,
                "old_size": None,
                "reason": "源端已删除 → 增量模式保留不删",
            })

    entries.sort(key=lambda e: (_SORT_ORDER.get(e["action"], 9), e["rel"]))
    has_changes = bool(counts["new"] or counts["modified"] or counts["remove"])
    summary = {
        **counts,
        "bytes": bytes_new,
        "mode": mode,
        "total_source": len(src),
        "total_recorded": len(old),
        "has_changes": has_changes,
    }
    return {"summary": summary, "entries": entries}


def summary_text(summary: dict) -> str:
    """把对比摘要渲染成一行中文（界面与日志通用）。"""
    mode = "全量镜像（完全一致）" if summary.get("mode") == "mirror" else "增量备份（只增不删）"
    parts = [f"模式：{mode}",
             f"新增 {summary.get('new', 0)}",
             f"修改 {summary.get('modified', 0)}"]
    if summary.get("mode") == "mirror":
        parts.append(f"将回收 {summary.get('remove', 0)}")
    elif summary.get("kept"):
        parts.append(f"保留不删 {summary.get('kept', 0)}")
    if summary.get("adopt"):
        parts.append(f"采纳已有 {summary.get('adopt', 0)}")
    parts.append(f"未变化 {summary.get('same', 0)}")
    parts.append(f"需传输 {summary.get('bytes', 0) / 1024**2:.1f}MB")
    return " · ".join(parts)
