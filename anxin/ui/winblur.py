# -*- coding: utf-8 -*-
"""Windows 原生实时模糊：通过未公开的 SetWindowCompositionAttribute
启用 DWM 毛玻璃（Acrylic / Blur-behind），实现“透出桌面并实时虚化”的效果。
失败时静默返回 False（调用方退回自绘渐变背景）。"""
from __future__ import annotations

import ctypes
import os
import sys

from ..logutil import get_logger

log = get_logger("winblur")

WCA_ACCENT_POLICY = 19
ACCENT_DISABLED = 0
ACCENT_ENABLE_BLURBEHIND = 3          # 实时糊化（流畅，Win10 1803+ 可用）
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4   # 亚克力（带噪点，部分机器拖动有延迟）


class _AccentPolicy(ctypes.Structure):
    _fields_ = [("AccentState", ctypes.c_uint),
                ("AccentFlags", ctypes.c_uint),
                ("GradientColor", ctypes.c_uint),
                ("AnimationId", ctypes.c_uint)]


class _WindowCompositionAttributeData(ctypes.Structure):
    _fields_ = [("Attribute", ctypes.c_uint),
                ("Data", ctypes.c_void_p),
                ("SizeOfData", ctypes.c_size_t)]


def _set_accent(hwnd: int, state: int, abgr: int = 0) -> bool:
    if os.name != "nt" or not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        fn = user32.SetWindowCompositionAttribute
        fn.argtypes = [ctypes.c_void_p,
                       ctypes.POINTER(_WindowCompositionAttributeData)]
        fn.restype = ctypes.c_int
        accent = _AccentPolicy()
        accent.AccentState = state
        accent.AccentFlags = 2 if state else 0
        accent.GradientColor = abgr
        accent.AnimationId = 0
        data = _WindowCompositionAttributeData()
        data.Attribute = WCA_ACCENT_POLICY
        data.Data = ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p)
        data.SizeOfData = ctypes.sizeof(accent)
        ok = fn(ctypes.c_void_p(hwnd), ctypes.byref(data))
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        log.debug("SetWindowCompositionAttribute 失败: %s", e)
        return False


def enable_blur(hwnd: int, r: int = 245, g: int = 248, b: int = 255,
                a: int = 0x66, acrylic: bool = False) -> bool:
    """对窗口启用实时模糊。r,g,b,a 为叠加色调（0-255）。返回是否成功。"""
    abgr = (a << 24) | (b << 16) | (g << 8) | r
    state = ACCENT_ENABLE_ACRYLICBLURBEHIND if acrylic else ACCENT_ENABLE_BLURBEHIND
    ok = _set_accent(hwnd, state, abgr)
    if ok:
        log.info("实时模糊已启用 (%s)", "acrylic" if acrylic else "blur")
    return ok


def disable_blur(hwnd: int) -> None:
    _set_accent(hwnd, ACCENT_DISABLED, 0)
