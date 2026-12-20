# -*- coding: utf-8 -*-
"""对话框：任务编辑、危险操作二次复核确认。"""
from __future__ import annotations

import uuid

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
    QPushButton, QScrollArea, QSpinBox, QTimeEdit, QVBoxLayout, QWidget,
)
from PySide6.QtCore import QTime
from .glass import GlassDialog


class TaskEditDialog(GlassDialog):
    """任务编辑窗口：新建/修改任务全部参数。"""

    def __init__(self, task: dict | None = None, parent=None,
                 preset_type: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("编辑任务" if task else "新建备份任务")
        self.setMinimumWidth(600)
        self.task = dict(task) if task else {
            "id": str(uuid.uuid4()),
            "name": "手机备份任务" if preset_type == "adb" else "文件夹备份任务",
            "type": preset_type if preset_type in ("adb", "local") else "local",
            "source": "/sdcard/" if preset_type == "adb" else "",
            "target": "", "mode": "incremental",
            "enabled": True, "dry_run": True, "verify_level": "basic",
            "recycle_retention_days": 30,
            "filters": {"exclude_patterns": [
                "*.tmp", "~$*", "Thumbs.db", "desktop.ini",
                "*System Volume Information*", "*$RECYCLE.BIN*"],
                "exclude_hidden": False},
            "schedule": {"type": "manual"},
        }
        # 内容放入滚动区域：小屏/低分辨率也不裁切
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        holder.setObjectName("transparentPage")
        scroll.setWidget(holder)
        outer.addWidget(scroll, 1)
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(4, 0, 8, 0)
        form = QFormLayout()

        self.name_edit = QLineEdit(self.task.get("name", ""))
        form.addRow("任务名称", self.name_edit)

        self.type_combo = QComboBox()
        self.type_combo.addItems(["本地目录同步", "手机 ADB 备份"])
        self.type_combo.setCurrentIndex(0 if self.task["type"] == "local" else 1)
        self.type_combo.currentIndexChanged.connect(self._on_type)
        form.addRow("任务类型", self.type_combo)

        src_row = QHBoxLayout()
        self.src_edit = QLineEdit(self.task.get("source", ""))
        self.src_btn = QPushButton("浏览…")
        self.src_btn.setObjectName("secondary")
        self.src_btn.clicked.connect(self._pick_source)
        src_row.addWidget(self.src_edit, 1)
        src_row.addWidget(self.src_btn)
        src_wrap = QWidget()
        src_wrap.setLayout(src_row)
        form.addRow("源路径", src_wrap)

        dst_row = QHBoxLayout()
        self.dst_edit = QLineEdit(self.task.get("target", ""))
        self.dst_btn = QPushButton("浏览…")
        self.dst_btn.setObjectName("secondary")
        self.dst_btn.clicked.connect(self._pick_target)
        dst_row.addWidget(self.dst_edit, 1)
        dst_row.addWidget(self.dst_btn)
        dst_wrap = QWidget()
        dst_wrap.setLayout(dst_row)
        form.addRow("目标路径", dst_wrap)

        self.mode_combo = QComboBox()
        self.mode_combo.addItems([
            "增量备份（只增不删：只复制新增/修改，不删目标多余文件）",
            "全量镜像（完全一致：源端删除的移入回收站，30天可找回）"])
        self.mode_combo.setCurrentIndex(0 if self.task["mode"] == "incremental" else 1)
        form.addRow("同步方式", self.mode_combo)

        self.verify_combo = QComboBox()
        self.verify_combo.addItems(["数量+大小（快）", "抽样哈希（均衡）",
                                     "全量哈希（最严格）"])
        self.verify_combo.setCurrentIndex(
            {"basic": 0, "sample": 1, "full": 2}.get(
                self.task.get("verify_level", "basic"), 0))
        form.addRow("复核强度", self.verify_combo)

        self.retention_spin = QSpinBox()
        self.retention_spin.setRange(1, 365)
        self.retention_spin.setValue(int(self.task.get("recycle_retention_days", 30)))
        self.retention_spin.setSuffix(" 天")
        form.addRow("回收站保留", self.retention_spin)

        self.excl_edit = QLineEdit(", ".join(
            self.task.get("filters", {}).get("exclude_patterns", [])))
        self.excl_edit.setPlaceholderText("如: *.tmp, */cache/*（逗号分隔）")
        form.addRow("排除规则", self.excl_edit)

        self.hidden_chk = QCheckBox("排除隐藏文件（. 开头）")
        self.hidden_chk.setChecked(
            self.task.get("filters", {}).get("exclude_hidden", False))
        form.addRow("", self.hidden_chk)

        self.dry_chk = QCheckBox("试运行（只生成计划，不实际写入）")
        self.dry_chk.setChecked(bool(self.task.get("dry_run", True)))
        form.addRow("", self.dry_chk)

        self.enabled_chk = QCheckBox("启用该任务")
        self.enabled_chk.setChecked(bool(self.task.get("enabled", True)))
        form.addRow("", self.enabled_chk)

        # 文件大小过滤（0 = 不限）
        flt = self.task.get("filters", {})
        size_row = QHBoxLayout()
        self.min_size_spin = QSpinBox()
        self.min_size_spin.setRange(0, 1024 * 1024)
        self.min_size_spin.setSuffix(" MB")
        self.min_size_spin.setValue(int((flt.get("min_size") or 0) / 1024**2))
        self.max_size_spin = QSpinBox()
        self.max_size_spin.setRange(0, 1024 * 1024)
        self.max_size_spin.setSuffix(" MB")
        self.max_size_spin.setValue(int((flt.get("max_size") or 0) / 1024**2))
        size_row.addWidget(QLabel("最小"))
        size_row.addWidget(self.min_size_spin)
        size_row.addWidget(QLabel("最大"))
        size_row.addWidget(self.max_size_spin)
        size_row.addWidget(QLabel("（0 = 不限）"))
        size_wrap = QWidget()
        size_wrap.setLayout(size_row)
        form.addRow("大小过滤", size_wrap)

        # 手机任务：指定设备序列号（多手机时区分；留空 = 自动取第一台在线设备）
        self.serial_edit = QLineEdit(self.task.get("serial", "") or "")
        self.serial_edit.setPlaceholderText("留空 = 任意一台在线手机；多手机时填序列号（adb devices 第一列）")
        form.addRow("设备序列号", self.serial_edit)
        lay.addLayout(form)

        # 调度设置
        sched_box = QGroupBox("定时调度")
        sf = QFormLayout(sched_box)
        self.sched_combo = QComboBox()
        self.sched_combo.addItems(["手动执行", "每 N 小时", "每天", "每周", "每月",
                                   "每 N 分钟"])
        sched = self.task.get("schedule", {})
        self.sched_combo.setCurrentIndex(
            {"manual": 0, "interval": 1, "daily": 2, "weekly": 3,
             "monthly": 4, "interval_min": 5}.get(sched.get("type", "manual"), 0))
        self.sched_combo.currentIndexChanged.connect(self._on_sched)
        sf.addRow("频率", self.sched_combo)

        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 720)
        self.interval_spin.setValue(int(sched.get("hours", 24)))
        self.interval_spin.setSuffix(" 小时")
        sf.addRow("间隔", self.interval_spin)

        self.time_edit = QTimeEdit(QTime(int(sched.get("hour", 3)),
                                         int(sched.get("minute", 0))))
        self.time_edit.setDisplayFormat("HH:mm")
        sf.addRow("时间", self.time_edit)

        self.weekday_combo = QComboBox()
        self.weekday_combo.addItems(["周一", "周二", "周三", "周四",
                                      "周五", "周六", "周日"])
        self.weekday_combo.setCurrentIndex(int(sched.get("weekday", 0)))
        sf.addRow("星期", self.weekday_combo)

        self.day_spin = QSpinBox()
        self.day_spin.setRange(1, 28)
        self.day_spin.setValue(int(sched.get("day", 1)))
        self.day_spin.setSuffix(" 日")
        sf.addRow("日期", self.day_spin)
        lay.addWidget(sched_box)
        self._on_type(self.type_combo.currentIndex())
        self._on_sched(self.sched_combo.currentIndex())

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Save).setText("保存")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        outer.addWidget(btns)

    def _on_type(self, idx: int) -> None:
        is_adb = idx == 1
        self.src_btn.setEnabled(not is_adb)
        self.serial_edit.setEnabled(is_adb)
        if is_adb:
            self.src_edit.setPlaceholderText("手机路径，如 /sdcard/DCIM/")
            self.verify_combo.setCurrentIndex(0)
            self.verify_combo.setEnabled(False)
            self.mode_combo.setCurrentIndex(0)
            self.mode_combo.setEnabled(False)
        else:
            self.src_edit.setPlaceholderText("")
            self.verify_combo.setEnabled(True)
            self.mode_combo.setEnabled(True)

    def _on_sched(self, idx: int) -> None:
        self.interval_spin.setVisible(idx in (1, 5))
        if idx == 5:
            self.interval_spin.setSuffix(" 分钟")
            self.interval_spin.setRange(1, 1440)
        elif idx == 1:
            self.interval_spin.setSuffix(" 小时")
            self.interval_spin.setRange(1, 720)
        self.time_edit.setVisible(idx >= 2 and idx <= 4)
        self.weekday_combo.setVisible(idx == 3)
        self.day_spin.setVisible(idx == 4)

    def _pick_source(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择源目录")
        if d:
            self.src_edit.setText(d)

    def _pick_target(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择目标目录")
        if d:
            self.dst_edit.setText(d)

    def _save(self) -> None:
        name = self.name_edit.text().strip()
        src = self.src_edit.text().strip()
        dst = self.dst_edit.text().strip()
        if not name or not src or not dst:
            QMessageBox.warning(self, "提示", "任务名称、源路径、目标路径均为必填。")
            return
        if self.type_combo.currentIndex() == 0 and src.rstrip("\\/") == dst.rstrip("\\/"):
            QMessageBox.warning(self, "提示", "源路径与目标路径不能相同。")
            return
        sched_map = {0: {"type": "manual"},
                     1: {"type": "interval", "hours": self.interval_spin.value()},
                     2: {"type": "daily"},
                     3: {"type": "weekly", "weekday": self.weekday_combo.currentIndex()},
                     4: {"type": "monthly", "day": self.day_spin.value()},
                     5: {"type": "interval_min", "minutes": self.interval_spin.value()}}
        sched = sched_map[self.sched_combo.currentIndex()]
        if sched["type"] not in ("manual", "interval", "interval_min"):
            sched["hour"] = self.time_edit.time().hour()
            sched["minute"] = self.time_edit.time().minute()
        excl = [p.strip() for p in self.excl_edit.text().split(",") if p.strip()]
        min_s = self.min_size_spin.value() * 1024**2 or None
        max_s = self.max_size_spin.value() * 1024**2 or None
        self.task.update({
            "name": name,
            "type": "adb" if self.type_combo.currentIndex() == 1 else "local",
            "source": src, "target": dst,
            "serial": self.serial_edit.text().strip() or None,
            "mode": "mirror" if self.mode_combo.currentIndex() == 1 else "incremental",
            "verify_level": {0: "basic", 1: "sample", 2: "full"}[
                self.verify_combo.currentIndex()],
            "recycle_retention_days": self.retention_spin.value(),
            "filters": {"exclude_patterns": excl,
                         "exclude_hidden": self.hidden_chk.isChecked(),
                         "min_size": min_s, "max_size": max_s},
            "dry_run": self.dry_chk.isChecked(),
            "enabled": self.enabled_chk.isChecked(),
            "schedule": sched,
        })
        self.accept()


class ConfirmDialog(GlassDialog):
    """危险操作二次复核确认：必须输入指定文字才能继续。"""

    def __init__(self, title: str, summary: str, items: list[str],
                 confirm_word: str = "确认", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(520)
        self.confirmed = False
        lay = QVBoxLayout(self)
        warn = QLabel(f"⚠️ {summary}")
        warn.setStyleSheet("color: #ca5010; font-weight: 600;")
        warn.setWordWrap(True)
        lay.addWidget(warn)
        lst = QListWidget()
        preview = items[:200]
        lst.addItems(preview)
        if len(items) > 200:
            lst.addItem(f"…… 以及另外 {len(items) - 200} 项")
        lay.addWidget(lst)
        lay.addWidget(QLabel(f"请输入「{confirm_word}」以继续："))
        self.input = QLineEdit()
        self.input.setPlaceholderText(confirm_word)
        lay.addWidget(self.input)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("确定")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.button(QDialogButtonBox.Ok).setEnabled(False)
        btns.accepted.connect(self._ok)
        btns.rejected.connect(self.reject)
        self.input.textChanged.connect(
            lambda t: btns.button(QDialogButtonBox.Ok).setEnabled(
                t.strip() == confirm_word))
        lay.addWidget(btns)

    def _ok(self) -> None:
        self.confirmed = True
        self.accept()
