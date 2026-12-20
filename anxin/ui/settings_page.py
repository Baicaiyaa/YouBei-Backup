# -*- coding: utf-8 -*-
"""设置页（v4.1）：皮肤 / 自定义调色盘主题色 / 实时模糊 / 行为开关 / Webhook / 作者信息。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QFileDialog, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSlider,
    QVBoxLayout, QWidget,
)

from .. import (AUTHOR, AUTHOR_BILI_UID, AUTHOR_BILI_URL, AUTHOR_NETEASE_ID,
                AUTHOR_NETEASE_URL, AUTHOR_QQ, AUTHOR_QQ_URL, __version__)
from .theme import SKINS, palette, skin_label
from .widgets import Card


class SettingsPage(QWidget):
    def __init__(self, service, main, parent=None):
        super().__init__(parent)
        self.service = service
        self.main = main
        cfg = service.config
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("transparentPage")
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(14)
        lay.setAlignment(Qt.AlignTop)

        title = QLabel("设置")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        sub = QLabel("外观皮肤、实时模糊、通知、行为与关于作者")
        sub.setObjectName("pageSub")
        lay.addWidget(sub)

        # ---------- 外观卡片 ----------
        look = Card()
        ll = QVBoxLayout(look)
        ll.setContentsMargins(20, 16, 20, 18)
        ll.setSpacing(12)
        ltitle = QLabel("外观")
        ltitle.setObjectName("sectionTitle")
        ll.addWidget(ltitle)

        skin_row = QHBoxLayout()
        skin_row.addWidget(QLabel("皮肤"))
        self.skin_combo = QComboBox()
        self.skin_combo.setMinimumWidth(180)
        for key, name, _, _ in SKINS:
            self.skin_combo.addItem(name, key)
        cur = cfg.get("theme", "mist")
        idx = self.skin_combo.findData(cur)
        self.skin_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.skin_combo.currentIndexChanged.connect(self._skin_changed)
        skin_row.addWidget(self.skin_combo)
        skin_row.addSpacing(16)
        skin_row.addWidget(QLabel("自定义主题色"))
        self.swatch = QLabel()
        self.swatch.setFixedSize(30, 30)
        skin_row.addWidget(self.swatch)
        pick_btn = QPushButton("调色盘…")
        pick_btn.setObjectName("secondary")
        pick_btn.clicked.connect(self._pick_color)
        skin_row.addWidget(pick_btn)
        reset_btn = QPushButton("恢复皮肤默认")
        reset_btn.setObjectName("secondary")
        reset_btn.clicked.connect(self._reset_color)
        skin_row.addWidget(reset_btn)
        skin_row.addStretch(1)
        ll.addLayout(skin_row)
        self._refresh_swatch()

        blur_note = QLabel("实时模糊：开启后窗口背景由系统实时虚化桌面（毛玻璃），"
                           "光斑/色调仍随皮肤与主题色变化；关闭则退回自绘渐变背景。")
        blur_note.setObjectName("tiny")
        blur_note.setWordWrap(True)
        ll.addWidget(blur_note)
        self.blur_chk = QCheckBox("实时模糊（Windows 毛玻璃透桌面）")
        self.blur_chk.setChecked(bool(cfg.get("realtime_blur", True)))
        self.blur_chk.stateChanged.connect(self._blur_changed)
        ll.addWidget(self.blur_chk)

        # 主界面模糊强度
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("主界面模糊强度"))
        self.blur_main_slider = QSlider(Qt.Horizontal)
        self.blur_main_slider.setRange(0, 100)
        self.blur_main_slider.setValue(int(cfg.get("blur_strength", 56)))
        self.blur_main_slider.setMaximumWidth(320)
        self.blur_main_val = QLabel(f"{self.blur_main_slider.value()}")
        self.blur_main_val.setObjectName("tiny")
        self.blur_main_slider.valueChanged.connect(self._blur_main_changed)
        r1.addWidget(self.blur_main_slider)
        r1.addWidget(self.blur_main_val)
        r1.addWidget(QLabel("（0 清透 ~ 100 浓雾）"))
        r1.addStretch(1)
        ll.addLayout(r1)

        # 弹窗磨砂独立开关 + 强度
        self.dlg_blur_chk = QCheckBox("弹窗/对话框启用磨砂玻璃（独立开关）")
        self.dlg_blur_chk.setChecked(bool(cfg.get("dialog_blur", True)))
        self.dlg_blur_chk.stateChanged.connect(self._dlg_blur_changed)
        ll.addWidget(self.dlg_blur_chk)
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("弹窗模糊强度"))
        self.blur_dlg_slider = QSlider(Qt.Horizontal)
        self.blur_dlg_slider.setRange(0, 100)
        self.blur_dlg_slider.setValue(int(cfg.get("dialog_blur_strength", 78)))
        self.blur_dlg_slider.setMaximumWidth(320)
        self.blur_dlg_val = QLabel(f"{self.blur_dlg_slider.value()}")
        self.blur_dlg_val.setObjectName("tiny")
        self.blur_dlg_slider.valueChanged.connect(self._blur_dlg_changed)
        r2.addWidget(self.blur_dlg_slider)
        r2.addWidget(self.blur_dlg_val)
        r2.addWidget(QLabel("（下一弹窗生效，独立于主界面）"))
        r2.addStretch(1)
        ll.addLayout(r2)
        lay.addWidget(look)

        # ---------- 行为卡片 ----------
        beh = Card()
        bl = QVBoxLayout(beh)
        bl.setContentsMargins(20, 16, 20, 18)
        bl.setSpacing(8)
        btitle = QLabel("行为与通知")
        btitle.setObjectName("sectionTitle")
        bl.addWidget(btitle)

        self.autostart_chk = QCheckBox("开机自动启动（最小化到托盘）")
        self.autostart_chk.setChecked(bool(cfg.get("autostart")))
        self.autostart_chk.stateChanged.connect(self._autostart)
        bl.addWidget(self.autostart_chk)

        self.tray_chk = QCheckBox("关闭窗口时最小化到系统托盘")
        self.tray_chk.setChecked(bool(cfg.get("minimize_to_tray", True)))
        self.tray_chk.stateChanged.connect(
            lambda s: cfg.set("minimize_to_tray", bool(s)))
        bl.addWidget(self.tray_chk)

        self.notify_chk = QCheckBox("任务完成/失败时发送 Windows 通知")
        self.notify_chk.setChecked(bool(cfg.get("notify_windows", True)))
        self.notify_chk.stateChanged.connect(
            lambda s: cfg.set("notify_windows", bool(s)))
        bl.addWidget(self.notify_chk)

        self.alert_chk = QCheckBox("磁盘空间低于阈值时预警")
        self.alert_chk.setChecked(bool(cfg.get("space_alert_enabled", True)))
        self.alert_chk.stateChanged.connect(
            lambda s: cfg.set("space_alert_enabled", bool(s)))
        bl.addWidget(self.alert_chk)

        self.compare_chk = QCheckBox(
            "备份前先对比预览（列出新增/修改/未变化/将回收，确认后再执行）")
        self.compare_chk.setChecked(bool(cfg.get("compare_before_run", True)))
        self.compare_chk.stateChanged.connect(
            lambda s: cfg.set("compare_before_run", bool(s)))
        bl.addWidget(self.compare_chk)

        self.autobackup_chk = QCheckBox("手机连接后自动执行手机备份（每次连接触发一次）")
        self.autobackup_chk.setChecked(bool(cfg.get("auto_backup_on_connect", False)))
        self.autobackup_chk.stateChanged.connect(
            lambda s: cfg.set("auto_backup_on_connect", bool(s)))
        bl.addWidget(self.autobackup_chk)

        hook_row = QHBoxLayout()
        hook_row.addWidget(QLabel("Webhook 通知地址（可空，支持 Server酱 / 企业微信机器人 / 自定义）"))
        self.hook_edit = QLineEdit(str(cfg.get("webhook_url", "") or ""))
        self.hook_edit.setPlaceholderText("https://… 填写后备份完成/失败时自动 POST 通知")
        hook_save = QPushButton("保存")
        hook_save.setObjectName("secondary")
        hook_save.clicked.connect(self._save_hook)
        hook_row.addWidget(self.hook_edit, 1)
        hook_row.addWidget(hook_save)
        bl.addLayout(hook_row)

        io_row = QHBoxLayout()
        exp = QPushButton("导出配置…")
        exp.setObjectName("secondary")
        exp.clicked.connect(self._export)
        imp = QPushButton("导入配置…")
        imp.setObjectName("secondary")
        imp.clicked.connect(self._import)
        io_row.addWidget(exp)
        io_row.addWidget(imp)
        io_row.addStretch(1)
        bl.addLayout(io_row)
        lay.addWidget(beh)

        # ---------- 作者卡片 ----------
        about = Card()
        al = QVBoxLayout(about)
        al.setContentsMargins(20, 16, 20, 18)
        al.setSpacing(8)
        atitle = QLabel("关于作者")
        atitle.setObjectName("sectionTitle")
        al.addWidget(atitle)
        self.author_lbl = QLabel(self._author_html())
        self.author_lbl.setObjectName("authorLink")
        self.author_lbl.setOpenExternalLinks(True)
        self.author_lbl.setTextFormat(Qt.RichText)
        self.author_lbl.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.author_lbl.setWordWrap(True)
        al.addWidget(self.author_lbl)
        ver = QLabel(f"有备 v{__version__} · 作者：{AUTHOR}（请勿篡改作者信息）")
        ver.setObjectName("tiny")
        al.addWidget(ver)
        about_btn = QPushButton("打开「关于作者」窗口（B站 / 网易云音乐 / QQ 可点击）")
        about_btn.setObjectName("secondary")
        about_btn.clicked.connect(self.main._open_about)
        al.addWidget(about_btn)
        lay.addWidget(about)

        note = QLabel("配置文件与历史版本自动保存于数据目录，"
                      "误删任务可通过「导入配置」从历史版本恢复。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        lay.addWidget(note)

    # ---------- 作者信息 ----------
    @staticmethod
    def _author_html() -> str:
        return (
            f"作者：<a href='{AUTHOR_BILI_URL}'><b>{AUTHOR}</b></a>　"
            f"哔哩哔哩：<a href='{AUTHOR_BILI_URL}'>UID {AUTHOR_BILI_UID}</a>　"
            f"网易云音乐：<a href='{AUTHOR_NETEASE_URL}'>ID {AUTHOR_NETEASE_ID}</a>　"
            f"QQ：<a href='{AUTHOR_QQ_URL}'>{AUTHOR_QQ}</a>"
        )

    # ---------- 外观 ----------
    def _skin_changed(self, idx: int) -> None:
        key = self.skin_combo.itemData(idx) or "mist"
        self.main.apply_theme(key)
        self._refresh_swatch()

    def _refresh_swatch(self) -> None:
        cfg = self.service.config
        pal = palette(cfg.get("theme", "mist"))
        self.swatch.setStyleSheet(
            f"background: {pal['accent']}; border-radius: 9px;"
            f"border: 2px solid {pal['border']};")
        custom = cfg.get("custom_accent", "") or ""
        self.swatch.setToolTip(f"当前主题色：{custom or '皮肤默认'}")

    def _pick_color(self) -> None:
        cfg = self.service.config
        pal = palette(cfg.get("theme", "mist"))
        cur = QColor(cfg.get("custom_accent", "") or pal["accent"])
        c = QColorDialog.getColor(cur, self, "选择主题色（调色盘）")
        if not c.isValid():
            return
        hex_color = c.name()
        self.main.apply_custom_accent(hex_color)
        self._refresh_swatch()

    def _reset_color(self) -> None:
        self.main.apply_custom_accent("")
        self._refresh_swatch()

    def _blur_changed(self, state) -> None:
        self.main.apply_blur_state(bool(state))

    def _blur_main_changed(self, v: int) -> None:
        self.blur_main_val.setText(str(v))
        self.main.apply_blur_strength(v)

    def _dlg_blur_changed(self, state) -> None:
        self.main.apply_dialog_blur_state(bool(state))

    def _blur_dlg_changed(self, v: int) -> None:
        self.blur_dlg_val.setText(str(v))
        self.main.apply_dialog_blur_strength(v)

    # ---------- 行为 ----------
    def _autostart(self, state) -> None:
        from ..core.scheduler import set_autostart
        ok = set_autostart(bool(state))
        if not ok:
            QMessageBox.warning(self, "失败", "无法写入注册表启动项。")
        self.service.config.set("autostart", bool(state))

    def _save_hook(self) -> None:
        self.service.config.set("webhook_url", self.hook_edit.text().strip())
        QMessageBox.information(self, "已保存", "Webhook 地址已保存。")

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "导出配置", "anxin_config.json", "JSON (*.json)")
        if path:
            self.service.config.export_to(path)
            QMessageBox.information(self, "完成", f"配置已导出到 {path}")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "导入配置", "", "JSON (*.json)")
        if path:
            self.service.config.import_from(path)
            self.main.reload_all()
            QMessageBox.information(self, "完成", "配置已导入并生效。")
