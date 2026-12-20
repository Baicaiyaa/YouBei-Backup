# -*- mode: python ; coding: utf-8 -*-
import os

# 作者本地签名密钥（不在仓库中）：存在时随 exe 注入，保证兑换码兼容
_SECRET_DATAS = ([('LICENSE_SECRET.key', '.')]
                 if os.path.isfile('LICENSE_SECRET.key') else [])


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=_SECRET_DATAS,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='有备',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['build_assets/anxin.ico'],
)
