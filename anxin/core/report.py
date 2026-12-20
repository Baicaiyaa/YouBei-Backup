# -*- coding: utf-8 -*-
"""诊断报告：把「出了什么问题」打包成可下载的反馈文件（.txt 人读 + .json 机读）。
包含：环境、任务、失败明细与错误代码、原因分析与处理建议、步骤时间线。"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import sys
import time

from .. import (AUTHOR, AUTHOR_BILI_URL, AUTHOR_NETEASE_URL, AUTHOR_QQ,
                __version__)
from . import adb as adb_mod
from .errcodes import CODES, extract_codes


def _mask_url(url: str) -> str:
    """脱敏 webhook 地址：只保留协议+域名（路径里的 token/密钥全部掩码）。"""
    if not url:
        return ""
    try:
        from urllib.parse import urlsplit
        p = urlsplit(url)
        if p.scheme and p.netloc:
            return f"{p.scheme}://{p.netloc}/***"
        return "***"
    except Exception:  # noqa: BLE001
        return "***"


def _drives(tasks: list[dict]) -> list[dict]:
    out = []
    seen = set()
    for t in tasks:
        d = os.path.splitdrive(t.get("target", ""))[0] + "\\"
        if d in seen or not os.path.exists(d):
            continue
        seen.add(d)
        try:
            u = shutil.disk_usage(d)
            out.append({"drive": d, "total_gb": round(u.total / 1024**3, 1),
                        "free_gb": round(u.free / 1024**3, 1),
                        "used_pct": round((1 - u.free / u.total) * 100, 1)})
        except OSError:
            pass
    return out


def build_report(config, manifest, run_id: str | None = None,
                 task_id: str | None = None, max_runs: int = 6) -> dict:
    """收集诊断信息，生成结构化报告。run_id 优先指定单次运行。"""
    tasks = config.tasks
    names = {t["id"]: t["name"] for t in tasks}
    if run_id:
        runs = [r for r in manifest.recent_runs(limit=500) if r[0] == run_id]
    elif task_id:
        runs = manifest.recent_runs(task_id=task_id, limit=max_runs)
    else:
        runs = manifest.recent_runs(limit=max_runs)

    run_details = []
    all_texts: list[str] = []
    for r in runs:
        (rid, tid, started, finished, status, mode, total, done, bdone,
         verify, err) = r
        steps = manifest.run_steps(rid)
        fails = []
        for ts, step, file, level, detail in steps:
            if level in ("error", "warn"):
                fails.append({"time": _t(ts), "step": step, "file": file or "",
                              "level": level, "detail": detail})
                all_texts.append(detail)
        all_texts.append(err or "")
        all_texts.append(verify or "")
        code_hint = []
        for f in fails:
            code_hint.extend(re.findall(r"AX-\d{4}", f["detail"]))
        if status == "failed" and not code_hint:
            code_hint.append("AX-9999")
        # 步骤时间线只带失败运行的（最多 160 条），正常运行的只带摘要
        timeline = []
        if status != "success" or run_id:
            timeline = [{"time": _t(ts), "step": step, "file": file or "",
                         "level": level, "detail": detail}
                        for ts, step, file, level, detail in steps[:160]]
        run_details.append({
            "run_id": rid, "task_id": tid, "task_name": names.get(tid, tid),
            "started": _t(started), "finished": _t(finished) if finished else "",
            "status": status, "mode": mode,
            "files_done": done, "files_total": total,
            "bytes_done": bdone, "verify": verify or "", "error": err or "",
            "failures": fails[:80], "codes": sorted(set(code_hint)),
            "timeline": timeline,
        })

    codes = extract_codes(all_texts)
    for rd in run_details:
        for c in rd["codes"]:
            if c not in codes:
                codes.append(c)
    issues = [{"code": c, **CODES.get(c, CODES["AX-9999"])} for c in codes]

    adb_path = adb_mod.locate_adb()
    devices = adb_mod.list_devices(adb_path) if adb_path else []
    env = {
        "app_version": __version__,
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "frozen": bool(getattr(sys, "frozen", False)),
        "adb_found": bool(adb_path),
        "adb_path": adb_path or "",
        "devices": [{"serial": d["serial"], "model": d["model"]} for d in devices],
        "drives": _drives(tasks),
    }
    cfg_view = {
        "theme": config.get("theme"), "realtime_blur": config.get("realtime_blur"),
        "blur_strength": config.get("blur_strength"),
        "dialog_blur": config.get("dialog_blur"),
        "dialog_blur_strength": config.get("dialog_blur_strength"),
        "notify_windows": config.get("notify_windows"),
        "webhook_url": _mask_url(str(config.get("webhook_url", "") or "")),
        "auto_backup_on_connect": config.get("auto_backup_on_connect"),
    }
    task_views = [{
        "id": t.get("id"), "name": t.get("name"), "type": t.get("type"),
        "source": t.get("source"), "target": t.get("target"),
        "mode": t.get("mode"), "verify_level": t.get("verify_level"),
        "dry_run": t.get("dry_run"), "enabled": t.get("enabled"),
        "schedule": t.get("schedule"), "filters": t.get("filters"),
        "serial": t.get("serial"),
    } for t in tasks]

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "author": AUTHOR,
        "author_links": {"bilibili": AUTHOR_BILI_URL,
                         "netease": AUTHOR_NETEASE_URL, "qq": AUTHOR_QQ},
        "env": env, "config": cfg_view, "tasks": task_views,
        "runs": run_details, "codes": codes, "issues": issues,
    }


def _t(ts) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else ""


STATUS_CN = {"success": "成功", "failed": "失败", "cancelled": "已取消",
             "running": "执行中"}


def render_text(rep: dict) -> str:
    """渲染为人可读的 .txt 诊断报告（适合直接发给作者）。"""
    L: list[str] = []
    L.append("=" * 64)
    L.append(f"有备 问题诊断报告（v{rep['env']['app_version']}）")
    L.append(f"生成时间：{rep['generated_at']}")
    L.append(f"作者：{AUTHOR}  B站：{AUTHOR_BILI_URL}  QQ：{AUTHOR_QQ}")
    L.append("=" * 64)
    L.append("")
    L.append("【一、运行环境】")
    e = rep["env"]
    L.append(f"  系统：{e['os']}    便携版：{'是' if e['frozen'] else '否'}")
    L.append(f"  ADB：{'已定位 ' + e['adb_path'] if e['adb_found'] else '未找到'}")
    if e["devices"]:
        L.append("  已连接设备：" + "、".join(
            f"{d['model'] or '未知型号'}({d['serial']})" for d in e["devices"]))
    else:
        L.append("  已连接设备：无（若手机在充电模式，请在通知栏选择「传输文件」）")
    for d in e["drives"]:
        L.append(f"  磁盘 {d['drive']}：已用 {d['used_pct']}%，"
                 f"剩余 {d['free_gb']}GB / 共 {d['total_gb']}GB")
    L.append("")
    L.append("【二、界面与配置概况】")
    for k, v in rep["config"].items():
        L.append(f"  {k} = {v}")
    L.append("")
    L.append("【三、任务配置】")
    for t in rep["tasks"]:
        L.append(f"  - {t['name']}  [{t['type']}/{t['mode']}]  "
                 f"{t['source']}  →  {t['target']}  "
                 f"启用={t['enabled']} 试运行={t['dry_run']} 复核={t['verify_level']}")
    L.append("")
    L.append("【四、运行记录】")
    if not rep["runs"]:
        L.append("  （无运行记录）")
    for r in rep["runs"]:
        L.append(f"  ■ {r['task_name']}  运行ID {r['run_id'][:8]}")
        L.append(f"    时间：{r['started']} → {r['finished'] or '—'}")
        L.append(f"    状态：{STATUS_CN.get(r['status'], r['status'])}"
                 f"（{r['status']}）  模式：{r['mode']}  "
                 f"文件：{r['files_done']}/{r['files_total']}  "
                 f"数据量：{(r['bytes_done'] or 0) / 1024**2:.1f}MB")
        L.append(f"    复核：{r['verify'] or '—'}")
        if r["error"]:
            L.append(f"    错误：{r['error']}")
        if r["codes"]:
            L.append(f"    错误代码：{', '.join(r['codes'])}")
        for f in r["failures"][:15]:
            L.append(f"    ✗ [{f['time']}] ({f['step']}) {f['file']}  {f['detail']}")
        if len(r["failures"]) > 15:
            L.append(f"    …… 另有 {len(r['failures']) - 15} 条失败/警告，详见 JSON")
        if r["timeline"]:
            L.append("    — 步骤时间线 —")
            for s in r["timeline"]:
                mark = {"error": "✗", "warn": "!"}.get(s["level"], "·")
                L.append(f"      {s['time']} {mark} [{s['step']}] "
                         f"{s['file']}  {s['detail']}"[:200])
    L.append("")
    L.append("【五、问题原因分析与处理建议】")
    if not rep["issues"]:
        L.append("  未发现带错误代码的失败项；如有异常请描述操作步骤后反馈。")
    for it in rep["issues"]:
        L.append(f"  ● {it['code']}  {it['title']}")
        L.append(f"    可能原因：{it['cause']}")
        L.append(f"    处理建议：{it['fix']}")
    L.append("")
    L.append("【六、如何反馈给作者】")
    L.append(f"  1. 把本报告（.txt 与同名 .json）发给作者：QQ {AUTHOR_QQ}")
    L.append(f"  2. 或到 B站 {AUTHOR_BILI_URL} 私信并说明操作步骤")
    L.append("  3. 作者将结合错误代码定位原因，并发布修复后的新版本")
    L.append("")
    L.append("—— 本报告由「有备」自动生成，含脱敏配置，不含备份文件内容 ——")
    return "\n".join(L)


def export_report(config, manifest, base_path: str,
                  run_id: str | None = None,
                  task_id: str | None = None) -> tuple[str, str]:
    """导出诊断报告：<base_path>.txt + <base_path>.json。返回实际写入的两个路径。"""
    rep = build_report(config, manifest, run_id=run_id, task_id=task_id)
    base = base_path
    if base.lower().endswith((".txt", ".json")):
        base = os.path.splitext(base)[0]
    txt_path, json_path = base + ".txt", base + ".json"
    os.makedirs(os.path.dirname(os.path.abspath(base)) or ".", exist_ok=True)
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(render_text(rep))
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    return txt_path, json_path
