# -*- coding: utf-8 -*-
"""命令行执行器（实机测试/排障用）：
    python tools/run_task_cli.py <任务名或id> [--real]
不带 --real 时为试运行（只生成计划，不落盘）。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from anxin.logutil import init_logging, get_logger  # noqa: E402
from anxin.config import ConfigManager, LOG_DIR, DB_DIR  # noqa: E402
from anxin.core.manifest import Manifest  # noqa: E402
from anxin.core.engine import SyncEngine, CancelToken  # noqa: E402
from anxin.core import adb as adb_mod  # noqa: E402
from anxin.core.engine import LocalProvider  # noqa: E402

log = get_logger("cli")


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    real = "--real" in sys.argv
    if not args:
        print(__doc__)
        return 2
    init_logging(LOG_DIR)
    cfg = ConfigManager()
    key = args[0]
    task = next((t for t in cfg.tasks
                 if t["id"] == key or t["name"] == key), None)
    if not task:
        print("未找到任务:", key)
        print("可用任务:", [t["name"] for t in cfg.tasks])
        return 2
    task = dict(task, dry_run=not real)
    manifest = Manifest(os.path.join(DB_DIR, "manifest.db"))
    if task["type"] == "adb":
        provider = adb_mod.AdbProvider(task["source"])
    else:
        provider = LocalProvider(task["source"])
    print(f"任务: {task['name']} | {task['source']} -> {task['target']}")
    print(f"模式: {'真实执行' if real else '试运行'} | 复核: {task.get('verify_level')}")
    last = [time.time()]

    def progress(e):
        if e.get("phase") == "transfer":
            if e["index"] % 20 == 1 or e["total"] < 30:
                print(f"  传输 {e['index']}/{e['total']}  {e['file']}")
        elif e.get("phase") == "transfer_bytes":
            now = time.time()
            if now - last[0] >= 3:
                last[0] = now
                sp = e.get("speed", 0)
                print(f"  进度 {e['percent']:.0f}%  "
                      f"{sp / 1024**2:.1f}MB/s  "
                      f"{e['done'] / 1024**2:.0f}/{e['total'] / 1024**2:.0f}MB")
        elif e.get("phase") == "scan":
            print(f"  扫描中… 已发现 {e.get('scanned', 0)} 个文件")

    engine = SyncEngine(task, provider, manifest, progress=progress)
    r = engine.run()
    print("\n=== 结果 ===")
    print(r.summary())
    for err in r.errors:
        print("错误:", err)
    for f in r.failures[:20]:
        print(f"失败: {f['path']} -> {f['reason']}")
    if r.failures and len(r.failures) > 20:
        print(f"…… 另有 {len(r.failures) - 20} 个失败")
    # 打印关键步骤
    print("\n=== 步骤时间线（节选） ===")
    for ts, step, file, level, detail in manifest.run_steps(r.run_id):
        if step != "transfer" or level != "info":
            t = time.strftime("%H:%M:%S", time.localtime(ts))
            print(f"[{t}] [{step}] ({level}) {(file or ''):<40} {detail}")
    manifest.close()
    return 0 if r.status == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
