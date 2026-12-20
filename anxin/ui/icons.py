# -*- coding: utf-8 -*-
"""统一线性矢量导航图标：全部由 QPainter 自绘，同一线宽/圆角/20px 画布，
视觉大小与基线一致（替代原先风格各异的 Unicode 符号）。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

_S = 20.0      # 画布逻辑尺寸
_LW = 1.7      # 统一线宽
_PAD = 3.2     # 统一内边距（保证视觉重量一致）


def _pen(color: QColor) -> QPen:
    pen = QPen(color, _LW, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    return pen


def _draw(name: str, color: QColor) -> QPixmap:
    dpr = 2.0  # 2x 超采样保证高清屏锐利
    pm = QPixmap(int(_S * dpr), int(_S * dpr))
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(dpr, dpr)
    pen = _pen(color)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    a, b = _PAD, _S - _PAD

    if name == "dashboard":
        # 四宫格圆角方块
        gap = 2.0
        w = (b - a - gap) / 2
        for x, y in ((a, a), (a + w + gap, a), (a, a + w + gap),
                     (a + w + gap, a + w + gap)):
            p.drawRoundedRect(QRectF(x, y, w, w), 1.6, 1.6)
    elif name == "tasks":
        # 清单：三条横线 + 前置要点
        for i, y in enumerate((a + 2.2, _S / 2, b - 2.2)):
            p.drawPoint(QPointF(a + 1.4, y))
            p.setBrush(color)
            p.drawEllipse(QPointF(a + 1.4, y), 1.15, 1.15)
            p.setBrush(Qt.NoBrush)
            p.drawLine(QPointF(a + 5, y), QPointF(b, y))
    elif name == "restore":
        # 逆时针回转箭头
        r = (b - a) / 2 - 0.6
        c = QPointF(_S / 2, _S / 2)
        rect = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
        # 自 60° 逆时针画 300°
        p.drawArc(rect, 90, 285)
        # 箭头（位于左侧开口处）
        tip = QPointF(a + 0.4, _S / 2 - r * 0.62)
        y = _S / 2 - r * 0.62
        p.drawLine(QPointF(a + 0.4, y - 3.0), QPointF(a + 0.4, y + 2.6))
        p.drawLine(QPointF(a + 0.4, y - 3.0), QPointF(a + 3.4, y - 2.4))
    elif name == "logs":
        # 文档 + 文本行
        p.drawRoundedRect(QRectF(a + 1.2, a - 0.4, b - a - 2.4, b - a + 0.8),
                          2.2, 2.2)
        for y in (a + 4.2, _S / 2 + 0.4, b - 3.2):
            p.drawLine(QPointF(a + 4.6, y), QPointF(b - 4.2, y))
    elif name == "dedup":
        # 两个相互叠合的圆角方框
        s = 8.2
        p.drawRoundedRect(QRectF(a, a, s, s), 2.0, 2.0)
        p.drawRoundedRect(QRectF(b - s, b - s, s, s), 2.0, 2.0)
    elif name == "search":
        # 放大镜
        c = QPointF(_S * 0.44, _S * 0.44)
        r = 5.0
        p.drawEllipse(c, r, r)
        p.drawLine(QPointF(c.x() + r * 0.72, c.y() + r * 0.72),
                   QPointF(b - 0.4, b - 0.4))
    elif name == "repair":
        # 扳手：斜柄 + 开口扳头
        p.drawLine(QPointF(a + 3.4, b - 1.6), QPointF(_S - 7.0, 7.0))
        head = QPointF(_S - 6.2, 6.2)
        p.drawArc(QRectF(head.x() - 3.6, head.y() - 3.6, 7.2, 7.2),
                  40 * 16, 250 * 16)  # 左侧留缺口
    elif name == "settings":
        # 三根滑杆（均衡器式设置）
        for y, kx in ((a + 2.4, b - 4.2), (_S / 2, a + 4.4), (b - 2.4, _S - 7.0)):
            p.drawLine(QPointF(a, y), QPointF(b, y))
            p.setBrush(color)
            p.drawEllipse(QPointF(kx, y), 1.9, 1.9)
            p.setBrush(Qt.NoBrush)
    p.end()
    return pm


def nav_icon(name: str, normal: str | QColor, active: str | QColor,
             size: int = 20) -> QIcon:
    """生成支持 Normal/Active 与 On/Off 状态的导航图标。"""
    c_n = QColor(normal) if not isinstance(normal, QColor) else normal
    c_a = QColor(active) if not isinstance(active, QColor) else active
    icon = QIcon()
    off = _draw(name, c_n)
    on = _draw(name, c_a)
    icon.addPixmap(off, QIcon.Normal, QIcon.Off)
    icon.addPixmap(on, QIcon.Normal, QIcon.On)
    icon.addPixmap(off, QIcon.Active, QIcon.Off)
    icon.addPixmap(on, QIcon.Active, QIcon.On)
    return icon


def brand_pixmap(size: int = 40, c1: str = "#0a84ff", c2: str = "#5e5ce6") -> QPixmap:
    """应用图标（安全渲染，不会裁字）：
    iOS 风格渐变圆角方块 + 顶部柔光高光 + 精确居中的白色「安」。
    4x 超采样绘制后缩放，返回带 DPR=2 的清晰位图（逻辑尺寸 = size）。"""
    from PySide6.QtGui import QFont, QFontMetricsF, QLinearGradient, QRadialGradient
    ss = 4                              # 超采样倍数
    canvas = size * ss                  # 逻辑画布
    big = QPixmap(canvas, canvas)
    big.fill(Qt.transparent)
    p = QPainter(big)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)

    r = canvas * 0.265
    g = QLinearGradient(0, 0, canvas, canvas)
    g.setColorAt(0.0, QColor(c1).lighter(112))
    g.setColorAt(0.55, QColor(c1))
    g.setColorAt(1.0, QColor(c2))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(QRectF(0, 0, canvas, canvas), r, r)

    # 顶部柔光（iOS 图标质感）
    hl = QRadialGradient(QPointF(canvas * 0.30, canvas * 0.12), canvas * 0.85)
    hl.setColorAt(0.0, QColor(255, 255, 255, 70))
    hl.setColorAt(0.55, QColor(255, 255, 255, 14))
    hl.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setBrush(hl)
    p.drawRoundedRect(QRectF(0, 0, canvas, canvas), r, r)
    # 内描边高光
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 60), canvas * 0.012))
    p.drawRoundedRect(QRectF(canvas * 0.018, canvas * 0.018,
                             canvas * 0.964, canvas * 0.964),
                      r * 0.94, r * 0.94)

    # 白色「安」：用 AlignCenter 在整块画布上精确居中（不依赖 boundingRect 的 origin）
    f = QFont("Microsoft YaHei UI")
    f.setBold(True)
    f.setPixelSize(int(canvas * 0.50))
    p.setFont(f)
    text_rect = QRectF(0, -canvas * 0.012, canvas, canvas)   # 轻微光学上移
    p.setPen(QColor(15, 35, 110, 60))                         # 柔和投影
    p.drawText(text_rect.translated(0, canvas * 0.012),
               Qt.AlignCenter, "安")
    p.setPen(QColor("#ffffff"))
    p.drawText(text_rect, Qt.AlignCenter, "安")
    p.end()

    out_px = size * 2
    out = big.scaled(out_px, out_px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    out.setDevicePixelRatio(2.0)
    return out


def brand_icon(size: int = 64) -> QIcon:
    """多尺寸窗口/任务栏图标（16~256，按需缩放渲染，避免模糊或裁切）。"""
    icon = QIcon()
    for px in (16, 24, 32, 48, 64, 128, 256):
        pm = brand_pixmap(px)
        pm.setDevicePixelRatio(1.0)   # QIcon 用物理像素
        icon.addPixmap(pm)
    return icon
