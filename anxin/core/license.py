# -*- coding: utf-8 -*-
"""首次使用门禁的离线授权：兑换码生成/校验 + 作者免检判定。

兑换码格式：12 位无歧义字符（去掉 I/O/0/1），显示为 XXXX-XXXX-XXXX。
前 6 位为随机负载，后 6 位 = HMAC-SHA256(SECRET, payload) 截取的签名。
输入时不区分大小写、忽略横杠与空格；离线校验，无需联网。
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sys

# ---------------- 签名密钥（不随源码分发） ----------------
# 公开仓库不含真实密钥：作者本地通过 LICENSE_SECRET.key 或环境变量注入，
# 未注入时回退到公开演示密钥，仅保证源码可编译、可自测。
_DEMO_SECRET = b"youbei-public-demo-secret-not-for-release"
_SECRET_FILE = "LICENSE_SECRET.key"


def _secret_candidate_paths() -> list[str]:
    """密钥文件候选位置：环境变量指定 > 数据目录 > exe 同级/打包临时目录 > 项目根。"""
    from ..config import CONFIG_DIR, _DATA_ROOT
    paths = []
    env_file = os.environ.get("YOUBEI_LICENSE_KEY_FILE", "").strip()
    if env_file:
        paths.append(env_file)
    paths += [os.path.join(CONFIG_DIR, _SECRET_FILE),
              os.path.join(_DATA_ROOT, _SECRET_FILE)]
    if getattr(sys, "frozen", False):
        paths.append(os.path.join(os.path.dirname(sys.executable), _SECRET_FILE))
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            paths.append(os.path.join(meipass, _SECRET_FILE))
    else:
        here = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        paths.append(os.path.join(here, _SECRET_FILE))
    return paths


def _load_secret() -> bytes:
    """运行时加载签名密钥；任何情况下都不把真实密钥写进源码或仓库。"""
    env = os.environ.get("YOUBEI_LICENSE_SECRET", "").strip()
    if env:
        return env.encode("utf-8")
    for p in _secret_candidate_paths():
        try:
            if os.path.isfile(p):
                with open(p, "rb") as f:
                    data = f.read().strip()
                if data:
                    return data
        except OSError:
            continue
    return _DEMO_SECRET


_SECRET = _load_secret()

_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # 32 字符，无 0/O/1/I/L
_PAYLOAD_LEN = 6
_SIG_LEN = 6


def _b32(data: bytes, n: int) -> str:
    """把字节流映射为 n 位无歧义字符（每字节取低位 5 bit，模 32）。"""
    return "".join(_ALPHABET[b % len(_ALPHABET)] for b in data[:n])


def _sign(payload: str) -> str:
    digest = hmac.new(_SECRET, payload.encode("ascii"),
                      hashlib.sha256).digest()
    return _b32(digest, _SIG_LEN)


def normalize_code(code: str) -> str:
    """去横杠/空格并转大写；只保留字母数字。"""
    return "".join(ch for ch in (code or "").upper() if ch.isalnum())


def verify_code(code: str) -> bool:
    """校验兑换码是否有效。"""
    raw = normalize_code(code)
    if len(raw) != _PAYLOAD_LEN + _SIG_LEN:
        return False
    if any(ch not in _ALPHABET for ch in raw):
        return False
    payload, sig = raw[:_PAYLOAD_LEN], raw[_PAYLOAD_LEN:]
    return hmac.compare_digest(_sign(payload), sig)


def generate_code() -> str:
    """生成一个新兑换码（显示格式 XXXX-XXXX-XXXX）。"""
    payload = "".join(secrets.choice(_ALPHABET) for _ in range(_PAYLOAD_LEN))
    raw = payload + _sign(payload)
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:12]}"


def generate_codes(n: int = 10) -> list[str]:
    return [generate_code() for _ in range(max(1, min(500, int(n))))]


# ---------------- 作者免检 ----------------
def author_bypass_paths() -> list[str]:
    """作者密钥文件候选位置：环境数据目录/config、exe 同级、项目根。"""
    from ..config import CONFIG_DIR, _DATA_ROOT
    paths = [
        os.path.join(CONFIG_DIR, "AUTHOR.key"),
        os.path.join(_DATA_ROOT, "AUTHOR.key"),
    ]
    if getattr(sys, "frozen", False):
        paths.append(os.path.join(os.path.dirname(sys.executable), "AUTHOR.key"))
    else:
        here = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        paths.append(os.path.join(here, "AUTHOR.key"))
    return paths


def is_author_env() -> bool:
    return os.environ.get("ANXIN_AUTHOR", "").strip().lower() in ("1", "true", "yes")


def has_author_key() -> bool:
    for p in author_bypass_paths():
        try:
            if os.path.isfile(p):
                return True
        except OSError:
            continue
    return False


def license_state(config) -> dict:
    lic = config.get("license", None)
    return lic if isinstance(lic, dict) else {"unlocked": False, "method": ""}


def unlock(config, method: str, detail: str = "") -> None:
    """写入解锁状态（持久化，后续启动不再询问）。"""
    import time
    config.set("license", {
        "unlocked": True, "method": method, "detail": detail,
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
