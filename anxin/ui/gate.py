# -*- coding: utf-8 -*-
"""首次使用欢迎门禁：支持作者（关注网易云音乐）确认 或 兑换码解锁。
QQ 仅作为「问题反馈 / 加好友」入口展示，无需勾选；解锁状态写入配置，此后永久免检。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QVBoxLayout,
)

from .. import (AUTHOR, AUTHOR_NETEASE_ID, AUTHOR_NETEASE_URL, AUTHOR_QQ,
                AUTHOR_QQ_URL)
from ..core.license import unlock, verify_code
from .glass import GlassDialog
from .icons import brand_pixmap


class FirstRunGateDialog(GlassDialog):
    def __init__(self, config, parent=None):
        super().__init__(parent)
        self._config = config
        self.setWindowTitle("欢迎使用 有备")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(30, 26, 30, 22)
        self.lay.setSpacing(12)

        logo = QLabel()
        logo.setPixmap(brand_pixmap(64))
        logo.setAlignment(Qt.AlignCenter)
        self.lay.addWidget(logo)

        title = QLabel("欢迎使用 有备")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 22px; font-weight: 800;")
        self.lay.addWidget(title)

        sub = QLabel("首次使用请先支持作者：关注网易云音乐，或输入兑换码解锁。\n"
                     "仅首次验证一次，解锁后以后启动不再询问。")
        sub.setAlignment(Qt.AlignCenter)
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        self.lay.addWidget(sub)

        self.chk_netease = self._check_row(
            "云", "#ff3a3a", "网易云音乐", f"{AUTHOR} · ID {AUTHOR_NETEASE_ID}",
            AUTHOR_NETEASE_URL, "打开主页", "我已关注")
        # QQ 仅作为反馈渠道展示，不参与解锁条件
        self._feedback_row(
            "Q", "#12b7f5", "QQ（问题反馈 / 加好友）",
            f"{AUTHOR_QQ} · 遇到问题可直接加好友反馈",
            AUTHOR_QQ_URL, "加好友")
        self.chk_netease.stateChanged.connect(self._refresh_confirm)

        sep_row = QHBoxLayout()
        line1 = QFrame()
        line1.setFrameShape(QFrame.HLine)
        line2 = QFrame()
        line2.setFrameShape(QFrame.HLine)
        or_lbl = QLabel("或 使用兑换码解锁")
        or_lbl.setObjectName("tiny")
        sep_row.addWidget(line1, 1)
        sep_row.addWidget(or_lbl)
        sep_row.addWidget(line2, 1)
        self.lay.addLayout(sep_row)

        code_row = QHBoxLayout()
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("输入兑换码，例如 ABCD-EFGH-JKLM（不区分大小写）")
        self.code_edit.returnPressed.connect(self._verify_code)
        self.code_btn = QPushButton("验证并解锁")
        self.code_btn.setObjectName("secondary")
        self.code_btn.clicked.connect(self._verify_code)
        code_row.addWidget(self.code_edit, 1)
        code_row.addWidget(self.code_btn)
        self.lay.addLayout(code_row)

        self.msg_lbl = QLabel("")
        self.msg_lbl.setObjectName("tiny")
        self.msg_lbl.setAlignment(Qt.AlignCenter)
        self.lay.addWidget(self.msg_lbl)

        btns = QHBoxLayout()
        quit_btn = QPushButton("暂不使用，退出")
        quit_btn.setObjectName("secondary")
        quit_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton("已完成，开始使用")
        self.ok_btn.setEnabled(False)
        self.ok_btn.clicked.connect(self._confirm_follow)
        btns.addWidget(quit_btn)
        btns.addStretch(1)
        btns.addWidget(self.ok_btn)
        self.lay.addLayout(btns)

        foot = QLabel("作者本人运行本软件时自动免检，无需关注或兑换码。")
        foot.setObjectName("tiny")
        foot.setAlignment(Qt.AlignCenter)
        self.lay.addWidget(foot)

    def _check_row(self, badge: str, color: str, name: str, detail: str,
                   url: str, btn_text: str, chk_text: str) -> QCheckBox:
        row = QHBoxLayout()
        row.setSpacing(10)
        b = QLabel(badge)
        b.setFixedSize(34, 34)
        b.setAlignment(Qt.AlignCenter)
        b.setStyleSheet(f"background: {color}; color: #fff; border-radius: 10px;"
                        "font-weight: 800; font-size: 16px;")
        row.addWidget(b)
        info = QVBoxLayout()
        info.setSpacing(0)
        n = QLabel(name)
        n.setStyleSheet("font-weight: 700;")
        d = QLabel(detail)
        d.setObjectName("tiny")
        info.addWidget(n)
        info.addWidget(d)
        row.addLayout(info, 1)
        open_btn = QPushButton(btn_text)
        open_btn.setObjectName("secondary")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))
        row.addWidget(open_btn)
        chk = QCheckBox(chk_text)
        row.addWidget(chk)
        self.lay.addLayout(row)
        return chk

    def _feedback_row(self, badge: str, color: str, name: str, detail: str,
                      url: str, btn_text: str) -> None:
        """仅展示的联系方式行（无勾选框，不参与解锁判断）。"""
        row = QHBoxLayout()
        row.setSpacing(10)
        b = QLabel(badge)
        b.setFixedSize(34, 34)
        b.setAlignment(Qt.AlignCenter)
        b.setStyleSheet(f"background: {color}; color: #fff; border-radius: 10px;"
                        "font-weight: 800; font-size: 16px;")
        row.addWidget(b)
        info = QVBoxLayout()
        info.setSpacing(0)
        n = QLabel(name)
        n.setStyleSheet("font-weight: 700;")
        d = QLabel(detail)
        d.setObjectName("tiny")
        info.addWidget(n)
        info.addWidget(d)
        row.addLayout(info, 1)
        open_btn = QPushButton(btn_text)
        open_btn.setObjectName("secondary")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))
        row.addWidget(open_btn)
        self.lay.addLayout(row)

    def _refresh_confirm(self, *_args) -> None:
        self.ok_btn.setEnabled(self.chk_netease.isChecked())
        if self.ok_btn.isEnabled():
            self.msg_lbl.setStyleSheet("")
            self.msg_lbl.setText("网易云已关注，可以开始使用啦～")

    # 测试可注入：confirm_hook() -> bool（代替弹出逗趣确认框）
    confirm_hook = None

    def _confirm_follow(self) -> None:
        if not self.chk_netease.isChecked():
            return
        hook = getattr(self, "confirm_hook", None)
        if callable(hook):
            ok = bool(hook())
        else:
            ok = bool(PinkyPromiseDialog(self).exec_centered() == 1)
        if not ok:
            return
        unlock(self._config, "follow", "已关注网易云音乐")
        self.accept()

    def _verify_code(self) -> None:
        code = self.code_edit.text().strip()
        if not code:
            self.msg_lbl.setText("请输入兑换码")
            return
        if verify_code(code):
            unlock(self._config, "code", code.upper()[-4:])
            self.accept()
        else:
            self.msg_lbl.setStyleSheet("color: #ff3b30;")
            self.msg_lbl.setText("兑换码无效，请核对后重试（注意区分 0/O、1/I）")
            self.code_edit.selectAll()

    def exec_centered(self) -> None:
        """居中玻璃弹窗（固定宽度，限制在屏幕内）。"""
        self.setFixedWidth(580)
        self.adjustSize()
        self.lay.activate()
        parent = self.parent()
        screen = parent.screen() if parent is not None else None
        app = None
        if screen is None:
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            screen = app.primaryScreen() if app is not None else None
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


class PinkyPromiseDialog(GlassDialog):
    """逗趣确认框：勾完「我已关注」后再确认一次——真的关注了吗？
    （平台无法匿名校验关注关系，这里用轻松的方式提醒用户真诚一点～）"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("等一下！真的关注了吗？")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 26, 30, 22)
        lay.setSpacing(10)

        eyes = QLabel("👀")
        eyes.setAlignment(Qt.AlignCenter)
        eyes.setStyleSheet("font-size: 44px;")
        lay.addWidget(eyes)

        title = QLabel("没关注也没关系，我不怪你～")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 19px; font-weight: 800;")
        lay.addWidget(title)

        body = QLabel(
            "说实话这里没有读心术，真没关注也能继续用，\n"
            "只是白菜呀会有点小失落……\n"
            "关注了当然最好啦，以后修 Bug 都更有劲！\n"
            "（QQ 978572374 也一直开着，有问题随时加好友找我）\n"
            "（那……到底关注了没嘛？）")
        body.setAlignment(Qt.AlignCenter)
        body.setObjectName("muted")
        body.setWordWrap(True)
        lay.addWidget(body)

        row = QHBoxLayout()
        go_btn = QPushButton("还没呢，这就去（打开网易云主页）")
        go_btn.setObjectName("secondary")
        go_btn.clicked.connect(self._go_follow)
        ok_btn = QPushButton("关注啦，真的！（骗你是小狗）")
        ok_btn.clicked.connect(self.accept)
        row.addWidget(go_btn)
        row.addStretch(1)
        row.addWidget(ok_btn)
        lay.addLayout(row)

        tip = QLabel("（点了「这就去」也没关系，回来再点一次照样能解锁～）")
        tip.setObjectName("tiny")
        tip.setAlignment(Qt.AlignCenter)
        lay.addWidget(tip)

    def _go_follow(self) -> None:
        QDesktopServices.openUrl(QUrl(AUTHOR_NETEASE_URL))
        self.reject()

    def exec_centered(self) -> int:
        """居中弹出并返回 Accept(1)/Reject(0)。"""
        self.setFixedWidth(470)
        self.adjustSize()
        self.lay_activate()
        parent = self.parent()
        screen = parent.screen() if parent is not None else None
        if screen is None:
            from PySide6.QtWidgets import QApplication
            screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        if parent is not None:
            geo = parent.frameGeometry()
            x = geo.center().x() - self.width() // 2
            y = geo.center().y() - self.height() // 2
        elif avail is not None:
            x = avail.center().x() - self.width() // 2
            y = avail.center().y() - self.height() // 2
        else:
            x = y = 120
        if avail is not None:
            x = max(avail.left() + 12, min(x, avail.right() - self.width() - 12))
            y = max(avail.top() + 12, min(y, avail.bottom() - self.height() - 12))
        self.move(x, y)
        return self.exec()

    def lay_activate(self) -> None:
        """让固定宽度后的布局完成测量（避免换行标签测量偏差）。"""
        self.layout().activate()
