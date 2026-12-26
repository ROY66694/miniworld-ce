# -*- coding: utf-8 -*-
"""demo_fixer.py — modgen heal 的自动修复器示例（演示全自动自修循环用）。

由 modgen.py heal --fixer 调用:
    python demo_fixer.py <request.json> <out.lua>

规则（机械式，仅 demo）:
  * diagnosis.phase == "runtime" 且带 line → 把出错那一行注释掉（加 "-- [auto-fix] " 前缀）
  * 其它情况 → 退出码 1（不会修）
"""
import json
import sys


def main():
    if len(sys.argv) < 3:
        print("usage: demo_fixer.py <request.json> <out.lua>")
        return 1
    with open(sys.argv[1], "r", encoding="utf-8") as f:
        req = json.load(f)
    code = req.get("code") or ""
    diag = req.get("diagnosis") or {}
    phase = diag.get("phase")
    lines = code.splitlines()
    changed = False
    if phase == "runtime" and diag.get("line"):
        n = int(diag["line"])
        if 1 <= n <= len(lines):
            lines[n - 1] = "-- [auto-fix] " + lines[n - 1]
            changed = True
    if not changed:
        print("demo_fixer: no mechanical fix for phase=%s" % phase)
        return 1
    with open(sys.argv[2], "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print("demo_fixer: patched line %s" % diag.get("line"))
    return 0


if __name__ == "__main__":
    sys.exit(main())