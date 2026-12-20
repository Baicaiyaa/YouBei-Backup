# -*- coding: utf-8 -*-
"""Windows 原生通知（无第三方依赖，通过 PowerShell Toast）+ 托盘回调。"""
from __future__ import annotations

import subprocess

from ..logutil import get_logger

log = get_logger("notify")


def windows_toast(title: str, message: str) -> bool:
    """弹出 Windows 10 系统通知。失败时仅记录日志，不影响主流程。"""
    ps = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications,"
        " ContentType = WindowsRuntime] | Out-Null;"
        "$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        f"$t.GetElementsByTagName('text')[0].AppendChild($t.CreateTextNode('{_esc(title)}')) | Out-Null;"
        f"$t.GetElementsByTagName('text')[1].AppendChild($t.CreateTextNode('{_esc(message)}')) | Out-Null;"
        "$n = [Windows.UI.Notifications.ToastNotification]::new($t);"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        "'AnXinBackup').Show($n);"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            timeout=15, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True
    except (subprocess.TimeoutExpired, OSError) as e:
        log.warning("系统通知发送失败: %s", e)
        return False


def _esc(s: str) -> str:
    return s.replace("'", "''").replace("`", "``")


def webhook_post(url: str, title: str, message: str) -> bool:
    """通用 Webhook 通知（POST）。
    - Server酱（含 sctapi.ftqq.com）：表单 title/desp
    - 其余（企业微信机器人 / 自定义）：JSON {"title","text","msgtype","text"}
    失败仅记录日志，不影响备份任务。"""
    import json
    import urllib.parse
    import urllib.request
    if not url:
        return False
    try:
        if "sctapi.ftqq.com" in url or "serverchan" in url:
            data = urllib.parse.urlencode({"title": title, "desp": message}).encode()
            req = urllib.request.Request(url, data=data, headers={
                "Content-Type": "application/x-www-form-urlencoded"})
        elif "qyapi.weixin.qq.com" in url:
            payload = {"msgtype": "text",
                       "text": {"content": f"{title}\n{message}"}}
            req = urllib.request.Request(
                url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"})
        else:
            payload = {"title": title, "text": message}
            req = urllib.request.Request(
                url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            log.info("Webhook 通知已发送: HTTP %s", resp.status)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("Webhook 通知失败: %s", e)
        return False
