#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""probe_ugc_surface.py — 全量扫描 UGC 3.0 Lua 沙箱的全局名 / 类方法表（真机，只读）。

在 **Windows 真机** 上跑（需要游戏已启动、已进世界、mwrc 已注入并连上 11460）：
  python scripts\\probe_ugc_surface.py
  python scripts\\probe_ugc_surface.py --out 工作文件\\探针输出\\probe_ugc_surface.txt
  python scripts\\probe_ugc_surface.py --names Player,Actor,World --max-lines 800

做法：对每个候选命名空间调用 mwrc 的 `exec_lua(mode=ugc)`，在沙箱里用
pairs(对象) + debug.getmetatable(对象).__index（退回 getmetatable）枚举方法名，
输出 `命名空间<TAB>方法名<TAB>类型`；另输出 `#COUNT 命名空间 N` 与 `#MISSING`
标记。最后汇总成一份文本 + JSON，方便后续往 `references/lua-api.md` 补表。

注意：
  · 只读：不调用任何会改世界状态的函数，只 `pairs` / `type` / `tostring`；
  · 方法归属（静态类表 vs 实例元表）两边都会列，去重过；
  · 一次调用最多回 MAX_LINES 行（防 exec_lua 返回体过大被截断）；
  · 推荐在**试玩态**跑一遍（UGC 沙箱完整），编辑器态跑一遍对比（可选）。
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import os
import sys

DEFAULT_URL = os.environ.get("MW_MCP_URL") or "http://127.0.0.1:11460/mcp"

# 候选命名空间；不存在的会得到 #MISSING，无害
DEFAULT_NAMES = [
    "_G",
    "Player", "Actor", "World", "Block", "Backpack", "CustomUI", "GameObject",
    "Mini", "ObjType", "RoleAttr", "TriggerEvent", "KeyCode",
    "Event", "Scene", "Camera", "UI", "Item", "Math", "Vec3", "Vec2",
]

LUA_TEMPLATE = r"""
local TARGET = __TARGET__
local MAXLINES = __MAXLINES__
local out = {}
local trunc = false
local function emit(s)
  if #out >= MAXLINES then trunc = true; return end
  out[#out + 1] = s
end
local function ty(v) local ok, r = pcall(type, v); if ok then return r end; return "?" end
local function safe(v) local ok, r = pcall(tostring, v); if ok then return r end; return "?" end

local ok_g, G = pcall(function() return _G end)
if not ok_g or ty(G) ~= "table" then
  return "#NO_G\terror=" .. safe(G) .. " type=" .. ty(G)
end

local function listing(label, obj)
  local seen, n = {}, 0
  local ok, err = pcall(function()
    if ty(obj) == "table" then
      for k, v in pairs(obj) do
        local ks = safe(k)
        if not seen["." .. ks] then
          seen["." .. ks] = true; n = n + 1
          emit(label .. "\t" .. ks .. "\t" .. ty(v))
        end
      end
    end
    local mt = nil
    local dbg = rawget(G, "debug")
    if dbg ~= nil then
      local okm, m = pcall(dbg.getmetatable, obj)
      if okm then mt = m end
    end
    if mt == nil then
      local okm, m = pcall(getmetatable, obj)
      if okm then mt = m end
    end
    if ty(mt) == "table" then
      local idx = rawget(mt, "__index")
      if ty(idx) == "table" then
        for k, v in pairs(idx) do
          local ks = safe(k)
          if not seen["@" .. ks] then
            seen["@" .. ks] = true; n = n + 1
            emit(label .. "\t" .. ks .. "\t" .. ty(v))
          end
        end
      elseif idx ~= nil then
        emit(label .. "\t<__index:" .. ty(idx) .. ">\t-")
      end
    end
  end)
  if not ok then emit(label .. "\t<ERR>\t" .. safe(err)) end
  emit("#COUNT\t" .. label .. "\t" .. n)
  if trunc then emit("#TRUNCATED\t" .. label .. "\tMAXLINES=" .. MAXLINES) end
end

if TARGET == "_G" then
  listing("_G", G)
else
  local okv, obj = pcall(function() return G[TARGET] end)
  if (not okv) or obj == nil then
    return "#MISSING\t" .. TARGET .. "\t" .. safe(obj)
  end
  listing(TARGET, obj)
end
return table.concat(out, "\n")
"""


def _parse_returns(res):
    """从 MCP CallToolResult 里取 returns 文本（与 tools/lua_ugc.py 同一套解析）。"""
    sc = getattr(res, "structuredContent", None)
    rets = None
    if isinstance(sc, dict):
        inner = sc.get("result", sc)
        if isinstance(inner, dict):
            rets = inner.get("returns")
    parts = []
    if rets is not None:
        parts.append("\n".join("" if x is None else str(x) for x in rets))
    texts = [getattr(c, "text", None) for c in getattr(res, "content", []) or []]
    parts.extend(t for t in texts if t is not None)
    return "\n".join(p for p in parts if p)


async def _probe_all(url, names, max_lines, timeout):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    results = {}
    async with streamablehttp_client(url) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            for nm in names:
                code = LUA_TEMPLATE.replace("__TARGET__", json.dumps(nm)).replace("__MAXLINES__", str(int(max_lines)))
                try:
                    res = await asyncio.wait_for(
                        s.call_tool("exec_lua", {"mode": "ugc", "code": code, "name": "probe_surface_" + nm}),
                        timeout,
                    )
                    body = _parse_returns(res)
                except Exception as e:  # noqa: BLE001 - 单个命名空间失败不影响其它
                    body = "#CALL_ERR\t%s\t%s: %s" % (nm, type(e).__name__, str(e)[:200])
                results[nm] = body
                cnt = ""
                for line in body.splitlines():
                    if line.startswith("#COUNT\t"):
                        cnt = line.split("\t")[-1]
                first = ""
                for line in body.splitlines():
                    if line.startswith("#MISSING") or line.startswith("#NO_G") or line.startswith("#CALL_ERR"):
                        first = line.split("\t", 2)[-1][:60]
                print("[%s] %s %s" % (nm, (cnt + " 项") if cnt else "", ("→ " + first) if first else ""), flush=True)
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description="全量扫描 UGC 3.0 Lua 沙箱命名空间/方法表（真机只读）")
    ap.add_argument("--url", default=DEFAULT_URL, help="mwrc MCP 地址（默认 env MW_MCP_URL 或 http://127.0.0.1:11460/mcp）")
    ap.add_argument("--names", default="", help="逗号分隔的命名空间列表；默认 _G + Player/Actor/World/Block/... 21 个")
    ap.add_argument("--max-lines", type=int, default=600, help="每个命名空间最多返回多少行（默认 600）")
    ap.add_argument("--timeout", type=float, default=60.0, help="单次 exec_lua 超时秒数（默认 60）")
    ap.add_argument("--out", default="", help="输出文件前缀（会写 <out>.txt 和 <out>.json）；默认 probe_ugc_surface_<时间>")
    a = ap.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    names = [x.strip() for x in a.names.split(",") if x.strip()] or list(DEFAULT_NAMES)
    results = asyncio.run(_probe_all(a.url, names, a.max_lines, a.timeout))

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = a.out or os.path.join(os.getcwd(), "probe_ugc_surface_%s" % ts)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)

    lines = ["# probe_ugc_surface @ %s" % ts, "# url: %s" % a.url, "# 格式: 命名空间<TAB>名字<TAB>类型（. 静态/对象自身键，@ 元表 __index 方法；#COUNT/#MISSING/#TRUNCATED/#ERR 为标记）", ""]
    summary = {}
    for nm in names:
        body = results.get(nm, "")
        lines.append("## " + nm)
        lines.append(body)
        lines.append("")
        summary[nm] = body
    with open(out + ".txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    with open(out + ".json", "w", encoding="utf-8") as f:
        json.dump({"ts": ts, "url": a.url, "namespaces": summary}, f, ensure_ascii=False, indent=1)
    print("written:", out + ".txt", "/", out + ".json")


if __name__ == "__main__":
    main()
