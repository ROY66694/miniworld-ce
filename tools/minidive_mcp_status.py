#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""走完整 MCP stdio 链路测 minidive3.0mcp：spawn server.py → initialize → list_tools → get_runtime_status(connect_game=True)。

用法（用 minidive3.0mcp 自己的 .venv 的 python）：
    python tools\\minidive_mcp_status.py
    （minidive 目录用环境变量 MINIDIVE_ROOT 或 <PKG>/config.local.json 的 minidive_root 指定）

大厅(未进图)下预期：get_runtime_status(connect_game=True) 返回 game_connected=false + game_error="RuntimeError: Enter a map first"
→ 说明 MCP server → miniworld_bridge_native → 游戏内 Lua 整条链路已通。
"""
import asyncio
import sys
import time
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "modgen"))
import mwce_config as _cfg

ROOT = _cfg.minidive_root()
PY = _cfg.minidive_py(ROOT) if ROOT else None


async def main():
    if not ROOT or not (ROOT / "server.py").is_file():
        print("FAILED: " + _cfg.MINIDIVE_HINT, flush=True)
        return
    params = StdioServerParameters(
        command=str(PY),
        args=["-B", "-X", "utf8", "-u", str(ROOT / "server.py")],
        cwd=str(ROOT),
    )
    t0 = time.time()
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=60)) as session:
            init = await session.initialize()
            print("serverInfo:", init.serverInfo.name, init.serverInfo.version, "(%dms)" % int((time.time() - t0) * 1000), flush=True)
            tools = await session.list_tools()
            print("tool_count:", len(tools.tools), flush=True)

            t1 = time.time()
            res = await session.call_tool("get_runtime_status", {"connect_game": True})
            texts = "\n".join(c.text for c in res.content if hasattr(c, "text"))
            print("get_runtime_status(connect_game=True) isError=%s (%dms)" % (res.isError, int((time.time() - t1) * 1000)), flush=True)
            print(texts, flush=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:  # noqa: BLE001
        print("FAILED: %s: %s" % (type(exc).__name__, exc), flush=True)
        sys.exit(1)