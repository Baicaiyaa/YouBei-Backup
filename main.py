# -*- coding: utf-8 -*-
"""有备 — 应用入口。支持 --minimized 静默启动（开机自启用）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication

from anxin.logutil import init_logging, get_logger
from anxin.config import ConfigManager, LOG_DIR
from anxin import __version__, AUTHOR_LINE


def ensure_first_run_license(config, log) -> bool:
    """首次使用门禁：未解锁时弹出欢迎页（关注确认 / 兑换码）。
    解锁状态写入配置，之后永久免检；作者本人自动免检。"""
    from anxin.core import license as lic
    state = lic.license_state(config)
    if state.get("unlocked"):
        log.info("授权状态：已解锁（方式=%s）", state.get("method") or "-")
        return True
    # 作者免检：环境变量或 AUTHOR.key 密钥文件
    if lic.is_author_env() or lic.has_author_key():
        lic.unlock(config, "author", "作者本人免检")
        log.info("授权状态：作者本人免检，已自动解锁")
        return True
    # 首次启动：弹出玻璃欢迎门禁
    from anxin.ui import glass
    glass.set_config(config)
    from anxin.ui.gate import FirstRunGateDialog
    dlg = FirstRunGateDialog(config)
    dlg.exec_centered()
    state = lic.license_state(config)
    if state.get("unlocked"):
        log.info("首次门禁已通过：方式=%s", state.get("method"))
        return True
    log.info("用户未完成首次解锁，退出程序")
    return False


def main() -> int:
    log = init_logging(LOG_DIR)
    log.info("有备 v%s 启动 | %s", __version__, AUTHOR_LINE)
    app = QApplication(sys.argv)
    app.setApplicationName("AnXinBackup")
    app.setQuitOnLastWindowClosed(False)

    config = ConfigManager()
    if not ensure_first_run_license(config, log):
        return 0

    from anxin.service import BackupService
    from anxin.ui.main_window import MainWindow
    service = BackupService(config)
    window = MainWindow(service)

    if "--minimized" not in sys.argv:
        window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
