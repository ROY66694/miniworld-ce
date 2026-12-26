# -*- coding: utf-8 -*-
"""fgclick.py — 按 fgui 路径直接点击（path-only target，不需要先 snapshot）。

用法: python tools/fgclick.py 4/4/5/0 [--op click] [--text 值]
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

_OP_ZH = {"click": "点击", "longpress": "长按", "press": "按下", "drag": "拖动",
          "input": "输入文字", "text": "输入文字", "scroll": "滚动"}

URL = "http://127.0.0.1:11460/mcp"


async def main(argv):
    path = argv[0]
    op = "click"
    text = None
    if "--op" in argv:
        op = argv[argv.index("--op") + 1]
    if "--text" in argv:
        text = argv[argv.index("--text") + 1]
    args = {"action": "act", "op": op, "target": {"path": path}}
    if text is not None:
        args["text"] = text
    if "--confirm" in argv:
        args["confirm"] = True
    async with streamablehttp_client(URL) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            res = await asyncio.wait_for(s.call_tool("fgui", args), 180)
            sc = getattr(res, "structuredContent", None) or {}
            print(json.dumps(sc, ensure_ascii=False)[:900])
            return sc


if __name__ == "__main__":
    t0 = time.time()
    try:
        sc = asyncio.run(main(sys.argv[1:]))
    except Exception as e:
        _why, _hint = _errzh("%s: %s" % (type(e).__name__, e))
        _al("fgclick", sys.argv[1:], summary="fgui 点击异常: %s: %s" % (type(e).__name__, str(e)[:160]),
            ok=False, ms=int((time.time() - t0) * 1000), cmd="click",
            zh=_zh("点界面节点失败：%s" % _why, "调试",
                   ["原始报错：%s %s" % (type(e).__name__, str(e)[:90])], why=_why, hint=_hint))
        raise
    av = sys.argv[1:]
    op = av[av.index("--op") + 1] if "--op" in av else "click"
    ok = not (isinstance(sc, dict) and sc.get("success") is False)
    extra = ""
    _why = _hint = ""
    if isinstance(sc, dict):
        if sc.get("error"):
            extra = " → " + str(sc.get("error"))[:140]
            _why, _hint = _errzh(str(sc.get("error")))
        elif sc.get("confirm_required"):
            extra = " → 需要 confirm（guarded 目标）"
            _why = "这个节点被保护（guarded），不加 --confirm 不肯点"
            _hint = "确认要动它，就加 --confirm 再跑一次"
    _opzh = _OP_ZH.get(op, op)
    _bs = ["目标节点：%s" % (av[0] if av else "?"), "动作：%s" % _opzh]
    if "--text" in av:
        _bs.append("输入内容：%s" % av[av.index("--text") + 1][:60])
    if isinstance(sc, dict) and sc.get("result") is not None:
        _bs.append("游戏返回：%s" % str(sc.get("result"))[:100])
    _al("fgclick", av, summary="fgui %s %s%s" % (op, av[0] if av else "", extra),
        ok=ok, ms=int((time.time() - t0) * 1000), cmd="click", detail=sc,
        zh=_zh("%s界面节点 %s → %s" % (_opzh, av[0] if av else "?", "成功" if ok else "失败"), "调试",
               _bs, why=_why, hint=_hint))