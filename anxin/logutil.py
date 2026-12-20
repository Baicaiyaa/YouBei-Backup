# -*- coding: utf-8 -*-
"""日志系统：按大小轮转的文本日志 + 每次备份任务的独立审计记录。"""
from __future__ import annotations

import logging
import logging.handlers
import os
import time

_LOGGER_INITIALISED = False


def init_logging(log_dir: str, level: int = logging.INFO) -> logging.Logger:
    """初始化全局日志。日志文件自动轮转，避免无限膨胀。"""
    global _LOGGER_INITIALISED
    os.makedirs(log_dir, exist_ok=True)
    logger = logging.getLogger("anxin")
    if _LOGGER_INITIALISED:
        return logger
    logger.setLevel(level)
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    fh = logging.handlers.RotatingFileHandler(
        os.path.join(log_dir, "anxin.log"),
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    fh.setFormatter(fmt)
    logger.addHandler(fh)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    _LOGGER_INITIALISED = True
    logger.info("日志系统初始化完成，目录: %s", log_dir)
    return logger


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"anxin.{name}")


class RunTimer:
    """任务耗时统计。"""

    def __init__(self) -> None:
        self.start = time.time()

    def elapsed(self) -> float:
        return time.time() - self.start

    def elapsed_text(self) -> str:
        s = int(self.elapsed())
        h, s = divmod(s, 3600)
        m, s = divmod(s, 60)
        return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
