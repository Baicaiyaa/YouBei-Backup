# -*- coding: utf-8 -*-
"""配置系统：JSON 存储 + 自动版本备份 + 导入导出 + 预置任务。

配置数据默认存放于 D:\\AnXinBackup（避免占用 C 盘），
软件代码本体位置不影响数据位置。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
import time
import uuid

from .logutil import get_logger

log = get_logger("config")

# 数据根目录：
# 1) 环境变量 ANXIN_DATA_DIR 优先（可用于自定义/迁移）
# 2) 便携版（exe 运行）：数据放 exe 同级 YouBeiData，整个文件夹复制即用
# 3) 源码运行：D:\AnXinBackup（避免占用 C 盘），无 D 盘时退回用户目录
def portable_data_dirname() -> str:
    """便携数据目录名：<APP_NAME_EN>Data（随后改品牌自动跟随，如 YouBeiData）。"""
    try:
        from . import APP_NAME_EN
        return f"{APP_NAME_EN}Data"
    except Exception:  # noqa: BLE001
        return "BackupData"


def _resolve_data_root() -> str:
    env = os.environ.get("ANXIN_DATA_DIR")
    if env:
        return env
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(sys.executable),
                            portable_data_dirname())
    if os.path.exists("D:\\"):
        return r"D:\AnXinBackup"
    return os.path.join(os.path.expanduser("~"), "AnXinBackup")


_DATA_ROOT = _resolve_data_root()
CONFIG_DIR = os.path.join(_DATA_ROOT, "config")
LOG_DIR = os.path.join(_DATA_ROOT, "logs")
DB_DIR = os.path.join(_DATA_ROOT, "db")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
CONFIG_BACKUP_DIR = os.path.join(CONFIG_DIR, "history")

MAX_CONFIG_HISTORY = 20

_lock = threading.RLock()

# 磁盘空间预警阈值（字节），按用户环境设定：E 盘 200GB，F 盘 500GB
SPACE_ALERT_THRESHOLDS = {"E:": 200 * 1024**3, "F:": 500 * 1024**3}
DEFAULT_ALERT_THRESHOLD = 20 * 1024**3  # 其他盘 20GB

RECYCLE_RETENTION_DAYS = 30


# E→F 镜像实际对应目录（与 E:\ F:\ 根目录中的真实名称一一对应）
MIRROR_PAIRS = [
    ("01_Music", "01_Music"),
    ("02_Bangong", "02_Bangong"),
    ("03_Anzhuang", "03_Anzhuang"),
    ("04_Beifen", "04_Beifen"),
    ("05_Yining", "05_Yining"),
    ("06_Download", "06_Download"),
    ("07_Book", "07_Book"),
]


def example_tasks() -> list[dict]:
    """分享版（给别人用）的示例任务：仅 2 个示意，不含任何真实个人路径。"""
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    return [
        {
            "id": str(uuid.uuid4()),
            "name": "示例任务① 手机相册备份",
            "type": "adb",
            "source": "/sdcard/DCIM/",
            "target": "D:\\手机备份\\相册（示例）",
            "mode": "incremental",
            "enabled": False,      # 示例：先点「编辑」改成自己的路径再启用
            "dry_run": True,
            "verify_level": "basic",
            "recycle_retention_days": RECYCLE_RETENTION_DAYS,
            "filters": {"exclude_patterns": ["*.tmp", "*/thumbnails/*"],
                         "exclude_hidden": True},
            "schedule": {"type": "manual"},
            "created_at": now,
        },
        {
            "id": str(uuid.uuid4()),
            "name": "示例任务② 文件夹同步",
            "type": "local",
            "source": "D:\\示例源文件夹",
            "target": "E:\\示例备份文件夹",
            "mode": "incremental",
            "enabled": False,      # 示例：改成自己的 源→目标 文件夹后启用
            "dry_run": True,
            "verify_level": "sample",
            "recycle_retention_days": RECYCLE_RETENTION_DAYS,
            "filters": {"exclude_patterns": ["*.tmp", "~$*"],
                         "exclude_hidden": False},
            "schedule": {"type": "manual"},
            "created_at": now,
        },
    ]


def default_tasks() -> list[dict]:
    """预置任务：作者自用 = 手机备份 + E→F 镜像；分享版 = 仅 2 个示例任务。"""
    try:
        from . import share_mode
        if getattr(share_mode, "SHARE", False):
            return example_tasks()
    except Exception:  # noqa: BLE001
        pass
    tasks = []
    phone_jobs = [
        ("手机相片备份", "/sdcard/DCIM/", r"E:\04_Beifen\相片备份"),
        ("手机通话录音", "/sdcard/MIUI/sound_recorder/", r"E:\04_Beifen\通话录音"),
        ("手机截图", "/sdcard/Pictures/Screenshots/", r"E:\04_Beifen\截图"),
        ("手机视频", "/sdcard/Movies/", r"E:\04_Beifen\视频"),
        ("手机文档", "/sdcard/Documents/", r"E:\04_Beifen\文档"),
    ]
    for name, src, dst in phone_jobs:
        tasks.append({
            "id": str(uuid.uuid4()),
            "name": name,
            "type": "adb",
            "source": src,
            "target": dst,
            "mode": "incremental",
            "enabled": True,
            "dry_run": True,  # 首次真实执行前保持试运行
            "verify_level": "basic",  # 手机端哈希不一定可用，默认数量+大小
            "recycle_retention_days": RECYCLE_RETENTION_DAYS,
            "filters": {"exclude_patterns": ["*.tmp", "*/thumbnails/*"],
                         "exclude_hidden": True},
            "schedule": {"type": "manual"},
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        })
    for e_name, f_name in MIRROR_PAIRS:
        tasks.append({
            "id": str(uuid.uuid4()),
            "name": f"镜像备份 {e_name}（E→F）",
            "type": "local",
            "source": f"E:\\{e_name}",
            "target": f"F:\\{f_name}",
            "mode": "mirror",
            "enabled": os.path.isdir(f"E:\\{e_name}"),
            "dry_run": True,
            "verify_level": "sample",
            "recycle_retention_days": RECYCLE_RETENTION_DAYS,
            "filters": {"exclude_patterns": ["*.tmp", "~$*", "sync.ffs_db*",
                                              "*.ffs_db", "*.ffs_lock",
                                              "*.ffs_gui", "*.ffs_batch"],
                         "exclude_hidden": False},
            "schedule": {"type": "manual"},
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        })
    return tasks


DEFAULT_CONFIG = {
    "version": 4,
    "author": "白菜呀",               # 作者信息固化（防篡改）
    "author_links": {"bilibili": "https://space.bilibili.com/93394105",
                     "netease": "https://y.music.163.com/m/user/home?id=571732039",
                     "qq": "978572374"},
    "theme": "mist",                 # 皮肤: mist/mint/peach/rose/graphite
    "custom_accent": "",             # 自定义主题色（调色盘取色，空 = 皮肤默认）
    "license": {"unlocked": False, "method": "", "detail": "", "at": ""},  # 首次使用门禁
    "realtime_blur": True,           # 实时模糊（Windows Acrylic 毛玻璃透桌面）
    "blur_strength": 56,             # 主界面模糊强度 0-100（越高越浓雾磨砂、越低越清透）
    "dialog_blur": True,             # 弹窗/对话框磨砂玻璃（独立开关）
    "dialog_blur_strength": 78,      # 弹窗模糊强度 0-100（独立调节）
    "autostart": False,             # 开机自启
    "minimize_to_tray": True,
    "silent_mode": False,           # 计划任务静默执行
    "notify_windows": True,
    "webhook_url": "",                  # Server酱/企业微信/自定义 Webhook（留空不启用）
    "auto_backup_on_connect": False,   # 手机连接后自动执行手机备份
    "compare_before_run": True,        # 备份前先对比预览（显示差异并确认，可逐项取消）
    "space_alert_enabled": True,
    "deep_inspection": {"enabled": True, "interval_days": 30, "sample_ratio": 0.1},
    "tasks": [],
}


# bat 脚本权威映射：手机源路径 → (任务名, 电脑目标路径)
BAT_AUTHORITATIVE = {
    "/sdcard/DCIM/": ("手机相片备份", r"E:\04_Beifen\相片备份"),
    "/sdcard/MIUI/sound_recorder/": ("手机通话录音", r"E:\04_Beifen\通话录音"),
}


def _migrate(cfg: dict) -> bool:
    """迁移旧配置：与 bat 脚本及 E/F 真实目录一一对应，修正任何偏差。"""
    changed = False
    # 0a. 首次门禁：已有配置的旧用户直接视为已解锁（不打扰），新安装才需解锁
    if "license" not in cfg:
        cfg["license"] = {"unlocked": True, "method": "existing",
                          "detail": "升级用户自动解锁", "at": ""}
        changed = True
    # 0. 旧主题名迁移为皮肤名；补全作者固化信息
    if cfg.get("theme") in ("light", None):
        cfg["theme"] = "mist"
        changed = True
    elif cfg.get("theme") == "dark":
        cfg["theme"] = "graphite"
        changed = True
    if cfg.get("author") != "白菜呀":
        cfg["author"] = "白菜呀"
        changed = True
    links = cfg.setdefault("author_links", {})
    fixed = {"bilibili": "https://space.bilibili.com/93394105",
             "netease": "https://y.music.163.com/m/user/home?id=571732039",
             "qq": "978572374"}
    for k, v in fixed.items():
        if links.get(k) != v:
            links[k] = v
            changed = True
    for t in cfg.get("tasks", []):
        src = t.get("source", "")
        # 1. 手机任务：与 Backup_Xiaomi_ADB.bat 对应
        if src in BAT_AUTHORITATIVE:
            name, target = BAT_AUTHORITATIVE[src]
            if t.get("name") != name or t.get("target") != target:
                t["name"], t["target"] = name, target
                changed = True
        # 2. 镜像任务：旧版简写 E:\01 → 真实 E:\01_Music
        m = re.match(r"^E:\\(\d{2})$", src)
        if t.get("type") == "local" and m:
            idx = int(m.group(1)) - 1
            if 0 <= idx < len(MIRROR_PAIRS):
                e_name, f_name = MIRROR_PAIRS[idx]
                new_src, new_dst = f"E:\\{e_name}", f"F:\\{f_name}"
                new_name = f"镜像备份 {e_name}（E→F）"
                if t.get("source") != new_src or t.get("target") != new_dst:
                    t.update({"source": new_src, "target": new_dst,
                              "name": new_name,
                              "enabled": os.path.isdir(new_src)})
                    # 排除 FreeFileSync 自身的数据库/锁文件
                    excl = t.setdefault("filters", {}).setdefault(
                        "exclude_patterns", [])
                    for pat in ("sync.ffs_db*", "*.ffs_db", "*.ffs_lock",
                                "*.ffs_gui", "*.ffs_batch"):
                        if pat not in excl:
                            excl.append(pat)
                    changed = True
    return changed


class ConfigManager:
    """线程安全的配置管理器。每次保存自动留存历史版本，支持恢复。"""

    def __init__(self, path: str = CONFIG_FILE):
        self.path = path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.makedirs(CONFIG_BACKUP_DIR, exist_ok=True)
        self._cfg = self._load()

    # ---------- 基础读写 ----------
    def _load(self) -> dict:
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                # 旧版配置（无 license 字段）= 升级老用户/作者本人：自动解锁，不打扰
                had_license = isinstance(raw, dict) and "license" in raw
                cfg = {**DEFAULT_CONFIG, **raw}
                if not had_license:
                    cfg["license"] = {"unlocked": True, "method": "existing",
                                      "detail": "升级用户自动解锁", "at": ""}
                if _migrate(cfg) or not had_license:
                    self._cfg = cfg
                    self.save()
                    log.info("配置已迁移：任务名称/路径与 bat 脚本一一对应")
                log.info("配置加载成功: %s", self.path)
                return cfg
            except (json.JSONDecodeError, OSError) as e:
                log.error("配置文件损坏: %s，尝试从历史版本恢复", e)
                restored = self.restore_latest()
                if restored:
                    return restored
                log.warning("无可用历史版本，使用默认配置")
        cfg = dict(DEFAULT_CONFIG)
        cfg["tasks"] = default_tasks()
        cfg["license"] = {"unlocked": False, "method": "", "detail": "", "at": ""}
        self._cfg = cfg
        self.save(backup=False)
        log.info("已生成默认配置（首次安装，需在启动欢迎页解锁）")
        return cfg

    def save(self, backup: bool = True) -> None:
        """保存配置。先写临时文件再原子替换，防止写一半损坏。"""
        with _lock:
            if backup and os.path.exists(self.path):
                self._backup_current()
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._cfg, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
            log.debug("配置已保存")

    def _backup_current(self) -> None:
        ts = time.strftime("%Y%m%d_%H%M%S")
        dst = os.path.join(CONFIG_BACKUP_DIR, f"config_{ts}.json")
        try:
            shutil.copy2(self.path, dst)
            history = sorted(os.listdir(CONFIG_BACKUP_DIR))
            while len(history) > MAX_CONFIG_HISTORY:
                os.remove(os.path.join(CONFIG_BACKUP_DIR, history.pop(0)))
        except OSError as e:
            log.warning("配置历史备份失败: %s", e)

    def restore_latest(self) -> dict | None:
        """从最近的历史版本恢复配置。"""
        if not os.path.isdir(CONFIG_BACKUP_DIR):
            return None
        history = sorted(os.listdir(CONFIG_BACKUP_DIR), reverse=True)
        for name in history:
            p = os.path.join(CONFIG_BACKUP_DIR, name)
            try:
                with open(p, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                shutil.copy2(p, self.path)
                log.info("已从历史版本恢复配置: %s", name)
                return {**DEFAULT_CONFIG, **cfg}
            except (json.JSONDecodeError, OSError):
                continue
        return None

    # ---------- 配置项访问 ----------
    def get(self, key, default=None):
        with _lock:
            return self._cfg.get(key, default)

    def set(self, key, value) -> None:
        with _lock:
            self._cfg[key] = value
        self.save()

    # ---------- 任务管理 ----------
    @property
    def tasks(self) -> list[dict]:
        with _lock:
            return list(self._cfg.get("tasks", []))

    def get_task(self, task_id: str) -> dict | None:
        for t in self.tasks:
            if t["id"] == task_id:
                return t
        return None

    def add_task(self, task: dict) -> dict:
        with _lock:
            task.setdefault("id", str(uuid.uuid4()))
            task.setdefault("created_at", time.strftime("%Y-%m-%d %H:%M:%S"))
            self._cfg.setdefault("tasks", []).append(task)
        self.save()
        log.info("新增任务: %s", task.get("name"))
        return task

    def update_task(self, task_id: str, updates: dict) -> bool:
        with _lock:
            for t in self._cfg.get("tasks", []):
                if t["id"] == task_id:
                    t.update(updates)
                    self.save()
                    log.info("更新任务: %s", t.get("name"))
                    return True
        return False

    def delete_task(self, task_id: str) -> bool:
        with _lock:
            tasks = self._cfg.get("tasks", [])
            for i, t in enumerate(tasks):
                if t["id"] == task_id:
                    removed = tasks.pop(i)
                    self.save()
                    log.info("删除任务: %s（配置历史可恢复）", removed.get("name"))
                    return True
        return False

    # ---------- 导入导出 ----------
    def export_to(self, path: str) -> None:
        with _lock:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self._cfg, f, ensure_ascii=False, indent=2)

    def import_from(self, path: str) -> None:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        with _lock:
            self._cfg = {**DEFAULT_CONFIG, **cfg}
        self.save()
        log.info("配置已从 %s 导入", path)


def drive_alert_threshold(drive: str, total: float | None = None) -> int:
    """返回指定盘符的预警阈值（字节）。drive 形如 'E:'。

    - 已单独配置的盘（本机 E:/F:）用配置值；
    - 其他盘按容量自适应：min(默认20GB, 容量5%)，最低 2GB——换电脑/换盘符也合理。
    """
    d = drive.upper()
    if d in SPACE_ALERT_THRESHOLDS:
        return SPACE_ALERT_THRESHOLDS[d]
    if total:
        return int(max(2 * 1024**3, min(DEFAULT_ALERT_THRESHOLD, total * 0.05)))
    return DEFAULT_ALERT_THRESHOLD
