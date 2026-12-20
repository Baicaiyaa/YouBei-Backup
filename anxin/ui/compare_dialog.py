# -*- coding: utf-8 -*-
"""备份前对比对话框（FreeFileSync 风格预览，只读）：
先扫描源与基准库，列出「新增 / 修改 / 将回收 / 首次采纳 / 保留不删 / 未变化」，
并按确认结果执行；可逐项取消勾选，让个别文件本次不复制、不回收。
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ..core.compare import (ACTION_LABELS, ACTIONABLE, compare_task,
                            summary_text)
from ..logutil import get_logger
from .glass import GlassDialog
from .theme import fmt_bytes, palette

log = get_logger("compare_ui")

MAX_ROWS = 400      # 单任务明细最多展示行数（其余默认执行，避免超长列表卡顿）


def _friendly(exc: BaseException) -> str:
    try:
        from ..core.errcodes import code_for_exception, tag
        return tag(code_for_exception(exc), str(exc))
    except Exception:  # noqa: BLE001
        return str(exc)


class CompareWorker(QThread):
    """后台只读对比（逐任务顺序执行），不修改任何文件。"""

    progress = Signal(str)
    done = Signal(list)

    def __init__(self, tasks: list[dict], manifest, parent=None):
        super().__init__(parent)
        self.tasks = tasks
        self.manifest = manifest
        from ..core.engine import CancelToken
        self.token = CancelToken()

    def cancel(self) -> None:
        self.token.cancel.set()

    def run(self) -> None:
        results = []
        total = len(self.tasks)
        for i, t in enumerate(self.tasks):
            if self.token.cancel.is_set():
                break
            self.progress.emit(f"正在对比（{i + 1}/{total}）：{t['name']}")
            try:
                res = compare_task(t, self.manifest, token=self.token)
                res["task"] = t
            except InterruptedError:
                break
            except Exception as e:  # noqa: BLE001
                log.warning("对比失败 %s: %s", t.get("name"), e)
                res = {"task": t, "error": _friendly(e),
                       "summary": None, "entries": []}
            results.append(res)
        self.done.emit(results)


class CompareDialog(GlassDialog):
    """备份前对比窗口。exec() 返回 Accepted 后：
    - self.run_ids：仍需执行的任务 id（有勾选变更）
    - self.skip_by_task：{task_id: 本次被手动取消的 rel 集合}
    """

    def __init__(self, service, task_ids: list[str], parent=None):
        super().__init__(parent)
        self.service = service
        self.task_ids = list(task_ids)
        self._tasks = [t for t in (service.config.get_task(i)
                                   for i in self.task_ids) if t]
        self._results: list[dict] = []
        self._by_id: dict[str, dict] = {}
        self._rows: list[dict] = []
        self._updating = False
        self._closed = False
        self._worker: CompareWorker | None = None
        self.skip_by_task: dict[str, set[str]] = {}
        self.run_ids: list[str] = []

        self.setWindowTitle("备份前对比")
        self.setModal(True)
        self._theme = service.config.get("theme", "mist")
        self._pal = palette(self._theme)
        self._build_ui()

    # ---------------- 界面 ----------------
    def _build_ui(self) -> None:
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(26, 22, 26, 18)
        self.lay.setSpacing(10)

        title = QLabel("备份前对比")
        title.setStyleSheet("font-size: 20px; font-weight: 800;")
        self.lay.addWidget(title)

        sub = QLabel("只读扫描，不改动任何文件；确认差异后再执行。"
                     "「增量备份」只增不删，「全量镜像」会把源端已删除的文件移入回收站。")
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        self.lay.addWidget(sub)

        # 扫描进度
        self.scan_row = QHBoxLayout()
        self.scan_lbl = QLabel("准备对比…")
        self.scan_lbl.setObjectName("tiny")
        self.scan_bar = QProgressBar()
        self.scan_bar.setRange(0, 0)
        self.scan_bar.setTextVisible(False)
        self.scan_bar.setFixedHeight(10)
        self.scan_bar.setMaximumWidth(260)
        self.scan_row.addWidget(self.scan_lbl, 1)
        self.scan_row.addWidget(self.scan_bar)
        self.lay.addLayout(self.scan_row)

        # 任务选择 + 摘要
        pick_row = QHBoxLayout()
        pick_row.setSpacing(10)
        pick_lbl = QLabel("任务")
        pick_lbl.setObjectName("muted")
        self.task_combo = QComboBox()
        self.task_combo.setMinimumWidth(320)
        self.task_combo.currentIndexChanged.connect(self._on_task_changed)
        self.mode_lbl = QLabel("")
        self.mode_lbl.setObjectName("tiny")
        pick_row.addWidget(pick_lbl)
        pick_row.addWidget(self.task_combo, 1)
        pick_row.addWidget(self.mode_lbl)
        self.lay.addLayout(pick_row)

        self.summary_lbl = QLabel("正在读取源目录并比对差异…")
        self.summary_lbl.setWordWrap(True)
        self.summary_lbl.setStyleSheet("font-weight: 600;")
        self.lay.addWidget(self.summary_lbl)

        self.error_lbl = QLabel("")
        self.error_lbl.setWordWrap(True)
        self.error_lbl.setStyleSheet(f"color: {self._pal['err']}; font-weight: 600;")
        self.error_lbl.setVisible(False)
        self.lay.addWidget(self.error_lbl)

        # 差异明细表
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["执行", "操作", "文件", "大小", "说明"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.Fixed)
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.Fixed)
        hdr.setSectionResizeMode(4, QHeaderView.Interactive)
        self.table.setColumnWidth(0, 54)
        self.table.setColumnWidth(1, 82)
        self.table.setColumnWidth(3, 92)
        self.table.setColumnWidth(4, 330)
        self.table.itemChanged.connect(self._on_item_changed)
        self.lay.addWidget(self.table, 1)

        self.note_lbl = QLabel(
            "勾选 = 本次执行；取消勾选 = 该文件本次不复制 / 不回收（以后对比仍会提示）。")
        self.note_lbl.setObjectName("tiny")
        self.lay.addWidget(self.note_lbl)

        # 底部按钮
        btns = QHBoxLayout()
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setObjectName("secondary")
        self.cancel_btn.clicked.connect(self.reject)
        self.start_btn = QPushButton("开始备份")
        self.start_btn.setEnabled(False)
        self.start_btn.clicked.connect(self._accept_run)
        btns.addStretch(1)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.start_btn)
        self.lay.addLayout(btns)

    # ---------------- 扫描 ----------------
    def start_scan(self) -> None:
        for t in self._tasks:
            self.task_combo.addItem(t["name"], t["id"])
        self._worker = CompareWorker(self._tasks, self.service.manifest, self)
        self._worker.progress.connect(self._on_progress)
        self._worker.done.connect(self._on_done)
        self._worker.start()

    def _on_progress(self, text: str) -> None:
        if not self._closed:
            self.scan_lbl.setText(text)

    def _on_done(self, results: list) -> None:
        if self._closed:
            return
        self._results = results
        self._by_id = {r["task"]["id"]: r for r in results}
        self.scan_bar.setVisible(False)
        self.scan_lbl.setText("对比完成（只读扫描，未改动任何文件）")
        # 填充下拉框状态提示
        for i, tid in enumerate(self._task_ids_in_combo()):
            r = self._by_id.get(tid)
            t = self.service.config.get_task(tid)
            if r is None:
                text = f"{t['name']}（未对比）"
            elif r.get("error"):
                text = f"{t['name']}（对比失败）"
            else:
                s = r["summary"]
                changes = s["new"] + s["modified"] + s.get("remove", 0)
                text = f"{t['name']}（{'需处理 %d 项' % changes if changes else '无变化'}）"
            self.task_combo.setItemText(i, text)
        self._on_task_changed()

    def _task_ids_in_combo(self) -> list[str]:
        return [self.task_combo.itemData(i) for i in range(self.task_combo.count())]

    # ---------------- 明细渲染 ----------------
    def _current_id(self) -> str | None:
        return self.task_combo.currentData()

    def _on_task_changed(self, *_args) -> None:
        tid = self._current_id()
        r = self._by_id.get(tid) if tid else None
        self._updating = True
        try:
            self.table.setRowCount(0)
            self._rows = []
            if r is None:
                self.summary_lbl.setText("正在对比…" if not self._results
                                         else "该任务未参与本次对比。")
                self.error_lbl.setVisible(False)
                self.mode_lbl.setText("")
                return
            t = r["task"]
            mode_txt = ("全量镜像（完全一致）" if t.get("mode") == "mirror"
                        else "增量备份（只增不删）")
            self.mode_lbl.setText(mode_txt)
            if r.get("error"):
                self.summary_lbl.setText("对比失败——该任务本次不会执行。")
                self.error_lbl.setText(r["error"])
                self.error_lbl.setVisible(True)
                return
            self.error_lbl.setVisible(False)
            summary = r["summary"]
            entries = r.get("entries", [])
            for e in entries[:MAX_ROWS]:
                self._append_row(e)
            self._render_summary(summary)   # 行渲染完再统计勾选数
            if len(entries) > MAX_ROWS:
                self.note_lbl.setText(
                    f"列表仅显示前 {MAX_ROWS} 项（共 {len(entries)} 项待关注）；"
                    "未显示的项目保持默认执行。")
            else:
                self.note_lbl.setText(
                    "勾选 = 本次执行；取消勾选 = 该文件本次不复制 / 不回收"
                    "（以后对比仍会提示）。")
        finally:
            self._updating = False
        self._refresh_buttons()

    def _append_row(self, e: dict) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        action = e["action"]
        pal = self._pal
        check_item = QTableWidgetItem("")
        if action in ACTIONABLE:
            check_item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled |
                                Qt.ItemIsSelectable)
            check_item.setCheckState(Qt.Checked)
        else:
            check_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            check_item.setText("—")
        self.table.setItem(row, 0, check_item)

        op_item = QTableWidgetItem(ACTION_LABELS.get(action, action))
        color = {"new": pal["ok"], "modified": pal["warn"],
                 "remove": pal["err"]}.get(action)
        if color:
            from PySide6.QtGui import QColor
            op_item.setForeground(QColor(color))
        self.table.setItem(row, 1, op_item)

        path_item = QTableWidgetItem(e["rel"])
        path_item.setToolTip(e["rel"])
        self.table.setItem(row, 2, path_item)

        size_txt = fmt_bytes(e["size"])
        if action == "modified" and e.get("old_size") is not None:
            size_txt = f"{fmt_bytes(e['old_size'])} → {size_txt}"
        self.table.setItem(row, 3, QTableWidgetItem(size_txt))

        reason_item = QTableWidgetItem(e.get("reason", ""))
        reason_item.setToolTip(e.get("reason", ""))
        self.table.setItem(row, 4, reason_item)
        self._rows.append({"rel": e["rel"], "action": action})

    def _render_summary(self, summary: dict) -> None:
        picked = self._count_checked()
        total_actionable = (summary["new"] + summary["modified"] +
                            (summary.get("remove", 0) if summary.get("mode") == "mirror" else 0))
        base = summary_text(summary)
        if total_actionable:
            base += f"　｜　本次已勾选 {picked}/{total_actionable} 项"
        else:
            base += "　｜　无需备份"
        self.summary_lbl.setText(base)

    def _count_checked(self) -> int:
        n = 0
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and (it.flags() & Qt.ItemIsUserCheckable) and \
                    it.checkState() == Qt.Checked:
                n += 1
        return n

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating or item.column() != 0:
            return
        tid = self._current_id()
        r = self._by_id.get(tid) if tid else None
        if r and r.get("summary"):
            self._render_summary(r["summary"])
        self._refresh_buttons()

    # ---------------- 结果计算 ----------------
    def _current_skip_set(self) -> set[str]:
        """当前任务表格里被取消勾选的可执行文件。"""
        skipped: set[str] = set()
        for row, meta in enumerate(self._rows):
            if meta["action"] not in ACTIONABLE:
                continue
            it = self.table.item(row, 0)
            if it and it.checkState() != Qt.Checked:
                skipped.add(meta["rel"])
        return skipped

    def _recompute(self) -> tuple[list[str], dict[str, set[str]]]:
        """返回 (需执行的任务 id, 每任务跳过集合)。隐藏行（超过 MAX_ROWS）默认执行。"""
        run_ids: list[str] = []
        skips: dict[str, set[str]] = {}
        cur_id = self._current_id()
        for tid in self._task_ids_in_combo():
            r = self._by_id.get(tid)
            if r is None or r.get("error"):
                continue
            s = r["summary"]
            actionable = s["new"] + s["modified"] + s.get("remove", 0)
            if actionable <= 0:
                continue
            task_skips: set[str] = set()
            if tid == cur_id:
                task_skips = self._current_skip_set()
            # 是否还有可执行项（隐藏行默认执行；被取消勾选的仅限当前任务已渲染行）
            total_actionable = sum(1 for e in r.get("entries", [])
                                   if e["action"] in ACTIONABLE)
            remaining = total_actionable - (len(task_skips) if tid == cur_id else 0)
            if remaining > 0:
                run_ids.append(tid)
                if task_skips:
                    skips[tid] = task_skips
        return run_ids, skips

    def _refresh_buttons(self) -> None:
        scanning = bool(self._worker and self._worker.isRunning() and
                        not self._results)
        if scanning or not self._results:
            self.start_btn.setEnabled(False)
            self.start_btn.setText("对比中…")
            return
        run_ids, skips = self._recompute()
        self.start_btn.setEnabled(bool(run_ids))
        if run_ids:
            self.start_btn.setText(f"开始备份（{len(run_ids)} 个任务）")
        else:
            self.start_btn.setText("无需备份")

    def _accept_run(self) -> None:
        run_ids, skips = self._recompute()
        if not run_ids:
            return
        self.run_ids = run_ids
        self.skip_by_task = skips
        self.accept()

    # ---------------- 生命周期 ----------------
    def closeEvent(self, event):
        self._closed = True
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
        super().closeEvent(event)

    def reject(self) -> None:
        self._closed = True
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
        super().reject()

    def exec_centered(self) -> int:
        """居中显示（固定宽高，限制在屏幕内）。"""
        self.setFixedSize(920, 640)
        parent = self.parent()
        screen = parent.screen() if parent is not None else None
        if screen is None:
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            screen = app.primaryScreen() if app else None
        avail = screen.availableGeometry() if screen is not None else None
        if parent is not None:
            geo = parent.frameGeometry()
            x = geo.center().x() - self.width() // 2
            y = geo.center().y() - self.height() // 2
        elif avail is not None:
            x = avail.center().x() - self.width() // 2
            y = avail.center().y() - self.height() // 2
        else:
            x = y = 80
        if avail is not None:
            x = max(avail.left() + 12, min(x, avail.right() - self.width() - 12))
            y = max(avail.top() + 12, min(y, avail.bottom() - self.height() - 12))
        self.move(x, y)
        self.start_scan()
        return self.exec()
