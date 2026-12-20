# -*- coding: utf-8 -*-
"""软件内预览：图片缩略图、文本片段、文件夹内容列表。
不依赖第三方库：QImageReader 生成缩略图；文本读前若干 KB；未知类型显示类型徽标。"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QColor, QFont, QImageReader, QIcon, QPainter, QPixmap
from .glass import GlassDialog
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QTextEdit, QVBoxLayout,
)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".ico", ".tif",
              ".tiff", ".jfif", ".heic"}
TEXT_EXTS = {".txt", ".log", ".md", ".json", ".csv", ".ini", ".cfg", ".xml",
             ".yml", ".yaml", ".bat", ".cmd", ".py", ".js", ".html", ".css",
             ".sql", ".conf", ".nfo", ".srt", ".lrc"}
_EXT_COLORS = {
    ".jpg": "#ff375f", ".jpeg": "#ff375f", ".png": "#0a84ff", ".webp": "#5e5ce6",
    ".gif": "#ff9f0a", ".mp4": "#af52de", ".mkv": "#af52de", ".mov": "#af52de",
    ".mp3": "#ff375f", ".wav": "#ff375f", ".aac": "#ff375f", ".amr": "#ff375f",
    ".m4a": "#ff375f", ".flac": "#ff375f", ".doc": "#2b6be6", ".docx": "#2b6be6",
    ".xls": "#1e9e5a", ".xlsx": "#1e9e5e", ".ppt": "#e2622b", ".pptx": "#e2622b",
    ".zip": "#8e8e93", ".rar": "#8e8e93", ".7z": "#8e8e93", ".apk": "#30d158",
    ".pdf": "#e63946", ".exe": "#636366",
}

_thumb_cache: dict[tuple[str, int], QPixmap] = {}


def is_image(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in IMAGE_EXTS


def is_text(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in TEXT_EXTS


def badge_icon(path: str, size: int = 40, is_dir: bool = False) -> QPixmap:
    """非图片文件/文件夹的圆角类型徽标。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    if is_dir:
        color, label = "#0a84ff", "夹"
    else:
        ext = os.path.splitext(path)[1].lower()
        color = _EXT_COLORS.get(ext, "#8e8e93")
        label = (ext[1:4] if ext else "文件").upper()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(1, 1, size - 2, size - 2, size * 0.26, size * 0.26)
    p.setPen(QColor("#ffffff"))
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(max(8, int(size * (0.42 if is_dir else 0.28))))
    f.setBold(True)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, label)
    p.end()
    return pm


def thumbnail_pixmap(path: str, size: int = 42) -> QPixmap | None:
    """读取图片缩略图（按需缩放，快速解码）。失败返回 None。"""
    key = (path, size)
    if key in _thumb_cache:
        return _thumb_cache[key]
    if not is_image(path):
        return None
    try:
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        orig = reader.size()
        if orig.isValid() and orig.width() > 0 and orig.height() > 0:
            scaled = orig.scaled(size, size, Qt.KeepAspectRatio)
            reader.setScaledSize(scaled)
        img = reader.read()
        if img.isNull():
            return None
        pm = QPixmap.fromImage(img).scaled(
            size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if len(_thumb_cache) > 3000:
            _thumb_cache.clear()
        _thumb_cache[key] = pm
        return pm
    except Exception:  # noqa: BLE001
        return None


def file_icon(path: str, size: int = 40, is_dir: bool = False) -> QIcon:
    """图片返回真实缩略图，其他返回类型徽标。"""
    if not is_dir and is_image(path):
        pm = thumbnail_pixmap(path, size)
        if pm is not None:
            # 居中画到固定大小透明画布上，保持行高一致
            canvas = QPixmap(size, size)
            canvas.fill(Qt.transparent)
            p = QPainter(canvas)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap((size - pm.width()) // 2, (size - pm.height()) // 2, pm)
            p.end()
            return QIcon(canvas)
    return QIcon(badge_icon(path, size, is_dir))


class PreviewDialog(GlassDialog):
    """文件/文件夹预览：图片大图、文本片段、文件夹内容、其它类型信息。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("预览")
        self.resize(760, 600)
        self._path = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        self.name_lbl = QLabel("")
        self.name_lbl.setObjectName("cardTitle")
        self.name_lbl.setWordWrap(True)
        lay.addWidget(self.name_lbl)
        self.meta_lbl = QLabel("")
        self.meta_lbl.setObjectName("tiny")
        self.meta_lbl.setWordWrap(True)
        lay.addWidget(self.meta_lbl)

        self.image_lbl = QLabel()
        self.image_lbl.setAlignment(Qt.AlignCenter)
        self.image_lbl.setMinimumHeight(280)
        lay.addWidget(self.image_lbl, 1)
        self.text_view = QTextEdit()
        self.text_view.setReadOnly(True)
        lay.addWidget(self.text_view, 1)
        self.list_view = QListWidget()
        lay.addWidget(self.list_view, 1)

        btns = QHBoxLayout()
        open_btn = QPushButton("用系统程序打开")
        open_btn.setObjectName("secondary")
        open_btn.clicked.connect(self._open_external)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        btns.addWidget(open_btn)
        btns.addStretch(1)
        btns.addWidget(close_btn)
        lay.addLayout(btns)

    # ---------- 加载 ----------
    def show_path(self, path: str) -> None:
        self._path = path
        self.image_lbl.clear()
        self.text_view.clear()
        self.list_view.clear()
        is_dir = os.path.isdir(path)
        self.image_lbl.setVisible(False)
        self.text_view.setVisible(False)
        self.list_view.setVisible(False)
        self.name_lbl.setText(os.path.basename(path.rstrip("\\/")) or path)
        if not os.path.exists(path):
            self.meta_lbl.setText(f"路径不存在：{path}")
            return
        try:
            st = os.stat(path)
        except OSError as e:
            self.meta_lbl.setText(str(e))
            return
        mt = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))
        if is_dir:
            self._show_folder(path, mt)
        elif is_image(path):
            self._show_image(path, st.st_size, mt)
        elif is_text(path):
            self._show_text(path, st.st_size, mt)
        else:
            self.meta_lbl.setText(
                f"{path}\n大小 {_fmt(st.st_size)} · 修改时间 {mt} · 此类型暂不支持内嵌预览，"
                "可点击下方「用系统程序打开」")
            self.image_lbl.setVisible(True)
            self.image_lbl.setPixmap(badge_icon(path, 96))

    def _show_image(self, path: str, size: int, mt: str) -> None:
        self.meta_lbl.setText(f"{path}\n大小 {_fmt(size)} · 修改时间 {mt}")
        self.image_lbl.setVisible(True)
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        img = reader.read()
        if img.isNull():
            self.image_lbl.setText("无法解码此图片")
            return
        target = QSize(max(280, self.width() - 60), max(300, self.height() - 200))
        pm = QPixmap.fromImage(img).scaled(target, Qt.KeepAspectRatio,
                                           Qt.SmoothTransformation)
        self.image_lbl.setPixmap(pm)
        self.meta_lbl.setText(
            f"{path}\n大小 {_fmt(size)} · 修改时间 {mt} · "
            f"分辨率 {img.width()}×{img.height()}")

    def _show_text(self, path: str, size: int, mt: str) -> None:
        self.meta_lbl.setText(f"{path}\n大小 {_fmt(size)} · 修改时间 {mt} · 显示前 64KB")
        self.text_view.setVisible(True)
        try:
            with open(path, "rb") as f:
                data = f.read(64 * 1024)
            for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
                try:
                    self.text_view.setPlainText(data.decode(enc))
                    return
                except UnicodeDecodeError:
                    continue
        except OSError as e:
            self.text_view.setPlainText(str(e))

    def _show_folder(self, path: str, mt: str) -> None:
        try:
            names = sorted(os.listdir(path),
                           key=lambda n: (not os.path.isdir(os.path.join(path, n)),
                                          n.lower()))
        except OSError as e:
            self.meta_lbl.setText(f"{path}\n{e}")
            return
        dirs = sum(1 for n in names if os.path.isdir(os.path.join(path, n)))
        self.meta_lbl.setText(
            f"{path}\n共 {len(names)} 项（文件夹 {dirs} 个）· 修改时间 {mt} · "
            f"展示前 {min(len(names), 300)} 项")
        self.list_view.setVisible(True)
        for n in names[:300]:
            full = os.path.join(path, n)
            is_d = os.path.isdir(full)
            extra = ""
            try:
                st = os.stat(full)
                extra = "文件夹" if is_d else _fmt(st.st_size)
            except OSError:
                pass
            item = QListWidgetItem(file_icon(full, 34, is_d), f"{n}    {extra}")
            item.setSizeHint(QSize(100, 44))
            self.list_view.addItem(item)

    def _open_external(self) -> None:
        if self._path and os.path.exists(self._path):
            os.startfile(self._path)


def _fmt(n: float) -> str:
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.1f}{u}"
        n /= 1024
    return f"{n:.1f}TB"
