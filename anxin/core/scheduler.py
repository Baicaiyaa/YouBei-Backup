# -*- coding: utf-8 -*-
"""定时调度：APScheduler 实现每天/每周/每月/间隔N小时；磁盘空间预警；
开机自启动注册（Windows 注册表 Run 键）。
"""
from __future__ import annotations

import os
import shutil
import sys
import winreg

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from ..logutil import get_logger
from ..config import drive_alert_threshold

log = get_logger("scheduler")

AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "YouBei"


class TaskScheduler:
    """任务调度器。executor(task_id) 由外部注入，真正执行备份。"""

    def __init__(self, executor, on_alert=None):
        self.scheduler = BackgroundScheduler(timezone=None)
        self.executor = executor
        self.on_alert = on_alert or (lambda msg: None)
        self.scheduler.start()
        log.info("调度器已启动")

    def schedule_task(self, task: dict) -> None:
        """按任务配置注册/更新调度。schedule.type:
        manual / interval{hours} / daily{hour,minute} /
        weekly{weekday,hour,minute} / monthly{day,hour,minute}
        """
        job_id = f"task_{task['id']}"
        self.unschedule(task["id"])
        sched = task.get("schedule", {})
        stype = sched.get("type", "manual")
        if not task.get("enabled") or stype == "manual":
            return
        trigger = None
        if stype == "interval":
            trigger = IntervalTrigger(hours=float(sched.get("hours", 24)))
        elif stype == "interval_min":
            trigger = IntervalTrigger(minutes=max(1, int(sched.get("minutes", 30))))
        elif stype == "daily":
            trigger = CronTrigger(hour=int(sched.get("hour", 3)),
                                  minute=int(sched.get("minute", 0)))
        elif stype == "weekly":
            trigger = CronTrigger(day_of_week=int(sched.get("weekday", 0)),
                                  hour=int(sched.get("hour", 3)),
                                  minute=int(sched.get("minute", 0)))
        elif stype == "monthly":
            trigger = CronTrigger(day=int(sched.get("day", 1)),
                                  hour=int(sched.get("hour", 3)),
                                  minute=int(sched.get("minute", 0)))
        if trigger:
            self.scheduler.add_job(
                self._guarded, trigger, id=job_id, args=[task["id"]],
                misfire_grace_time=3600, coalesce=True,
                max_instances=1, replace_existing=True)
            log.info("任务已调度: %s (%s)", task["name"], stype)

    def _guarded(self, task_id: str) -> None:
        """单个任务异常不影响调度器整体。"""
        try:
            self.executor(task_id)
        except Exception as e:
            log.exception("计划任务执行异常(%s): %s", task_id, e)

    def unschedule(self, task_id: str) -> None:
        job_id = f"task_{task_id}"
        if self.scheduler.get_job(job_id):
            self.scheduler.remove_job(job_id)

    def next_run(self, task_id: str):
        job = self.scheduler.get_job(f"task_{task_id}")
        return job.next_run_time if job else None

    def schedule_space_watchdog(self, drives: list[str], interval_min: int = 60):
        """磁盘空间看门狗：低于阈值时告警并返回 False。"""
        def check():
            for d in drives:
                try:
                    usage = shutil.disk_usage(d + "\\")
                except OSError:
                    continue
                threshold = drive_alert_threshold(d, usage.total)
                if usage.free < threshold:
                    self.on_alert(
                        f"磁盘 {d} 剩余空间不足：{usage.free / 1024**3:.1f}GB，"
                        f"低于预警阈值 {threshold / 1024**3:.0f}GB，"
                        f"建议清理或暂停相关备份任务。")
        self.scheduler.add_job(check, IntervalTrigger(minutes=interval_min),
                               id="space_watchdog", replace_existing=True)

    def shutdown(self) -> None:
        self.scheduler.shutdown(wait=False)


def set_autostart(enable: bool) -> bool:
    """注册/取消开机自启。返回是否成功。"""
    if getattr(sys, "frozen", False):  # 便携版 exe
        value = f'"{sys.executable}" --minimized'
    else:
        exe = sys.executable
        script = os.path.join(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))), "main.py")
        value = f'"{exe}" "{script}" --minimized'
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY,
                            0, winreg.KEY_SET_VALUE) as key:
            if enable:
                winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, value)
            else:
                try:
                    winreg.DeleteValue(key, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        log.info("开机自启: %s", "开启" if enable else "关闭")
        return True
    except OSError as e:
        log.error("设置开机自启失败: %s", e)
        return False
