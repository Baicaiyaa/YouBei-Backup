# -*- coding: utf-8 -*-
"""生成应用图标 build_assets/anxin.ico（多尺寸）与 anxin.png。
在真实 Windows 平台运行（需要系统字体）：
    python tools/make_icon.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)
from anxin.ui.icons import brand_pixmap  # noqa: E402

out_dir = os.path.join(ROOT, "build_assets")
os.makedirs(out_dir, exist_ok=True)
sizes = [16, 24, 32, 48, 64, 128, 256]
pngs = []
for s in sizes:
    pm = brand_pixmap(s)
    pm.setDevicePixelRatio(1.0)
    p = os.path.join(out_dir, f"anxin_{s}.png")
    pm.save(p)
    pngs.append(p)
big = pngs[-1]
try:
    from PIL import Image
    img = Image.open(big).convert("RGBA")
    ico = os.path.join(out_dir, "anxin.ico")
    img.save(ico, format="ICO",
             sizes=[(s, s) for s in sizes])
    img.save(os.path.join(out_dir, "anxin.png"))
    print("ICO:", ico, os.path.getsize(ico), "bytes")
except Exception as e:  # noqa: BLE001
    print("Pillow 不可用，仅生成 PNG：", e)
