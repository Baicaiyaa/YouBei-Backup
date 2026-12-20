# -*- coding: utf-8 -*-
"""离屏截图 QA：等页面淡入动画结束后捕获（检查玻璃/渐变/布局）。"""
import os
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from anxin.logutil import init_logging
from anxin.config import ConfigManager
from anxin.service import BackupService
from anxin.ui.main_window import MainWindow

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="anxin_shot_")
    init_logging(os.path.join(tmp, "logs"))
    app = QApplication(sys.argv)
    cfg = ConfigManager(os.path.join(tmp, "config", "config.json"))
    src = os.path.join(tmp, "src")
    dst = os.path.join(tmp, "dst")
    os.makedirs(src)
    for i in range(30):
        with open(os.path.join(src, f"file_{i:02d}.bin"), "wb") as f:
            f.write(os.urandom(64 * 1024))
    cfg._cfg["compare_before_run"] = False
    cfg._cfg["tasks"] = [
        {"id": "shot1", "name": "手机相片备份", "type": "adb",
         "source": "/sdcard/DCIM/", "target": r"E:\04_Beifen\相片备份",
         "mode": "incremental", "enabled": True, "dry_run": False,
         "verify_level": "basic", "recycle_retention_days": 30,
         "filters": {}, "schedule": {"type": "daily", "hour": 3, "minute": 0}},
        {"id": "shot2", "name": "镜像备份 01_Music（E→F）", "type": "local",
         "source": src, "target": dst, "mode": "mirror", "enabled": True,
         "dry_run": False, "verify_level": "full", "recycle_retention_days": 30,
         "filters": {}, "schedule": {"type": "manual"}},
    ]
    cfg.save(backup=False)
    service = BackupService(cfg)
    window = MainWindow(service)
    window.resize(1280, 820)
    window.show()
    window.dashboard().set_devices([{"serial": "x", "model": "Xiaomi 17 Pro Max"}])

    def snap(name):
        window.grab().save(os.path.join(OUT, name))
        print("saved", name)

    def snap_dlg(name):
        if window.run_dialog.isVisible():
            window.run_dialog.grab().save(os.path.join(OUT, name))
            print("saved", name)

    pages = [(0, "dashboard"), (1, "tasks"), (2, "restore"), (3, "logs"),
             (4, "dedup"), (5, "search"), (6, "repair"), (7, "settings")]

    def run_task_flow():
        window._switch(1)
        QTimer.singleShot(420, lambda: (
            snap("tasks.png"), window.run_task("shot2"),
            window.run_dialog.resize(840, 640),
            QTimer.singleShot(150, lambda: snap_dlg("run_progress.png")),
            QTimer.singleShot(1600, lambda: (snap_dlg("run_done.png"),
                                             step_pages(0)))))

    def step_pages(i):
        if i >= len(pages):
            app.quit()
            return
        idx, nm = pages[i]
        window._switch(idx)
        QTimer.singleShot(430, lambda: (snap(f"page_{idx}_{nm}.png"),
                                        step_pages(i + 1)))

    # 首次截图：仪表盘（等待数字滚动/圆环动画完成）
    QTimer.singleShot(900, lambda: (snap("dashboard.png"), run_task_flow()))
    QTimer.singleShot(60000, app.quit)
    app.exec()
    service.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
