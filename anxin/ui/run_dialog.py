# -*- coding: utf-8 -*-
"""执行进度对话框：开始（启动确认）→ 进行（阶段/进度/速度/日志）→ 完成（结果报告）。
支持隐藏到托盘后台继续运行；由服务层信号驱动。"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QProgressBar,
    QPushButton, QStackedLayout, QVBoxLayout, QWidget,
)

from .theme import palette, fmt_bytes, fmt_eta
from .widgets import Card, SmoothProgressBar
from .glass import GlassDialog

STAGES = [("precheck", "预检"), ("scan", "扫描"), ("plan", "计划"),
          ("transfer", "传输"), ("verify", "复核"), ("commit", "提交"),
          ("finish", "完成")]


class RunDialog(GlassDialog):
    """执行中心：展示队列中每个任务的开始/进行/完成全过程。"""

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self.setWindowTitle("执行中心 · 有备")
        self.setMinimumSize(780, 560)
        self.resize(820, 600)
        self.setModal(False)
        self._results: list = []       # [(task_name, RunResult)]
        self._logs: list[str] = []
        self._build()
        self._connect()

    # ---------- 构建 ----------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        self.stack = QStackedLayout()
        root.addLayout(self.stack, 1)

        # ---- 进行页 ----
        prog_page = QWidget()
        pl = QVBoxLayout(prog_page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(12)

        self.head_title = QLabel("正在执行备份")
        self.head_title.setObjectName("pageTitle")
        pl.addWidget(self.head_title)
        self.head_sub = QLabel("")
        self.head_sub.setObjectName("pageSub")
        pl.addWidget(self.head_sub)

        # 阶段指示器
        stage_row = QHBoxLayout()
        stage_row.setSpacing(6)
        self.stage_lbls: dict[str, QLabel] = {}
        for key, name in STAGES:
            lbl = QLabel(name)
            lbl.setObjectName("stagePill")
            lbl.setAlignment(Qt.AlignCenter)
            self.stage_lbls[key] = lbl
            stage_row.addWidget(lbl, 1)
        pl.addLayout(stage_row)

        # 当前任务卡
        card = Card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 14, 18, 14)
        cl.setSpacing(8)
        self.cur_task_lbl = QLabel("等待任务启动…")
        self.cur_task_lbl.setObjectName("cardTitle")
        cl.addWidget(self.cur_task_lbl)
        self.cur_path_lbl = QLabel("")
        self.cur_path_lbl.setObjectName("tiny")
        cl.addWidget(self.cur_path_lbl)
        self.bar = SmoothProgressBar()
        self.bar.setValue(0)
        cl.addWidget(self.bar)
        stats = QHBoxLayout()
        self.stat_files = QLabel("文件 0/0")
        self.stat_speed = QLabel("速度 --")
        self.stat_eta = QLabel("剩余 --:--")
        for s in (self.stat_files, self.stat_speed, self.stat_eta):
            s.setObjectName("tiny")
            stats.addWidget(s)
        stats.addStretch(1)
        cl.addLayout(stats)
        self.cur_file_lbl = QLabel("")
        self.cur_file_lbl.setObjectName("muted")
        cl.addWidget(self.cur_file_lbl)
        pl.addWidget(card)

        # 日志区
        log_title = QLabel("执行过程")
        log_title.setObjectName("sectionTitle")
        pl.addWidget(log_title)
        self.log_list = QListWidget()
        self.log_list.setMaximumHeight(170)
        pl.addWidget(self.log_list)

        # 按钮
        btns = QHBoxLayout()
        self.pause_btn = QPushButton("暂停")
        self.pause_btn.setObjectName("secondary")
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.cancel_btn = QPushButton("取消当前任务")
        self.cancel_btn.setObjectName("secondary")
        self.cancel_btn.clicked.connect(self._cancel_current)
        self.hide_btn = QPushButton("隐藏到托盘（后台继续）")
        self.hide_btn.setObjectName("secondary")
        self.hide_btn.clicked.connect(self.hide)
        btns.addWidget(self.pause_btn)
        btns.addWidget(self.cancel_btn)
        btns.addStretch(1)
        btns.addWidget(self.hide_btn)
        pl.addLayout(btns)
        self.stack.addWidget(prog_page)

        # ---- 完成页 ----
        done_page = QWidget()
        dl = QVBoxLayout(done_page)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(12)
        self.done_icon = QLabel("✅")
        self.done_icon.setStyleSheet("font-size: 42px;")
        self.done_icon.setAlignment(Qt.AlignCenter)
        dl.addWidget(self.done_icon)
        self.done_title = QLabel("全部完成")
        self.done_title.setObjectName("pageTitle")
        self.done_title.setAlignment(Qt.AlignCenter)
        dl.addWidget(self.done_title)
        self.done_sub = QLabel("")
        self.done_sub.setObjectName("pageSub")
        self.done_sub.setAlignment(Qt.AlignCenter)
        dl.addWidget(self.done_sub)
        self.done_list = QListWidget()
        dl.addWidget(self.done_list, 1)
        row = QHBoxLayout()
        self.detail_btn = QPushButton("查看执行日志")
        self.detail_btn.setObjectName("secondary")
        self.detail_btn.clicked.connect(self._open_logs)
        self.report_btn = QPushButton("导出问题报告（含错误代码）…")
        self.report_btn.setObjectName("secondary")
        self.report_btn.clicked.connect(self._export_report)
        self.report_btn.setVisible(False)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.hide)
        row.addWidget(self.detail_btn)
        row.addWidget(self.report_btn)
        row.addStretch(1)
        row.addWidget(close_btn)
        dl.addLayout(row)
        self.stack.addWidget(done_page)
        self._cur_task_id: str | None = None
        self._cur_stage = "precheck"

    def refresh_theme(self) -> None:
        """皮肤/主题色切换后刷新阶段胶囊配色。"""
        self._set_stage(self._cur_stage)

    def _connect(self) -> None:
        s = self.service
        s.task_started.connect(self._on_started)
        s.task_progress.connect(self._on_progress)
        s.task_finished.connect(self._on_finished)
        s.queue_changed.connect(self._on_queue)
        s.task_queued.connect(self._on_queued)

    # ---------- 外部入口 ----------
    def begin(self) -> None:
        """开始新一批执行时调用：重置为进行页。"""
        self._results.clear()
        self._logs.clear()
        self.log_list.clear()
        self.bar.setValue(0)
        self.stack.setCurrentIndex(0)
        self._reset_stages()
        self.head_title.setText("正在执行备份")
        self._update_queue_text()

    # ---------- 阶段样式 ----------
    def _reset_stages(self) -> None:
        pal = palette(self.service.config.get("theme", "light"))
        for lbl in self.stage_lbls.values():
            lbl.setStyleSheet(
                f"border-radius: 11px; padding: 4px 10px; font-size: 12px;"
                f"background: {pal['input']}; color: {pal['text3']};")
        self._stage_idx = 0

    def _set_stage(self, key: str) -> None:
        self._cur_stage = key
        pal = palette(self.service.config.get("theme", "mist"))
        keys = [k for k, _ in STAGES]
        idx = keys.index(key) if key in keys else 0
        for i, k in enumerate(keys):
            lbl = self.stage_lbls[k]
            if i < idx:
                lbl.setStyleSheet(
                    f"border-radius: 11px; padding: 4px 10px; font-size: 12px;"
                    f"background: {pal['ok_soft']}; color: {pal['ok']}; font-weight: 600;")
            elif i == idx:
                lbl.setStyleSheet(
                    f"border-radius: 11px; padding: 4px 10px; font-size: 12px;"
                    f"background: {pal['accent']}; color: #ffffff; font-weight: 700;")
            else:
                lbl.setStyleSheet(
                    f"border-radius: 11px; padding: 4px 10px; font-size: 12px;"
                    f"background: {pal['input']}; color: {pal['text3']};")

    def _log(self, text: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.log_list.addItem(f"[{ts}] {text}")
        self.log_list.scrollToBottom()
        while self.log_list.count() > 300:
            self.log_list.takeItem(0)

    # ---------- 服务信号 ----------
    def _on_started(self, task_id: str) -> None:
        task = self.service.config.get_task(task_id) or {}
        self._cur_task_id = task_id
        self.stack.setCurrentIndex(0)
        self._reset_stages()
        self._set_stage("precheck")
        self.cur_task_lbl.setText(f"当前任务：{task.get('name', task_id)}")
        self.cur_path_lbl.setText(f"{task.get('source', '')}  →  {task.get('target', '')}")
        self.cur_file_lbl.setText("")
        self.bar.setValue(0)
        self.stat_files.setText("文件 0/0")
        self.stat_speed.setText("速度 --")
        self.stat_eta.setText("剩余 --:--")
        self._paused = False
        self.pause_btn.setText("暂停")
        self._log(f"开始任务：{task.get('name', task_id)}")
        self._update_queue_text()

    def _on_queued(self, task_id: str, pos: int) -> None:
        task = self.service.config.get_task(task_id) or {}
        self._log(f"排队（第 {pos} 位）：{task.get('name', task_id)}")
        self._update_queue_text()

    def _on_queue(self, *_args) -> None:
        self._update_queue_text()

    def _update_queue_text(self) -> None:
        names = {t["id"]: t["name"] for t in self.service.config.tasks}
        parts = []
        if self.service.workers:
            parts.append("正在执行：" + "、".join(
                names.get(t, t) for t in self.service.workers))
        if self.service.queue:
            parts.append("排队中：" + " → ".join(
                names.get(t, t) for t in self.service.queue))
        self.head_sub.setText("    ".join(parts) if parts else "当前没有执行中的任务")
        self.cancel_btn.setEnabled(bool(self.service.workers))

    def _on_progress(self, task_id: str, event: dict) -> None:
        phase = event.get("phase", "")
        if task_id != self._cur_task_id and len(self.service.workers) == 1:
            return
        if phase == "scan":
            self._set_stage("scan")
            self.cur_file_lbl.setText(f"正在扫描源目录… 已发现 {event.get('scanned', 0)} 个文件")
            self.stat_files.setText(f"扫描 {event.get('scanned', 0)}")
        elif phase == "transfer":
            self._set_stage("transfer")
            idx, total = event.get("index", 0), event.get("total", 0)
            f = event.get("file", "")
            self.cur_file_lbl.setText(f"正在传输 {idx}/{total}：{os.path.basename(f)}")
            self.stat_files.setText(f"文件 {idx}/{total}")
        elif phase == "transfer_bytes":
            self._set_stage("transfer")
            pct = event.get("percent", 0)
            self.bar.setValueSmooth(int(pct))
            sp = event.get("speed")
            self.stat_speed.setText(f"速度 {fmt_bytes(sp)}/s" if sp else "速度 --")
            self.stat_eta.setText(f"剩余 {fmt_eta(event.get('eta'))}"
                                  if sp else "剩余 --:--")

    def _on_finished(self, task_id: str, result) -> None:
        name = result.task.get("name", task_id)
        self._results.append((name, result))
        status = {"success": "成功", "failed": "有失败项", "cancelled": "已取消"}.get(
            result.status, result.status)
        self._log(f"任务结束：{name} → {status}")
        # 如果队列仍有任务，继续显示进行页（下一任务 started 会刷新）
        if not self.service.workers and not self.service.queue:
            QTimer.singleShot(350, self._show_done)

    def _show_done(self) -> None:
        if not self._results:
            return
        ok_all = all(r.status == "success" for _, r in self._results)
        self.done_icon.setText("✅" if ok_all else "⚠️")
        self.done_title.setText("全部完成" if ok_all else "执行完成（部分任务需要处理）")
        total_files = sum(len(r.copied) for _, r in self._results)
        total_bytes = sum(r.bytes_done for _, r in self._results)
        total_adopt = sum(len(r.adopted) for _, r in self._results)
        self.done_sub.setText(
            f"共 {len(self._results)} 个任务  ·  复制 {total_files} 个文件"
            f"（{fmt_bytes(total_bytes)}）  ·  采纳已有 {total_adopt} 个")
        self.done_list.clear()
        for name, r in self._results:
            mark = "✅" if r.status == "success" else "⚠️"
            extra = ""
            if r.failures:
                extra = f"  —  {len(r.failures)} 个文件失败：{r.failures[0]['reason'][:40]}"
            self.done_list.addItem(
                f"{mark}  {name}    复制 {len(r.copied)} / 采纳 {len(r.adopted)} / "
                f"回收 {len(r.recycled)} / 失败 {len(r.failures)}  ·  "
                f"{fmt_bytes(r.bytes_done)}  ·  耗时 {r.timer.elapsed_text()}{extra}")
            for f in r.failures[:5]:
                self.done_list.addItem(f"        ✗ {f['path']}  →  {f['reason']}")
        # 有失败/取消 → 显示「导出问题报告」按钮
        need_report = any(r.status != "success" for _, r in self._results)
        self.report_btn.setVisible(need_report)
        self.stack.setCurrentIndex(1)

    def _export_report(self) -> None:
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        from ..core.report import export_report
        base, _ = QFileDialog.getSaveFileName(
            self, "保存问题诊断报告（.txt + .json）",
            f"有备_问题报告_{time.strftime('%Y%m%d_%H%M')}.txt",
            "文本报告 (*.txt)")
        if not base:
            return
        try:
            txt_p, json_p = export_report(self.service.config,
                                          self.service.manifest, base)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "导出失败", str(e))
            return
        QMessageBox.information(
            self, "问题报告已导出",
            f"已生成：\n{txt_p}\n{json_p}\n\n"
            "报告包含：错误代码、失败文件与原因分析、处理建议、执行步骤时间线。\n"
            "请发给作者 QQ 978572374，作者会据此定位并发布修复版本。")

    # ---------- 按钮 ----------
    def _toggle_pause(self) -> None:
        self._paused = not getattr(self, "_paused", False)
        for tid in self.service.workers:
            self.service.pause_task(tid, self._paused)
        self.pause_btn.setText("继续" if self._paused else "暂停")
        self._log("已暂停（点击继续恢复）" if self._paused else "已继续执行")

    def _cancel_current(self) -> None:
        for tid in list(self.service.workers):
            self.service.cancel_task(tid)
            self._log("已请求取消当前任务…")

    def _open_logs(self) -> None:
        self.hide()
        win = self.parent()
        if win is not None and hasattr(win, "_switch"):
            win._switch(3)

    def closeEvent(self, event):
        # 关闭按钮 = 隐藏，任务继续在后台执行
        if self.service.workers or self.service.queue:
            event.ignore()
            self.hide()
        else:
            event.accept()
