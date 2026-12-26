# -*- coding: utf-8 -*-
"""mwcall.py — 通用调用 mwrc(11460/mcp) 上的任意 MCP 工具（调试用）.

用法（mwrc venv python）:
  python tools/mwcall.py <tool> '<json args>'
例:
  python tools/mwcall.py prefab_session '{"action":"save","uuid":"r0_xxx"}'
  python tools/mwcall.py get_prefab_tree '{"owid":<owid>,"uuid":"r0_xxx"}'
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
except Exception:
    def _al(*a, **k):
        return {}
    def _zh(*a, **k):
        return None
    def _errzh(t):
        return ("", "")

URL = "http://127.0.0.1:11460/mcp"


async def main(name, payload, out_file=None):
    async with streamablehttp_client(URL) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            res = await asyncio.wait_for(s.call_tool(name, payload), 120)
            texts = [getattr(c, "text", None) for c in res.content]
            texts = [t for t in texts if t is not None]
            sc = getattr(res, "structuredContent", None)
            out = {"isError": bool(res.isError), "structured": sc, "texts": texts}
            if out_file:
                with open(out_file, "w", encoding="utf-8") as f:
                    json.dump(out, f, ensure_ascii=False, indent=1)
                print("written", out_file, "isError=", out["isError"])
            else:
                print(json.dumps(out, ensure_ascii=False)[:12000])
            return out


if __name__ == "__main__":
    argv = sys.argv[1:]
    tool = argv[0] if argv else "?"
    t0 = time.time()
    args = None
    try:
        args = json.loads(argv[1]) if len(argv) > 1 else {}
        outf = None
        if "--out" in argv:
            outf = argv[argv.index("--out") + 1]
        out = asyncio.run(main(tool, args, outf))
    except Exception as e:
        _why, _hint = _errzh("%s: %s" % (type(e).__name__, e))
        _al("mwcall", argv, summary="调 MCP %s 异常: %s: %s" % (tool, type(e).__name__, str(e)[:160]),
            ok=False, ms=int((time.time() - t0) * 1000), cmd=tool,
            detail={"args": args},
            zh=_zh("调 MCP 工具 %s 失败：%s" % (tool, _why), "调试",
                   ["工具：%s" % tool, "参数：%s" % json.dumps(args, ensure_ascii=False)[:100],
                    "原始报错：%s %s" % (type(e).__name__, str(e)[:90])],
                   why=_why, hint=_hint))
        raise
    snip = ""
    for t in (out.get("texts") or []):
        if t:
            snip = " ".join(str(t).split())[:110]
            break
    argbrief = json.dumps(args, ensure_ascii=False)[:90]
    _is_err = bool(out.get("isError"))
    _al("mwcall", argv, summary="调 MCP %s(%s) → %s%s" % (tool, argbrief, "失败" if _is_err else "ok",
                                                       (" · " + snip) if snip else ""),
        ok=not _is_err, ms=int((time.time() - t0) * 1000), cmd=tool, detail=out,
        zh=_zh("调 MCP 工具 %s → %s" % (tool, "失败" if _is_err else "成功"), "调试",
               ["工具：%s" % tool, "参数：%s" % argbrief] + ([("返回片段：%s" % snip)] if snip else []),
               why=(_errzh(snip)[0] if (_is_err and snip) else ""),
               hint=(_errzh(snip)[1] if (_is_err and snip) else "")))