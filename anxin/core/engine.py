# -*- coding: utf-8 -*-
"""事务式同步引擎：预检 → 临时区传输 → 复核 → 提交。

设计原则：宁可备份不做，不可做错备份。
- 所有新文件先写入目标目录旁的 .staging 临时区，逐文件校验通过后才提交归位；
- 复核不通过的文件不会污染已有备份；
- 镜像删除走 .Recycle 回收站目录，保留 N 天可找回；
- dry_run 模式只产出变更计划，不落盘。
"""
from __future__ import annotations

import fnmatch
import os
import shutil
import threading
import time
import uuid

from ..logutil import get_logger, RunTimer
from .manifest import Manifest
from .verify import sha256_file, VerifyReport, select_verify_files
from .errcodes import code_for_exception, tag

log = get_logger("engine")

STAGING_DIR = ".staging"
RECYCLE_DIR = ".Recycle"
TMP_SUFFIX = ".tmp"


class CancelToken:
    """取消/暂停控制。UI 通过它中断或暂停任务。"""

    def __init__(self) -> None:
        self.cancel = threading.Event()
        self.pause = threading.Event()

    def check(self) -> None:
        while self.pause.is_set() and not self.cancel.is_set():
            time.sleep(0.2)
        if self.cancel.is_set():
            raise InterruptedError("任务被用户取消")


class RunResult:
    def __init__(self, run_id: str, task: dict):
        self.run_id = run_id
        self.task = task
        self.status = "running"
        self.errors: list[str] = []
        self.failures: list[dict] = []       # 传输失败 [{path, reason}]
        self.copied: list[str] = []
        self.recycled: list[str] = []
        self.adopted: list[str] = []         # 首次运行采纳的已存在文件（未重复拷贝）
        self.skipped = 0
        self.bytes_done = 0
        self.bytes_total = 0
        self.verify = VerifyReport(task.get("verify_level", "basic"))
        self.dry_run = bool(task.get("dry_run"))
        self.timer = RunTimer()
        self.plan: dict = {}                 # dry_run 时的变更计划

    def finish(self, status: str) -> None:
        self.status = status

    def summary(self) -> str:
        head = "[试运行] " if self.dry_run else ""
        return (f"{head}状态={self.status}，复制 {len(self.copied)} 个 / "
                f"采纳已有 {len(self.adopted)} 个 / "
                f"回收 {len(self.recycled)} 个 / 跳过 {self.skipped} 个，"
                f"失败 {len(self.failures)} 个，数据量 {self.bytes_done / 1024**2:.1f}MB，"
                f"耗时 {self.timer.elapsed_text()}；{self.verify.summary()}")


class LocalProvider:
    """本地文件源。"""

    is_local = True

    def __init__(self, root: str):
        self.root = os.path.abspath(root)

    def exists(self) -> bool:
        return os.path.isdir(self.root)

    def list_files(self, filters: dict, token: CancelToken,
                   progress=None) -> dict[str, tuple[int, float]]:
        result: dict[str, tuple[int, float]] = {}
        excl = filters.get("exclude_patterns", [])
        excl_hidden = filters.get("exclude_hidden", False)
        for dirpath, dirnames, filenames in os.walk(self.root):
            token.check()
            # 排除内部目录
            dirnames[:] = [d for d in dirnames
                           if d not in (STAGING_DIR, RECYCLE_DIR)
                           and not (excl_hidden and d.startswith("."))
                           and not _match_any(os.path.join(dirpath, d), self.root, excl)]
            for fn in filenames:
                full = os.path.join(dirpath, fn)
                if excl_hidden and fn.startswith("."):
                    continue
                if _match_any(full, self.root, excl):
                    continue
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                if not os.path.isfile(full):
                    continue
                rel = os.path.relpath(full, self.root)
                min_s = filters.get("min_size")
                max_s = filters.get("max_size")
                if min_s is not None and st.st_size < min_s:
                    continue
                if max_s is not None and st.st_size > max_s:
                    continue
                result[rel] = (st.st_size, st.st_mtime)
                if progress:
                    progress({"phase": "scan", "scanned": len(result)})
        return result

    def fetch(self, rel: str, dest: str, token: CancelToken,
              progress_bytes=None) -> None:
        """复制源文件到 dest（临时文件），分块复制支持取消与进度。"""
        src = os.path.join(self.root, rel)
        tmp = dest + TMP_SUFFIX
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(src, "rb") as fin, open(tmp, "wb") as fout:
            while True:
                token.check()
                chunk = fin.read(4 * 1024 * 1024)
                if not chunk:
                    break
                fout.write(chunk)
                if progress_bytes:
                    progress_bytes(len(chunk))
        os.replace(tmp, dest)
        shutil.copystat(src, dest)

    def hash_of(self, rel: str, token: CancelToken) -> str:
        return sha256_file(os.path.join(self.root, rel), cancel=token.cancel)

    def abs_path(self, rel: str) -> str:
        return os.path.join(self.root, rel)


def _match_any(full_path: str, root: str, patterns: list[str]) -> bool:
    rel = os.path.relpath(full_path, root).replace(os.sep, "/")
    for p in patterns:
        p = p.replace("\\", "/")
        if fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(os.path.basename(rel), p):
            return True
    return False


def classify_error(exc: BaseException) -> str:
    """失败归因：可读原因 + [错误代码 AX-xxxx]。"""
    return tag(code_for_exception(exc), _classify_msg(exc))


def _classify_msg(exc: BaseException) -> str:
    """失败归因：把异常翻译成用户能看懂的原因。"""
    name = type(exc).__name__
    text = str(exc)
    if isinstance(exc, FileNotFoundError):
        return f"源文件不存在（可能已被移动或删除）: {text}"
    if isinstance(exc, PermissionError):
        return f"权限不足，无法读写文件: {text}"
    if isinstance(exc, TimeoutError) or "timed out" in text.lower():
        return f"连接超时（手机任务请检查线缆是否松动）: {text}"
    if isinstance(exc, InterruptedError):
        return "任务被用户取消"
    if isinstance(exc, OSError):
        if getattr(exc, "errno", None) in (28, 112):  # ENOSPC / ERROR_DISK_FULL
            return f"磁盘空间不足: {text}"
        if getattr(exc, "errno", None) in (123, 267):
            return f"路径或文件名不合法: {text}"
        if "adb pull" in text:
            return (f"手机传输中断（断连/进入充电模式，请在手机通知栏选择"
                    f"「传输文件」模式后重试）: {text}")
    if "大小不一致" in text:
        return f"传输不完整（文件大小与源不一致，可能传输中断）: {text}"
    return f"{name}: {text}"


class PrecheckError(Exception):
    """预检失败，附带可修复提示。"""

    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.hint = hint


class SyncEngine:
    """执行单个备份任务的引擎。"""

    def __init__(self, task: dict, provider, manifest: Manifest,
                 progress=None, token: CancelToken | None = None,
                 skip_rels: set[str] | None = None):
        self.task = task
        self.provider = provider
        self.manifest = manifest
        self.progress = progress or (lambda e: None)
        self.token = token or CancelToken()
        self.skip_rels: set[str] = set(skip_rels or ())  # 对比预览中手动取消的文件
        self.target = os.path.abspath(task["target"])
        self.staging = os.path.join(self.target, STAGING_DIR)
        self.recycle = os.path.join(self.target, RECYCLE_DIR)
        self.result = RunResult(str(uuid.uuid4()), task)
        self.mode = task.get("mode", "incremental")
        self.retention_days = int(task.get("recycle_retention_days", 30))

    # ---------- 步骤日志 ----------
    def step(self, step: str, file: str | None = None, level: str = "info",
             detail: str = "") -> None:
        """记录步骤级日志：既进日志文件，也进基准库供 UI 展示时间线。"""
        self.manifest.log_step(self.result.run_id, step, file, level, detail)
        msg = f"[{step}] {file or ''} {detail}".strip()
        getattr(log, "debug" if level == "info" else
                ("warning" if level == "warn" else "error"))(msg)

    # ---------- 阶段 1：预检 ----------
    def precheck(self) -> None:
        t = self.task
        if not self.provider.exists():
            raise PrecheckError(
                f"源路径不存在：{t['source']} [错误代码 AX-1001]",
                "请检查路径是否变更；手机任务请确认设备已连接并授权 USB 调试。")
        drive = os.path.splitdrive(self.target)[0] + "\\"
        if not os.path.exists(drive):
            raise PrecheckError(
                f"目标盘符不存在：{drive} [错误代码 AX-1011]",
                "请检查硬盘是否已挂载；如盘符变更请在任务设置中重新映射。")
        # 源/目标重叠检查（仅对本地源有意义；手机源为 Linux 路径，跳过）
        src_root = getattr(self.provider, "root", None)
        if getattr(self.provider, "is_local", True) and src_root:
            try:
                if os.path.commonpath([self.target]) == os.path.commonpath(
                        [self.target, src_root]):
                    raise PrecheckError("目标目录与源目录重叠，存在数据风险，已阻止。[错误代码 AX-1012]")
            except ValueError:
                pass  # 不同盘符，必然不重叠
        if not os.path.isdir(self.target):
            if self.result.dry_run:
                log.info("[试运行] 将创建目标目录: %s", self.target)
            else:
                os.makedirs(self.target, exist_ok=True)
        # 可写性检查：对最近存在的上级目录判断（目标可能尚未创建）
        probe = self.target
        while not os.path.exists(probe):
            parent = os.path.dirname(probe)
            if parent == probe:
                break
            probe = parent
        if not os.access(probe, os.W_OK):
            raise PrecheckError(f"目标目录不可写：{self.target} [错误代码 AX-1002]",
                                "请检查权限，或以管理员身份运行。")
        self.step("precheck", detail="预检通过（源可读、目标盘可用、可写）")
        log.info("预检通过: %s", t["name"])

    # ---------- 阶段 2：扫描与计划 ----------
    def plan(self) -> tuple[dict, list[str]]:
        filters = self.task.get("filters", {})
        log.info("扫描源目录...")
        src_files = self.provider.list_files(filters, self.token, self.progress)
        self.step("scan", detail=f"扫描完成，源目录共 {len(src_files)} 个文件")
        old = self.manifest.all_files(self.task["id"])
        to_copy: dict[str, tuple[int, float]] = {}
        adopt: list[tuple[str, int, float]] = []
        for rel, (size, mtime) in src_files.items():
            rec = old.get(rel)
            if rec is None:
                # 首次运行（该文件无基准记录）：目标已存在且大小一致 → 采纳，
                # 不重复拷贝也不覆盖存档；否则视为新增待拷贝
                dst = os.path.join(self.target, rel)
                try:
                    if os.path.isfile(dst) and os.path.getsize(dst) == size:
                        adopt.append((rel, size, mtime))
                        continue
                except OSError:
                    pass
                to_copy[rel] = (size, mtime)
            else:
                old_size, old_mtime, _ = rec
                if old_size != size:
                    to_copy[rel] = (size, mtime)
                else:
                    # FAT/手机端时间精度为 2 秒（整数偶数秒），此时保留容差；
                    # NTFS 有小数精度，采用精确比较，避免"同大小、2秒内改写"漏检
                    fat_like = (float(old_mtime).is_integer()
                                and int(old_mtime) % 2 == 0)
                    changed = (abs(old_mtime - mtime) > 2 if fat_like
                               else old_mtime != mtime)
                    if changed:
                        to_copy[rel] = (size, mtime)
        to_delete = []
        if self.mode == "mirror":
            to_delete = [rel for rel in old if rel not in src_files]
        # 对比预览中用户手动取消的文件：本次既不复制也不回收
        manual_skipped = 0
        if self.skip_rels:
            manual_skipped = sum(1 for r in to_copy if r in self.skip_rels)
            if to_copy:
                to_copy = {r: v for r, v in to_copy.items()
                           if r not in self.skip_rels}
            if to_delete:
                to_delete = [r for r in to_delete if r not in self.skip_rels]
        if manual_skipped:
            self.result.skipped += manual_skipped
        self._adopt = adopt
        self._src_meta = dict(to_copy)  # 保存源端大小/mtime，提交时写入基准库
        self.result.bytes_total = sum(s for s, _ in to_copy.values())
        self.result.plan = {"copy": len(to_copy), "delete": len(to_delete),
                            "adopt": len(adopt), "bytes": self.result.bytes_total,
                            "manual_skipped": manual_skipped}
        mode_label = ("全量镜像（完全一致，多余移入回收站）" if self.mode == "mirror"
                      else "增量备份（只增不删）")
        self.step("plan", detail=(
            f"执行逻辑[{mode_label}]: 新增/变更 {len(to_copy)} 个文件"
            f"（{self.result.bytes_total / 1024**2:.1f}MB），"
            f"首次采纳已有 {len(adopt)} 个，回收 {len(to_delete)} 个，"
            f"未变更跳过 {len(src_files) - len(to_copy) - len(adopt)} 个"
            + (f"，手动跳过 {manual_skipped} 个" if manual_skipped else "")))
        log.info("计划: 复制 %d 个（%.1fMB），采纳已有 %d 个，回收 %d 个，手动跳过 %d 个",
                 len(to_copy), self.result.bytes_total / 1024**2,
                 len(adopt), len(to_delete), manual_skipped)
        return to_copy, to_delete

    def _check_space(self, need_bytes: int) -> None:
        usage = shutil.disk_usage(os.path.splitdrive(self.target)[0] + "\\")
        if usage.free < need_bytes * 1.05:  # 5% 余量
            raise PrecheckError(
                f"目标盘空间不足 [错误代码 AX-1003]：需要 {need_bytes / 1024**3:.1f}GB，"
                f"可用 {usage.free / 1024**3:.1f}GB",
                "可使用查重功能清理重复文件，或更换目标盘。")

    # ---------- 阶段 3：传输（临时区） ----------
    def transfer(self, to_copy: dict) -> None:
        items = sorted(to_copy.items())
        total = len(items)
        copied_bytes = [0]
        last_t = [time.time()]

        def bytes_cb(n):
            copied_bytes[0] += n
            now = time.time()
            if now - last_t[0] >= 0.5:
                last_t[0] = now
                self._emit_transfer(copied_bytes[0])

        run_staging = os.path.join(self.staging, self.result.run_id)
        for i, (rel, (size, mtime)) in enumerate(items):
            self.token.check()
            dest = os.path.join(run_staging, rel)
            self.progress({"phase": "transfer", "file": rel,
                           "index": i + 1, "total": total})
            self.step("transfer", file=rel,
                      detail=f"开始传输（{i + 1}/{total}，{size / 1024**2:.1f}MB）")
            try:
                if self._resume_valid(dest, rel, size):
                    log.debug("断点续传: 跳过已完成 %s", rel)
                    self.step("transfer", file=rel, detail="断点续传：已完成，跳过")
                    copied_bytes[0] += size
                else:
                    self.provider.fetch(rel, dest, self.token, bytes_cb)
                    # 单文件即时校验
                    if os.path.getsize(dest) != size:
                        raise IOError(f"大小不一致（{os.path.getsize(dest)} != {size}）")
                self.result.copied.append(rel)
                self.result.bytes_done += size
            except InterruptedError:
                self.step("transfer", file=rel, level="warn",
                          detail="任务在此文件处被用户取消")
                raise
            except Exception as e:  # 单文件失败不中断任务
                reason = classify_error(e)
                log.warning("传输失败 %s: %s", rel, reason)
                self.step("transfer", file=rel, level="error",
                          detail=f"失败：{reason}")
                self.result.failures.append({"path": rel, "reason": reason})
        self._emit_transfer(copied_bytes[0])
        self.step("transfer", detail=(
            f"传输阶段结束：成功 {len(self.result.copied)} 个，"
            f"失败 {len(self.result.failures)} 个"))

    def _resume_valid(self, dest: str, rel: str, size: int) -> bool:
        """断点续传：临时区已有完整且一致的文件则复用。"""
        if not os.path.exists(dest):
            return False
        if os.path.getsize(dest) != size:
            return False
        try:
            src_hash = self.provider.hash_of(rel, self.token)
            return sha256_file(dest, cancel=self.token.cancel) == src_hash
        except AttributeError:
            return True  # ADB 等无哈希源：大小一致即视为可续传
        except (OSError, InterruptedError):
            return False

    def _emit_transfer(self, done: int) -> None:
        total = max(self.result.bytes_total, 1)
        self.progress({"phase": "transfer_bytes", "done": done,
                       "total": self.result.bytes_total,
                       "percent": done / total * 100})

    # ---------- 阶段 4：复核 ----------
    def verify(self, run_staging: str) -> None:
        level = self.task.get("verify_level", "basic")
        self.result.verify = VerifyReport(level)
        files = [os.path.join(run_staging, r) for r in self.result.copied
                 if os.path.exists(os.path.join(run_staging, r))]
        hash_set = set(select_verify_files(files, level))
        for f in files:
            self.token.check()
            rel = os.path.relpath(f, run_staging)
            try:
                if f in hash_set:
                    src_hash = self.provider.hash_of(rel, self.token)
                    ok = sha256_file(f, cancel=self.token.cancel) == src_hash
                    self.result.verify.hash_checked += 1
                    if not ok:
                        self.result.verify.add_fail(rel, "哈希不一致 [错误代码 AX-1010]")
                        continue
                self.result.verify.add_pass()
            except AttributeError:
                self.result.verify.add_pass()  # 无哈希源（ADB）：传输时已校验大小
            except OSError as e:
                self.result.verify.add_fail(rel, tag(code_for_exception(e), str(e)))
        self.step("verify", level="warn" if not self.result.verify.ok else "info",
                  detail=self.result.verify.summary())
        log.info(self.result.verify.summary())

    # ---------- 阶段 5：提交 ----------
    def commit(self, run_staging: str, to_delete: list[str]) -> None:
        run_id = self.result.run_id
        # 首次采纳：目标已存在同大小文件 → 直接写入基准库，不重复拷贝
        adopt = getattr(self, "_adopt", [])
        for rel, size, mtime in adopt:
            self.manifest.upsert_file(self.task["id"], rel, size, mtime, None)
            self.result.adopted.append(rel)
        if adopt:
            self.step("adopt", detail=f"首次运行采纳已存在的同大小文件 {len(adopt)} 个（未重复拷贝）")
        # 提交新文件：从临时区原子移入正式位置；覆盖前旧版本先存档（支撑撤回）
        for rel in self.result.copied:
            self.token.check()
            src = os.path.join(run_staging, rel)
            if not os.path.exists(src):
                continue
            dst = os.path.join(self.target, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.exists(dst):
                stash = self._stash_path(run_id, "_overwritten", rel)
                os.makedirs(os.path.dirname(stash), exist_ok=True)
                os.replace(dst, stash)
                self.manifest.record_run_file(run_id, rel, "overwrite", stash)
                self.step("commit", file=rel, detail="覆盖：旧版本已存档")
            else:
                self.manifest.record_run_file(run_id, rel, "new")
            os.replace(src, dst)
            st = os.stat(dst)
            sha = None
            level = self.task.get("verify_level", "basic")
            if level in ("sample", "full"):
                try:
                    sha = sha256_file(dst, cancel=self.token.cancel)
                except (OSError, InterruptedError):
                    sha = None
            # 基准库记录“源端”大小与 mtime（ADB 落盘后本地 mtime 为复制时刻，
            # 若记录本地 mtime 会导致每次比对都误判为变更、重复拷贝）
            src_meta = getattr(self, "_src_meta", {}).get(rel)
            rec_size, rec_mtime = src_meta if src_meta else (st.st_size, st.st_mtime)
            self.manifest.upsert_file(self.task["id"], rel, rec_size,
                                      rec_mtime, sha)
        # 镜像回收：源端删除的文件移入回收站目录
        if self.mode == "mirror":
            for rel in to_delete:
                self.token.check()
                src = os.path.join(self.target, rel)
                stash = self._stash_path(run_id, time.strftime("%Y%m%d"), rel)
                if os.path.exists(src):
                    os.makedirs(os.path.dirname(stash), exist_ok=True)
                    try:
                        os.replace(src, stash)
                    except OSError:
                        shutil.move(src, stash)
                    self.result.recycled.append(rel)
                    self.manifest.record_run_file(run_id, rel, "recycle", stash)
                    self.manifest.audit("recycle",
                                        f"{rel} -> {os.path.relpath(stash, self.target)}",
                                        self.task["id"])
                    self.step("recycle", file=rel, detail="源端已删除，移入回收站")
                self.manifest.remove_file(self.task["id"], rel)
        self.manifest.commit()
        # 清理本次临时区与过期回收站
        shutil.rmtree(run_staging, ignore_errors=True)
        self._cleanup_recycle()
        self.step("commit", detail="提交完成，基准库已更新")

    def _stash_path(self, run_id: str, sub: str, rel: str) -> str:
        return os.path.join(self.recycle, f"{sub}_{run_id[:8]}", rel)

    def _cleanup_recycle(self) -> None:
        if not os.path.isdir(self.recycle):
            return
        deadline = time.time() - self.retention_days * 86400
        for date_dir in os.listdir(self.recycle):
            p = os.path.join(self.recycle, date_dir)
            try:
                if os.path.getmtime(p) < deadline:
                    shutil.rmtree(p)
                    self.manifest.audit("recycle_purge", p, self.task["id"])
                    log.info("回收站过期清理: %s", p)
            except OSError:
                pass

    # ---------- 主流程 ----------
    def run(self) -> RunResult:
        r = self.result
        self.manifest.run_start(r.run_id, self.task["id"], self.mode)
        try:
            self.precheck()
            to_copy, to_delete = self.plan()
            if r.dry_run:
                r.status = "success"
                log.info("[试运行] %s", r.plan)
                return self._finish("success")
            self._check_space(r.bytes_total)
            run_staging = os.path.join(self.staging, r.run_id)
            os.makedirs(run_staging, exist_ok=True)
            self.transfer(to_copy)
            self.verify(run_staging)
            if not r.verify.ok:
                # 复核不通过：不一致文件不提交，标记待处理
                bad = {f["path"] for f in r.verify.failed}
                r.copied = [p for p in r.copied if p not in bad]
                r.failures.extend(r.verify.failed)
                log.error("复核发现 %d 个不一致文件，已拒绝提交", len(bad))
            self.commit(run_staging, to_delete)
            status = "success" if not r.failures else "failed"
            return self._finish(status)
        except InterruptedError:
            log.warning("任务已取消: %s", self.task["name"])
            return self._finish("cancelled")
        except PrecheckError as e:
            r.errors.append(f"{e} {e.hint}".strip())
            self.step("precheck", level="error", detail=f"预检失败：{e} {e.hint}")
            log.error("预检失败: %s %s", e, e.hint)
            return self._finish("failed", error=str(e))
        except Exception as e:
            reason = classify_error(e)
            log.exception("任务异常: %s", e)
            self.step("error", level="error", detail=f"任务异常：{reason}")
            r.errors.append(reason)
            return self._finish("failed", error=reason)

    def _finish(self, status: str, error: str = "") -> RunResult:
        r = self.result
        r.status = status
        self.manifest.run_finish(
            r.run_id, status, len(r.copied) + len(r.failures), len(r.copied),
            r.bytes_done, r.verify.summary(), error)
        self.step("finish",
                  level="info" if status == "success" else "warn",
                  detail=f"任务结束[{status}] {r.summary()}")
        log.info("任务结束[%s]: %s", status, r.summary())
        return r


def undo_run(task: dict, manifest: Manifest, run_id: str,
             token: CancelToken | None = None) -> dict:
    """撤回一次运行（逆序回放逐文件动作）：
    - new：本次新增的文件移入回收站（不直接删除）；
    - overwrite：把存档的旧版本恢复到原位置；
    - recycle：把回收站中的文件还原到原位置。
    返回 {restored, moved, failed[]}。该操作本身也记录审计日志。
    """
    token = token or CancelToken()
    target = os.path.abspath(task["target"])
    undo_dir = os.path.join(target, RECYCLE_DIR, f"_undo_{run_id[:8]}")
    files = manifest.run_files(run_id)
    restored = moved = 0
    failed: list[dict] = []
    for rel, action, stash, undone in reversed(files):
        token.check()
        if undone:
            continue
        dst = os.path.join(target, rel)
        try:
            if action == "new":
                if os.path.exists(dst):
                    os.makedirs(os.path.dirname(
                        os.path.join(undo_dir, rel)), exist_ok=True)
                    shutil.move(dst, os.path.join(undo_dir, rel))
                    moved += 1
                manifest.remove_file(task["id"], rel)
            elif action in ("overwrite", "recycle") and stash:
                if os.path.exists(stash):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.move(stash, dst)
                    restored += 1
                if action == "recycle":
                    st = os.stat(dst)
                    rec = None
                    manifest.upsert_file(task["id"], rel, st.st_size,
                                         st.st_mtime, rec)
        except OSError as e:
            failed.append({"path": rel, "reason": classify_error(e)})
    manifest.mark_undone(run_id)
    manifest.commit()
    manifest.audit(
        "undo_run",
        f"撤回运行 {run_id[:8]}：还原 {restored} 个、移入回收站 {moved} 个、"
        f"失败 {len(failed)} 个", task["id"])
    manifest.log_step(run_id, "undo",
                      level="warn" if failed else "info",
                      detail=f"撤回完成：还原 {restored}、移回收站 {moved}、失败 {len(failed)}")
    log.info("撤回运行 %s: 还原 %d / 回收 %d / 失败 %d",
             run_id[:8], restored, moved, len(failed))
    return {"restored": restored, "moved": moved, "failed": failed}
