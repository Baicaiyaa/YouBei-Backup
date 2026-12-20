# -*- coding: utf-8 -*-
"""玻璃弹窗基类：对对话框启用 DWM 实时模糊 + 半透明磨砂着色，
模糊强度独立于主界面（dialog_blur_strength），失败自动退回渐变底色。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QDialog

from . import winblur
from .theme import palette

_CONFIG = None


def set_config(cfg) -> None:
    global _CONFIG
    _CONFIG = cfg


def _cfg():
    return _CONFIG


class GlassDialog(QDialog):
    """带磨砂玻璃底色的对话框。子类正常使用 QDialog 布局即可。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("glassDialog")
        cfg = _cfg()
        if cfg is not None and cfg.get("dialog_blur", True):
            self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._glass_ok = False

    # 兼容旧调用：某些对话框内部用 .exec() 阻塞，showEvent 仍会触发
    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(25, self._setup_glass)

    def _setup_glass(self) -> None:
        cfg = _cfg()
        if cfg is None or not cfg.get("dialog_blur", True):
            self._glass_ok = False
            if self.testAttribute(Qt.WA_TranslucentBackground):
                self.setAttribute(Qt.WA_TranslucentBackground, False)
            self.update()
            return
        strength = max(0, min(100, int(cfg.get("dialog_blur_strength", 78))))
        pal = palette(cfg.get("theme", "mist"))
        try:
            hwnd = int(self.winId())
        except Exception:  # noqa: BLE001
            hwnd = 0
        ok = False
        if hwnd:
            # 取卡片基色作为着色（比主界面 tint 更实一点，保证弹窗可读）
            base = pal["card"]
            from .widgets import _rgba
            c = _rgba(base)
            c.setAlphaF(max(0.25, strength / 100 + 0.18))
            ok = winblur.enable_blur(hwnd, c.red(), c.green(), c.blue(),
                                     c.alpha(), acrylic=False)
        self._glass_ok = ok
        self.update()

    def refresh_glass(self) -> None:
        self._setup_glass()

    def paintEvent(self, _event):
        from .widgets import _rgba
        cfg = _cfg()
        pal = palette(cfg.get("theme", "mist") if cfg else "mist")
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = 14.0
        if self._glass_ok:
            strength = (int(cfg.get("dialog_blur_strength", 78)) / 100
                        if cfg else 0.78)
            fill = _rgba(pal["card"])
            fill.setAlphaF(max(0.35, min(0.95, strength + 0.15)))
            p.setPen(QPen(_rgba(pal["glass_hi"]), 1))
            p.setBrush(fill)
            p.drawRoundedRect(rect, radius, radius)
        else:
            g = QLinearGradient(0, 0, self.width(), self.height())
            g.setColorAt(0, QColor(pal["bg"]))
            g.setColorAt(0.6, QColor(pal["bg2"]))
            g.setColorAt(1, QColor(pal["bg3"]))
            p.setPen(QPen(_rgba(pal["border_soft"]), 1))
            p.setBrush(g)
            p.drawRoundedRect(rect, radius, radius)
        p.end()
