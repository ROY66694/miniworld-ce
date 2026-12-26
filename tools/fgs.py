# -*- coding: utf-8 -*-
"""fgs.py — 紧凑打印 fgui 子树 / find 结果（调试用）。

用法（mwrc venv python）:
  python tools/fgs.py 5/0                 # 打印 5/0 子树（默认深度 6 / 300 节点）
  python tools/fgs.py 5/0 --depth 8 --max 600
  python tools/fgs.py --find name m2_addResBtn
  python tools/fgs.py --find text 确认
  python tools/fgs.py --screens
"""
import asyncio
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


async def call(s, args, timeout=90):
    res = await asyncio.wait_for(s.call_tool("fgui", args), timeout)
    sc = getattr(res, "structuredContent", None) or {}
    if sc.get("success") is False:
        return {"__fail__": str(sc.get("error"))[:300]}
    return sc.get("result", {})


def short(v, n=36):
    v = "" if v is None else str(v)
    return v if len(v) <= n else v[:n] + "…"


def render(d, out):
    if "__fail__" in d:
        out.append("FAIL " + d["__fail__"])
        return
    nodes = d.get("nodes") or []
    out.append("count=%s trunc=%s ms=%s" % (d.get("count"), d.get("truncated"), d.get("ms")))
    for n in nodes:
        rc = n.get("rect") or {}
        ind = "  " * int(n.get("depth") or 0)
        v = "" if n.get("visible", True) else " [hid]"
        t = "" if not n.get("touchable") else ""
        out.append("%s%s %s name=%s text=%s (%dx%d @%.0f,%.0f)%s%s" % (
            ind, n.get("path"), (n.get("cls") or "").replace("miniui.", ""),
            n.get("name"), short(n.get("text")), int(rc.get("w") or 0), int(rc.get("h") or 0),
            float(rc.get("x") or 0), float(rc.get("y") or 0), v, t))


async def main(argv):
    out = []
    t0 = time.time()
    async with streamablehttp_client(URL) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            if argv and argv[0] == "--screens":
                d = await call(s, {"action": "screen", "op": "list"})
                out.append("screens: %s" % d.get("count"))
                for x in d.get("screens", []):
                    if x.get("visible"):
                        out.append("  %-10s %-32s %-34s %s" % (x.get("path"), x.get("name"), x.get("classlua"), x.get("rect")))
                sys.stdout.write("\n".join(out) + "\n")
                _al("fgs", argv, summary="界面列表: %s 个屏" % d.get("count"),
                    ok=("__fail__" not in d), ms=int((time.time() - t0) * 1000), cmd="screens",
                    zh=_zh("看界面列表：%s 个屏" % d.get("count"), "调试",
                           ["界面：%s" % "、".join(str(x.get("name")) for x in (d.get("screens") or [])[:6] if x.get("visible"))] if d.get("screens") else [],
                           why=(_errzh(d.get("__fail__"))[0] if "__fail__" in d else "")))
                return
            if argv and argv[0] == "--find":
                by = argv[1]
                val = argv[2]
                d = await call(s, {"action": "find", "limit": 100, by: val})
                ms = d.get("matches") or []
                out.append("matches=%d" % len(ms))
                for m in ms:
                    rc = m.get("rect") or {}
                    out.append("  %-22s %-26s %-18s vis=%s touch=%s (%dx%d @%.0f,%.0f) text=%s np=%s" % (
                        m.get("path"), short(m.get("name"), 24), (m.get("cls") or "").replace("miniui.", ""),
                        m.get("visible"), m.get("touchable"), int(rc.get("w") or 0), int(rc.get("h") or 0),
                        float(rc.get("x") or 0), float(rc.get("y") or 0), short(m.get("text"), 24),
                        short(m.get("name_path"), 90)))
                sys.stdout.write("\n".join(out) + "\n")
                _al("fgs", argv, summary="find %s=%s → %d 命中" % (by, val, len(ms)),
                    ok=("__fail__" not in d), ms=int((time.time() - t0) * 1000), cmd="find",
                    zh=_zh("在界面里找 %s=%s：%s 个命中" % (by, val, len(ms)), "调试",
                           ["命中：%s" % "、".join(str(m.get("path")) for m in ms[:5])] if ms else ["一个都没找到"],
                           why=(_errzh(d.get("__fail__"))[0] if "__fail__" in d else ""),
                           hint=("" if ms else "换个关键字，或先 --screens / 快照看结构")))
                return
            path = argv[0] if argv else None
            depth = 6
            maxn = 300
            if "--depth" in argv:
                depth = int(argv[argv.index("--depth") + 1])
            if "--max" in argv:
                maxn = int(argv[argv.index("--max") + 1])
            a = {"action": "snapshot", "max_depth": depth, "max_nodes": maxn}
            if path and path != "-":
                a["ref"] = {"path": path}
            d = await call(s, a)
            render(d, out)
            sys.stdout.write("\n".join(out) + "\n")
            _al("fgs", argv, summary="快照 %s → count=%s trunc=%s" % (path or "-", d.get("count"), d.get("truncated")),
                ok=("__fail__" not in d), ms=int((time.time() - t0) * 1000), cmd="snapshot",
                zh=_zh("看界面结构快照：%s 个节点%s" % (d.get("count"), "（太多被截断）" if d.get("truncated") else ""), "调试",
                       ["起点：%s" % (path or "整棵界面树"), "节点数：%s" % d.get("count")],
                       why=(_errzh(d.get("__fail__"))[0] if "__fail__" in d else "")))


try:
    asyncio.run(main(sys.argv[1:]))
except Exception as e:
    _why, _hint = _errzh("%s: %s" % (type(e).__name__, e))
    _al("fgs", sys.argv[1:], summary="fgui 查询异常: %s: %s" % (type(e).__name__, str(e)[:160]),
        ok=False, cmd=(sys.argv[1] if len(sys.argv) > 1 else ""),
        zh=_zh("查界面结构失败：%s" % _why, "调试",
               ["原始报错：%s %s" % (type(e).__name__, str(e)[:90])], why=_why, hint=_hint))
    raise