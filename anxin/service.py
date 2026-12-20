# -*- coding: utf-8 -*-
"""服务层：连接核心引擎与 UI。任务在独立线程执行，通过 Qt 信号汇报进度。"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QObject, QThread, Signal

from .logutil import get_logger
from .config import ConfigManager, DB_DIR
from .core.manifest import Manifest
from .core.engine import SyncEngine, LocalProvider, CancelToken
from .core.scheduler import TaskScheduler
from .core import adb as adb_mod
from .core.notify import windows_toast
from .core.search import DeepInspector

log = get_logger("service")


class BackupWorker(QThread):
    """单任务工作线程。信号: progress(dict) / finished(object)"""

    progress = Signal(dict)
    finished = Signal(object)

    def __init__(self, task: dict, manifest: Manifest, parent=None,
                 skip_rels: set[str] | None = None):
        super().__init__(parent)
        self.task = task
        self.manifest = manifest
        self.token = CancelToken()
        self.skip_rels = set(skip_rels or ())
        self._speed_window: list[tuple[float, int]] = []

    def run(self) -> None:
        try:
            provider = self._make_provider()
        except Exception as e:
            from .core.engine import RunResult
            r = RunResult("no-run", self.task)
            r.status = "failed"
            r.errors.append(str(e))
            self.finished.emit(r)
            return
        engine = SyncEngine(self.task, provider, self.manifest,
                            progress=self._on_progress, token=self.token,
                            skip_rels=self.skip_rels)
        result = engine.run()
        self.finished.emit(result)

    def _make_provider(self):
        if self.task["type"] == "adb":
            serial = self.task.get("serial") or None  # 多手机：指定设备序列号
            return adb_mod.AdbProvider(self.task["source"], serial=serial)
        return LocalProvider(self.task["source"])

    def _on_progress(self, event: dict) -> None:
        if event.get("phase") == "transfer_bytes":
            now = time.time()
            self._speed_window.append((now, event["done"]))
            self._speed_window = [(t, d) for t, d in self._speed_window
                                  if now - t <= 5]
            if len(self._speed_window) >= 2:
                span = now - self._speed_window[0][0]
                if span > 0:
                    delta = event["done"] - self._speed_window[0][1]
                    event["speed"] = delta / span
            remaining = event.get("total", 0) - event.get("done", 0)
            if event.get("speed"):
                event["eta"] = remaining / max(event["speed"], 1)
        self.progress.emit(event)

    def pause(self, on: bool) -> None:
        self.token.pause.set() if on else self.token.pause.clear()

    def cancel(self) -> None:
        self.token.cancel.set()


class BackupService(QObject):
    """应用级服务：管理配置、任务队列执行、调度、巡检、通知。

    队列模型：同一时间只运行一个任务（稳定优先，避免多任务抢磁盘 IO）。
    点击多个任务会进入候选队列，前一个完成后自动执行下一个。
    """

    task_started = Signal(str)            # task_id
    task_progress = Signal(str, dict)     # task_id, event
    task_finished = Signal(str, object)   # task_id, RunResult
    task_queued = Signal(str, int)        # task_id, 队列位置
    queue_changed = Signal(list)          # 当前队列 task_id 列表
    alert = Signal(str)                   # 预警消息
    device_status = Signal(list)          # ADB 设备列表

    def __init__(self, config: ConfigManager):
        super().__init__()
        self.config = config
        self.manifest = Manifest(os.path.join(DB_DIR, "manifest.db"))
        self.workers: dict[str, BackupWorker] = {}
        self.queue: list[str] = []
        self._skip_map: dict[str, set[str]] = {}  # 对比预览中手动跳过的文件（按任务）
        self._batch_results: list = []   # 本批（队列全部跑完前）结果，用于合并通知
        self.scheduler = TaskScheduler(self._scheduled_run,
                                       on_alert=lambda m: self.alert.emit(m))
        self.inspector = DeepInspector(self.manifest)
        self._last_devices: list[dict] = []
        for t in self.config.tasks:
            self.scheduler.schedule_task(t)
        self._setup_watchdog()
        # 崩溃恢复：发现上次未完成运行 → 告警提示
        if self.manifest.unfinished_runs():
            self.alert.emit("检测到上次有任务未正常结束，将在下次执行时自动续传。")

    # ---------- 队列执行 ----------
    def run_task(self, task_id: str, skip_rels: set[str] | None = None) -> bool:
        """任务入队。已在运行或队列中时忽略。返回是否成功入队/启动。

        skip_rels：对比预览中用户手动取消的文件（本次跳过复制/回收）。
        """
        if task_id in self.workers or task_id in self.queue:
            return False
        task = self.config.get_task(task_id)
        if not task:
            return False
        if skip_rels is not None:
            self._skip_map[task_id] = set(skip_rels)
        if self.workers:  # 有任务在跑 → 进入候选队列
            self.queue.append(task_id)
            self.task_queued.emit(task_id, len(self.queue))
            self.queue_changed.emit(list(self.queue))
            log.info("任务进入队列（第 %d 位）: %s", len(self.queue), task["name"])
            return True
        return self._start_worker(task)

    def run_group(self, task_type: str) -> int:
        """分组一键执行：task_type 为 'adb'（手机）或 'local'（电脑）。"""
        n = 0
        for t in self.config.tasks:
            if t.get("type") != task_type or not t.get("enabled"):
                continue
            if self.run_task(t["id"]):
                n += 1
        return n

    def run_all(self, only_enabled: bool = True) -> int:
        n = 0
        for t in self.config.tasks:
            if only_enabled and not t.get("enabled"):
                continue
            if self.run_task(t["id"]):
                n += 1
        return n

    def _start_worker(self, task: dict) -> bool:
        task_id = task["id"]
        skips = self._skip_map.pop(task_id, None)
        worker = BackupWorker(task, self.manifest, self, skip_rels=skips)
        worker.progress.connect(
            lambda e, tid=task_id: self.task_progress.emit(tid, e))
        worker.finished.connect(
            lambda r, tid=task_id: self._on_finished(tid, r))
        self.workers[task_id] = worker
        worker.start()
        self.task_started.emit(task_id)
        return True

    def _pump_queue(self) -> None:
        """队列中有任务且当前空闲 → 启动下一个。"""
        if self.workers or not self.queue:
            return
        task_id = self.queue.pop(0)
        self.queue_changed.emit(list(self.queue))
        task = self.config.get_task(task_id)
        if task:
            log.info("队列自动接续: %s", task["name"])
            self._start_worker(task)

    def queued_position(self, task_id: str) -> int:
        """返回队列位置（0=未排队）。"""
        return self.queue.index(task_id) + 1 if task_id in self.queue else 0

    def pause_task(self, task_id: str, on: bool) -> None:
        w = self.workers.get(task_id)
        if w:
            w.pause(on)

    def cancel_task(self, task_id: str) -> None:
        if task_id in self.queue:
            self.queue.remove(task_id)
            self.queue_changed.emit(list(self.queue))
            return
        w = self.workers.get(task_id)
        if w:
            w.cancel()

    def _on_finished(self, task_id: str, result) -> None:
        self.workers.pop(task_id, None)
        self._batch_results.append(result)
        self.task_finished.emit(task_id, result)
        self._pump_queue()  # 前一个完成 → 自动执行队列中下一个
        # 整批（队列全部跑完）才通知一次：避免逐任务刷屏打扰
        if not self.workers and not self.queue:
            self._notify_batch()

    def _notify_batch(self) -> None:
        """合并本批全部结果 → 只弹一次 Windows 通知 / 一次 Webhook。
        规则：全部成功 → 「全部完成」；有失败 → 「需要处理」。用户手动取消不打扰。"""
        results = self._batch_results
        self._batch_results = []
        if not results:
            return
        failed = [r for r in results if r.status == "failed"]
        done = [r for r in results if r.status != "failed"]
        names = {t["id"]: t.get("name", "任务") for t in self.config.tasks}

        def _name(r):
            return r.task.get("name") or names.get(r.task.get("id"), "任务")

        if failed:
            lines = []
            for r in failed[:5]:
                detail = ""
                if r.failures:
                    detail = f"（{r.failures[0]['reason'][:60]}）"
                elif r.errors:
                    detail = f"（{str(r.errors[0])[:60]}）"
                lines.append(f"{_name(r)}{detail}")
            if len(failed) > 5:
                lines.append(f"… 另有 {len(failed) - 5} 个失败")
            title = "有备 · 需要处理"
            text = (f"{len(failed)} 个任务失败、{len(done)} 个完成：\n"
                    + "\n".join(lines) + "\n详情请查看执行日志。")
        else:
            copied = sum(len(r.copied) for r in done)
            adopted = sum(len(r.adopted) for r in done)
            total_b = sum(r.bytes_done for r in done)
            if len(done) == 1:
                r = done[0]
                title = "有备 · 全部完成"
                text = f"{_name(r)} 完成：{r.verify.summary()}"
            else:
                title = "有备 · 全部完成"
                text = (f"{len(done)} 个任务全部完成：复制 {copied} 个文件"
                        f"（{total_b / 1024**2:.1f}MB），采纳已有 {adopted} 个。")

        if self.config.get("notify_windows", True):
            windows_toast(title, text)
        url = self.config.get("webhook_url", "") or ""
        if url:
            import threading
            from .core.notify import webhook_post
            threading.Thread(target=webhook_post, args=(url, title, text),
                             daemon=True).start()
        log.info("整批通知：%s | %s", title, text.replace("\n", " "))

    def _scheduled_run(self, task_id: str) -> None:
        log.info("计划触发: %s", task_id)
        self.run_task(task_id)

    # ---------- 预警 ----------
    def _setup_watchdog(self) -> None:
        drives = sorted({os.path.splitdrive(t["target"])[0]
                         for t in self.config.tasks if t.get("target")})
        if drives and self.config.get("space_alert_enabled", True):
            self.scheduler.schedule_space_watchdog(drives)

    # ---------- 任务变更 ----------
    def reload_task(self, task_id: str) -> None:
        task = self.config.get_task(task_id)
        if task:
            self.scheduler.schedule_task(task)

    def unschedule(self, task_id: str) -> None:
        self.scheduler.unschedule(task_id)

    # ---------- 设备状态 ----------
    def poll_devices(self) -> list[dict]:
        try:
            adb_path = adb_mod.locate_adb()
            devices = adb_mod.list_devices(adb_path) if adb_path else []
        except Exception:
            devices = []
        # 断连提醒：曾在线 → 现在消失，通常是手机切到了充电模式
        if self._last_devices and not devices:
            self.alert.emit("手机连接已断开：若手机进入了充电模式，"
                            "请在手机通知栏点「正在通过 USB 充电」选择「传输文件」模式。")
        self._last_devices = list(devices)
        self.device_status.emit(devices)
        return devices

    def shutdown(self) -> None:
        for w in list(self.workers.values()):
            w.cancel()
        self.scheduler.shutdown()
