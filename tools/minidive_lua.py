#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通过 minidive 原生桥接直接 exec_lua（不走 MCP、不写 runtime/bridge.lock）。

用法（minidive3.0mcp 的 .venv python）：
  python minidive_lua.py --code "return _VERSION"
  python minidive_lua.py --code "return 1" --code "return 2"   # 同一attach会话里顺序执行
  python minidive_lua.py --file some.lua
  python minidive_lua.py --code "..." --wait 30                # 等 agent 就绪最多 30s

注意：
  - 跑的时候别同时开 minidive 的 MCP 会话（同一游戏进程只允许一个 bridge 客户端）。
  - 只做探测/调试用；正式写方块还是走 modgen.py world（有 journal + restore）。
"""
import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "modgen"))
try:
    from actlog import log as _al
except Exception:
    def _al(*a, **k):
        return {}
import mwce_config as _cfg


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=None,
                    help="minidive3.0mcp 根目录（默认：环境变量 MINIDIVE_ROOT / config.local.json 的 minidive_root）")
    ap.add_argument("--code", action="append", default=[], help="要执行的 Lua 代码（可重复）")
    ap.add_argument("--file", default=None, help="从文件读一段 Lua 当代码")
    ap.add_argument("--wait", type=float, default=30.0, help="等 agent 就绪最多多少秒")
    ap.add_argument("--timeout", type=float, default=15.0, help="单次 exec_lua 超时")
    ap.add_argument("--poll", type=float, default=0.25)
    args = ap.parse_args()

    codes = list(args.code)
    if args.file:
        codes.append(Path(args.file).read_text(encoding="utf-8-sig"))
    if not codes:
        ap.print_help()
        return 2

    root = Path(args.root) if args.root else _cfg.minidive_root()
    if not root or not (root / "server.py").is_file():
        log("ERROR: " + _cfg.MINIDIVE_HINT)
        return 1
    sys.path.insert(0, str(root))
    import miniworld_bridge_native as mbn

    keeper = mbn._get_keeper()
    t_end = time.time() + args.wait
    ready_pid = None
    while time.time() < t_end:
        for pid in mbn.find_pids():
            if mbn._mapping_state(pid) in ("active", "inactive"):
                ready_pid = pid
                break
        if ready_pid:
            break
        time.sleep(args.poll)
    if not ready_pid:
        log("TIMEOUT waiting for agent")
        _al("minidive_lua", sys.argv[1:], summary="等 minidive agent 就绪超时（%ss）" % args.wait,
            ok=False, cmd="exec_lua")
        return 1

    b = mbn.MiniWorldBridge()
    b.attach(pid=ready_pid, timeout=30, attach_timeout=10)
    log("attached pid=%d" % ready_pid)
    rc = 0
    got = []
    t_all = time.time()
    try:
        for i, code in enumerate(codes):
            t0 = time.time()
            try:
                v = b.exec_lua(code, timeout=args.timeout)
                log("code[%d] -> %r (%dms)" % (i, v, int((time.time() - t0) * 1000)))
                got.append("code[%d]→%s" % (i, str(v)[:90]))
            except Exception as e:  # noqa: BLE001
                log("code[%d] -> ERROR %s: %s" % (i, type(e).__name__, e))
                got.append("code[%d] ERR %s: %s" % (i, type(e).__name__, str(e)[:90]))
                rc = 1
    finally:
        try:
            b.detach()
        except Exception as e:  # noqa: BLE001
            log("detach warning: %s" % e)
    src = ("file=" + Path(args.file).name) if args.file else ("%d 段 --code" % len(codes))
    _al("minidive_lua", sys.argv[1:], summary="exec_lua %s → %s" % (src, " | ".join(got)[:220]),
        ok=(rc == 0), ms=int((time.time() - t_all) * 1000), cmd="exec_lua",
        detail={"rc": rc, "results": got[:20]})
    return rc


if __name__ == "__main__":
    raise SystemExit(main())