# -*- coding: utf-8 -*-
"""主窗口（v2.0 重构）：侧边导航 + 页面堆叠 + 执行中心对话框 + 系统托盘。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import QAction, QCloseEvent, QIcon, QPainter, QPixmap, QColor
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QPushButton, QStackedWidget, QSystemTrayIcon, QMenu, QVBoxLayout, QWidget,
)

from .theme import qss, palette, set_custom_accent
from .pages import (DashboardPage, TasksPage, LogsPage, DedupPage,
                    SearchPage, RestorePage, RepairPage)
from .settings_page import SettingsPage
from .dialogs import TaskEditDialog
from .run_dialog import RunDialog
from .compare_dialog import CompareDialog
from .widgets import BackdropWidget, _rgba
from . import winblur
from .icons import nav_icon, brand_pixmap, brand_icon
from .about import AboutDialog
from .. import AUTHOR, AUTHOR_BILI_URL
from ..service import BackupService
from ..logutil import get_logger
from PySide6.QtCore import QEasingCurve, QPropertyAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect

log = get_logger("ui")


def _make_icon(color: str = "#0a84ff") -> QIcon:
    return brand_icon(128)


NAV = [("仪表盘", "dashboard"), ("备份任务", "tasks"), ("恢复中心", "restore"),
       ("执行日志", "logs"), ("重复文件", "dedup"), ("文件搜索", "search"),
       ("修复向导", "repair"), ("设置", "settings")]


class MainWindow(QMainWindow):
    def __init__(self, service: BackupService):
        super().__init__()
        self.service = service
        from . import glass
        glass.set_config(service.config)
        self.setWindowTitle("有备 · 数据备份中心")
        self.setWindowIcon(_make_icon())
        self.resize(1280, 820)
        self.setMinimumSize(1080, 720)

        # 实时模糊需要透明窗口底（由系统对窗口后方实时虚化）
        self._blur_on = False
        if bool(service.config.get("realtime_blur", True)):
            self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._backdrop = BackdropWidget(service.config.get("theme", "mist"))
        self._backdrop.setObjectName("root")
        central = self._backdrop
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._page_anim = None

        # ---------- 侧边导航 ----------
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(212)
        side_lay = QVBoxLayout(sidebar)
        side_lay.setContentsMargins(14, 20, 14, 16)
        side_lay.setSpacing(4)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setFixedSize(38, 38)
        logo.setPixmap(brand_pixmap(38))
        logo.setStyleSheet("background: transparent;")
        brand.addWidget(logo)
        bt = QVBoxLayout()
        bt.setSpacing(0)
        t1 = QLabel("有备")
        t1.setObjectName("appTitle")
        t2 = QLabel("稳定 · 可靠 · 可复核")
        t2.setObjectName("appSub")
        bt.addWidget(t1)
        bt.addWidget(t2)
        brand.addLayout(bt)
        brand.addStretch(1)
        side_lay.addLayout(brand)
        side_lay.addSpacing(14)
        nav_hint = QLabel("功能导航")
        nav_hint.setObjectName("tiny")
        side_lay.addWidget(nav_hint)
        side_lay.addSpacing(2)

        self.nav_btns: list[QPushButton] = []
        self.pages = QStackedWidget()
        classes = [DashboardPage, TasksPage, RestorePage, LogsPage, DedupPage,
                   SearchPage, RepairPage, SettingsPage]
        for i, ((name, icon_name), cls) in enumerate(zip(NAV, classes)):
            btn = QPushButton(name)
            btn.setObjectName("nav")
            btn.setCheckable(True)
            btn.setFocusPolicy(Qt.NoFocus)   # 不保留键盘焦点，避免选中项出现虚线焦点框
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, idx=i: self._switch(idx))
            side_lay.addWidget(btn)
            self.nav_btns.append(btn)
            if cls is TasksPage or cls is SettingsPage:
                page = cls(service, self)
            else:
                page = cls(service)
            self.pages.addWidget(page)
        side_lay.addStretch(1)

        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        side_lay.addWidget(sep)
        # 作者信息固化（防篡改）：点击打开 B 站主页
        self.author_btn = QPushButton(f"© 关于作者 · {AUTHOR}")
        self.author_btn.setObjectName("ghost")
        self.author_btn.setCursor(Qt.PointingHandCursor)
        self.author_btn.setToolTip("点击查看作者联系方式：B站 / 网易云音乐 / QQ")
        self.author_btn.clicked.connect(self._open_about)
        side_lay.addWidget(self.author_btn)
        self.status_lbl = QLabel("就绪")
        self.status_lbl.setObjectName("tiny")
        self.status_lbl.setWordWrap(True)
        side_lay.addWidget(self.status_lbl)

        root.addWidget(sidebar)
        root.addWidget(self.pages, 1)
        self.setCentralWidget(central)
        self.nav_btns[0].setChecked(True)

        # ---------- 执行中心对话框 ----------
        self.run_dialog = RunDialog(service, self)

        # ---------- 服务信号 ----------
        service.task_started.connect(self._on_started)
        service.task_progress.connect(self._on_progress)
        service.task_finished.connect(self._on_finished)
        service.task_queued.connect(lambda *_: self._refresh_queue())
        service.queue_changed.connect(lambda *_: self._refresh_queue())
        service.alert.connect(self._on_alert)
        service.device_status.connect(self._on_devices)
        self.dashboard().run_group_clicked.connect(self.run_group)
        self.dashboard().quick_add_clicked.connect(self.quick_add_task)
        self.dashboard().blur_main_changed.connect(self.apply_blur_strength)
        self.dashboard().blur_dialog_changed.connect(self.apply_dialog_blur_strength)

        # ---------- 托盘 ----------
        self._setup_tray()

        # ---------- 设备轮询 ----------
        self._last_online = 0
        self._device_timer = QTimer(self)
        self._device_timer.timeout.connect(self._poll_devices)
        self._device_timer.start(10000)
        QTimer.singleShot(500, self._poll_devices)

        self.apply_theme(service.config.get("theme", "mist"))

    def showEvent(self, event):
        super().showEvent(event)
        # 窗口原生句柄就绪后再启用 DWM 实时模糊（show 后可能被重建，重试一次）
        if self.service.config.get("realtime_blur", True):
            from PySide6.QtCore import QTimer
            QTimer.singleShot(60, lambda: self._apply_blur(True))

    # ---------- 页面访问 ----------
    def dashboard(self) -> DashboardPage:
        return self.pages.widget(0)

    def tasks_page(self) -> TasksPage:
        return self.pages.widget(1)

    def logs_page(self) -> LogsPage:
        return self.pages.widget(3)

    def restore_page(self) -> RestorePage:
        return self.pages.widget(2)

    def _switch(self, idx: int) -> None:
        changed = idx != self.pages.currentIndex()
        self.pages.setCurrentIndex(idx)
        for i, b in enumerate(self.nav_btns):
            b.setChecked(i == idx)
            b.clearFocus()
        if changed:
            self._animate_page(self.pages.currentWidget())
        if idx == 0:
            self.dashboard().refresh()
        elif idx == 2:
            self.restore_page().refresh_tasks()
        elif idx == 3:
            self.logs_page().refresh()

    def _animate_page(self, page: QWidget) -> None:
        """iOS 风格页面淡入 + 轻微上浮（只动画透明度/位移，保证流畅）。"""
        if self._page_anim is not None:
            self._page_anim.stop()
            try:
                self._page_anim.targetObject().setGraphicsEffect(None)
            except Exception:
                pass
        eff = QGraphicsOpacityEffect(page)
        eff.setOpacity(0.0)
        page.setGraphicsEffect(eff)
        anim = QPropertyAnimation(eff, b"opacity", self)
        anim.setDuration(210)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)

        def cleanup():
            try:
                page.setGraphicsEffect(None)
            except Exception:
                pass

        anim.finished.connect(cleanup)
        self._page_anim = anim
        anim.start()

    # ---------- 主题 ----------
    def apply_theme(self, name: str) -> None:
        cfg = self.service.config
        cfg.set("theme", name)
        set_custom_accent(cfg.get("custom_accent", "") or None)
        QApplication.instance().setStyleSheet(qss(name))
        self._backdrop.set_theme(name)
        self.dashboard().apply_theme(name)
        self.tasks_page().refresh()
        self.run_dialog.refresh_theme()
        self._apply_blur(bool(cfg.get("realtime_blur", True)))

    def _open_about(self) -> None:
        dlg = AboutDialog(self)
        dlg.exec_centered()

    def apply_custom_accent(self, hex_color: str) -> None:
        """调色盘选色：全界面重新派生强调色/光斑/色调并即时生效。"""
        self.service.config.set("custom_accent", hex_color or "")
        self.apply_theme(self.service.config.get("theme", "mist"))

    def apply_blur_state(self, on: bool) -> None:
        self.service.config.set("realtime_blur", bool(on))
        self._apply_blur(bool(on))

    def apply_blur_strength(self, value: int) -> None:
        """模糊强度 0-100 实时调整（磨砂层浓度 + 系统着色层透明度）。"""
        v = max(0, min(100, int(value)))
        self.service.config.set("blur_strength", v)
        self._backdrop.set_blur_strength(v / 100)
        if self._blur_on:
            self._apply_blur(True)

    def apply_dialog_blur_state(self, on: bool) -> None:
        """弹窗磨砂独立开关（对之后打开的对话框生效）。"""
        self.service.config.set("dialog_blur", bool(on))

    def apply_dialog_blur_strength(self, value: int) -> None:
        """弹窗模糊强度 0-100（独立于主界面，下一次弹窗生效）。"""
        self.service.config.set("dialog_blur_strength",
                                max(0, min(100, int(value))))

    def _apply_blur(self, on: bool) -> None:
        """启用/关闭系统实时模糊；若启用失败自动退回渐变自绘背景。"""
        hwnd = int(self.winId()) if self.isVisible() else 0
        if on and not hwnd:
            return  # 窗口尚未显示：等 showEvent 后再启用，不算失败
        ok = False
        if on:
            if not self.testAttribute(Qt.WA_TranslucentBackground):
                self.setAttribute(Qt.WA_TranslucentBackground, True)
                if self.isVisible():
                    self.hide()
                    self.show()
                    hwnd = int(self.winId())
            if hwnd:
                pal = palette(self.service.config.get("theme", "mist"))
                c = _rgba(pal["tint"])
                strength = max(0, min(100, int(
                    self.service.config.get("blur_strength", 56))))
                self._backdrop.set_blur_strength(strength / 100)
                ok = winblur.enable_blur(hwnd, c.red(), c.green(), c.blue(),
                                         int(255 * strength / 100), acrylic=False)
            if not ok:
                self._blur_on = False
                self._backdrop.set_blur_mode(False)
                log.warning("实时模糊未生效，已退回渐变背景")
                return
        else:
            if hwnd:
                winblur.disable_blur(hwnd)
            if self.testAttribute(Qt.WA_TranslucentBackground):
                self.setAttribute(Qt.WA_TranslucentBackground, False)
        self._blur_on = on
        self._backdrop.set_blur_mode(on)
        self.update()

    def reload_all(self) -> None:
        self.tasks_page().refresh()
        self.dashboard().refresh()

    # ---------- 任务操作 ----------
    def _open_run_dialog(self) -> None:
        self.run_dialog.begin()
        self.run_dialog.show()
        self.run_dialog.raise_()
        self.run_dialog.activateWindow()

    def _compare_gate(self, task_ids: list[str]):
        """备份前先对比：返回 (需执行任务列表, {任务: 手动跳过文件集合})；取消返回 None。"""
        tasks = [tid for tid in task_ids if self.service.config.get_task(tid)]
        if not tasks:
            return [], {}
        if not self.service.config.get("compare_before_run", True):
            return tasks, {}
        dlg = CompareDialog(self.service, tasks, self)
        if dlg.exec_centered() != QDialog.Accepted:
            self.status_lbl.setText("已取消（对比后未执行任何备份）")
            return None
        return dlg.run_ids, dlg.skip_by_task

    def run_task(self, task_id: str) -> None:
        gate = self._compare_gate([task_id])
        if gate is None:
            return
        run_ids, skips = gate
        if task_id not in run_ids:
            task = self.service.config.get_task(task_id)
            self.status_lbl.setText(
                f"「{task['name'] if task else task_id}」对比后无需要执行的变更，未运行。")
            return
        self._open_run_dialog()
        if self.service.run_task(task_id, skip_rels=skips.get(task_id)):
            self._refresh_queue()
            if task_id in self.service.workers:
                self.tasks_page().set_running(task_id, True)

    def _run_many(self, run_ids: list[str], skips: dict[str, set[str]],
                  label: str) -> int:
        self._open_run_dialog()
        n = 0
        for tid in run_ids:
            if self.service.run_task(tid, skip_rels=skips.get(tid)):
                n += 1
        self.status_lbl.setText(f"已启动「{label}」：{n} 个任务自动排队执行")
        self._refresh_queue()
        for tid in self.service.workers:
            self.tasks_page().set_running(tid, True)
        return n

    def run_group(self, task_type: str) -> None:
        ids = [t["id"] for t in self.service.config.tasks
               if t.get("type") == task_type and t.get("enabled")]
        label = "手机备份" if task_type == "adb" else "电脑备份"
        if not ids:
            self.status_lbl.setText(f"没有已启用的「{label}」任务")
            return
        gate = self._compare_gate(ids)
        if gate is None:
            return
        run_ids, skips = gate
        if not run_ids:
            self.status_lbl.setText(f"「{label}」对比后均无变化，无需备份")
            return
        self._run_many(run_ids, skips, label)

    def run_all(self) -> None:
        ids = [t["id"] for t in self.service.config.tasks if t.get("enabled")]
        if not ids:
            self.status_lbl.setText("没有已启用的任务")
            return
        gate = self._compare_gate(ids)
        if gate is None:
            return
        run_ids, skips = gate
        if not run_ids:
            self.status_lbl.setText("全部任务对比后均无变化，无需备份")
            return
        self._run_many(run_ids, skips, "全部任务")

    def _refresh_queue(self) -> None:
        self.dashboard().set_queue(self.service.queue, self.service.workers)
        self.tasks_page().set_queue(self.service.queue)

    def add_task(self, preset_type: str | None = None) -> None:
        dlg = TaskEditDialog(parent=self, preset_type=preset_type)
        if dlg.exec():
            task = self.service.config.add_task(dlg.task)
            self.service.reload_task(task["id"])
            self.tasks_page().refresh()
            self.dashboard().refresh()
            self.restore_page().refresh_tasks()
            self.status_lbl.setText(f"已新增备份任务：{task['name']}")

    def quick_add_task(self, preset_type: str) -> None:
        self.add_task(preset_type if preset_type in ("adb", "local") else None)

    def edit_task(self, task_id: str) -> None:
        task = self.service.config.get_task(task_id)
        if not task:
            return
        dlg = TaskEditDialog(task, self)
        if dlg.exec():
            self.service.config.update_task(task_id, dlg.task)
            self.service.reload_task(task_id)
            self.tasks_page().refresh()

    def toggle_task(self, task_id: str, enabled: bool) -> None:
        self.service.config.update_task(task_id, {"enabled": enabled})
        self.service.reload_task(task_id)
        self.tasks_page().refresh()
        self.dashboard().refresh()

    def delete_task(self, task_id: str) -> None:
        task = self.service.config.get_task(task_id)
        if not task:
            return
        ret = QMessageBox.question(
            self, "删除任务",
            f"确定删除任务「{task['name']}」？\n"
            "只删除任务配置，不删除任何已备份文件。\n"
            "（配置历史版本可通过「设置 → 导入配置」恢复）")
        if ret == QMessageBox.Yes:
            self.service.cancel_task(task_id)
            self.service.unschedule(task_id)
            self.service.config.delete_task(task_id)
            self.tasks_page().refresh()
            self.dashboard().refresh()

    # ---------- 服务回调 ----------
    def _on_started(self, task_id: str) -> None:
        self.tasks_page().set_running(task_id, True)
        self._refresh_queue()

    def _on_progress(self, task_id: str, event: dict) -> None:
        self.tasks_page().update_progress(task_id, event)

    def _on_finished(self, task_id: str, result) -> None:
        self.tasks_page().set_result(task_id, result)
        name = result.task.get("name", "")
        self.dashboard().add_run_row(name, result)
        self.dashboard().refresh()
        self.status_lbl.setText(f"{name}：{result.status}")
        self._tray.setToolTip(f"有备 · 最近: {name} {result.status}")
        self._refresh_queue()

    def _on_alert(self, msg: str) -> None:
        self.status_lbl.setText(msg)
        self._tray.showMessage("有备 · 提醒", msg,
                               QSystemTrayIcon.Warning, 8000)

    def _on_devices(self, devices: list) -> None:
        self.dashboard().set_devices(devices)
        online = len(devices)
        # 研究采纳功能：手机连接后自动执行手机备份（每次连接仅触发一次）
        if (self.service.config.get("auto_backup_on_connect", False)
                and online > 0 and self._last_online == 0
                and not self.service.workers and not self.service.queue):
            self.status_lbl.setText("检测到手机已连接：自动执行手机备份…")
            self.run_group("adb")
        self._last_online = online

    def _poll_devices(self) -> None:
        self.service.poll_devices()

    # ---------- 托盘 ----------
    def _setup_tray(self) -> None:
        self._tray = QSystemTrayIcon(_make_icon(), self)
        self._tray.setToolTip("有备")
        menu = QMenu()
        show = QAction("打开主界面", self)
        show.triggered.connect(self._show_normal)
        phone = QAction("一键执行 · 手机备份", self)
        phone.triggered.connect(lambda: self.run_group("adb"))
        pc = QAction("一键执行 · 电脑备份", self)
        pc.triggered.connect(lambda: self.run_group("local"))
        quit_act = QAction("退出", self)
        quit_act.triggered.connect(self._quit)
        menu.addAction(show)
        menu.addSeparator()
        menu.addAction(phone)
        menu.addAction(pc)
        menu.addSeparator()
        menu.addAction(quit_act)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._tray_activated)
        self._tray.show()

    def _tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.DoubleClick:
            self._show_normal()

    def _show_normal(self) -> None:
        self.showNormal()
        self.activateWindow()

    def _quit(self) -> None:
        self.service.shutdown()
        self._tray.hide()
        QApplication.instance().quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.service.config.get("minimize_to_tray", True):
            event.ignore()
            self.hide()   # 静默最小化到托盘，不弹提示音/气泡
        else:
            self._quit()
