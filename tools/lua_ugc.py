# -*- coding: utf-8 -*-
"""lua_ugc.py — 把 .lua 文件(或 -e 代码) 通过 exec_lua(mode=ugc) 丢给迷你世界的 UGC 脚本沙箱执行并打印返回.

和 tools/lua.py 的区别（P2-②）：
  * lua.py   → exec_lua(mode=global)：只有全局 World 之类的编辑器层 API；
  * lua_ugc.py → exec_lua(mode=ugc)：Player / Actor / CustomUI / Backpack 这些 UGC 层 API 在这一层，
    例如 `local u = Player:GetHostUin(); Actor:SetPosition(u, 1, 2, 3)`、`Player:OpenUIView(u, uiid)`。
  注意：mode=ugc 不接受 confirm 参数（和 global 不同）；返回结果在 result.returns 里。

用法（mwrc venv python）:
  python tools/lua_ugc.py <file.lua>
  python tools/lua_ugc.py -e "return tostring(Player:GetHostUin())"
  python tools/lua_ugc.py <file.lua> --name my_probe --out out.txt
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
except Exception:  # 日志模块坏了也不能影响主流程
    def _al(*a, **k):
        return {}
    def _zh(*a, **k):
        return None
    def _errzh(t):
        return ("", "")

URL = os.environ.get("MW_MCP_URL") or "http://127.0.0.1:11460/mcp"


async def main(code, name="lua_ugc", out_file=None):
    async with streamablehttp_client(URL) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            res = await asyncio.wait_for(
                s.call_tool("exec_lua", {"mode": "ugc", "code": code, "name": name}), 180
            )
            texts = [getattr(c, "text", None) for c in res.content]
            texts = [t for t in texts if t is not None]
            sc = getattr(res, "structuredContent", None)
            rets = None
            if isinstance(sc, dict):
                inner = sc.get("result", sc)
                if isinstance(inner, dict):
                    rets = inner.get("returns")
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
    name = "lua_ugc"
    if "--out" in av:
        i = av.index("--out")
        outf = av[i + 1]
        del av[i:i + 2]
    if "--name" in av:
        i = av.index("--name")
        name = av[i + 1] or name
        del av[i:i + 2]
    if av and av[0] == "-e":
        code = av[1]
        src = "内联 " + code.replace("\n", " ")[:80]
        src_show = "内联代码：" + code.replace("\n", " ")[:60]
    else:
        if not av:
            print(__doc__)
            sys.exit(2)
        with open(av[0], "r", encoding="utf-8") as f:
            code = f.read()
        src = os.path.basename(av[0])
        src_show = "脚本文件：%s（%d 字节）" % (src, len(code.encode("utf-8", "ignore")))
    try:
        body = asyncio.run(main(code, name, outf))
    except Exception as e:
        _why, _hint = _errzh("%s: %s" % (type(e).__name__, e))
        _al("lua_ugc", sys.argv[1:], summary="exec_lua(ugc) %s 失败: %s: %s" % (src, type(e).__name__, str(e)[:160]),
            ok=False, ms=int((time.time() - t0) * 1000), cmd="exec_lua_ugc", detail={"src": src[:300]},
            zh=_zh("往 UGC 沙箱丢一段 Lua（%s）→ 失败：%s" % (src if av and av[0] != "-e" else "内联代码", _why), "脚本",
                   [src_show, "原始报错：%s %s" % (type(e).__name__, str(e)[:90])], why=_why, hint=_hint))
        raise
    _snip = " ".join(body.split())[:90]
    _al("lua_ugc", sys.argv[1:], summary="exec_lua(ugc) %s (%dB) → %s" % (src, len(body), _snip),
        ok=True, ms=int((time.time() - t0) * 1000), cmd="exec_lua_ugc", detail={"src": src[:300], "return": body[:800]},
        zh=_zh("往 UGC 沙箱丢一段 Lua（%s）→ 执行成功" % (src if av and av[0] != "-e" else "内联代码"), "脚本",
               [src_show, "返回内容：%s" % (_snip if _snip else "（空）")],
               logs=[_snip] if _snip else None))