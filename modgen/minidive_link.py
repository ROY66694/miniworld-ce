# -*- coding: utf-8 -*-
"""modgen × minidive3.0mcp 连接层 —— 把 minidive 的原生桥接工具当 modgen 的「世界真值」数据通道。

为什么需要它（见 NOTES.md 「验证手段的坑」）:
  * modgen 旧链路（mwrc/global exec_lua）里没有 Block 全局，World:GetBlockId 无返回值；
    脚本组件上下文里 Block:GetBlockID 在 1.61 恒返回哨兵 4095 → 没法验证「蓝图/放置到底落盘没有」。
  * minidive 走 CurWorld:getBlockID / getBlockData（只读安全），带 世界会话 token、
    前置条件校验（expected_id/expected_data）、持久 journal 和 restore —— 正好补上这个缺口。

用法（库）:
    from minidive_link import open_minidive
    async with open_minidive() as md:
        st   = await md.status()                     # get_runtime_status(connect_game=True)
        pos  = await md.player_pos()                 # (x, y, z)
        res  = await md.read([(212,73,800)])         # {'world_token':..., 'blocks':[{x,y,z,id,data},...]}
        r    = await md.apply(op_id, token, rows)    # apply_block_batch
        r    = await md.restore(op_id, token)        # restore_block_batch

环境变量:
    MINIDIVE_ROOT   覆盖 minidive3.0mcp 项目根（也可写 <PKG>/config.local.json 的 minidive_root）
    MINIDIVE_PY     覆盖 minidive 的 python（默认 <root>/.venv/Scripts/python.exe）
"""
from __future__ import annotations

import json
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import mwce_config as _cfg

CLEAR_ENV = ("PYTHONPATH", "PYTHONHOME", "MINIWORLD_ENABLE_RAW_LUA",
             "MINIWORLD_ENABLE_LEGACY_WRITES", "MINIWORLD_ICON_ROOT")

MAX_READ = 512     # get_block_states 上限
MAX_WRITE = 256    # apply_block_batch 上限


class MiniDiveError(RuntimeError):
    pass


def _paths():
    """(minidive_root, minidive_py)：读环境变量 / config.local.json，没配就报错带指引。"""
    root = _cfg.minidive_root()
    if not root:
        raise MiniDiveError(_cfg.MINIDIVE_HINT)
    if not (root / "server.py").is_file():
        raise MiniDiveError("minidive_root 目录里没有 server.py：%s" % root)
    py = _cfg.minidive_py(root)
    if not py or not py.is_file():
        raise MiniDiveError("minidive 的 python 不存在：%s（设 MINIDIVE_PY 或确认 .venv 已建）" % py)
    return root, py


def _server_params():
    root, py = _paths()
    env = {k: v for k, v in os.environ.items() if k not in CLEAR_ENV}
    return StdioServerParameters(
        command=str(py),
        args=["-B", "-X", "utf8", "-u", str(root / "server.py")],
        env=env,
        cwd=str(root),
    )


def new_op_id(prefix="modgen"):
    return "%s_%s" % (prefix, time.strftime("%m%d_%H%M%S"))


class MiniDive:
    """minidive MCP 工具的一层薄封装（一个 stdio 会话内可连续调很多次）。"""

    def __init__(self, session: ClientSession):
        self.session = session

    async def call(self, name, args=None):
        res = await self.session.call_tool(name, args or {})
        text = "\n".join(c.text for c in res.content if getattr(c, "type", None) == "text")
        if res.isError:
            raise MiniDiveError("%s: %s" % (name, text[:800]))
        try:
            return json.loads(text)
        except Exception:
            return {"_text": text}

    # ---- 世界会话 ---------------------------------------------------------- #
    async def status(self, connect_game=True):
        return await self.call("get_runtime_status", {"connect_game": connect_game})

    async def world_info(self):
        return await self.call("get_world_info")

    async def player_pos(self):
        r = await self.call("get_player_pos")
        if isinstance(r, dict) and "x" in r:
            return (int(r["x"]), int(r["y"]), int(r["z"]))
        raw = r.get("_text", "") if isinstance(r, dict) else str(r)
        m = re.search(r"(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)", raw)
        if not m:
            raise MiniDiveError("解析不了玩家坐标: %r" % (raw,))
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)))

    # ---- 读 ---------------------------------------------------------------- #
    async def read(self, positions):
        """positions: [(x,y,z), ...] → {'world_token': str, 'blocks': [{x,y,z,id,data}, ...]}"""
        pts = [tuple(int(v) for v in p) for p in positions]
        token = None
        blocks = []
        for i in range(0, len(pts), MAX_READ):
            chunk = pts[i:i + MAX_READ]
            r = await self.call("get_block_states", {"positions": [{"x": x, "y": y, "z": z} for x, y, z in chunk]})
            token = r.get("world_token", token)
            blocks.extend(r.get("blocks", []))
        return {"world_token": token, "blocks": blocks}

    async def token(self):
        r = await self.read([(0, 0, 0)])
        return r["world_token"]

    # ---- 写 ---------------------------------------------------------------- #
    async def apply(self, op_id, token, rows):
        """rows: [{'x','y','z','id','data','expected_id','expected_data'}, ...] (1..256)"""
        return await self.call("apply_block_batch", {"operation_id": op_id, "world_token": token, "blocks": rows})

    async def restore(self, op_id, token):
        return await self.call("restore_block_batch", {"operation_id": op_id, "world_token": token})


@asynccontextmanager
async def open_minidive():
    """打开一个 minidive stdio 会话 → yield MiniDive。"""
    async with stdio_client(_server_params()) as (read, write):
        async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=120)) as session:
            await session.initialize()
            yield MiniDive(session)