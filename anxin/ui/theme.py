# -*- coding: utf-8 -*-
"""v4.1 视觉主题：iOS 玻璃风 + 5 套克制皮肤 + 实时模糊适配。

皮肤（skin）：
  mist      晨雾蓝（默认，清透蓝紫）
  mint      薄荷青（青绿清爽）
  peach     暖阳橘（奶油暖橙）
  rose      樱霞粉（樱粉柔霞）
  graphite  石墨黑（深色夜色）

皮肤只替换：背景渐变、三色光斑、强调色与选中态——保持克制统一，
卡片一律半透明玻璃 + 细高光描边（亮色 0.68 白 / 深色 0.62 蓝黑）。
启用实时模糊时由系统在窗口后方实时虚化桌面，本主题同时提供 tint 画布。
"""
from __future__ import annotations

# 皮肤定义：(key, 显示名, 是否深色, 覆盖项)
SKINS: list[tuple[str, str, bool, dict]] = [
    ("mist", "晨雾蓝", False, {
        "bg": "#e9eef7", "bg2": "#dfe8f5", "bg3": "#f1ecf9",
        "accent": "#007aff", "accent_hover": "#0066d6", "accent_soft": "rgba(0,122,255,0.10)",
        "sidebar_sel": "rgba(0,122,255,0.13)", "hover": "rgba(0,122,255,0.06)",
        "blob1": "rgba(90,150,255,0.32)", "blob2": "rgba(160,110,255,0.22)",
        "blob3": "rgba(60,210,200,0.22)", "blob4": "rgba(255,160,120,0.15)",
        "tint": "rgba(238,244,255,0.56)",
    }),
    ("mint", "薄荷青", False, {
        "bg": "#e6f3ee", "bg2": "#d9efe9", "bg3": "#e9f6f1",
        "accent": "#0a9d7c", "accent_hover": "#0a866b", "accent_soft": "rgba(10,157,124,0.11)",
        "sidebar_sel": "rgba(10,157,124,0.14)", "hover": "rgba(10,157,124,0.07)",
        "blob1": "rgba(60,200,170,0.30)", "blob2": "rgba(90,190,240,0.22)",
        "blob3": "rgba(170,230,140,0.22)", "blob4": "rgba(70,210,205,0.16)",
        "tint": "rgba(232,248,242,0.56)",
    }),
    ("peach", "暖阳橘", False, {
        "bg": "#f8efe5", "bg2": "#f5e6d8", "bg3": "#fbf2e4",
        "accent": "#f97316", "accent_hover": "#e4650c", "accent_soft": "rgba(249,115,22,0.11)",
        "sidebar_sel": "rgba(249,115,22,0.14)", "hover": "rgba(249,115,22,0.07)",
        "blob1": "rgba(255,170,90,0.32)", "blob2": "rgba(255,210,120,0.26)",
        "blob3": "rgba(255,140,140,0.16)", "blob4": "rgba(255,190,150,0.20)",
        "tint": "rgba(255,245,234,0.58)",
    }),
    ("rose", "樱霞粉", False, {
        "bg": "#f7ecf2", "bg2": "#f4e2ed", "bg3": "#faf1f6",
        "accent": "#e5488c", "accent_hover": "#cf3a7a", "accent_soft": "rgba(229,72,140,0.10)",
        "sidebar_sel": "rgba(229,72,140,0.14)", "hover": "rgba(229,72,140,0.06)",
        "blob1": "rgba(255,130,180,0.28)", "blob2": "rgba(200,130,255,0.22)",
        "blob3": "rgba(120,180,255,0.18)", "blob4": "rgba(255,190,150,0.18)",
        "tint": "rgba(252,240,247,0.58)",
    }),
    ("graphite", "石墨黑", True, {
        "bg": "#0d111c", "bg2": "#0a0f1a", "bg3": "#141129",
        "accent": "#0a84ff", "accent_hover": "#3399ff", "accent_soft": "rgba(10,132,255,0.16)",
        "sidebar_sel": "rgba(10,132,255,0.22)", "hover": "rgba(255,255,255,0.06)",
        "blob1": "rgba(40,110,255,0.28)", "blob2": "rgba(120,70,255,0.20)",
        "blob3": "rgba(0,170,170,0.16)", "blob4": "rgba(255,110,90,0.10)",
        "tint": "rgba(14,20,34,0.64)",
    }),
]

_LIGHT_BASE = {
    "card": "rgba(255,255,255,0.68)", "card_hover": "rgba(255,255,255,0.84)",
    "border": "rgba(255,255,255,0.88)", "border_soft": "rgba(120,140,180,0.16)",
    "text": "#1c2430", "text2": "#5d6b80", "text3": "#93a0b4",
    "ok": "#34c759", "ok_soft": "rgba(52,199,89,0.14)",
    "warn": "#ff9500", "warn_soft": "rgba(255,149,0,0.14)",
    "err": "#ff3b30", "err_soft": "rgba(255,59,48,0.12)",
    "sidebar": "rgba(255,255,255,0.50)", "input": "rgba(255,255,255,0.70)",
    "shadow": "rgba(30,60,120,0.14)", "glass_hi": "rgba(255,255,255,0.95)",
    "input_text": "#1c2430",
}

_DARK_BASE = {
    "card": "rgba(28,34,52,0.62)", "card_hover": "rgba(36,44,66,0.76)",
    "border": "rgba(255,255,255,0.11)", "border_soft": "rgba(255,255,255,0.08)",
    "text": "#eef1f7", "text2": "#9aa6bc", "text3": "#67748c",
    "ok": "#30d158", "ok_soft": "rgba(48,209,88,0.15)",
    "warn": "#ff9f0a", "warn_soft": "rgba(255,159,10,0.16)",
    "err": "#ff453a", "err_soft": "rgba(255,69,58,0.15)",
    "sidebar": "rgba(18,22,36,0.55)", "input": "rgba(255,255,255,0.07)",
    "shadow": "rgba(0,0,0,0.35)", "glass_hi": "rgba(255,255,255,0.14)",
    "input_text": "#eef1f7",
}

_CACHE: dict[str, dict] = {}
_CUSTOM_ACCENT: str | None = None


def _hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.strip().lstrip("#")
    if len(h) != 6:
        raise ValueError(h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_hex(rgb: tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(x))) for x in rgb)


def _mix(a: str, b: str, t: float) -> str:
    """混色：t=0 返回 a，t=1 返回 b。"""
    ra, rb = _hex_rgb(a), _hex_rgb(b)
    return _rgb_hex(tuple(ra[i] * (1 - t) + rb[i] * t for i in range(3)))


def _rgba(hex_color: str, alpha: float) -> str:
    r, g, b = _hex_rgb(hex_color)
    return f"rgba({r},{g},{b},{alpha})"


def set_custom_accent(hex_color: str | None) -> None:
    """设置自定义主题色（调色盘取色）。None/空 表示恢复皮肤默认。"""
    global _CUSTOM_ACCENT
    if hex_color:
        try:
            _hex_rgb(hex_color)
        except ValueError:
            hex_color = None
    _CUSTOM_ACCENT = hex_color
    _CACHE.clear()


def custom_accent() -> str | None:
    return _CUSTOM_ACCENT


def _custom_overrides(dark: bool) -> dict:
    """由自定义主题色派生一整套协调的强调色/光斑/色调，保持克制统一。"""
    a = _CUSTOM_ACCENT
    assert a
    return {
        "accent": a,
        "accent_hover": _mix(a, "#000000", 0.14),
        "accent_soft": _rgba(a, 0.12),
        "sidebar_sel": _rgba(a, 0.15),
        "hover": _rgba(a, 0.07),
        "blob1": _rgba(a, 0.30),
        "blob2": _rgba(_mix(a, "#8b5cf6", 0.5), 0.20),
        "blob3": _rgba(_mix(a, "#2dd4bf", 0.55), 0.20),
        "blob4": _rgba(_mix(a, "#ffb86b", 0.5), 0.16),
        "tint": (_rgba(_mix(a, "#0f1420", 0.84), 0.62) if dark
                 else _rgba(_mix(a, "#ffffff", 0.90), 0.55)),
    }


def skin_keys() -> list[str]:
    return [s[0] for s in SKINS]


def skin_label(key: str) -> str:
    for k, name, _, _ in SKINS:
        if k == key:
            return name
    return SKINS[0][1]


def is_dark(key: str) -> bool:
    for k, _, dark, _ in SKINS:
        if k == key:
            return dark
    return False


def palette(name: str) -> dict:
    """按皮肤名取完整调色板；旧名 light/dark 兼容映射。"""
    alias = {"light": "mist", "dark": "graphite"}
    key = alias.get(name, name)
    if key in _CACHE:
        return _CACHE[key]
    entry = next((s for s in SKINS if s[0] == key), None)
    if entry is None:
        entry = SKINS[0]
    _, _, dark, overrides = entry
    pal = dict(_DARK_BASE if dark else _LIGHT_BASE)
    pal.update(overrides)
    if _CUSTOM_ACCENT:
        pal.update(_custom_overrides(dark))
    # 选中态统一色：比 accent_soft 更深一档（实色感），用于导航选中、列表/表格选中
    a = pal["accent"]
    pal["sel_bg"] = _rgba(a, 0.34 if dark else 0.20)
    pal["nav_sel"] = _rgba(a, 0.30 if dark else 0.17)
    _CACHE[key] = pal
    return pal


_QSS = """
* {{ font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif;
     font-size: 13px; color: {text}; outline: none; }}
QMainWindow, QWidget#root {{ background: transparent; }}
QWidget#sidebar {{ background: {sidebar}; border-right: 1px solid {border_soft}; }}
QLabel#appTitle {{ font-size: 20px; font-weight: 700; color: {text}; }}
QLabel#appSub {{ font-size: 11px; color: {text3}; }}
QLabel#pageTitle {{ font-size: 24px; font-weight: 700; color: {text}; }}
QLabel#pageSub {{ font-size: 13px; color: {text2}; }}
QLabel#muted {{ color: {text2}; }}
QLabel#tiny {{ color: {text3}; font-size: 12px; }}
QLabel#big {{ font-size: 30px; font-weight: 800; color: {text}; }}
QLabel#cardTitle {{ font-size: 15px; font-weight: 700; color: {text}; }}
QLabel#sectionTitle {{ font-size: 15px; font-weight: 700; color: {text}; }}
QFrame#card {{ background: {card}; border: 1px solid {border}; border-radius: 20px; }}
QFrame#card:hover {{ background: {card_hover}; border: 1px solid {glass_hi}; }}
QFrame#inner {{ background: {input}; border: 1px solid {border_soft}; border-radius: 14px; }}

QPushButton {{ background: {accent}; color: #ffffff; border: none;
    border-radius: 12px; padding: 8px 18px; font-weight: 600; min-height: 18px; }}
QPushButton:hover {{ background: {accent_hover}; }}
QPushButton:pressed {{ background: {accent}; }}
QPushButton:disabled {{ background: {border_soft}; color: {text3}; }}
QPushButton#secondary {{ background: {input}; color: {accent}; border: 1px solid {border_soft};
    font-weight: 600; }}
QPushButton#secondary:hover {{ background: {accent_soft}; border: 1px solid {accent}; }}
QPushButton#danger {{ background: {err}; color: #ffffff; }}
QPushButton#danger:hover {{ background: #d70015; }}
QPushButton#ghost {{ background: transparent; color: {text2}; border: none;
    padding: 6px 10px; }}
QPushButton#ghost:hover {{ background: {hover}; color: {text}; }}
QPushButton#bigActionPhone {{ font-size: 15px; font-weight: 700; padding: 16px 24px;
    min-height: 40px; line-height: 150%;
    border-radius: 18px; text-align: left; color: #ffffff;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {accent}, stop:0.6 {accent_hover}, stop:1 #5e5ce6); }}
QPushButton#bigActionPhone:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {accent_hover}, stop:1 #716ef0); }}
QPushButton#bigActionPC {{ font-size: 15px; font-weight: 700; padding: 16px 24px;
    min-height: 40px; line-height: 150%;
    border-radius: 18px; text-align: left; color: #ffffff;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #30d158, stop:0.5 #00b8a9, stop:1 {accent}); }}
QPushButton#bigActionPC:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #48dc6c, stop:1 {accent_hover}); }}

QPushButton#nav {{ text-align: left; padding: 11px 16px; border: none;
    border-radius: 14px; color: {text2}; background: transparent; font-size: 14px;
    font-weight: 600; outline: none; }}
QPushButton#nav:hover {{ background: {hover}; color: {text}; }}
QPushButton#nav:checked {{ background: {nav_sel}; color: {accent}; font-weight: 700;
    border: none; outline: none; }}
QPushButton#nav:checked:hover {{ background: {nav_sel}; color: {accent}; }}
QPushButton#nav:focus, QPushButton#nav:checked:focus {{ outline: none; border: none; }}
QPushButton#nav:!checked:focus {{ background: {hover}; color: {text}; }}
QPushButton:focus, QPushButton:pressed, QPushButton:checked {{ outline: none; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTimeEdit, QDateEdit {{
    background: {input}; color: {input_text}; border: 1px solid {border_soft};
    border-radius: 12px; padding: 8px 12px; min-height: 18px;
    selection-background-color: {accent}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border: 1.5px solid {accent}; background: {card_hover}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{ background: {bg}; color: {input_text};
    border: 1px solid {border_soft}; border-radius: 12px; outline: none;
    selection-background-color: {sel_bg}; selection-color: {text}; padding: 4px; }}

QProgressBar {{ background: {border_soft}; border: none; border-radius: 6px;
    height: 12px; color: transparent; }}
QProgressBar::chunk {{ border-radius: 6px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {accent}, stop:1 #5ac8fa); }}

QTableWidget, QTreeWidget, QListWidget, QListView, QTableView {{
    background: {input}; color: {input_text};
    border: 1px solid {border_soft}; border-radius: 16px; gridline-color: transparent;
    alternate-background-color: {card}; outline: 0;
    selection-background-color: {sel_bg}; selection-color: {text}; }}
QTableWidget::item, QTreeWidget::item, QListWidget::item, QListView::item {{
    padding: 6px; outline: none; border: none; }}
QTableWidget::item:selected, QTreeWidget::item:selected, QListWidget::item:selected,
QListView::item:selected, QListView::item:active, QTableView::item:active {{
    background: {sel_bg}; color: {text}; border: none; outline: none; }}
QTableWidget::item:selected:active, QTreeWidget::item:selected:active,
QListWidget::item:selected:active {{ background: {sel_bg}; color: {text}; border: none; }}
QTableWidget::item:focus, QTreeWidget::item:focus, QListWidget::item:focus,
QListView::item:focus {{ outline: none; border: none; }}
QAbstractItemView {{ outline: 0; }}
QHeaderView::section {{ background: transparent; color: {text2}; border: none;
    border-bottom: 1px solid {border_soft}; padding: 9px 8px; font-weight: 700; }}
QTableCornerButton::section {{ background: transparent; border: none; }}
QTreeWidget::branch {{ background: transparent; }}

QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {border_soft}; border-radius: 5px; min-height: 32px; }}
QScrollBar::handle:vertical:hover {{ background: {text3}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {border_soft}; border-radius: 5px; min-width: 32px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

QGroupBox {{ border: 1px solid {border_soft}; border-radius: 16px; margin-top: 16px;
    padding: 14px 10px 10px 10px; font-weight: 700; background: {card}; }}
QGroupBox::title {{ color: {text2}; subcontrol-origin: margin; left: 14px; padding: 0 6px; }}
QCheckBox {{ spacing: 8px; min-height: 24px; }}
QCheckBox::indicator {{ width: 20px; height: 20px; border-radius: 6px;
    border: 1.5px solid {border_soft}; background: {input}; }}
QCheckBox::indicator:hover {{ border-color: {accent}; }}
QCheckBox::indicator:checked {{ background: {accent}; border-color: {accent}; }}
QCheckBox:focus {{ outline: none; }}
QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ outline: none; }}
QToolTip {{ background: {bg}; color: {input_text}; border: 1px solid {border_soft};
    padding: 6px; border-radius: 8px; }}
QMenu {{ background: {bg}; border: 1px solid {border_soft}; border-radius: 14px; padding: 6px; }}
QMenu::item {{ padding: 8px 24px; border-radius: 10px; color: {input_text}; }}
QMenu::item:selected {{ background: {accent_soft}; }}
QDialog {{ background: {bg}; }}
QDialog#glassDialog {{ background: transparent; }}
QMessageBox {{ background: {bg}; }}
QMessageBox QLabel {{ color: {text}; }}
QStackedWidget {{ background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollArea > QWidget > QScrollBar {{ background: transparent; }}
QWidget#transparentPage {{ background: transparent; }}
QLabel#authorLink {{ color: {text2}; font-size: 12px; }}
QLabel#authorLink a {{ color: {accent}; text-decoration: none; font-weight: 600; }}
"""


def qss(name: str) -> str:
    return _QSS.format(**palette(name))


def fmt_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f}{unit}" if unit != "B" else f"{int(n)}B"
        n /= 1024
    return f"{n:.1f}TB"


def fmt_eta(seconds: float | None) -> str:
    if not seconds or seconds != seconds or seconds == float("inf"):
        return "--:--"
    s = int(seconds)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
