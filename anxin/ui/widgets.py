# -*- coding: utf-8 -*-
"""可复用组件（v4.0 iOS 玻璃风）：渐变背景、磨砂卡片、动画数字、环形图、平滑进度条、任务卡。"""
from __future__ import annotations

from PySide6.QtCore import (Qt, QEasingCurve, QPointF, QPropertyAnimation,
                            QRectF, QVariantAnimation, Signal)
from PySide6.QtGui import (QColor, QLinearGradient, QPainter, QPen, QRadialGradient,
                           QBrush, QFont)
from PySide6.QtWidgets import (
    QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QProgressBar,
    QPushButton, QVBoxLayout, QWidget,
)

from .theme import palette, fmt_bytes


def _rgba(style: str, alpha: float | None = None) -> QColor:
    """把 'rgba(r,g,b,a)' / '#rrggbb' 解析为 QColor，可选覆盖 alpha。"""
    s = style.strip()
    if s.startswith("#"):
        c = QColor(s)
    else:
        try:
            nums = s[s.index("(") + 1:s.rindex(")")].split(",")
            r, g, b = (int(float(x)) for x in nums[:3])
            a = float(nums[3]) if len(nums) > 3 else 1.0
            c = QColor(r, g, b, int(a * 255))
        except Exception:  # noqa: BLE001
            c = QColor("#ffffff")
    if alpha is not None:
        c.setAlphaF(alpha)
    return c


class BackdropWidget(QWidget):
    """窗口底层：渐变 + 柔和彩色光斑（模拟磨砂玻璃后方的环境光）。
    开启实时模糊时只画一层半透明色调 tint，透出系统虚化后的桌面。"""

    def __init__(self, theme: str = "light", parent=None):
        super().__init__(parent)
        self._theme = theme
        self._blur_mode = False
        self._strength = 0.56  # 模糊强度 0-1（磨砂色调不透明度）

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def set_blur_mode(self, on: bool) -> None:
        self._blur_mode = on
        self.update()

    def set_blur_strength(self, strength: float) -> None:
        self._strength = max(0.0, min(1.0, strength))
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = palette(self._theme)
        w, h = self.width(), self.height()
        if self._blur_mode:
            # 实时模糊：系统已把窗口后方虚化，这里按模糊强度叠加磨砂色调
            base = _rgba(pal["tint"])
            base.setAlphaF(self._strength)
            p.fillRect(self.rect(), base)
            for color, cx, cy, rad in [
                (pal["blob1"], w * 0.16, h * 0.10, max(w, h) * 0.34),
                (pal["blob2"], w * 0.88, h * 0.16, max(w, h) * 0.30),
                (pal["blob3"], w * 0.78, h * 0.92, max(w, h) * 0.32),
            ]:
                c = _rgba(color)
                c.setAlphaF(c.alphaF() * 0.45)
                rg = QRadialGradient(QPointF(cx, cy), rad)
                rg.setColorAt(0.0, c)
                rg.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 0))
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(rg))
                p.drawEllipse(QPointF(cx, cy), rad, rad)
            p.end()
            return
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0, QColor(pal["bg"]))
        g.setColorAt(0.55, QColor(pal["bg2"]))
        g.setColorAt(1, QColor(pal["bg3"]))
        p.fillRect(self.rect(), g)
        blobs = [
            (pal["blob1"], w * 0.18, h * 0.12, max(w, h) * 0.42),
            (pal["blob2"], w * 0.86, h * 0.18, max(w, h) * 0.38),
            (pal["blob3"], w * 0.75, h * 0.90, max(w, h) * 0.40),
            (pal["blob4"], w * 0.10, h * 0.85, max(w, h) * 0.30),
        ]
        for color, cx, cy, rad in blobs:
            c = _rgba(color)
            rg = QRadialGradient(QPointF(cx, cy), rad)
            rg.setColorAt(0.0, c)
            rg.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(rg))
            p.drawEllipse(QPointF(cx, cy), rad, rad)
        p.end()


def apply_shadow(widget: QWidget, blur: int = 26, dy: int = 7,
                 theme: str = "light") -> None:
    """柔和投影（玻璃层次）。注意只应用于卡片级控件，避免大量小控件开销。"""
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(blur)
    eff.setOffset(0, dy)
    eff.setColor(_rgba(palette(theme)["shadow"]))
    widget.setGraphicsEffect(eff)


class Card(QFrame):
    def __init__(self, parent=None, shadow: bool = True):
        super().__init__(parent)
        self.setObjectName("card")
        if shadow:
            apply_shadow(self)


class StatCard(Card):
    """统计卡片：左侧内嵌圆角色条 + 标题 + 大数字（支持滚动动画）+ 副标题。
    色条通过 paintEvent 自绘在卡片圆角内部，不会超出边框。"""

    def __init__(self, title: str, value: str = "--", sub: str = "",
                 accent: str = "accent", parent=None):
        super().__init__(parent)
        self._accent = accent
        self._anim: QVariantAnimation | None = None
        self._cur_num = 0.0
        self._fmt = lambda v: f"{v:.0f}"
        body = QVBoxLayout(self)
        body.setContentsMargins(20, 14, 16, 14)
        body.setSpacing(4)
        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("muted")
        self.value_lbl = QLabel(value)
        self.value_lbl.setObjectName("big")
        self.sub_lbl = QLabel(sub)
        self.sub_lbl.setObjectName("tiny")
        body.addWidget(self.title_lbl)
        body.addWidget(self.value_lbl)
        body.addWidget(self.sub_lbl)

    def paintEvent(self, event):
        super().paintEvent(event)
        pal = palette("mist")
        # 使用当前主题的强调色（通过动态属性传入，见 set_accent_theme）
        from .theme import palette as _pal
        color = _pal(getattr(self, "_theme", "mist")).get(
            self._accent, _pal(getattr(self, "_theme", "mist"))["accent"])
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(_rgba(color))
        h = max(12, self.height() - 26)
        p.drawRoundedRect(QRectF(9, (self.height() - h) / 2, 4, h), 2, 2)
        p.end()

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def set_value(self, value: str, sub: str = "") -> None:
        self.value_lbl.setText(value)
        if sub:
            self.sub_lbl.setText(sub)

    def set_value_animated(self, num: float, fmt, sub: str = "",
                           duration: int = 480) -> None:
        """数字滚动动画（iOS 风格）。fmt: 数值 → 显示文本。"""
        self._fmt = fmt
        if self._anim is not None:
            self._anim.stop()
        start = self._cur_num
        if start == num:
            self.value_lbl.setText(fmt(num))
            if sub:
                self.sub_lbl.setText(sub)
            return
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(duration)
        anim.setEasingCurve(QEasingCurve.OutCubic)

        def on_val(t):
            v = start + (num - start) * float(t)
            self._cur_num = v
            self.value_lbl.setText(fmt(v))

        anim.valueChanged.connect(on_val)
        anim.finished.connect(lambda: setattr(self, "_cur_num", num))
        self._anim = anim
        anim.start()
        if sub:
            self.sub_lbl.setText(sub)


class SmoothProgressBar(QProgressBar):
    """数值变化平滑插值的进度条（避免跳变卡顿感）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRange(0, 100)
        self._anim = QPropertyAnimation(self, b"value", self)
        self._anim.setDuration(260)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def setValueSmooth(self, v: int) -> None:
        v = max(0, min(100, int(v)))
        if v == self.value():
            return
        self._anim.stop()
        self._anim.setStartValue(self.value())
        self._anim.setEndValue(v)
        self._anim.start()


class RingGauge(QWidget):
    """iOS「健身圆环」风格磁盘用量环：渐变描边 + 居中百分比 + 下方两行说明。"""

    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        self.label = label
        self.ratio = 0.0
        self.text = "--"
        self._theme = "light"
        self.setMinimumSize(170, 176)
        self.setMinimumHeight(176)
        self._display_ratio = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(600)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)

    def _on_anim(self, v):
        self._display_ratio = float(v)
        self.update()

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def set_data(self, ratio: float, text: str) -> None:
        self.ratio = max(0.0, min(1.0, ratio))
        self.text = text
        if not self.isVisible():
            self._display_ratio = self.ratio
        else:
            self._anim.stop()
            self._anim.setStartValue(self._display_ratio)
            self._anim.setEndValue(self.ratio)
            self._anim.start()
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = palette(self._theme)
        w, h = self.width(), self.height()
        side = min(w - 16, h - 74, 110)
        ring_w = 11
        rect = QRectF((w - side) / 2, 6, side, side)
        inner = rect.adjusted(ring_w, ring_w, -ring_w, -ring_w)

        pen_bg = QPen(_rgba(pal["border_soft"]), ring_w, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen_bg)
        p.drawArc(inner, 0, 360 * 16)

        color = _rgba(pal["ok"])
        if self.ratio > 0.92:
            color = _rgba(pal["err"])
        elif self.ratio > 0.85:
            color = _rgba(pal["warn"])
        pen_fg = QPen(color, ring_w, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen_fg)
        p.drawArc(inner, 90 * 16, int(-360 * 16 * self._display_ratio))

        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(max(15, int(side * 0.2)))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(pal["text"]))
        p.drawText(rect, Qt.AlignCenter, f"{int(self._display_ratio * 100)}%")

        f2 = QFont("Microsoft YaHei UI")
        f2.setPixelSize(13)
        f2.setBold(True)
        p.setFont(f2)
        p.setPen(QColor(pal["text"]))
        y = rect.bottom() + 12
        p.drawText(QRectF(0, y, w, 20), Qt.AlignCenter, self.label)

        f3 = QFont("Microsoft YaHei UI")
        f3.setPixelSize(12)
        p.setFont(f3)
        p.setPen(QColor(pal["text2"]))
        p.drawText(QRectF(0, y + 20, w, 20), Qt.AlignCenter, self.text)
        p.end()


class TaskCard(Card):
    """任务卡片。"""

    run_clicked = Signal(str)
    edit_clicked = Signal(str)
    toggle_clicked = Signal(str, bool)
    delete_clicked = Signal(str)
    pause_clicked = Signal(str, bool)
    cancel_clicked = Signal(str)

    def __init__(self, task: dict, theme: str = "light", parent=None):
        super().__init__(parent)
        self.task = task
        self.theme = theme
        self._paused = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(7)

        top = QHBoxLayout()
        self.dot = QLabel("●")
        self._set_dot("warn" if not task.get("enabled") else "ok")
        self.name_lbl = QLabel(task["name"])
        self.name_lbl.setObjectName("cardTitle")
        self.state_lbl = QLabel("")
        self.state_lbl.setObjectName("muted")
        top.addWidget(self.dot)
        top.addWidget(self.name_lbl, 1)
        top.addWidget(self.state_lbl)
        lay.addLayout(top)

        arrow = "  →  "
        src = task.get("source", "")
        dst = task.get("target", "")
        full = f"{src}{arrow}{dst}"
        self.path_lbl = QLabel(full)
        self.path_lbl.setObjectName("muted")
        self.path_lbl.setToolTip(full)
        self.path_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.path_lbl)

        meta = ("模式: 全量镜像（完全一致）" if task.get('mode') == 'mirror'
                else "模式: 增量（只增不删）")
        meta += f"   ·   复核: {'数量+大小' if task.get('verify_level') == 'basic' else ('抽样哈希' if task.get('verify_level') == 'sample' else '全量哈希')}"
        if task.get("dry_run"):
            meta += "   ·   [试运行]"
        sched = task.get("schedule", {})
        meta += f"   ·   调度: {_sched_text(sched)}"
        self.meta_lbl = QLabel(meta)
        self.meta_lbl.setObjectName("tiny")
        lay.addWidget(self.meta_lbl)

        self.progress = SmoothProgressBar()
        self.progress.setValue(0)
        self.progress.setVisible(False)
        lay.addWidget(self.progress)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.run_btn = QPushButton("立即执行")
        self.pause_btn = QPushButton("暂停")
        self.pause_btn.setObjectName("secondary")
        self.pause_btn.setVisible(False)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setObjectName("secondary")
        self.cancel_btn.setVisible(False)
        self.edit_btn = QPushButton("编辑")
        self.edit_btn.setObjectName("secondary")
        self.toggle_btn = QPushButton("禁用" if task.get("enabled") else "启用")
        self.toggle_btn.setObjectName("secondary")
        self.del_btn = QPushButton("删除")
        self.del_btn.setObjectName("danger")
        for b in (self.run_btn, self.pause_btn, self.cancel_btn,
                  self.edit_btn, self.toggle_btn, self.del_btn):
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)

        tid = task["id"]
        self.run_btn.clicked.connect(lambda: self.run_clicked.emit(tid))
        self.edit_btn.clicked.connect(lambda: self.edit_clicked.emit(tid))
        self.toggle_btn.clicked.connect(
            lambda: self.toggle_clicked.emit(tid, not task.get("enabled")))
        self.del_btn.clicked.connect(lambda: self.delete_clicked.emit(tid))
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.cancel_btn.clicked.connect(lambda: self.cancel_clicked.emit(tid))

    def _toggle_pause(self):
        self._paused = not self._paused
        self.pause_btn.setText("继续" if self._paused else "暂停")
        self.pause_clicked.emit(self.task["id"], self._paused)

    def _set_dot(self, color_key: str):
        color = palette(self.theme)[color_key]
        self.dot.setStyleSheet(f"color: {color}; font-size: 14px;")

    def set_running(self, running: bool) -> None:
        self.progress.setVisible(running)
        self.pause_btn.setVisible(running)
        self.cancel_btn.setVisible(running)
        self.run_btn.setEnabled(not running)
        self.state_lbl.setText("执行中" if running else "")
        self._set_dot("accent" if running else
                      ("ok" if self.task.get("enabled") else "warn"))

    def set_queued(self, position: int) -> None:
        if position > 0:
            self.state_lbl.setText(f"排队中 · 第 {position} 位")
            self._set_dot("warn")
            self.run_btn.setEnabled(False)
            self.cancel_btn.setVisible(True)
        else:
            self.run_btn.setEnabled(True)
            self.cancel_btn.setVisible(False)
            self._set_dot("ok" if self.task.get("enabled") else "warn")
            self.state_lbl.setText("")

    def set_progress(self, percent: float, text: str = "") -> None:
        self.progress.setValueSmooth(int(percent))
        if text:
            self.state_lbl.setText(text)

    def set_result(self, ok: bool, text: str) -> None:
        self._set_dot("ok" if ok else "err")
        self.state_lbl.setText(text)


def _sched_text(sched: dict) -> str:
    t = sched.get("type", "manual")
    if t == "manual":
        return "手动"
    if t == "interval":
        return f"每 {sched.get('hours', 24)} 小时"
    if t == "interval_min":
        return f"每 {sched.get('minutes', 30)} 分钟"
    hm = f"{int(sched.get('hour', 3)):02d}:{int(sched.get('minute', 0)):02d}"
    if t == "daily":
        return f"每天 {hm}"
    if t == "weekly":
        days = "一二三四五六日"
        return f"每周{days[int(sched.get('weekday', 0))]} {hm}"
    if t == "monthly":
        return f"每月 {int(sched.get('day', 1))} 日 {hm}"
    return "手动"
