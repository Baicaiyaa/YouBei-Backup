# -*- coding: utf-8 -*-
"""一键修复向导：诊断常见问题并提供自动修复动作。
每项诊断返回 {id, name, ok, detail, fix(可选), fix_label}。
"""
from __future__ import annotations

import os
import shutil

from ..logutil import get_logger
from ..config import drive_alert_threshold
from . import adb as adb_mod

log = get_logger("repair")


def diagnose(tasks: list[dict]) -> list[dict]:
    """全面诊断。返回问题/状态列表，供 UI 展示与执行修复。"""
    results = []
    # 1. ADB
    adb_path = adb_mod.locate_adb()
    results.append({
        "id": "adb",
        "name": "ADB 工具",
        "ok": adb_path is not None,
        "detail": f"已定位: {adb_path}" if adb_path else "未找到 adb.exe",
        "fix_label": "自动下载 platform-tools" if not adb_path else None,
    })
    # 2. 手机连接 + 手机存储空间
    if adb_path:
        devices = adb_mod.list_devices(adb_path)
        results.append({
            "id": "device",
            "name": "手机连接",
            "ok": len(devices) > 0,
            "detail": (f"已连接 {len(devices)} 台: "
                       + ", ".join(d["model"] or d["serial"] for d in devices))
                      if devices else "未检测到已授权设备（断连后若在充电，"
                      "请在手机通知栏选择「传输文件」模式）",
        })
        if devices:
            try:
                raw = adb_mod._run(
                    adb_path, ["shell", "df -k /data 2>/dev/null | tail -1"],
                    timeout=15)
                parts = raw.stdout.decode("utf-8", "replace").split()
                # 常见列：Filesystem 1K-blocks Used Available Use% Mounted
                nums = [int(x) for x in parts if x.isdigit()]
                if len(nums) >= 3:
                    total, avail = nums[0] * 1024, nums[-2] * 1024 if len(nums) >= 5 else nums[2] * 1024
                    results.append({
                        "id": "phone_storage", "name": "手机存储空间",
                        "ok": avail > 5 * 1024**3,
                        "detail": f"可用 {avail / 1024**3:.1f}GB / 共 {total / 1024**3:.1f}GB",
                    })
            except Exception:
                pass
    # 3. 任务路径
    for t in tasks:
        if t["type"] == "local" and not os.path.isdir(t["source"]):
            results.append({
                "id": f"src_{t['id']}", "name": f"任务「{t['name']}」源路径",
                "ok": False, "detail": f"源目录不存在: {t['source']}",
            })
        drive = os.path.splitdrive(t["target"])[0] + "\\"
        if not os.path.exists(drive):
            results.append({
                "id": f"drv_{t['id']}", "name": f"任务「{t['name']}」目标盘",
                "ok": False, "detail": f"目标盘符不存在: {drive}",
            })
    # 4. 旧脚本 adb 位置提醒（非问题，仅信息）
    if adb_path and os.path.normcase(os.path.dirname(adb_path)) == os.path.normcase(r"E:\Beifen_phone"):
        results.append({
            "id": "adb_legacy", "name": "ADB 位置",
            "ok": True,
            "detail": f"使用旧脚本目录中的 ADB：{adb_path}（可正常使用）",
        })
    # 5. 磁盘空间
    drives = sorted({os.path.splitdrive(t["target"])[0]
                     for t in tasks if t.get("target")})
    for d in drives:
        try:
            usage = shutil.disk_usage(d + "\\")
        except OSError:
            continue
        threshold = drive_alert_threshold(d, usage.total)
        ok = usage.free >= threshold
        results.append({
            "id": f"space_{d}", "name": f"磁盘 {d} 空间（当前任务目标盘）",
            "ok": ok,
            "detail": (f"剩余 {usage.free / 1024**3:.1f}GB / "
                       f"共 {usage.total / 1024**3:.1f}GB"
                       f"（预警阈值 {threshold / 1024**3:.1f}GB）"
                       + ("" if ok else "，低于预警阈值，建议清理空间")),
        })
    if not drives:
        results.append({
            "id": "space_none", "name": "磁盘空间", "ok": True,
            "detail": "当前没有配置备份目标盘（新建任务后会自动检测对应盘符）",
        })
    return results


def fix_adb(progress=None) -> str:
    """自动下载 platform-tools 到 D:\\AnXinBackup\\tools（或用户目录）。"""
    from ..config import _DATA_ROOT
    dest = os.path.join(_DATA_ROOT, "tools")
    path = adb_mod.download_platform_tools(dest, progress)
    log.info("ADB 修复完成: %s", path)
    return path
