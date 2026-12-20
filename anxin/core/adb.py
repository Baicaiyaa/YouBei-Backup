# -*- coding: utf-8 -*-
"""ADB 手机备份模块：自动定位、设备检测、增量拉取。

与引擎的 Provider 接口一致，直接复用事务式流程。
手机端哈希不可用，复核采用数量+大小（basic），辅以 mtime 校验。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import zipfile

from ..logutil import get_logger
from .engine import CancelToken, PrecheckError, TMP_SUFFIX

log = get_logger("adb")

ADB_DOWNLOAD_URL = "https://googledownloads.cn/android/platform-tools-latest-windows.zip"

COMMON_ADB_PATHS = [
    r"C:\platform-tools\adb.exe",
    r"D:\platform-tools\adb.exe",
    r"E:\platform-tools\adb.exe",
    r"C:\Program Files\platform-tools\adb.exe",
    # 用户现有脚本目录（Backup_Xiaomi_ADB.bat 所在目录）
    r"E:\Beifen_phone\adb.exe",
    r"E:\Beifen_phone\platform-tools\adb.exe",
    # 软件一键修复下载到本地的位置
    r"D:\AnXinBackup\tools\platform-tools\adb.exe",
]


class AdbNotFoundError(PrecheckError):
    def __init__(self):
        super().__init__(
            "未找到 ADB 工具（adb.exe）",
            "请安装 platform-tools 并将其目录加入系统 PATH，"
            "或使用软件内「一键修复」自动下载。")


def locate_adb(extra_dirs: list[str] | None = None) -> str | None:
    """按优先级定位 adb.exe：PATH → 附加目录 → 常见路径。"""
    found = shutil.which("adb")
    if found:
        return found
    for d in extra_dirs or []:
        p = os.path.join(d, "adb.exe")
        if os.path.exists(p):
            return p
    for p in COMMON_ADB_PATHS:
        if os.path.exists(p):
            return p
    return None


def download_platform_tools(dest_dir: str, progress=None) -> str:
    """一键修复：下载并解压 platform-tools，返回 adb.exe 路径。"""
    import urllib.request
    os.makedirs(dest_dir, exist_ok=True)
    zip_path = os.path.join(dest_dir, "platform-tools.zip")

    def reporthook(blocks, block_size, total):
        if progress and total > 0:
            progress(min(blocks * block_size / total * 100, 100))

    log.info("正在下载 platform-tools → %s", zip_path)
    urllib.request.urlretrieve(ADB_DOWNLOAD_URL, zip_path, reporthook)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(dest_dir)
    os.remove(zip_path)
    adb = os.path.join(dest_dir, "platform-tools", "adb.exe")
    if not os.path.exists(adb):
        raise AdbNotFoundError()
    log.info("platform-tools 就绪: %s", adb)
    return adb


def _run(adb: str, args: list[str], timeout: int = 60,
         capture: bool = True) -> subprocess.CompletedProcess:
    """统一调用 adb，隐藏控制台窗口（Windows）。"""
    kwargs = {}
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kwargs["startupinfo"] = si
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run(
        [adb] + args, timeout=timeout,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        **kwargs)


def list_devices(adb: str) -> list[dict]:
    """返回已授权设备列表 [{serial, model}]。"""
    try:
        cp = _run(adb, ["devices", "-l"], timeout=15)
    except (subprocess.TimeoutExpired, OSError) as e:
        log.warning("adb devices 失败: %s", e)
        return []
    out = cp.stdout.decode("utf-8", errors="replace")
    devices = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line or "unauthorized" in line or "offline" in line:
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            model = ""
            m = re.search(r"model:(\S+)", line)
            if m:
                model = m.group(1)
            devices.append({"serial": parts[0], "model": model})
    return devices


class AdbProvider:
    """手机文件源。list_files 通过 adb shell find 枚举，fetch 通过 adb pull。"""

    is_local = False

    def __init__(self, root: str, serial: str | None = None,
                 adb_path: str | None = None):
        self.root = "/" + root.strip("/") + "/"
        self.adb = adb_path or locate_adb()
        if not self.adb:
            raise AdbNotFoundError()
        self.serial = serial
        self._base = [self.adb] + (["-s", serial] if serial else [])

    def _shell(self, cmd: str, timeout: int = 120) -> str:
        kwargs = {}
        if os.name == "nt":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            kwargs["startupinfo"] = si
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            cp = subprocess.run(
                self._base + ["shell", cmd], timeout=timeout,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
        except subprocess.TimeoutExpired:
            raise TimeoutError(
                f"adb shell 超时（{timeout}秒），可能是手机休眠或线缆断开")
        return cp.stdout.decode("utf-8", errors="replace")

    def device_online(self) -> bool:
        devices = list_devices(self.adb)
        if self.serial:
            return any(d["serial"] == self.serial for d in devices)
        return len(devices) > 0

    def exists(self) -> bool:
        """检查设备在线/已授权且源目录存在；不满足时抛出带原因与指引的预检错误。"""
        devices = list_devices(self.adb)
        if not devices:
            raw = _run(self.adb, ["devices"], timeout=15)
            text = (raw.stdout or b"").decode("utf-8", errors="replace")
            if "offline" in text and "unauthorized" not in text:
                # 手机休眠/线缆抖动常导致 offline：自动重连一次再判断
                log.info("设备 offline，尝试自动重连…")
                try:
                    _run(self.adb, ["reconnect", "offline"], timeout=15)
                except Exception:
                    pass
                time.sleep(2)
                devices = list_devices(self.adb)
            elif "unauthorized" in text:
                raise PrecheckError(
                    "手机未授权 USB 调试 [错误代码 AX-1006]",
                    "请在手机弹出的「允许 USB 调试」对话框点允许；"
                    "若未弹出，请拔插数据线或到开发者选项重新打开 USB 调试。")
            if not devices:
                # 断连后手机常自动进入充电模式：必须明确提醒切回传输文件模式
                raise PrecheckError(
                    "手机未连接（可能断连后进入了充电模式）[错误代码 AX-1007]",
                    "请在手机通知栏点「正在通过 USB 充电 / USB 选项」，"
                    "将 USB 用途切换为「传输文件」模式；"
                    "若仍无效，请插拔数据线并确认已开启 USB 调试。")

        if self.serial and not any(d["serial"] == self.serial for d in devices):
            raise PrecheckError(f"指定设备 {self.serial} 不在线 [错误代码 AX-1007]",
                                "请检查设备连接；若手机进入充电模式，"
                                "请在通知栏选择「传输文件」模式。")
        out = self._shell(f"[ -d '{self.root}' ] && echo OK").strip()
        if not out.endswith("OK"):
            raise PrecheckError(
                f"手机目录不存在：{self.root} [错误代码 AX-1011]",
                "请确认手机里该文件夹是否被移动或重命名。")
        return True

    def list_files(self, filters: dict, token: CancelToken,
                   progress=None) -> dict[str, tuple[int, float]]:
        """枚举手机文件。输出格式: size mtime path（以空格分隔）。"""
        token.check()
        cmd = (f"find '{self.root}' -type f "
               r"-printf '%s %T@ %p\n' 2>/dev/null")
        out = self._shell(cmd, timeout=600)
        result: dict[str, tuple[int, float]] = {}
        excl = [p.replace("\\", "/") for p in filters.get("exclude_patterns", [])]
        excl_hidden = filters.get("exclude_hidden", False)
        import fnmatch
        for line in out.splitlines():
            token.check()
            m = re.match(r"^(\d+)\s+([\d.]+)\s+(.+)$", line.strip())
            if not m:
                continue
            size, mtime, path = int(m.group(1)), float(m.group(2)), m.group(3)
            rel = path[len(self.root):] if path.startswith(self.root) else path
            if excl_hidden and any(p.startswith(".") for p in rel.split("/")):
                continue
            if any(fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(
                    os.path.basename(rel), p) for p in excl):
                continue
            min_s = filters.get("min_size")
            max_s = filters.get("max_size")
            if min_s is not None and size < min_s:
                continue
            if max_s is not None and size > max_s:
                continue
            result[rel] = (size, mtime)
            if progress and len(result) % 500 == 0:
                progress({"phase": "scan", "scanned": len(result)})
        return result

    def fetch(self, rel: str, dest: str, token: CancelToken,
              progress_bytes=None) -> None:
        token.check()
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        tmp = dest + TMP_SUFFIX
        remote = self.root + rel
        cp = _run(self._base[0], self._base[1:] + ["pull", remote, tmp],
                  timeout=3600)
        if cp.returncode != 0 or not os.path.exists(tmp):
            err = (cp.stderr or b"").decode("utf-8", errors="replace") if cp.stderr else ""
            raise IOError(f"adb pull 失败: {err.strip() or '未知错误'}")
        os.replace(tmp, dest)
        if progress_bytes:
            progress_bytes(os.path.getsize(dest))

    def hash_of(self, rel: str, token: CancelToken) -> str:
        """手机端不提供可靠哈希，交由引擎按大小校验。"""
        raise AttributeError("ADB 源不支持哈希")
