# -*- coding: utf-8 -*-
"""lua.py — 把 .lua 文件(或 -e 代码) 通过 exec_lua(mode=global) 丢给迷你世界执行并打印返回.

用法（mwrc venv python）:
  python tools/lua.py <file.lua>
  python tools/lua.py -e "return 1+1"
  python tools/lua.py <file.lua> --out out.txt
"""
import asyncio
import json
import os
import sys
import time

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modgen"))
try:
    from actlog import log as _al
    from actlog_zh import zh_make as _zh, err_zh as _errzh
except Exception:  # 日志模块坏了也不能影响主流程
    def _al(*a, **k):
        return {}
    def _zh(*a, **k):
        return None
    def _errzh(t):
        return ("", "")

URL = "http://127.0.0.1:11460/mcp"


async def main(code, out_file=None):
    async with streamablehttp_client(URL) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            res = await asyncio.wait_for(
                s.call_tool("exec_lua", {"mode": "global", "code": code, "confirm": True}), 180
            )
            texts = [getattr(c, "text", None) for c in res.content]
            texts = [t for t in texts if t is not None]
            sc = getattr(res, "structuredContent", None)
            rets = None
            if isinstance(sc, dict):
                rets = sc.get("result", sc).get("returns") if isinstance(sc.get("result", sc), dict) else None
            parts = []
            if rets is not None:
                parts.append("\n".join("" if x is None else str(x) for x in rets))
            parts.extend(texts)
            body = "\n".join(p for p in parts if p)
            if out_file:
                with open(out_file, "w", encoding="utf-8") as f:
                    f.write(body)
                print("written", out_file, len(body))
            else:
                try:
                    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
                except Exception:
                    pass
                print(body[:24000])
            return body


if __name__ == "__main__":
    av = sys.argv[1:]
    t0 = time.time()
    outf = None
    if "--out" in av:
        i = av.index("--out")
        outf = av[i + 1]
        del av[i:i + 2]
    if av and av[0] == "-e":
        code = av[1]
        src = "内联 " + code.replace("\n", " ")[:80]
        src_show = "内联代码：" + code.replace("\n", " ")[:60]
    else:
        with open(av[0], "r", encoding="utf-8") as f:
            code = f.read()
        src = os.path.basename(av[0])
        src_show = "脚本文件：%s（%d 字节）" % (src, len(code.encode("utf-8", "ignore")))
    try:
        body = asyncio.run(main(code, outf))
    except Exception as e:
        _why, _hint = _errzh("%s: %s" % (type(e).__name__, e))
        _al("lua", sys.argv[1:], summary="exec_lua %s 失败: %s: %s" % (src, type(e).__name__, str(e)[:160]),
            ok=False, ms=int((time.time() - t0) * 1000), cmd="exec_lua", detail={"src": src[:300]},
            zh=_zh("往游戏里丢一段 Lua（%s）→ 失败：%s" % (src if av and av[0] != "-e" else "内联代码", _why), "脚本",
                   [src_show, "原始报错：%s %s" % (type(e).__name__, str(e)[:90])], why=_why, hint=_hint))
        raise
    _snip = " ".join(body.split())[:90]
    _al("lua", sys.argv[1:], summary="exec_lua %s (%dB) → %s" % (src, len(body), _snip),
        ok=True, ms=int((time.time() - t0) * 1000), cmd="exec_lua", detail={"src": src[:300], "return": body[:800]},
        zh=_zh("往游戏里丢一段 Lua（%s）→ 执行成功" % (src if av and av[0] != "-e" else "内联代码"), "脚本",
               [src_show, "返回内容：%s" % (_snip if _snip else "（空）")],
               logs=[_snip] if _snip else None))