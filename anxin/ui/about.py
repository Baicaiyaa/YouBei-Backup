# -*- coding: utf-8 -*-
"""「关于作者」居中弹窗：B站 / 网易云音乐 / QQ 各自可点击打开，也可复制 ID。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)

from .. import (AUTHOR, AUTHOR_BILI_UID, AUTHOR_BILI_URL, AUTHOR_NETEASE_ID,
                AUTHOR_NETEASE_URL, AUTHOR_QQ, AUTHOR_QQ_URL, __version__)
from .glass import GlassDialog
from .icons import brand_pixmap


class AboutDialog(GlassDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("关于作者")
        self.setMinimumWidth(460)
        self.setModal(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 26, 30, 22)
        lay.setSpacing(10)

        logo = QLabel()
        logo.setPixmap(brand_pixmap(68))
        logo.setAlignment(Qt.AlignCenter)
        lay.addWidget(logo)

        title = QLabel("有备")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 22px; font-weight: 800;")
        lay.addWidget(title)

        sub = QLabel(f"v{__version__} · 稳定 · 可靠 · 二次复核")
        sub.setAlignment(Qt.AlignCenter)
        sub.setObjectName("tiny")
        lay.addWidget(sub)

        author = QLabel(f"作者：<b>{AUTHOR}</b>")
        author.setAlignment(Qt.AlignCenter)
        author.setStyleSheet("font-size: 15px;")
        lay.addWidget(author)

        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        lay.addWidget(sep)

        tip = QLabel("联系方式（点击按钮打开 / 复制）：")
        tip.setObjectName("muted")
        lay.addWidget(tip)

        # 三行：图标徽标 + 名称/ID + 打开 + 复制
        lay.addLayout(self._link_row(
            "哔", "#fb7299", "哔哩哔哩",
            f"@{AUTHOR} · UID {AUTHOR_BILI_UID}", AUTHOR_BILI_URL,
            AUTHOR_BILI_URL, AUTHOR_BILI_UID))
        lay.addLayout(self._link_row(
            "云", "#ff3a3a", "网易云音乐",
            f"ID {AUTHOR_NETEASE_ID}", AUTHOR_NETEASE_URL,
            AUTHOR_NETEASE_URL, AUTHOR_NETEASE_ID))
        lay.addLayout(self._link_row(
            "Q", "#12b7f5", "QQ",
            AUTHOR_QQ, AUTHOR_QQ_URL, AUTHOR_QQ, AUTHOR_QQ))

        note = QLabel("作者信息已在代码、配置、界面多处固化，请勿篡改。\n"
                      "程序遇到问题？到「执行日志」右上角导出诊断报告发给作者。")
        note.setObjectName("tiny")
        note.setAlignment(Qt.AlignCenter)
        note.setWordWrap(True)
        lay.addWidget(note)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        close_row.addStretch(1)
        lay.addLayout(close_row)

    def _link_row(self, badge: str, color: str, name: str, detail: str,
                  open_url: str, copy_text: str, _unused=None) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        b = QLabel(badge)
        b.setFixedSize(34, 34)
        b.setAlignment(Qt.AlignCenter)
        b.setStyleSheet(
            f"background: {color}; color: #fff; border-radius: 10px;"
            "font-weight: 800; font-size: 16px;")
        row.addWidget(b)
        info = QVBoxLayout()
        info.setSpacing(0)
        n = QLabel(name)
        n.setStyleSheet("font-weight: 700;")
        d = QLabel(detail)
        d.setObjectName("tiny")
        d.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info.addWidget(n)
        info.addWidget(d)
        row.addLayout(info, 1)
        open_btn = QPushButton("打开")
        open_btn.setFixedWidth(78)
        open_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(open_url)))
        row.addWidget(open_btn)
        cp_btn = QPushButton("复制ID")
        cp_btn.setObjectName("secondary")
        cp_btn.setFixedWidth(78)
        cp_btn.clicked.connect(lambda: self._copy(copy_text))
        row.addWidget(cp_btn)
        return row

    def _copy(self, text: str) -> None:
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(text)

    def exec_centered(self) -> None:
        """相对主窗口居中弹出（固定宽度 + 限制在屏幕可用区域内）。"""
        self.setFixedWidth(480)
        self.adjustSize()
        self.layout().activate()
        parent = self.parent()
        screen = parent.screen() if parent is not None else None
        avail = screen.availableGeometry() if screen is not None else None
        if parent is not None:
            geo = parent.frameGeometry()
            x = geo.center().x() - self.width() // 2
            y = geo.center().y() - self.height() // 2
        elif avail is not None:
            x = avail.center().x() - self.width() // 2
            y = avail.center().y() - self.height() // 2
        else:
            x = y = 100
        if avail is not None:
            x = max(avail.left() + 12, min(x, avail.right() - self.width() - 12))
            y = max(avail.top() + 12, min(y, avail.bottom() - self.height() - 12))
        self.move(x, y)
        self.exec()
