# -*- coding: utf-8 -*-
"""主界面各页面：仪表盘 / 任务 / 日志 / 查重 / 搜索 / 修复 / 设置。"""
from __future__ import annotations

import os
import shutil
import subprocess
import time

from PySide6.QtCore import Qt, QSize, QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSlider,
    QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget,
)

from .theme import fmt_bytes
from .glass import GlassDialog
from .widgets import StatCard, RingGauge, TaskCard, Card
from .dialogs import ConfirmDialog
from ..core.dedup import find_duplicates, delete_files
from ..core.search import FileIndex
from ..core.engine import CancelToken


def _ts(t: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else "--"


# ---------------- 仪表盘 ----------------
class DashboardPage(QWidget):
    run_all_clicked = Signal()
    run_group_clicked = Signal(str)  # 'adb' / 'local'
    quick_add_clicked = Signal(str)  # 'adb' / 'local'
    blur_main_changed = Signal(int)    # 主界面磨砂强度 0-100
    blur_dialog_changed = Signal(int)  # 弹窗磨砂强度 0-100

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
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
        lay.setSpacing(16)

        head = QVBoxLayout()
        head.setSpacing(2)
        title = QLabel("仪表盘")
        title.setObjectName("pageTitle")
        sub = QLabel("备份概况、磁盘空间与最近执行情况一览")
        sub.setObjectName("pageSub")
        head.addWidget(title)
        head.addWidget(sub)
        lay.addLayout(head)

        # 磨砂强度快捷调节（主界面 / 弹窗 各一个，实时生效）
        cfg = service.config
        glass_card = Card()
        gl2 = QHBoxLayout(glass_card)
        gl2.setContentsMargins(18, 10, 18, 10)
        gl2.setSpacing(8)
        gl_title = QLabel("磨砂强度")
        gl_title.setObjectName("sectionTitle")
        gl2.addWidget(gl_title)
        gl2.addSpacing(8)
        gl2.addWidget(QLabel("主界面"))
        self.blur_main_s = QSlider(Qt.Horizontal)
        self.blur_main_s.setRange(0, 100)
        self.blur_main_s.setMaximumWidth(190)
        self.blur_main_s.setValue(int(cfg.get("blur_strength", 56)))
        self._main_val = QLabel(str(self.blur_main_s.value()))
        self._main_val.setObjectName("tiny")
        self._main_val.setMinimumWidth(26)
        self.blur_main_s.valueChanged.connect(self._on_blur_main)
        gl2.addWidget(self.blur_main_s)
        gl2.addWidget(self._main_val)
        gl2.addSpacing(16)
        gl2.addWidget(QLabel("弹窗"))
        self.blur_dlg_s = QSlider(Qt.Horizontal)
        self.blur_dlg_s.setRange(0, 100)
        self.blur_dlg_s.setMaximumWidth(190)
        self.blur_dlg_s.setValue(int(cfg.get("dialog_blur_strength", 78)))
        self._dlg_val = QLabel(str(self.blur_dlg_s.value()))
        self._dlg_val.setObjectName("tiny")
        self._dlg_val.setMinimumWidth(26)
        self.blur_dlg_s.valueChanged.connect(self._on_blur_dlg)
        gl2.addWidget(self.blur_dlg_s)
        gl2.addWidget(self._dlg_val)
        gl2.addStretch(1)
        lay.addWidget(glass_card)

        row = QHBoxLayout()
        row.setSpacing(14)
        self.card_tasks = StatCard("备份任务", "--", accent="accent")
        self.card_volume = StatCard("累计备份量", "--", accent="ok")
        self.card_last = StatCard("最近成功备份", "--", accent="warn")
        self.card_rate = StatCard("任务成功率", "--", accent="err")
        for c in (self.card_tasks, self.card_volume, self.card_last,
                  self.card_rate):
            row.addWidget(c, 1)
        lay.addLayout(row)

        # 两大分组一键执行
        group_card = Card()
        gl = QVBoxLayout(group_card)
        gl.setContentsMargins(18, 14, 18, 14)
        gl.setSpacing(10)
        gl_title = QLabel("一键执行（多个任务自动排队，前一个完成自动执行下一个）")
        gl_title.setObjectName("cardTitle")
        gl.addWidget(gl_title)
        btns = QHBoxLayout()
        btns.setSpacing(14)
        self.phone_btn = QPushButton("📱   一键执行 · 手机备份")
        self.phone_btn.setObjectName("bigActionPhone")
        self.phone_btn.setMinimumHeight(78)   # 预留两行（标题+动态副标题）
        self.phone_btn.clicked.connect(lambda: self.run_group_clicked.emit("adb"))
        self.pc_btn = QPushButton("💻   一键执行 · 电脑备份")
        self.pc_btn.setObjectName("bigActionPC")
        self.pc_btn.setMinimumHeight(78)      # 预留两行（标题+动态副标题）
        self.pc_btn.clicked.connect(lambda: self.run_group_clicked.emit("local"))
        btns.addWidget(self.phone_btn, 1)
        btns.addWidget(self.pc_btn, 1)
        gl.addLayout(btns)
        self.queue_lbl = QLabel("")
        self.queue_lbl.setObjectName("muted")
        gl.addWidget(self.queue_lbl)
        lay.addWidget(group_card)

        # 快速新建任务入口
        quick_card = Card()
        ql = QHBoxLayout(quick_card)
        ql.setContentsMargins(18, 12, 18, 12)
        ql.setSpacing(10)
        ql_title = QLabel("快速添加备份")
        ql_title.setObjectName("sectionTitle")
        ql.addWidget(ql_title)
        q_add_phone = QPushButton("＋ 手机备份任务")
        q_add_phone.setObjectName("secondary")
        q_add_phone.clicked.connect(lambda: self.quick_add_clicked.emit("adb"))
        q_add_local = QPushButton("＋ 电脑文件夹任务")
        q_add_local.setObjectName("secondary")
        q_add_local.clicked.connect(lambda: self.quick_add_clicked.emit("local"))
        ql.addStretch(1)
        ql.addWidget(q_add_phone)
        ql.addWidget(q_add_local)
        lay.addWidget(quick_card)

        disk_card = Card()
        dl = QVBoxLayout(disk_card)
        dl.setContentsMargins(18, 14, 18, 16)
        dl.setSpacing(10)
        disk_title = QLabel("磁盘空间")
        disk_title.setObjectName("sectionTitle")
        dl.addWidget(disk_title)
        rings = QHBoxLayout()
        rings.setSpacing(8)
        self._gauges_lay = rings
        self.gauges: dict[str, RingGauge] = {}
        self._gauge_drives: list[str] = []
        self._gauge_empty = QLabel("尚未配置备份目标盘：新建任务后可在此看到对应磁盘空间")
        self._gauge_empty.setObjectName("muted")
        rings.addWidget(self._gauge_empty)
        rings.addStretch(1)
        dl.addLayout(rings)
        lay.addWidget(disk_card)
        self._sync_gauges(self._target_drives(service.config.tasks))
        dev_card = Card()
        dev_lay = QHBoxLayout(dev_card)
        dev_lay.setContentsMargins(18, 12, 18, 12)
        self.device_lbl = QLabel("手机状态：检测中…")
        self.device_lbl.setObjectName("muted")
        dev_lay.addWidget(self.device_lbl)
        dev_lay.addStretch(1)
        lay.addWidget(dev_card)

        lay.addWidget(QLabel("最近执行记录"))
        self.recent = QTableWidget(0, 4)
        self.recent.setHorizontalHeaderLabels(["时间", "任务", "结果", "复核"])
        self.recent.horizontalHeader().setStretchLastSection(True)
        self.recent.verticalHeader().setVisible(False)
        self.recent.verticalHeader().setDefaultSectionSize(32)
        self.recent.setEditTriggers(QTableWidget.NoEditTriggers)
        self.recent.setAlternatingRowColors(True)
        self.recent.setMinimumHeight(180)
        lay.addWidget(self.recent, 1)
        self.refresh()

    def _on_blur_main(self, v: int) -> None:
        self._main_val.setText(str(v))
        self.blur_main_changed.emit(v)

    def _on_blur_dlg(self, v: int) -> None:
        self._dlg_val.setText(str(v))
        self.blur_dialog_changed.emit(v)

    def apply_theme(self, name: str) -> None:
        """主题/皮肤切换时同步环形图与统计卡配色。"""
        for g in self.gauges.values():
            g.set_theme(name)
        for c in (self.card_tasks, self.card_volume, self.card_last,
                  self.card_rate):
            c.set_theme(name)

    @staticmethod
    def _target_drives(tasks: list[dict]) -> list[str]:
        """从当前任务配置推导需要展示的磁盘（不再固定 E/F）。"""
        return sorted({os.path.splitdrive(t["target"])[0].upper()
                       for t in tasks
                       if t.get("target") and os.path.splitdrive(t["target"])[0]})

    @staticmethod
    def _drive_label(path: str) -> str:
        d = os.path.splitdrive(path or "")[0]
        return d.upper() if d else (path or "")

    def _sync_gauges(self, drives: list[str]) -> None:
        if drives == self._gauge_drives:
            return
        for g in self.gauges.values():
            self._gauges_lay.removeWidget(g)
            g.deleteLater()
        self.gauges.clear()
        self._gauge_drives = list(drives)
        theme = self.service.config.get("theme", "light")
        for d in drives:
            g = RingGauge(f"{d} 盘")
            g.set_theme(theme)
            self.gauges[d] = g
            self._gauges_lay.insertWidget(self._gauges_lay.count() - 1, g)
        self._gauge_empty.setVisible(not drives)

    def _sync_group_buttons(self, tasks: list[dict]) -> None:
        """分组按钮副标题随当前任务配置变化（不同电脑/不同备份目录均对应）。"""
        phone = [t for t in tasks if t.get("type") == "adb" and t.get("enabled")]
        local = [t for t in tasks if t.get("type") == "local" and t.get("enabled")]
        if phone:
            phone_sub = f"ADB 拉取 {len(phone)} 项手机备份（相片/录音/文档等）"
        else:
            phone_sub = "暂无已启用的手机备份任务"
        pairs = []
        for t in local:
            key = f"{self._drive_label(t.get('source'))} → {self._drive_label(t.get('target'))}"
            if key not in pairs:
                pairs.append(key)
        if pairs:
            shown = "、".join(pairs[:2])
            more = f" 等 {len(pairs)} 组" if len(pairs) > 2 else ""
            pc_sub = f"{shown}{more} 文件夹镜像 / 增量同步"
        else:
            pc_sub = "暂无已启用的电脑文件夹任务"
        self.phone_btn.setText(f"📱   一键执行 · 手机备份\n       {phone_sub}")
        self.pc_btn.setText(f"💻   一键执行 · 电脑备份\n       {pc_sub}")
        self.phone_btn.updateGeometry()
        self.pc_btn.updateGeometry()

    def refresh(self) -> None:
        tasks = self.service.config.tasks
        drv_now = self._target_drives(tasks)
        self._sync_gauges(drv_now)
        self._sync_group_buttons(tasks)
        enabled = sum(1 for t in tasks if t.get("enabled"))
        self.card_tasks.set_value_animated(
            enabled, lambda v: f"{int(round(v))}/{len(tasks)}", "已启用 / 总数")
        stats = self.service.manifest.stats()
        self.card_volume.set_value_animated(
            float(stats["total_bytes"]), lambda v: fmt_bytes(float(v)))
        # 日期较长：缩小字号保证窄窗口不溢出
        self.card_last.value_lbl.setStyleSheet("font-size: 22px;")
        self.card_last.set_value(_ts(stats["last_success"]))
        total = stats["success"] + stats["failed"]
        if total:
            self.card_rate.set_value_animated(
                stats["success"] / total * 100,
                lambda v: f"{int(round(v))}%",
                f"成功 {stats['success']} / 失败 {stats['failed']}")
        else:
            self.card_rate.set_value("--", "成功 0 / 失败 0")
        for d, g in self.gauges.items():
            try:
                usage = shutil.disk_usage(d + "\\")
                g.set_data(1 - usage.free / usage.total,
                           f"余 {fmt_bytes(usage.free)}")
            except OSError:
                g.set_data(0, "不可用")

    def set_devices(self, devices: list) -> None:
        if devices:
            names = "、".join(d["model"] or d["serial"] for d in devices)
            self.device_lbl.setText(f"手机状态：已连接 {len(devices)} 台（{names}）")
        else:
            self.device_lbl.setText(
                "手机状态：未连接（若手机正在充电，请在手机通知栏点"
                "「正在通过 USB 充电」选择「传输文件」模式）")

    def set_queue(self, queue: list, running: dict) -> None:
        """更新队列状态显示。"""
        names = {t["id"]: t["name"] for t in self.service.config.tasks}
        parts = []
        if running:
            parts.append("执行中: " + "、".join(names.get(t, t) for t in running))
        if queue:
            parts.append("排队: " + " → ".join(
                names.get(t, t) for t in queue))
        self.queue_lbl.setText("  |  ".join(parts) if parts else "当前无执行或排队任务")

    def add_run_row(self, task_name: str, result) -> None:
        self.recent.insertRow(0)
        status = {"success": "成功", "failed": "需处理",
                  "cancelled": "已取消"}.get(result.status, result.status)
        for col, text in enumerate([
                time.strftime("%m-%d %H:%M"), task_name, status,
                result.verify.summary()]):
            self.recent.setItem(0, col, QTableWidgetItem(text))
        while self.recent.rowCount() > 20:
            self.recent.removeRow(self.recent.rowCount() - 1)


# ---------------- 任务页 ----------------
class TasksPage(QWidget):
    def __init__(self, service, main, parent=None):
        super().__init__(parent)
        self.service = service
        self.main = main
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(14)
        title = QLabel("备份任务")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        sub = QLabel("每个任务由「源 → 目标」构成；点击执行可自动排队")
        sub.setObjectName("pageSub")
        lay.addWidget(sub)
        top = QHBoxLayout()
        add_btn = QPushButton("＋ 新建任务")
        add_btn.clicked.connect(lambda: self.main.add_task())
        top.addWidget(add_btn)
        hint = QLabel("所有任务默认「试运行」，验证无误后在编辑中关闭；"
                      "点击多个任务将自动排队执行。")
        hint.setObjectName("muted")
        top.addWidget(hint, 1)
        lay.addLayout(top)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("按任务名称 / 路径过滤…")
        self.search_edit.setMaximumWidth(360)
        self.search_edit.textChanged.connect(self._apply_filter)
        lay.addWidget(self.search_edit)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.container = QWidget()
        self.cards_lay = QVBoxLayout(self.container)
        self.cards_lay.setAlignment(Qt.AlignTop)
        self.cards_lay.setSpacing(12)
        scroll.setWidget(self.container)
        lay.addWidget(scroll, 1)
        self.cards: dict[str, TaskCard] = {}
        self.refresh()

    def refresh(self) -> None:
        for card in list(self.cards.values()):
            card.deleteLater()
        self.cards.clear()
        theme = self.service.config.get("theme", "light")
        for task in self.service.config.tasks:
            card = TaskCard(task, theme)
            card.run_clicked.connect(self.main.run_task)
            card.edit_clicked.connect(self.main.edit_task)
            card.toggle_clicked.connect(self.main.toggle_task)
            card.delete_clicked.connect(self.main.delete_task)
            card.pause_clicked.connect(self.service.pause_task)
            card.cancel_clicked.connect(self.service.cancel_task)
            self.cards[task["id"]] = card
            self.cards_lay.addWidget(card)
            # 显示下次计划执行时间（若已配置调度）
            try:
                nr = self.service.scheduler.next_run(task["id"])
            except Exception:
                nr = None
            if nr is not None:
                card.meta_lbl.setText(
                    card.meta_lbl.text()
                    + f"   ·   下次: {nr.strftime('%m-%d %H:%M')}")
        if self.service.workers:
            for tid in self.service.workers:
                if tid in self.cards:
                    self.cards[tid].set_running(True)
        self._apply_filter()

    def _apply_filter(self) -> None:
        kw = self.search_edit.text().strip().lower()
        for card in self.cards.values():
            t = card.task
            text = (t.get("name", "") + " " + t.get("source", "")
                    + " " + t.get("target", "")).lower()
            card.setVisible(not kw or kw in text)

    def set_running(self, task_id: str, running: bool) -> None:
        if task_id in self.cards:
            self.cards[task_id].set_running(running)

    def set_queue(self, queue: list) -> None:
        """同步排队状态到任务卡片。"""
        for tid, card in self.cards.items():
            pos = self.service.queued_position(tid)
            if tid not in self.service.workers:
                card.set_queued(pos)

    def update_progress(self, task_id: str, event: dict) -> None:
        card = self.cards.get(task_id)
        if not card:
            return
        if event.get("phase") == "transfer_bytes":
            from .theme import fmt_eta
            speed = event.get("speed")
            text = f"{event.get('percent', 0):.0f}%"
            if speed:
                text += f"  {fmt_bytes(speed)}/s  剩余 {fmt_eta(event.get('eta'))}"
            card.set_progress(event.get("percent", 0), text)
        elif event.get("phase") == "transfer":
            card.set_progress(card.progress.value(),
                              f"传输 {event.get('index')}/{event.get('total')}："
                              f"{os.path.basename(event.get('file', ''))}")
        elif event.get("phase") == "scan":
            card.state_lbl.setText(f"扫描中… {event.get('scanned', 0)} 个文件")

    def set_result(self, task_id: str, result) -> None:
        if task_id in self.cards:
            ok = result.status == "success"
            self.cards[task_id].set_result(
                ok, "成功" if ok else result.status)
            self.cards[task_id].set_running(False)


# ---------------- 运行详情（步骤级时间线） ----------------
class RunDetailDialog(GlassDialog):
    """展示某次运行的完整执行逻辑时间线：什么时间、执行到哪一步、哪个文件、什么问题。"""

    LEVEL_TEXT = {"info": "信息", "warn": "警告", "error": "错误"}

    def __init__(self, manifest, run_row, task_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"执行详情 — {task_name}")
        self.resize(900, 560)
        lay = QVBoxLayout(self)
        (run_id, task_id, started, finished, status, mode,
         total, done, bdone, verify, error) = run_row
        head = QLabel(
            f"任务：{task_name}    开始：{_ts(started)}    结束：{_ts(finished)}\n"
            f"状态：{status}    模式：{mode}    文件：{done}/{total}    "
            f"数据量：{fmt_bytes(bdone or 0)}\n复核：{verify or '—'}")
        head.setWordWrap(True)
        lay.addWidget(head)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["时间", "步骤", "文件", "级别", "说明"])
        for col, w in enumerate([150, 100, 260, 70, 400]):
            self.tree.setColumnWidth(col, w)
        self.tree.setAlternatingRowColors(True)
        steps = manifest.run_steps(run_id)
        for ts, step, file, level, detail in steps:
            t = time.strftime("%H:%M:%S", time.localtime(ts))
            item = QTreeWidgetItem([t, step, file or "",
                                    self.LEVEL_TEXT.get(level, level), detail])
            if level == "error":
                for c in range(5):
                    item.setForeground(c, QColor("#d13438"))
            elif level == "warn":
                for c in range(5):
                    item.setForeground(c, QColor("#ca5010"))
            self.tree.addTopLevelItem(item)
        lay.addWidget(self.tree, 1)
        lay.addWidget(QLabel(f"共 {len(steps)} 条步骤记录。"
                             "失败记录会标明具体文件与原因（不存在/权限/空间/中断等）。"))
        close = QPushButton("关闭")
        close.clicked.connect(self.accept)
        lay.addWidget(close)


# ---------------- 日志页 ----------------
class LogsPage(QWidget):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(14)
        title = QLabel("执行日志")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        sub = QLabel("每次执行的完整记录：可查看步骤详情、失败原因与撤回")
        sub.setObjectName("pageSub")
        lay.addWidget(sub)
        top = QHBoxLayout()
        refresh = QPushButton("刷新")
        refresh.setObjectName("secondary")
        refresh.clicked.connect(self.refresh)
        open_dir = QPushButton("打开日志目录")
        open_dir.setObjectName("secondary")
        open_dir.clicked.connect(self._open_dir)
        self.detail_btn = QPushButton("查看执行详情")
        self.detail_btn.clicked.connect(self._detail)
        self.undo_btn = QPushButton("撤回此任务…")
        self.undo_btn.setObjectName("danger")
        self.undo_btn.clicked.connect(self._undo)
        export_btn = QPushButton("导出 CSV")
        export_btn.setObjectName("secondary")
        export_btn.clicked.connect(self._export_csv)
        self.report_btn = QPushButton("导出诊断报告（反馈给作者）…")
        self.report_btn.setObjectName("secondary")
        self.report_btn.clicked.connect(self._export_report)
        for b in (refresh, open_dir, self.detail_btn, self.undo_btn, export_btn,
                  self.report_btn):
            top.addWidget(b)
        top.addStretch(1)
        lay.addLayout(top)
        hint = QLabel("点击任一行可查看「几点执行、执行逻辑、卡在哪一步、哪个文件、"
                      "失败原因与错误代码」；撤回可回滚文件变动；右上角可导出诊断报告反馈给作者。")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["开始", "结束", "任务", "状态", "文件(完成/总数)", "复核结果"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setColumnWidth(0, 130)
        self.table.setColumnWidth(1, 130)
        self.table.setColumnWidth(2, 170)
        lay.addWidget(self.table, 1)
        self._rows: list[tuple] = []
        self.refresh()

    def _open_dir(self) -> None:
        from ..config import LOG_DIR
        os.startfile(LOG_DIR) if os.path.isdir(LOG_DIR) else None

    def _export_report(self) -> None:
        from ..core.report import export_report
        r = self._selected_row()
        base, _ = QFileDialog.getSaveFileName(
            self, "保存诊断报告（会同时生成 .txt 与 .json）",
            f"有备_诊断报告_{time.strftime('%Y%m%d_%H%M')}.txt",
            "文本报告 (*.txt)")
        if not base:
            return
        try:
            txt_p, json_p = export_report(
                self.service.config, self.service.manifest, base,
                run_id=r[0] if r else None)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "导出失败", str(e))
            return
        box = QMessageBox(self)
        box.setWindowTitle("诊断报告已导出")
        box.setText(
            "已生成两份文件（可直接发给作者 QQ 978572374）：\n"
            f"  · 人读版：{txt_p}\n  · 机读版：{json_p}\n\n"
            "报告含错误代码、原因分析与处理建议，已脱敏配置。")
        open_btn = box.addButton("打开所在文件夹", QMessageBox.ActionRole)
        box.addButton("确定", QMessageBox.AcceptRole)
        box.exec()
        if box.clickedButton() is open_btn:
            os.startfile(os.path.dirname(txt_p))

    def _export_csv(self) -> None:
        import csv
        path, _ = QFileDialog.getSaveFileName(
            self, "导出执行日志", "anxin_logs.csv", "CSV (*.csv)")
        if not path:
            return
        names = {t["id"]: t["name"] for t in self.service.config.tasks}
        runs = self.service.manifest.recent_runs(limit=1000)
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["开始", "结束", "任务", "状态", "模式", "完成/总数",
                            "数据量(B)", "复核结果", "错误", "已撤回"])
                for r in runs:
                    w.writerow([
                        _ts(r[2]), _ts(r[3]), names.get(r[1], r[1]), r[4], r[5],
                        f"{r[7]}/{r[6]}", r[8] or 0, r[9] or "", r[10] or "",
                        "是" if self.service.manifest.is_undone(r[0]) else ""])
            QMessageBox.information(self, "导出完成", f"已导出 {len(runs)} 条记录：\n{path}")
        except OSError as e:
            QMessageBox.warning(self, "导出失败", str(e))

    def _selected_row(self):
        row = self.table.currentRow()
        return self._rows[row] if 0 <= row < len(self._rows) else None

    def refresh(self) -> None:
        runs = self.service.manifest.recent_runs(limit=100)
        names = {t["id"]: t["name"] for t in self.service.config.tasks}
        self._rows = runs
        self.table.setRowCount(0)
        for r in runs:
            (run_id, task_id, started, finished, status, mode,
             total, done, bdone, verify, error) = r
            row = self.table.rowCount()
            self.table.insertRow(row)
            status_text = {"success": "成功", "failed": "失败",
                           "cancelled": "取消", "running": "执行中"}.get(status, status)
            if error:
                status_text += f"（{error[:30]}）"
            if self.service.manifest.is_undone(run_id):
                status_text += " [已撤回]"
            for col, text in enumerate([
                    _ts(started), _ts(finished),
                    names.get(task_id, task_id[:8]),
                    status_text, f"{done}/{total}", verify or ""]):
                self.table.setItem(row, col, QTableWidgetItem(str(text)))

    def _detail(self) -> None:
        r = self._selected_row()
        if not r:
            QMessageBox.information(self, "提示", "请先选择一行运行记录。")
            return
        names = {t["id"]: t["name"] for t in self.service.config.tasks}
        dlg = RunDetailDialog(self.service.manifest, r,
                              names.get(r[1], r[1][:8]), self)
        dlg.exec()

    def _undo(self) -> None:
        from ..core.engine import undo_run
        r = self._selected_row()
        if not r:
            QMessageBox.information(self, "提示", "请先选择一行运行记录。")
            return
        run_id, task_id = r[0], r[1]
        task = self.service.config.get_task(task_id)
        if not task:
            QMessageBox.warning(self, "无法撤回", "找不到该运行对应的任务配置。")
            return
        if self.service.manifest.is_undone(run_id):
            QMessageBox.information(self, "提示", "该运行已撤回过，不能重复撤回。")
            return
        files = self.service.manifest.run_files(run_id)
        if not files:
            QMessageBox.information(self, "提示",
                                    "该运行没有文件变动（如试运行或无变更），无需撤回。")
            return
        actions = {"new": "新增", "overwrite": "覆盖（存有旧版）",
                   "recycle": "回收（源端删除）"}
        summary = (f"将撤回 {_ts(r[2])} 的运行：共 {len(files)} 项文件变动。\n"
                   "新增文件移入回收站、被覆盖的旧版本还原、被回收的文件还原。")
        dlg = ConfirmDialog("撤回此任务", summary,
                            [f"[{actions.get(a, a)}] {p}" for p, a, _, _ in files],
                            confirm_word="确认撤回", parent=self)
        dlg.exec()
        if not dlg.confirmed:
            return
        try:
            rep = undo_run(task, self.service.manifest, run_id)
        except Exception as e:
            QMessageBox.warning(self, "撤回失败", str(e))
            return
        msg = (f"撤回完成：还原 {rep['restored']} 个，"
               f"新增文件移入回收站 {rep['moved']} 个，失败 {len(rep['failed'])} 个。")
        if rep["failed"]:
            msg += "\n" + "\n".join(
                f"{f['path']}: {f['reason']}" for f in rep["failed"][:5])
        QMessageBox.information(self, "撤回结果", msg)
        self.refresh()


# ---------------- 查重页 ----------------
class _DedupWorker(QThread):
    progress = Signal(dict)
    finished = Signal(list)

    def __init__(self, root: str, parent=None):
        super().__init__(parent)
        self.root = root
        self.token = CancelToken()

    def run(self) -> None:
        groups = find_duplicates(self.root, self.token,
                                 lambda e: self.progress.emit(e))
        self.finished.emit(groups)


class DedupPage(QWidget):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(14)
        title = QLabel("重复文件清理")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        sub = QLabel("按 大小 → 部分哈希 → 全量哈希 三级筛选识别重复文件，删除进回收站")
        sub.setObjectName("pageSub")
        lay.addWidget(sub)
        row = QHBoxLayout()
        self.dir_edit = QLineEdit()
        self.dir_edit.setPlaceholderText("选择要查重的目录（如 F:\\）")
        pick = QPushButton("浏览…")
        pick.setObjectName("secondary")
        pick.clicked.connect(self._pick)
        self.scan_btn = QPushButton("开始扫描")
        self.scan_btn.clicked.connect(self._scan)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setObjectName("secondary")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self._cancel)
        row.addWidget(self.dir_edit, 1)
        row.addWidget(pick)
        row.addWidget(self.scan_btn)
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        lay.addWidget(self.progress)
        self.summary = QLabel("选择目录后点击「开始扫描」。删除操作优先进系统回收站，"
                              "且需二次复核确认。")
        self.summary.setObjectName("muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["文件", "大小", "修改时间"])
        self.tree.setColumnWidth(0, 420)
        self.tree.setIconSize(QSize(30, 30))
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.itemDoubleClicked.connect(self._preview_item)
        lay.addWidget(self.tree, 1)
        bottom = QHBoxLayout()
        keep_new = QPushButton("每组保留最新")
        keep_new.setObjectName("secondary")
        keep_new.clicked.connect(lambda: self._auto_select("newest"))
        keep_first = QPushButton("每组保留第一个")
        keep_first.setObjectName("secondary")
        keep_first.clicked.connect(lambda: self._auto_select("first"))
        self.del_btn = QPushButton("删除选中项…")
        self.del_btn.setObjectName("danger")
        self.del_btn.setEnabled(False)
        self.del_btn.clicked.connect(self._delete_selected)
        bottom.addWidget(keep_new)
        bottom.addWidget(keep_first)
        bottom.addStretch(1)
        bottom.addWidget(self.del_btn)
        lay.addLayout(bottom)
        self.groups: list[dict] = []
        self.worker: _DedupWorker | None = None
        self._updating = False

    def _pick(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择目录")
        if d:
            self.dir_edit.setText(d)

    def _scan(self) -> None:
        root = self.dir_edit.text().strip()
        if not root or not os.path.isdir(root):
            QMessageBox.warning(self, "提示", "请选择有效目录。")
            return
        self.tree.clear()
        self.summary.setText("扫描中…")
        self.progress.setVisible(True)
        self.cancel_btn.setVisible(True)
        self.scan_btn.setEnabled(False)
        self.worker = _DedupWorker(root, self)
        self.worker.finished.connect(self._done)
        self.worker.start()

    def _cancel(self) -> None:
        if self.worker:
            self.worker.token.cancel.set()

    def _done(self, groups: list) -> None:
        self.progress.setVisible(False)
        self.cancel_btn.setVisible(False)
        self.scan_btn.setEnabled(True)
        self.groups = groups
        waste = sum(g["waste"] for g in groups)
        self.summary.setText(
            f"发现 {len(groups)} 组重复文件，可释放空间 {fmt_bytes(waste)}。"
            "勾选要删除的副本（每组至少保留一个）。")
        self._updating = True
        self.tree.clear()
        for g in groups:
            parent = QTreeWidgetItem([
                f"重复组 · {len(g['files'])} 份 · 浪费 {fmt_bytes(g['waste'])}",
                fmt_bytes(g["size"]), ""])
            parent.setFlags(parent.flags() & ~Qt.ItemIsUserCheckable)
            self.tree.addTopLevelItem(parent)
            from .preview import file_icon
            for f in g["files"]:
                try:
                    mt = time.strftime("%Y-%m-%d %H:%M",
                                       time.localtime(os.path.getmtime(f)))
                except OSError:
                    mt = "--"
                child = QTreeWidgetItem([f, fmt_bytes(g["size"]), mt])
                child.setFlags(child.flags() | Qt.ItemIsUserCheckable)
                child.setCheckState(0, Qt.Unchecked)
                child.setData(0, Qt.UserRole, f)
                child.setIcon(0, file_icon(f, 30))
                child.setToolTip(0, "双击可预览")
                parent.addChild(child)
            parent.setExpanded(False)
        self._updating = False
        self._refresh_del_btn()

    def _preview_item(self, item, _col: int = 0) -> None:
        p = item.data(0, Qt.UserRole)
        if p:
            from .preview import PreviewDialog
            dlg = PreviewDialog(self)
            dlg.show_path(p)
            dlg.exec()

    def _on_item_changed(self, *_args) -> None:
        if not self._updating:
            self._refresh_del_btn()

    def _checked_paths(self) -> list[str]:
        paths = []
        for i in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(i)
            for j in range(parent.childCount()):
                child = parent.child(j)
                if child.checkState(0) == Qt.Checked:
                    paths.append(child.data(0, Qt.UserRole))
        return paths

    def _refresh_del_btn(self) -> None:
        self.del_btn.setEnabled(len(self._checked_paths()) > 0)

    def _auto_select(self, strategy: str) -> None:
        self._updating = True
        for i in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(i)
            children = [parent.child(j) for j in range(parent.childCount())]
            if not children:
                continue
            keep_idx = 0
            if strategy == "newest":
                times = [c.text(2) for c in children]
                keep_idx = times.index(max(times))
            for j, c in enumerate(children):
                c.setCheckState(0, Qt.Unchecked if j == keep_idx else Qt.Checked)
        self._updating = False
        self._refresh_del_btn()

    def _delete_selected(self) -> None:
        paths = self._checked_paths()
        if not paths:
            return
        total = sum(os.path.getsize(p) for p in paths if os.path.exists(p))
        dlg = ConfirmDialog(
            "删除重复文件",
            f"此操作将删除 {len(paths)} 个文件（共 {fmt_bytes(total)}）。"
            "文件将优先进系统回收站；无法进回收站的将被永久删除，不可恢复！",
            paths, confirm_word="确认删除", parent=self)
        dlg.exec()
        if not dlg.confirmed:
            return
        failed = delete_files(paths)
        if failed:
            QMessageBox.warning(self, "部分失败",
                                f"{len(failed)} 个文件删除失败：\n" +
                                "\n".join(failed[:5]))
        else:
            QMessageBox.information(self, "完成",
                                    f"已删除 {len(paths)} 个文件。")
        self._scan()


# ---------------- 搜索页 ----------------
class _IndexWorker(QThread):
    progress = Signal(dict)
    finished = Signal(int)

    def __init__(self, index: FileIndex, roots: list[str], parent=None):
        super().__init__(parent)
        self.index = index
        self.roots = roots
        self.token = CancelToken()

    def run(self) -> None:
        n = self.index.rebuild(self.roots, self.token,
                               lambda e: self.progress.emit(e))
        self.finished.emit(n)


class SearchPage(QWidget):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        from ..config import DB_DIR
        self.index = FileIndex(os.path.join(DB_DIR, "file_index.db"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(14)
        title = QLabel("文件搜索")
        title.setObjectName("pageTitle")
        lay.addWidget(title)

        row1 = QHBoxLayout()
        self.kw = QLineEdit()
        self.kw.setPlaceholderText("输入文件名关键字（空格分隔多个词）…")
        self.kw.returnPressed.connect(self._search)
        self.ext = QLineEdit()
        self.ext.setPlaceholderText("扩展名，如 jpg,mp4（可空）")
        self.ext.setMaximumWidth(200)
        self.size_combo = QComboBox()
        self.size_combo.addItems(["大小不限", ">10MB", ">100MB", ">1GB", "<1MB"])
        search_btn = QPushButton("搜索")
        search_btn.clicked.connect(self._search)
        row1.addWidget(self.kw, 1)
        row1.addWidget(self.ext)
        row1.addWidget(self.size_combo)
        row1.addWidget(search_btn)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        self.idx_btn = QPushButton("重建索引（备份目录）")
        self.idx_btn.setObjectName("secondary")
        self.idx_btn.clicked.connect(self._rebuild)
        self.sel_all = QPushButton("全选结果")
        self.sel_all.setObjectName("secondary")
        self.sel_all.clicked.connect(self._toggle_select_all)
        self.del_btn = QPushButton("批量删除选中…")
        self.del_btn.setObjectName("danger")
        self.del_btn.clicked.connect(self._delete_selected)
        self.idx_status = QLabel("")
        self.idx_status.setObjectName("muted")
        for b in (self.idx_btn, self.sel_all, self.del_btn):
            row2.addWidget(b)
        row2.addWidget(self.idx_status, 1)
        lay.addLayout(row2)
        hint = QLabel("支持按关键词、扩展名、大小筛选；批量删除优先进系统回收站，"
                      "需输入确认文字二次复核。删除后自动刷新索引与结果。")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["✓", "路径", "大小", "修改时间", "操作"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setColumnWidth(0, 40)
        self.table.setColumnWidth(1, 480)
        self.table.setIconSize(QSize(34, 34))
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setAlternatingRowColors(True)
        self.table.cellDoubleClicked.connect(self._preview_row)
        lay.addWidget(self.table, 1)
        self._all_selected = False
        self._hit_paths: list[str] = []

    def _rebuild(self) -> None:
        roots = sorted({t["target"] for t in self.service.config.tasks
                        if t.get("type") == "local" or t.get("target")})
        roots = [r for r in roots if os.path.isdir(r)]
        if not roots:
            QMessageBox.information(self, "提示", "暂无可索引的备份目录。")
            return
        self.idx_btn.setEnabled(False)
        self.idx_status.setText("索引构建中…")
        self._iw = _IndexWorker(self.index, roots, self)
        self._iw.finished.connect(self._index_done)
        self._iw.start()

    def _index_done(self, n: int) -> None:
        self.idx_btn.setEnabled(True)
        self.idx_status.setText(f"索引完成，共 {n} 条。")

    def _search(self) -> None:
        kw = self.kw.text().strip()
        exts = [e.strip() for e in self.ext.text().split(",") if e.strip()]
        min_s = max_s = None
        sel = self.size_combo.currentIndex()
        if sel == 1:
            min_s = 10 * 1024**2
        elif sel == 2:
            min_s = 100 * 1024**2
        elif sel == 3:
            min_s = 1024**3
        elif sel == 4:
            max_s = 1024**2
        hits = self.index.search(kw, exts or None, min_s, max_s)
        self.table.setRowCount(0)
        self._hit_paths = [h[0] for h in hits]
        from .preview import file_icon
        for path, name, size, mtime in hits:
            row = self.table.rowCount()
            self.table.insertRow(row)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setCheckState(Qt.Unchecked)
            self.table.setItem(row, 0, chk)
            pitem = QTableWidgetItem(path)
            pitem.setIcon(file_icon(path, 34))
            pitem.setToolTip("双击行预览图片/文本内容")
            self.table.setItem(row, 1, pitem)
            self.table.setItem(row, 2, QTableWidgetItem(fmt_bytes(size)))
            self.table.setItem(row, 3, QTableWidgetItem(_ts(mtime)))
            btn = QPushButton("打开位置")
            btn.setObjectName("secondary")
            btn.clicked.connect(lambda _=False, p=path: subprocess.run(
                ["explorer", "/select,", os.path.normpath(p)]))
            self.table.setCellWidget(row, 4, btn)
        self._all_selected = False
        self.idx_status.setText(f"找到 {len(hits)} 个结果。")

    def _preview_row(self, row: int, _col: int = 0) -> None:
        if 0 <= row < len(self._hit_paths):
            from .preview import PreviewDialog
            dlg = PreviewDialog(self)
            dlg.show_path(self._hit_paths[row])
            dlg.exec()

    def _checked_paths(self) -> list[str]:
        return [self.table.item(r, 1).text()
                for r in range(self.table.rowCount())
                if self.table.item(r, 0) and
                self.table.item(r, 0).checkState() == Qt.Checked]

    def _toggle_select_all(self) -> None:
        self._all_selected = not self._all_selected
        state = Qt.Checked if self._all_selected else Qt.Unchecked
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0):
                self.table.item(r, 0).setCheckState(state)
        self.sel_all.setText("取消全选" if self._all_selected else "全选结果")

    def _delete_selected(self) -> None:
        from ..core.dedup import delete_files
        paths = self._checked_paths()
        if not paths:
            QMessageBox.information(self, "提示", "请先勾选要删除的结果。")
            return
        total = sum(os.path.getsize(p) for p in paths if os.path.exists(p))
        dlg = ConfirmDialog(
            "批量删除搜索结果",
            f"此操作将删除 {len(paths)} 个文件（共 {fmt_bytes(total)}）。"
            "文件将优先进系统回收站；无法进回收站的将被永久删除，不可恢复！",
            paths, confirm_word="确认删除", parent=self)
        dlg.exec()
        if not dlg.confirmed:
            return
        failed = delete_files(paths)
        if failed:
            QMessageBox.warning(self, "部分失败",
                                f"{len(failed)} 个文件删除失败：\n" +
                                "\n".join(failed[:5]))
        else:
            QMessageBox.information(self, "完成",
                                    f"已删除 {len(paths)} 个文件。")
        self._rebuild()
        self._search()


# ---------------- 修复页 ----------------
class _InspectWorker(QThread):
    finished = Signal(dict)

    def __init__(self, inspector, tasks: list[dict], parent=None):
        super().__init__(parent)
        self.inspector = inspector
        self.tasks = tasks
        self.token = CancelToken()

    def run(self) -> None:
        summary = {"tasks": 0, "checked": 0, "corrupted": [], "repaired": []}
        for t in self.tasks:
            if self.token.cancel.is_set():
                break
            try:
                rep = self.inspector.inspect(t, sample_ratio=0.10, token=self.token)
                summary["tasks"] += 1
                summary["checked"] += rep.get("checked", 0)
                for f in rep.get("corrupted", []):
                    summary["corrupted"].append(f"{t['name']}: {f}")
                for f in rep.get("repaired", []):
                    summary["repaired"].append(f"{t['name']}: {f}")
            except Exception as e:  # noqa: BLE001
                summary["corrupted"].append(f"{t['name']}: 巡检异常 {e}")
        self.finished.emit(summary)


class RepairPage(QWidget):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(14)
        title = QLabel("修复向导")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        sub = QLabel("一键诊断 ADB、设备连接、手机存储、任务路径与磁盘空间，"
                     "并提供自动修复与深度巡检")
        sub.setObjectName("pageSub")
        lay.addWidget(sub)
        row = QHBoxLayout()
        diag_btn = QPushButton("开始诊断")
        diag_btn.clicked.connect(self._diagnose)
        self.inspect_btn = QPushButton("深度巡检（抽检哈希）")
        self.inspect_btn.setObjectName("secondary")
        self.inspect_btn.clicked.connect(self._deep_inspect)
        row.addWidget(diag_btn)
        row.addWidget(self.inspect_btn)
        row.addStretch(1)
        lay.addLayout(row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        holder.setObjectName("transparentPage")
        self.list_lay = QVBoxLayout(holder)
        self.list_lay.setAlignment(Qt.AlignTop)
        self.list_lay.setSpacing(10)
        self.list_lay.setContentsMargins(0, 0, 8, 0)
        scroll.setWidget(holder)
        lay.addWidget(scroll, 1)

    def _deep_inspect(self) -> None:
        tasks = [t for t in self.service.config.tasks if t.get("enabled")]
        if not tasks:
            QMessageBox.information(self, "提示", "没有已启用的任务。")
            return
        self.inspect_btn.setEnabled(False)
        self.inspect_btn.setText("巡检中…")
        self._iw = _InspectWorker(self.service.inspector, tasks, self)

        def done(summary):
            self.inspect_btn.setEnabled(True)
            self.inspect_btn.setText("深度巡检（抽检哈希）")
            msg = (f"巡检 {summary['tasks']} 个任务，抽检 {summary['checked']} 个文件。\n"
                   f"发现损坏 {len(summary['corrupted'])} 个，自动修复 "
                   f"{len(summary['repaired'])} 个。")
            if summary["corrupted"]:
                msg += "\n" + "\n".join(summary["corrupted"][:10])
            QMessageBox.information(self, "深度巡检结果", msg)

        self._iw.finished.connect(done)
        self._iw.start()

    def _diagnose(self) -> None:
        from ..core.repair import diagnose, fix_adb
        while self.list_lay.count():
            item = self.list_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        results = diagnose(self.service.config.tasks)
        if not any(not r["ok"] for r in results):
            lbl = QLabel("✓ 一切正常，未发现需要修复的问题。")
            lbl.setStyleSheet("font-size:15px;")
            self.list_lay.addWidget(lbl)
        for r in results:
            card = Card()
            h = QHBoxLayout(card)
            icon = "✓" if r["ok"] else "✗"
            color = "#107c10" if r["ok"] else "#d13438"
            ilbl = QLabel(icon)
            ilbl.setStyleSheet(f"color:{color}; font-size:18px; font-weight:700;")
            text = QLabel(f"{r['name']}：{r['detail']}")
            text.setWordWrap(True)
            h.addWidget(ilbl)
            h.addWidget(text, 1)
            if r.get("fix_label"):
                btn = QPushButton(r["fix_label"])
                btn.clicked.connect(lambda _=False, b=btn: self._fix_adb(b))
                h.addWidget(btn)
            self.list_lay.addWidget(card)

    def _fix_adb(self, btn) -> None:
        from ..core.repair import fix_adb
        btn.setEnabled(False)
        btn.setText("下载中…")
        try:
            path = fix_adb()
            QMessageBox.information(self, "修复完成", f"ADB 已就绪：\n{path}")
        except Exception as e:
            QMessageBox.warning(self, "修复失败", str(e))
        finally:
            btn.setText("重新诊断")
            btn.setEnabled(True)
            self._diagnose()


# ---------------- 恢复中心 ----------------
class RestorePage(QWidget):
    """恢复中心：浏览备份 / 覆盖前版本 / 回收站，并还原到原位置或指定目录。"""

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self._rows: list[dict] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(14)
        title = QLabel("恢复中心")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        sub = QLabel("从备份中找文件并还原：当前备份 / 覆盖前历史版本 / 回收站文件")
        sub.setObjectName("pageSub")
        lay.addWidget(sub)

        row = QHBoxLayout()
        self.task_combo = QComboBox()
        self.task_combo.setMinimumWidth(240)
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["当前备份文件", "覆盖前历史版本", "回收站文件"])
        self.kw = QLineEdit()
        self.kw.setPlaceholderText("按文件名/路径关键字过滤…")
        self.kw.returnPressed.connect(self._load)
        self.load_btn = QPushButton("扫描/刷新")
        self.load_btn.clicked.connect(self._load)
        row.addWidget(QLabel("任务"))
        row.addWidget(self.task_combo)
        row.addWidget(QLabel("范围"))
        row.addWidget(self.mode_combo)
        row.addWidget(self.kw, 1)
        row.addWidget(self.load_btn)
        lay.addLayout(row)

        self.info_lbl = QLabel("选择任务后点击「扫描/刷新」。")
        self.info_lbl.setObjectName("muted")
        self.info_lbl.setWordWrap(True)
        lay.addWidget(self.info_lbl)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["✓", "文件（相对路径）", "大小", "时间", "操作"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setColumnWidth(0, 40)
        self.table.setColumnWidth(1, 560)
        self.table.setColumnWidth(2, 90)
        self.table.setColumnWidth(3, 140)
        self.table.setIconSize(QSize(34, 34))
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setAlternatingRowColors(True)
        self.table.cellDoubleClicked.connect(self._preview_row)
        lay.addWidget(self.table, 1)

        btns = QHBoxLayout()
        sel_all = QPushButton("全选")
        sel_all.setObjectName("secondary")
        sel_all.clicked.connect(self._select_all)
        self.restore_btn = QPushButton("还原选中到原位置…")
        self.restore_btn.setObjectName("danger")
        self.restore_btn.clicked.connect(lambda: self._restore(False))
        self.restore_to_btn = QPushButton("还原选中到指定文件夹…")
        self.restore_to_btn.setObjectName("secondary")
        self.restore_to_btn.clicked.connect(lambda: self._restore(True))
        self.purge_btn = QPushButton("清空回收站（不可恢复）…")
        self.purge_btn.setObjectName("danger")
        self.purge_btn.clicked.connect(self._purge_recycle)
        for b in (sel_all, self.restore_btn, self.restore_to_btn):
            btns.addWidget(b)
        btns.addStretch(1)
        btns.addWidget(self.purge_btn)
        lay.addLayout(btns)
        self.service.config_changed_hint = True
        self.refresh_tasks()

    def refresh_tasks(self) -> None:
        cur = self.task_combo.currentData()
        self.task_combo.clear()
        for t in self.service.config.tasks:
            if t.get("target"):
                self.task_combo.addItem(f"{t['name']}  ({t['target']})", t["id"])
        if cur:
            i = self.task_combo.findData(cur)
            if i >= 0:
                self.task_combo.setCurrentIndex(i)

    def _task(self) -> dict | None:
        tid = self.task_combo.currentData()
        return self.service.config.get_task(tid) if tid else None

    def _load(self) -> None:
        from ..core.restore import (list_backup_files, list_overwritten_versions,
                                    list_recycled)
        task = self._task()
        if not task:
            self.info_lbl.setText("暂无可查看的任务。")
            return
        kw = self.kw.text().strip()
        mode = self.mode_combo.currentIndex()
        self.table.setRowCount(0)
        self._rows = []
        self.info_lbl.setText("扫描中…")
        try:
            if mode == 0:
                items = [{"rel": r, "src": os.path.join(task["target"], r),
                          "size": s, "mtime": m}
                         for r, s, m in list_backup_files(task, kw, 800)]
            elif mode == 1:
                items = list_overwritten_versions(task, kw, 800)
            else:
                items = list_recycled(task, kw, 800)
        except Exception as e:  # noqa: BLE001
            self.info_lbl.setText(f"扫描失败：{e}")
            return
        self.info_lbl.setText(
            f"共 {len(items)} 个文件" + (f"（关键字：{kw}）" if kw else ""))
        for it in items:
            row = self.table.rowCount()
            self.table.insertRow(row)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setCheckState(Qt.Unchecked)
            self.table.setItem(row, 0, chk)
            rel = it["rel"] + (f"   [{it['bucket']}]" if it.get("bucket") else
                               (f"   [版本 {it['run_id']}]" if it.get("run_id") else ""))
            name_item = QTableWidgetItem(rel)
            from .preview import file_icon
            name_item.setIcon(file_icon(it["src"], 34))
            name_item.setToolTip("双击行可预览图片/文本/文件夹内容")
            self.table.setItem(row, 1, name_item)
            self.table.setItem(row, 2, QTableWidgetItem(fmt_bytes(it["size"])))
            self.table.setItem(row, 3, QTableWidgetItem(_ts(it["mtime"])))
            btn = QPushButton("还原此文件")
            btn.setObjectName("secondary")
            btn.clicked.connect(lambda _=False, r=row: self._restore_one(r))
            self.table.setCellWidget(row, 4, btn)
            self._rows.append(it)

    def _select_all(self) -> None:
        for r in range(self.table.rowCount()):
            self.table.item(r, 0).setCheckState(Qt.Checked)

    def _checked(self) -> list[dict]:
        return [self._rows[r] for r in range(self.table.rowCount())
                if self.table.item(r, 0) and
                self.table.item(r, 0).checkState() == Qt.Checked]

    def _preview_row(self, row: int, _col: int = 0) -> None:
        if not (0 <= row < len(self._rows)):
            return
        from .preview import PreviewDialog
        dlg = PreviewDialog(self)
        dlg.show_path(self._rows[row]["src"])
        dlg.exec()

    def _restore_one(self, row: int) -> None:
        self._do_restore([self._rows[row]])

    def _restore(self, to_dir: bool) -> None:
        items = self._checked()
        if not items:
            QMessageBox.information(self, "提示", "请先勾选要还原的文件。")
            return
        dest = None
        if to_dir:
            dest = QFileDialog.getExistingDirectory(self, "选择还原到的文件夹")
            if not dest:
                return
        self._do_restore(items, dest)

    def _purge_recycle(self) -> None:
        import shutil as _sh
        task = self._task()
        if not task:
            return
        recy = os.path.join(task["target"], ".Recycle")
        if not os.path.isdir(recy):
            QMessageBox.information(self, "提示", "回收站为空，无需清理。")
            return
        cnt = total = 0
        names = []
        for dp, _, fns in os.walk(recy):
            for fn in fns:
                p = os.path.join(dp, fn)
                try:
                    total += os.path.getsize(p)
                except OSError:
                    pass
                cnt += 1
                if len(names) < 50:
                    names.append(os.path.relpath(p, recy))
        if cnt == 0:
            QMessageBox.information(self, "提示", "回收站为空，无需清理。")
            return
        dlg = ConfirmDialog(
            "清空回收站",
            f"将永久删除「{task['name']}」回收站内 {cnt} 个文件（{fmt_bytes(total)}），"
            "包括被覆盖/删除的旧文件与还原前存档，删除后无法恢复！",
            names, confirm_word="确认清空", parent=self)
        dlg.exec()
        if not dlg.confirmed:
            return
        try:
            _sh.rmtree(recy)
            os.makedirs(recy, exist_ok=True)
            self.service.manifest.audit(
                "purge_recycle", f"清空回收站：{cnt} 个文件 / {total} 字节", task["id"])
            QMessageBox.information(self, "完成", f"已清空回收站（释放 {fmt_bytes(total)}）。")
        except OSError as e:
            QMessageBox.warning(self, "失败", str(e))
        self._load()

    def _do_restore(self, items: list[dict], dest_root: str | None = None) -> None:
        from ..core.restore import restore_items
        task = self._task()
        if not task:
            return
        where = dest_root or (task["target"] + "（原位置）")
        dlg = ConfirmDialog(
            "还原文件",
            f"将把 {len(items)} 个文件还原到：{where}\n"
            "目标位置若已有同名文件，会先移入备份目录的 .Recycle/_pre_restore_ 存档（可找回）。"
            "还原后会逐文件校验哈希。",
            [i["rel"] for i in items], confirm_word="确认还原", parent=self)
        dlg.exec()
        if not dlg.confirmed:
            return
        payload = [{"src": i["src"], "rel": i["rel"]} for i in items]
        rep = restore_items(task, payload, dest_root)
        msg = (f"还原成功 {rep['restored']} 个（哈希校验通过 {rep['verified']}），"
               f"原文件已存档 {rep['replaced_backup']} 个，失败 {len(rep['failed'])} 个。")
        if rep["failed"]:
            msg += "\n" + "\n".join(
                f"{f['path']}: {f['reason']}" for f in rep["failed"][:5])
        QMessageBox.information(self, "还原结果", msg)
        self._load()


# 设置页已迁移到独立模块（v4.1 皮肤/调色盘/作者信息）
from .settings_page import SettingsPage  # noqa: E402,F401
