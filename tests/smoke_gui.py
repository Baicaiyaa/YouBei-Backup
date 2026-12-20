# -*- coding: utf-8 -*-
"""GUI 冒烟测试：离屏模式创建主窗口、切换页面、触发一次试运行任务。"""
import os
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer

from anxin.logutil import init_logging
from anxin.config import ConfigManager
from anxin.service import BackupService
from anxin.ui.main_window import MainWindow


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="anxin_smoke_")
    init_logging(os.path.join(tmp, "logs"))
    app = QApplication(sys.argv)
    cfg = ConfigManager(os.path.join(tmp, "config", "config.json"))
    # 用临时测试任务替换预置任务
    src = os.path.join(tmp, "src")
    dst = os.path.join(tmp, "dst")
    os.makedirs(os.path.join(src, "sub"), exist_ok=True)
    for i in range(30):
        with open(os.path.join(src, "sub", f"f{i}.bin"), "wb") as f:
            f.write(os.urandom(8192))
    cfg._cfg["compare_before_run"] = False
    cfg._cfg["tasks"] = [{
        "id": "smoke1", "name": "冒烟测试任务", "type": "local",
        "source": src, "target": dst, "mode": "mirror",
        "enabled": True, "dry_run": False, "verify_level": "full",
        "recycle_retention_days": 30, "filters": {"exclude_patterns": []},
        "schedule": {"type": "manual"},
    }]
    cfg.save(backup=False)
    service = BackupService(cfg)
    window = MainWindow(service)
    window.show()

    results = {"ok": False, "error": None}

    def run_and_check():
        # 切换所有页面
        for i in range(6):
            window._switch(i)
        window._switch(1)
        window.run_task("smoke1")   # 经主窗口入口：应弹出执行中心对话框
        # 检查完成
        def check():
            if "smoke1" in service.workers:
                QTimer.singleShot(300, check)
                return
            QTimer.singleShot(700, final)  # 完成页在任务结束后 350ms 切换

        def final():
            copied = len(os.listdir(os.path.join(dst, "sub"))) \
                if os.path.isdir(os.path.join(dst, "sub")) else 0
            done_page = window.run_dialog.stack.currentIndex() == 1
            n_res = len(window.run_dialog._results)
            results_ok = done_page and n_res == 1
            results["ok"] = copied == 30 and results_ok
            results["error"] = (f"copied={copied}, done_page={done_page}, "
                                f"results={n_res}")
            app.quit()
        QTimer.singleShot(900, check)

    QTimer.singleShot(800, run_and_check)
    QTimer.singleShot(60000, app.quit)  # 超时保护
    app.exec()
    service.shutdown()
    print("SMOKE:", "PASS" if results["ok"] else f"FAIL {results['error']}")
    return 0 if results["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
