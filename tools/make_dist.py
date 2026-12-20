# -*- coding: utf-8 -*-
"""构建分发给别人的「有备 分享版」干净便携包（不含作者个人任务/数据）。
用法： python tools/make_dist.py
产物： 工作区/有备_分享版/有备.exe （首次运行只预置 2 个示例任务，需门禁解锁）
"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = os.path.dirname(ROOT)
FLAG = os.path.join(ROOT, "anxin", "share_mode.py")


def set_share(v: bool) -> None:
    s = open(FLAG, encoding="utf-8").read()
    import re
    s = re.sub(r"SHARE = (True|False)", f"SHARE = {v}", s)
    open(FLAG, "w", encoding="utf-8").write(s)


def main() -> int:
    out_dir = os.path.join(WS, "有备_分享版")
    dist = os.path.join(ROOT, "dist_share")
    work = os.path.join(ROOT, "build_share")
    shutil.rmtree(dist, ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
    set_share(True)
    try:
        cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
               "--onefile", "--windowed", "--name", "有备",
               "--icon", os.path.join(ROOT, "build_assets", "anxin.ico"),
               "--distpath", dist, "--workpath", work,
               "--specpath", work, os.path.join(ROOT, "main.py")]
        # 作者本地密钥不进仓库，但可随 exe 注入，保证分发版兑换码与手上的一致
        key_file = os.path.join(ROOT, "LICENSE_SECRET.key")
        if os.path.isfile(key_file):
            cmd += ["--add-data", f"{key_file}{os.pathsep}."]
        r = subprocess.run(cmd, cwd=ROOT)
        if r.returncode != 0:
            print("打包失败"); return 1
    finally:
        set_share(False)   # 还原：自用构建仍含作者真实任务
    os.makedirs(out_dir, exist_ok=True)
    src_exe = os.path.join(dist, "有备.exe")
    shutil.copy2(src_exe, os.path.join(out_dir, "有备.exe"))
    print("分享版已生成：", os.path.join(out_dir, "有备.exe"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
