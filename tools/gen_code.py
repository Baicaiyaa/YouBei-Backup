# -*- coding: utf-8 -*-
"""作者工具：批量生成有备兑换码（请勿随软件分发给普通用户）。
用法： python tools/gen_code.py [数量，默认10] [--check 码]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from anxin.core.license import generate_codes, verify_code  # noqa: E402


def main() -> int:
    args = sys.argv[1:]
    if "--check" in args:
        i = args.index("--check")
        code = args[i + 1] if i + 1 < len(args) else ""
        print(("有效 ✅" if verify_code(code) else "无效 ❌") + f"  {code}")
        return 0 if verify_code(code) else 1
    n = 10
    for a in args:
        if a.isdigit():
            n = int(a)
            break
    codes = generate_codes(n)
    print(f"已生成 {len(codes)} 个兑换码（可在软件首次启动页输入解锁）：")
    for c in codes:
        print("  " + c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
