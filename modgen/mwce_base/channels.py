"""MWCE 底座 v0：四类通道适配器。

- LuaChannel / MCPLuaChannel / BridgeLuaChannel：mwrc exec_lua（global / ugc）与 MCP raw 逃生口
- LuaWorldChannel：通过 global CurWorld 读写方块（读→写→回读校验）
- MwctlInputChannel：mwctl 桌面输入（状态/点击/按键/ensure-play）
- MwctlSnapChannel：mwctl snap --json 截图

通道层只负责「把一次原生调用变成结构化结果或 ChannelError」，不承载业务策略；
raw 逃生口（LuaChannel.raw_call / InputChannel.run）始终保留。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from .state import Coordinate, CursorMode, GameState, Observation


class ChannelError(RuntimeError):
    """通道调用失败；由动作层转为 Result.error。"""

    def __init__(
        self,
        kind: str,
        message: str,
        *,
        retryable: bool = False,
        hint: str = "",
        stage: str = "",
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retryable = bool(retryable)
        self.hint = hint
        self.stage = stage
        self.detail = dict(detail or {})

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "message": self.message,
            "retryable": self.retryable,
            "hint": self.hint,
            "stage": self.stage,
            "detail": self.detail,
        }


# --------------------------------------------------------------------------- #
# Lua 通道
# --------------------------------------------------------------------------- #
class LuaChannel:
    """Lua 通道抽象：global Lua、UGC 沙箱、原始 MCP 工具调用。"""

    async def lua(self, code: str) -> str:  # pragma: no cover - interface
        raise NotImplementedError

    async def ugc(self, code: str, name: str = "modgen") -> Any:  # pragma: no cover - interface
        raise NotImplementedError

    async def call(self, tool: str, args: dict[str, Any], timeout: float = 180.0) -> Any:  # pragma: no cover
        raise NotImplementedError

    async def raw_call(
        self, tool: str, args: dict[str, Any], timeout: float = 180.0
    ) -> tuple[bool, str, Any]:  # pragma: no cover - interface
        raise NotImplementedError


class BridgeLuaChannel(LuaChannel):
    """包装现有 modgen.Bridge（复用已经建立的 mwrc MCP 会话）。"""

    def __init__(self, bridge: Any) -> None:
        self.bridge = bridge

    async def lua(self, code: str) -> str:
        try:
            return await self.bridge.lua(code)
        except Exception as exc:
            raise ChannelError("lua_failed", f"global Lua 调用失败: {exc}", hint="确认 mwrc 已注入且游戏未卡死") from exc

    async def ugc(self, code: str, name: str = "modgen") -> Any:
        try:
            return await self.bridge.ugc(code, name=name)
        except Exception as exc:
            raise ChannelError("ugc_failed", f"UGC Lua 调用失败: {exc}", hint="UGC 脚本仅试玩态可用，确认当前状态") from exc

    async def call(self, tool: str, args: dict[str, Any], timeout: float = 180.0) -> Any:
        try:
            return await self.bridge.call(tool, args)
        except Exception as exc:
            raise ChannelError("lua_call_failed", f"mwrc 工具 {tool} 调用失败: {exc}") from exc

    async def raw_call(
        self, tool: str, args: dict[str, Any], timeout: float = 180.0
    ) -> tuple[bool, str, Any]:
        try:
            return await self.bridge.raw(tool, args, timeout=timeout)
        except Exception as exc:
            raise ChannelError("lua_call_failed", f"mwrc 工具 {tool} 原始调用失败: {exc}") from exc


class MCPLuaChannel(LuaChannel):
    """一次性 mwrc MCP 会话的 Lua 通道（不依赖已打开的 modgen 主进程）。"""

    def __init__(self, url: str | None = None, *, timeout: float = 60.0) -> None:
        self.url = (url or os.environ.get("MW_MCP_URL") or "http://127.0.0.1:11460/mcp").strip()
        self.timeout = float(timeout)

    async def _call_raw(self, tool: str, args: dict[str, Any], timeout: float) -> tuple[bool, str, Any]:
        try:
            from mcp import ClientSession
            from mcp.client.streamable_http import streamablehttp_client
        except Exception as exc:  # pragma: no cover - 真实部署环境依赖
            raise ChannelError(
                "channel_unavailable",
                "当前 Python 环境缺少 mcp 包，无法连接 mwrc MCP",
                hint="使用 mwrc venv 的 Python 运行，或改走 BridgeLuaChannel",
            ) from exc

        async def _do() -> tuple[bool, str, Any]:
            async with streamablehttp_client(self.url) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    res = await session.call_tool(tool, args)
                    texts = [getattr(c, "text", None) for c in getattr(res, "content", []) or []]
                    texts = [t for t in texts if t is not None]
                    sc = getattr(res, "structuredContent", None)
                    return bool(getattr(res, "isError", False)), "\n".join(texts), sc

        try:
            return await asyncio.wait_for(_do(), timeout=timeout)
        except ChannelError:
            raise
        except asyncio.TimeoutError as exc:
            raise ChannelError("timeout", f"mwrc MCP {tool} 超时 ({timeout}s)", retryable=True) from exc
        except Exception as exc:
            raise ChannelError(
                "connection_failed",
                f"连接 mwrc MCP 失败: {type(exc).__name__}: {str(exc)[:240]}",
                retryable=True,
                hint="先确认游戏已注入 mwrc（mwrc\\start.ps1 / mw.ps1 ping）",
            ) from exc

    async def raw_call(
        self, tool: str, args: dict[str, Any], timeout: float = 180.0
    ) -> tuple[bool, str, Any]:
        return await self._call_raw(tool, args, timeout=float(timeout))

    async def call(self, tool: str, args: dict[str, Any], timeout: float = 180.0) -> Any:
        is_err, text, sc = await self.raw_call(tool, args, timeout=timeout)
        if is_err:
            raise ChannelError("tool_error", f"{tool}: {(text or '')[:600]}")
        if isinstance(sc, dict):
            if sc.get("success") is False:
                e = sc.get("error") or {}
                raise ChannelError(
                    "tool_error",
                    f"{tool}: {e.get('message') or json.dumps(sc, ensure_ascii=False)[:600]}",
                )
            if "result" in sc:
                return sc["result"]
            return sc
        if text:
            try:
                return json.loads(text)
            except Exception:
                return text
        return None

    async def lua(self, code: str) -> str:
        r = await self.call("exec_lua", {"mode": "global", "code": code, "confirm": True}, timeout=self.timeout)
        returns = r.get("returns") if isinstance(r, dict) else None
        if returns is None:
            return "" if r is None else str(r)
        return "\n".join("" if x is None else str(x) for x in returns)

    async def ugc(self, code: str, name: str = "modgen") -> Any:
        return await self.call(
            "exec_lua", {"mode": "ugc", "code": code, "name": name}, timeout=self.timeout
        )


# --------------------------------------------------------------------------- #
# 世界通道（Lua global CurWorld）
# --------------------------------------------------------------------------- #
def _parse_block_probe_text(text: Any) -> dict[str, Any] | None:
    s = str(text or "").strip()
    if not s:
        return None
    if s.startswith("ERR:"):
        raise ChannelError("world_unavailable", f"读取方块失败: {s[:200]}", hint="确认已进入世界且 mwrc 在线")
    if "|" not in s:
        raise ChannelError("invalid_response", f"方块探测返回格式异常: {s[:200]}")
    sid, sdata = s.split("|", 1)
    sid, sdata = sid.strip(), sdata.strip()
    if sid in ("", "nil", "false"):
        return None
    try:
        bid: Any = int(sid) if re.fullmatch(r"-?\d+", sid) else sid
    except Exception:
        bid = sid
    try:
        data = int(float(sdata))
    except Exception:
        data = 0
    return {"id": bid, "data": data}


class WorldChannel:
    """方块世界通道抽象。"""

    async def read_block(self, pos: Coordinate) -> dict[str, Any] | None:  # pragma: no cover
        raise NotImplementedError

    async def write_block(
        self, pos: Coordinate, block_id: int | str, data: int = 0, *, verify: bool = True
    ) -> dict[str, Any]:  # pragma: no cover
        raise NotImplementedError

    async def read_blocks(self, positions: list[Coordinate]) -> list[dict[str, Any]]:
        """批量读兜底：逐个 read_block；每项 {"ok", "id", "data"?, "error"?}。"""
        out: list[dict[str, Any]] = []
        for pos in positions:
            try:
                blk = await self.read_block(pos)
                if isinstance(blk, dict):
                    out.append({"ok": True, "id": blk.get("id"), "data": blk.get("data", 0)})
                elif blk is None:
                    out.append({"ok": True, "id": None, "data": None})
                else:
                    out.append({"ok": True, "id": blk, "data": 0})
            except Exception as exc:
                out.append({"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
        return out

    async def write_blocks(
        self,
        items: list[tuple[Coordinate, int, int]],
        *,
        verify: bool = True,
        stop_on_error: bool = True,
    ) -> list[dict[str, Any]]:
        """批量写兜底：逐个 read_block + write_block；每项带 before/after/verified/ok。"""
        out: list[dict[str, Any]] = []
        for coord, block_id, data in items:
            entry: dict[str, Any] = {
                "ok": False, "pos": list(coord.int_tuple()) if isinstance(coord, Coordinate) else list(coord),
                "before": None, "after": None, "verified": None, "stage": "",
            }
            try:
                before = await self.read_block(coord)
                if isinstance(before, dict):
                    entry["before"] = {"id": int(before.get("id", 0)), "data": int(before.get("data", 0) or 0)}
                res = await self.write_block(coord, block_id, data=data, verify=verify)
                after = res.get("after") if isinstance(res, dict) else None
                if isinstance(after, dict):
                    entry["after"] = {"id": int(after.get("id", 0)), "data": int(after.get("data", 0) or 0)}
                entry["verified"] = bool(res.get("verified")) if isinstance(res, dict) else bool(verify)
                entry["ok"] = True
            except Exception as exc:
                entry["error"] = f"{type(exc).__name__}: {str(exc)[:240]}"
                entry["stage"] = "write"
                out.append(entry)
                if stop_on_error:
                    break
                continue
            out.append(entry)
        return out


class LuaWorldChannel(WorldChannel):
    """用 global CurWorld:getBlockID/getBlockData/setBlockAll 读写方块。

    只支持数字方块 id；自定义字符串 prefab 的解析留给 legacy world 解析层。
    写入前先读当前值并作为前置守卫传给 Lua；写入后默认逐格回读。
    批量接口把整批操作塞进单次 global Lua 调用，显著降低逐格 MCP 往返开销。
    """

    BATCH_SIZE = 512

    def __init__(self, lua: LuaChannel) -> None:
        self.lua = lua

    @staticmethod
    def _check_world_coord(pos: Coordinate) -> tuple[int, int, int]:
        if pos.space != "world":
            raise ChannelError(
                "invalid_param",
                f"LuaWorldChannel 只接受 world 坐标，收到 space={pos.space!r}",
                hint="局部坐标先由测试环境映射到世界坐标",
            )
        return pos.int_tuple()

    async def read_block(self, pos: Coordinate) -> dict[str, Any] | None:
        x, y, z = self._check_world_coord(pos)
        code = (
            "local w = _G.CurWorld\n"
            "if not w then return 'ERR:no_world' end\n"
            f"local ok1, id = pcall(function() return w:getBlockID({x},{y},{z}) end)\n"
            f"local ok2, dt = pcall(function() return w:getBlockData({x},{y},{z}) end)\n"
            "if not ok1 or not ok2 then return 'ERR:' .. tostring(id) .. ':' .. tostring(dt) end\n"
            "return tostring(id) .. '|' .. tostring(dt)\n"
        )
        return _parse_block_probe_text(await self.lua.lua(code))

    async def write_block(
        self, pos: Coordinate, block_id: int | str, data: int = 0, *, verify: bool = True
    ) -> dict[str, Any]:
        x, y, z = self._check_world_coord(pos)
        if isinstance(block_id, bool) or not isinstance(block_id, int):
            raise ChannelError(
                "unsupported",
                f"LuaWorldChannel 只支持数字方块 id，收到 {block_id!r}；字符串 prefab 请走 legacy world 解析层",
                hint="先用 modgen world id-map / world set 解析 UUID/名称",
            )
        before = await self.read_block(pos)
        if before is None:
            raise ChannelError("world_unavailable", f"读不到坐标 ({x},{y},{z}) 的当前方块")
        bid, bdata = int(before.get("id", 0)), int(before.get("data", 0))
        code = (
            "local w = _G.CurWorld\n"
            "if not w then return 'ERR:no_world' end\n"
            f"local x,y,z = {x},{y},{z}\n"
            f"local ok1, id = pcall(function() return w:getBlockID(x,y,z) end)\n"
            f"local ok2, dt = pcall(function() return w:getBlockData(x,y,z) end)\n"
            "if not ok1 or not ok2 then return 'ERR:' .. tostring(id) .. ':' .. tostring(dt) end\n"
            f"if tonumber(id) ~= {bid} or tonumber(dt) ~= {bdata} then\n"
            "  return 'MISMATCH:' .. tostring(id) .. '/' .. tostring(dt)\n"
            "end\n"
            f"local okw, errw = pcall(function() w:setBlockAll(x,y,z,{int(block_id)},{int(data)}) end)\n"
            "if not okw then return 'WRITE_FAIL:' .. tostring(errw) end\n"
            "return 'OK'\n"
        )
        try:
            txt = str(await self.lua.lua(code) or "").strip()
        except ChannelError:
            raise
        except Exception as exc:
            raise ChannelError("world_write_failed", f"写入方块异常: {exc}", retryable=True) from exc
        if not txt.startswith("OK"):
            kind = "write_conflict" if txt.startswith("MISMATCH") else "world_write_failed"
            raise ChannelError(
                kind,
                f"写入 ({x},{y},{z}) 失败: {txt[:240] or 'empty result'}",
                retryable=txt.startswith("MISMATCH"),
                detail={"method": "setBlockAll", "target": [x, y, z], "token": txt[:240]},
            )
        after = await self.read_block(pos) if verify else None
        out = {
            "pos": [x, y, z],
            "written": {"id": int(block_id), "data": int(data)},
            "before": before,
            "after": after,
            "verified": None,
        }
        if verify:
            want = {"id": int(block_id), "data": int(data)}
            out["verified"] = after == want
            if not out["verified"]:
                raise ChannelError(
                    "write_mismatch",
                    f"写入 ({x},{y},{z}) 后回读不一致: 期望 {want} 实际 {after}",
                    retryable=True,
                    detail=out,
                )
        return out

    @staticmethod
    def _batch_int(text: Any) -> int | None:
        s = str(text or "").strip()
        if s in ("", "nil", "None", "false"):
            return None
        try:
            return int(float(s))
        except Exception:
            return None

    async def read_blocks(self, positions: list[Coordinate]) -> list[dict[str, Any]]:
        """单次 global Lua 批量读方块（超过 BATCH_SIZE 自动分块）。

        返回与 positions 等长的列表：{"ok": True, "id": int|None, "data": int|None}
        或 {"ok": False, "error": str}；global 世界不可用才抛 ChannelError。
        """
        coords = [self._check_world_coord(p) for p in positions]
        if not coords:
            return []
        out: list[dict[str, Any]] = []
        for start in range(0, len(coords), self.BATCH_SIZE):
            chunk = coords[start:start + self.BATCH_SIZE]
            pts = ",".join(f"{{{x},{y},{z}}}" for x, y, z in chunk)
            code = (
                "local w = _G.CurWorld\n"
                "if not w then return 'ERR:no_world' end\n"
                f"local pts = {{{pts}}}\n"
                "local out = {}\n"
                "for i, p in ipairs(pts) do\n"
                "  local ok1, id = pcall(function() return w:getBlockID(p[1],p[2],p[3]) end)\n"
                "  local ok2, dt = pcall(function() return w:getBlockData(p[1],p[2],p[3]) end)\n"
                "  if not ok1 or not ok2 then out[i] = 'READERR|'..tostring(id)..'|'..tostring(dt)\n"
                "  elseif id == nil then out[i] = 'NIL'\n"
                "  else out[i] = tostring(id)..'|'..tostring(dt) end\n"
                "end\n"
                "return 'OK|' .. table.concat(out, ';')\n"
            )
            txt = str(await self.lua.lua(code) or "").strip()
            if txt.startswith("ERR:"):
                raise ChannelError("world_unavailable", f"批量读取方块失败: {txt[:200]}", hint="确认已进入世界且 mwrc 在线")
            if not txt.startswith("OK|"):
                raise ChannelError("invalid_response", f"批量读取方块返回格式异常: {txt[:200]}")
            body = txt[3:]
            parts = body.split(";") if body else []
            if len(parts) != len(chunk):
                raise ChannelError(
                    "invalid_response",
                    f"批量读取返回数量不匹配: 期望 {len(chunk)} 实际 {len(parts)}",
                    detail={"requested": len(chunk), "received": len(parts), "head": txt[:200]},
                )
            for part in parts:
                token = part.strip()
                if token == "NIL":
                    out.append({"ok": True, "id": None, "data": None})
                elif token.startswith("READERR|"):
                    fields = token.split("|", 2)
                    msg = "|".join(fields[1:]) if len(fields) > 1 else "read failed"
                    out.append({"ok": False, "error": f"read_failed: {msg[:180]}"})
                elif "|" in token:
                    sid, sdt = token.split("|", 1)
                    bid = self._batch_int(sid)
                    bdt = self._batch_int(sdt)
                    if bid is None:
                        out.append({"ok": False, "error": f"invalid_block_id: {token[:120]}"})
                    else:
                        out.append({"ok": True, "id": bid, "data": int(bdt or 0)})
                else:
                    out.append({"ok": False, "error": f"invalid_token: {token[:120]}"})
        return out

    async def write_blocks(
        self,
        items: list[tuple[Coordinate, int, int]],
        *,
        verify: bool = True,
        stop_on_error: bool = True,
    ) -> list[dict[str, Any]]:
        """单次 global Lua 批量写方块（读前值 → setBlockAll → 同调用内回读校验）。

        items: [(Coordinate(world), block_id:int, data:int), ...]；
        返回逐项结果 {"ok", "pos", "before", "after", "verified", "stage"?, "error"?}。
        stop_on_error=True 时遇到首个失败即停，后续项不写入也不返回；
        stop_on_error=False 时继续处理剩余项，用于清场尽量多清。
        """
        parsed: list[tuple[tuple[int, int, int], int, int]] = []
        for item in items:
            if not isinstance(item, (tuple, list)) or len(item) < 3:
                raise ChannelError("invalid_param", f"批量写入项格式非法: {item!r}")
            coord, block_id, data = item[0], item[1], item[2]
            x, y, z = self._check_world_coord(coord)
            if isinstance(block_id, bool) or not isinstance(block_id, int):
                raise ChannelError(
                    "unsupported",
                    f"LuaWorldChannel 只支持数字方块 id，收到 {block_id!r}",
                    hint="先用 world id-map / world set 解析 UUID/名称",
                )
            parsed.append(((x, y, z), int(block_id), int(data or 0)))
        if not parsed:
            return []
        out: list[dict[str, Any]] = []
        for start in range(0, len(parsed), self.BATCH_SIZE):
            if start > 0 and stop_on_error and (not out or not out[-1].get("ok")):
                break
            chunk = parsed[start:start + self.BATCH_SIZE]
            ops = ",".join(f"{{{x},{y},{z},{bid},{dt}}}" for (x, y, z), bid, dt in chunk)
            verify_lua = "true" if verify else "false"
            stop_lua = "true" if stop_on_error else "false"
            code = (
                "local w = _G.CurWorld\n"
                "if not w then return 'ERR:no_world' end\n"
                f"local ops = {{{ops}}}\n"
                f"local wantVerify = {verify_lua}\n"
                f"local stopOnError = {stop_lua}\n"
                "local function one(o)\n"
                "  local x,y,z,bid,dt = o[1],o[2],o[3],o[4],o[5]\n"
                "  local ok1, id0 = pcall(function() return w:getBlockID(x,y,z) end)\n"
                "  local ok2, d0 = pcall(function() return w:getBlockData(x,y,z) end)\n"
                "  if not ok1 or not ok2 or id0 == nil then return 'READERR|'..tostring(id0)..'|'..tostring(d0) end\n"
                "  local okw, ew = pcall(function() w:setBlockAll(x,y,z,bid,dt) end)\n"
                "  if not okw then return 'WRITEERR|'..tostring(id0)..'|'..tostring(d0)..'|'..tostring(ew) end\n"
                "  if wantVerify then\n"
                "    local ok3, id1 = pcall(function() return w:getBlockID(x,y,z) end)\n"
                "    local ok4, d1 = pcall(function() return w:getBlockData(x,y,z) end)\n"
                "    if not ok3 or not ok4 or id1 == nil then return 'VREADERR|'..tostring(id0)..'|'..tostring(d0)..'|'..tostring(id1)..'|'..tostring(d1) end\n"
                "    if tonumber(id1) ~= bid or tonumber(d1) ~= dt then\n"
                "      return 'MISMATCH|'..tostring(id0)..'|'..tostring(d0)..'|'..tostring(id1)..'|'..tostring(d1)\n"
                "    end\n"
                "    return 'OK|'..tostring(id0)..'|'..tostring(d0)..'|'..tostring(id1)..'|'..tostring(d1)\n"
                "  end\n"
                "  return 'OK|'..tostring(id0)..'|'..tostring(d0)..'|nil|nil'\n"
                "end\n"
                "local out = {}\n"
                "for i, o in ipairs(ops) do\n"
                "  local r = one(o)\n"
                "  out[i] = r\n"
                "  if stopOnError and string.sub(r, 1, 3) ~= 'OK|' then break end\n"
                "end\n"
                "return 'OK|' .. table.concat(out, ';')\n"
            )
            txt = str(await self.lua.lua(code) or "").strip()
            if txt.startswith("ERR:"):
                raise ChannelError("world_unavailable", f"批量写入方块失败: {txt[:200]}", hint="确认已进入世界且 mwrc 在线")
            if not txt.startswith("OK|"):
                raise ChannelError("invalid_response", f"批量写入方块返回格式异常: {txt[:200]}")
            body = txt[3:]
            parts = body.split(";") if body else []
            if not parts:
                raise ChannelError("invalid_response", f"批量写入无逐项结果: {txt[:200]}")
            for idx, part in enumerate(parts):
                if idx >= len(chunk):
                    break  # 理论上不会发生；忽略多余 token
                pos_tuple, bid, dt = chunk[idx]
                token = part.strip()
                entry: dict[str, Any] = {
                    "ok": False, "pos": list(pos_tuple), "before": None, "after": None,
                    "verified": None, "stage": "",
                }
                def _pair(a: str, b: str) -> dict[str, int] | None:
                    ia, ib = self._batch_int(a), self._batch_int(b)
                    if ia is None:
                        return None
                    return {"id": ia, "data": int(ib or 0)}
                if token.startswith("OK|"):
                    fields = token.split("|")
                    before = _pair(fields[1], fields[2]) if len(fields) >= 3 else None
                    entry["before"] = before
                    if verify:
                        after = _pair(fields[3], fields[4]) if len(fields) >= 5 else None
                        entry["after"] = after
                        okv = after is not None and after.get("id") == bid and after.get("data") == dt
                        entry["verified"] = okv
                        entry["ok"] = okv
                        if not okv:
                            entry["stage"] = "verify"
                            entry["error"] = f"写入后回读不一致: 期望 id={bid},data={dt} 实际 {after}"
                    else:
                        entry["verified"] = None
                        entry["ok"] = True
                    if not entry["ok"]:
                        out.append(entry)
                        if stop_on_error:
                            break
                        continue
                    out.append(entry)
                elif token.startswith("MISMATCH|"):
                    fields = token.split("|")
                    entry["stage"] = "verify"
                    entry["before"] = _pair(fields[1], fields[2]) if len(fields) >= 3 else None
                    entry["after"] = _pair(fields[3], fields[4]) if len(fields) >= 5 else None
                    entry["verified"] = False
                    entry["error"] = f"写入({pos_tuple})后回读不一致: 期望 id={bid},data={dt} 实际 {entry['after']}"
                    out.append(entry)
                    if stop_on_error:
                        break
                elif token.startswith("WRITEERR|"):
                    fields = token.split("|")
                    entry["stage"] = "write"
                    entry["before"] = _pair(fields[1], fields[2]) if len(fields) >= 3 else None
                    entry["error"] = f"写入({pos_tuple})失败: {fields[3] if len(fields) > 3 else token[:160]}"
                    out.append(entry)
                    if stop_on_error:
                        break
                elif token.startswith("VREADERR|"):
                    fields = token.split("|")
                    entry["stage"] = "verify"
                    entry["before"] = _pair(fields[1], fields[2]) if len(fields) >= 3 else None
                    entry["error"] = f"写入({pos_tuple})后回读失败: {token[:160]}"
                    out.append(entry)
                    if stop_on_error:
                        break
                else:
                    entry["stage"] = "read"
                    if token.startswith("READERR|"):
                        fields = token.split("|")
                        entry["error"] = f"读取({pos_tuple})失败: {'|'.join(fields[1:])[:160]}"
                    else:
                        entry["error"] = f"批量写入异常返回: {token[:160]}"
                    out.append(entry)
                    if stop_on_error:
                        break
        return out


# --------------------------------------------------------------------------- #
# 输入 / 截图通道（mwctl）
# --------------------------------------------------------------------------- #
def parse_json_output(text: str) -> dict[str, Any] | None:
    """从 mwctl --json 输出里取最后一个 JSON 对象（兼容前面有告警行）。"""
    text = (text or "").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
    dec = json.JSONDecoder()
    last: dict[str, Any] | None = None
    pos = 0
    while True:
        i = text.find("{", pos)
        if i < 0:
            break
        try:
            obj, end = dec.raw_decode(text[i:])
            if isinstance(obj, dict):
                last = obj
                pos = i + end
                continue
        except Exception:
            pass
        pos = i + 1
    return last


def parse_state_text(text: str) -> tuple[GameState, CursorMode, dict[str, Any]]:
    """解析 ``mwctl state`` 的文本输出。"""
    raw = text or ""
    state_match = re.search(r"(?:状态|status)\s*[:：]\s*([A-Za-z_]+)", raw)
    cap_match = re.search(r"captured\s*[:=]\s*(True|False|true|false|1|0)", raw)
    state = GameState.from_value(state_match.group(1)) if state_match else GameState.UNKNOWN
    cursor = CursorMode.from_value(cap_match.group(1)) if cap_match else CursorMode.UNKNOWN
    detail: dict[str, Any] = {}
    if state_match:
        detail["state_token"] = state_match.group(1)
    if cap_match:
        detail["captured_token"] = cap_match.group(1)
    return state, cursor, detail


def find_mwctl_script(start: str | Path | None = None) -> str | None:
    """按仓库布局 / 当前目录寻找 scripts/mwctl.py。"""
    here = Path(start).resolve() if start else Path(__file__).resolve()
    bases = [here] if here.is_dir() else [here.parent]
    bases.append(Path.cwd())
    for base in bases:
        for cand in (
            base / "scripts" / "mwctl.py",
            base / "mwctl.py",
            base.parent / "scripts" / "mwctl.py",
            base.parent / "mwctl.py",
        ):
            if cand.is_file():
                return str(cand)
    return None


_MWCTL_PY: str | None = None


def default_mwctl_python() -> str:
    """优先用 PATH 里带 PIL 的 Python（mwrc venv 通常没有 PIL），退回 sys.executable。"""
    global _MWCTL_PY
    if _MWCTL_PY:
        return _MWCTL_PY
    cands: list[str] = []
    for nm in ("python", "python3"):
        p = shutil.which(nm)
        if p and p not in cands:
            cands.append(p)
    if sys.executable not in cands:
        cands.append(sys.executable)
    for c in cands:
        try:
            r = subprocess.run([c, "-c", "import PIL"], capture_output=True, timeout=12)
            if r.returncode == 0:
                _MWCTL_PY = c
                return c
        except Exception:
            continue
    _MWCTL_PY = sys.executable
    return _MWCTL_PY


Runner = Callable[[list[str], float], Awaitable[tuple[int, str, str]]]


class InputChannel:
    """桌面输入通道抽象；``run`` 是原始 mwctl 逃生口。"""

    async def run(self, *argv: Any, timeout: float = 40.0) -> dict[str, Any]:  # pragma: no cover
        raise NotImplementedError

    async def observe(self) -> Observation:  # pragma: no cover
        raise NotImplementedError

    async def ensure_play(self, timeout: float = 15.0, retries: int = 4) -> dict[str, Any]:  # pragma: no cover
        raise NotImplementedError


class MwctlInputChannel(InputChannel):
    """通过 ``scripts/mwctl.py`` 子进程操作桌面/输入。"""

    def __init__(
        self,
        *,
        script_path: str | Path | None = None,
        python: str | None = None,
        runner: Runner | None = None,
        cwd: str | Path | None = None,
    ) -> None:
        self.script_path = str(script_path) if script_path else find_mwctl_script()
        self.python = python
        self._runner = runner
        self.cwd = str(cwd) if cwd else None

    async def _default_runner(self, argv: list[str], timeout: float) -> tuple[int, str, str]:
        if not self.script_path or not os.path.isfile(self.script_path):
            return 127, "", "mwctl.py not found"
        exe = self.python or default_mwctl_python()

        def _call() -> tuple[int, str, str]:
            r = subprocess.run(
                [exe, "-X", "utf8", self.script_path] + argv,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                cwd=self.cwd,
            )
            return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()

        try:
            return await asyncio.to_thread(_call)
        except subprocess.TimeoutExpired as exc:
            raise ChannelError(
                "timeout",
                f"mwctl {' '.join(argv[:3])} 超时 ({timeout}s)",
                retryable=True,
                hint="确认游戏窗口未卡死；必要时先 mwctl info 看状态",
            ) from exc
        except ChannelError:
            raise
        except Exception as exc:
            raise ChannelError("mwctl_failed", f"mwctl 启动失败: {type(exc).__name__}: {str(exc)[:240]}") from exc

    async def run(self, *argv: Any, timeout: float = 40.0) -> dict[str, Any]:
        args = [str(a) for a in argv]
        t0 = time.perf_counter()
        runner = self._runner or self._default_runner
        rc, out, err = await runner(args, float(timeout))
        elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
        return {
            "ok": rc == 0,
            "rc": rc,
            "stdout": out,
            "stderr": err,
            "argv": args,
            "elapsed_ms": elapsed_ms,
        }

    async def _run_checked(self, *argv: Any, timeout: float = 40.0) -> dict[str, Any]:
        r = await self.run(*argv, timeout=timeout)
        if not r["ok"]:
            blob = ((r.get("stdout") or "") + ("\n" + r["stderr"] if r.get("stderr") else "")).strip()
            kind = "mwctl_not_found" if r.get("rc") == 127 else "mwctl_failed"
            raise ChannelError(
                kind,
                f"mwctl {' '.join(str(a) for a in argv[:3])} 失败 rc={r.get('rc')}: {blob[:300]}",
                hint="检查 mwctl info / 游戏窗口 / vdesk 状态",
                detail={"rc": r.get("rc"), "stderr_tail": (r.get("stderr") or "")[-300:]},
            )
        return r

    async def observe(self) -> Observation:
        """跑 ``mwctl state`` 并转成 Observation；失败时返回 UNKNOWN 观测并带 evidence。"""
        r = await self.run("state", timeout=30.0)
        state, cursor, parsed = parse_state_text(r.get("stdout") or "")
        evidence = {
            "rc": r.get("rc"),
            "ok": r.get("ok"),
            "elapsed_ms": r.get("elapsed_ms"),
            **parsed,
        }
        if not r.get("ok"):
            evidence["stderr_tail"] = (r.get("stderr") or "")[-300:]
        return Observation(
            state=state,
            cursor=cursor,
            evidence=evidence,
            raw={"stdout": r.get("stdout") or "", "stderr": r.get("stderr") or ""},
        )

    async def ensure_play(self, timeout: float = 15.0, retries: int = 4) -> dict[str, Any]:
        r = await self.run("ensure-play", "--timeout", str(timeout), "--retries", str(int(retries)), timeout=float(timeout) + 10)
        out = dict(r)
        out["stage_hint"] = {0: "play_captured", 2: "not_in_play", 3: "capture_failed", 127: "mwctl_missing"}.get(
            int(r.get("rc") or 0), "error"
        )
        return out

    async def click(
        self,
        x: float,
        y: float,
        *,
        right: bool = False,
        allow_captured: bool = False,
        ensure_cursor: bool = False,
        atomic: bool = False,
        timeout: float = 20.0,
    ) -> dict[str, Any]:
        argv: list[Any] = ["click", str(int(x)), str(int(y))]
        if right:
            argv.append("--right")
        if allow_captured:
            argv.append("--allow-captured")
        if ensure_cursor:
            argv.append("--ensure-cursor")
        if atomic:
            argv.append("--atomic")
        return await self._run_checked(*argv, timeout=timeout)

    async def relmove(self, dx: int, dy: int, *, steps: int = 8, timeout: float = 20.0) -> dict[str, Any]:
        return await self._run_checked("relmove", str(int(dx)), str(int(dy)), "--steps", str(int(steps)), timeout=timeout)

    async def key(self, name: str, *, timeout: float = 20.0) -> dict[str, Any]:
        return await self._run_checked("key", str(name), timeout=timeout)

    async def cursor_release(self, *, timeout: float = 20.0) -> dict[str, Any]:
        return await self._run_checked("cursor", "release", timeout=timeout)


class SnapChannel:
    """截图通道抽象。"""

    async def snap(self, tag: str, *, roi: str | None = None, directory: str | None = None) -> dict[str, Any]:  # pragma: no cover
        raise NotImplementedError


class MwctlSnapChannel(SnapChannel):
    """调用 ``mwctl snap <tag> --json`` 并把结果整理为字典。"""

    def __init__(self, input_channel: InputChannel | None = None) -> None:
        self.input = input_channel or MwctlInputChannel()

    async def snap(self, tag: str, *, roi: str | None = None, directory: str | None = None, timeout: float = 60.0) -> dict[str, Any]:
        argv: list[Any] = ["snap", str(tag), "--json"]
        if roi:
            argv.extend(["--roi", str(roi)])
        if directory:
            argv.extend(["--dir", str(directory)])
        r = await self.input.run(*argv, timeout=timeout)
        data = parse_json_output(r.get("stdout") or "")
        if r.get("ok") and isinstance(data, dict) and data.get("path"):
            out = dict(data)
            out.setdefault("ok", True)
            out["raw_argv"] = r.get("argv")
            return out
        detail = "\n".join(x for x in (r.get("stdout"), r.get("stderr")) if x).strip()
        if isinstance(data, dict) and data.get("error"):
            detail = str(data.get("error"))
        raise ChannelError(
            "snap_failed",
            f"截图失败: {(detail or ('mwctl snap rc=%s' % r.get('rc')))[:300]}",
            hint="确认游戏窗口存在且 mwctl state 能跑通",
            detail={"rc": r.get("rc"), "parsed": data},
        )
