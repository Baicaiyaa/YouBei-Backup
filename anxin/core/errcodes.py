# -*- coding: utf-8 -*-
"""错误代码体系：每个失败都带可检索代码 [AX-xxxx]，
代码对应 原因分析 + 处理建议，供诊断报告与界面展示。"""
from __future__ import annotations

import re

CODES: dict[str, dict] = {
    "AX-1001": {"title": "源文件不存在",
                "cause": "扫描后到传输前源文件被移动/删除，或手机端路径变了",
                "fix": "确认文件是否仍在；重新执行任务（支持断点续传）；检查排除规则"},
    "AX-1002": {"title": "权限不足",
                "cause": "目标目录/文件被占用或无写权限，或需要管理员权限",
                "fix": "关闭占用文件的程序；以管理员身份运行；更换目标目录"},
    "AX-1003": {"title": "磁盘空间不足",
                "cause": "目标盘剩余空间低于本次所需（含 5% 安全余量）",
                "fix": "用「重复文件」清理；清空回收站；更换或扩容目标盘"},
    "AX-1004": {"title": "传输不完整",
                "cause": "文件大小与源不一致，可能是传输中断、线缆松动或设备休眠",
                "fix": "保持手机亮屏；重新插拔数据线；重新执行（断点续传自动跳过已完成）"},
    "AX-1005": {"title": "手机传输中断 / ADB 异常",
                "cause": "adb pull 失败：数据线松动、手机进入充电模式或设备离线",
                "fix": "在手机通知栏点「正在通过 USB 充电」→ 选择「传输文件」；重新插拔线缆后重试"},
    "AX-1006": {"title": "手机未授权 USB 调试",
                "cause": "手机未点「允许 USB 调试」，或开发者选项未开启调试",
                "fix": "解锁手机，在弹窗点「允许」；若无弹窗请拔插数据线或重新打开 USB 调试"},
    "AX-1007": {"title": "设备离线（自动重连未成功）",
                "cause": "手机休眠、线缆松动或驱动异常导致 ADB 离线",
                "fix": "点亮手机屏幕；切换一次 USB 模式；在修复向导查看设备状态"},
    "AX-1008": {"title": "文件名或路径不合法",
                "cause": "文件名含 Windows 非法字符（: * ? \" < > |）或路径过长",
                "fix": "在源端重命名该文件；或调整目标目录层级"},
    "AX-1009": {"title": "操作超时",
                "cause": "手机休眠/线缆断开导致 adb shell 超时，或大目录扫描超时",
                "fix": "保持手机亮屏并直连 USB 口；缩小单次任务范围后重试"},
    "AX-1010": {"title": "复核哈希不一致",
                "cause": "文件传输后内容校验不一致（传输损坏或磁盘坏块）",
                "fix": "重试该文件；若持续失败，检查源文件是否损坏及目标盘健康状态"},
    "AX-1011": {"title": "预检失败（路径/设备/空间）",
                "cause": "源目录、目标盘、手机连接或磁盘空间不满足执行条件",
                "fix": "按提示检查修复向导；确认源路径存在且手机已连接"},
    "AX-1012": {"title": "源与目标目录重叠",
                "cause": "任务的源目录与目标目录为同一处或互相包含，存在覆盖风险",
                "fix": "修改目标路径为独立目录后重试"},
    "AX-1013": {"title": "还原失败",
                "cause": "还原时源文件缺失、目标被占用或路径非法",
                "fix": "确认源备份文件仍在（回收站保留期内）；关闭占用程序后重试"},
    "AX-9999": {"title": "未知错误",
                "cause": "未归类的异常，需结合诊断报告上下文分析",
                "fix": "导出诊断报告发送给作者定位；先尝试重新执行任务"},
}

_CODE_RE = re.compile(r"AX-\d{4}")


def tag(code: str, message: str) -> str:
    """给消息追加错误代码标记。"""
    if code in message:
        return message
    return f"{message} [错误代码 {code}]"


def extract_codes(texts) -> list[str]:
    """从文本集合中提取去重后的错误代码（保持出现顺序）。"""
    seen: list[str] = []
    for t in texts:
        for c in _CODE_RE.findall(str(t or "")):
            if c in CODES and c not in seen:
                seen.append(c)
    return seen


def explain(code: str) -> dict | None:
    info = CODES.get(code)
    if not info:
        return None
    return {"code": code, **info}


def code_for_exception(exc: BaseException) -> str:
    """异常 → 错误代码（与 engine.classify_error 对应）。"""
    name = type(exc).__name__
    text = str(exc)
    if isinstance(exc, FileNotFoundError):
        return "AX-1001"
    if isinstance(exc, PermissionError):
        return "AX-1002"
    if isinstance(exc, TimeoutError) or "timed out" in text.lower():
        return "AX-1009"
    if isinstance(exc, InterruptedError):
        return "AX-9999"
    if isinstance(exc, OSError):
        if getattr(exc, "errno", None) in (28, 112):
            return "AX-1003"
        if getattr(exc, "errno", None) in (123, 267):
            return "AX-1008"
        if "adb pull" in text:
            return "AX-1005"
    if "大小不一致" in text:
        return "AX-1004"
    return "AX-9999"
