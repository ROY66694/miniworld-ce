"""测试环境运行时后端：把玩家位置/全局状态/姿态操作落到 GameSession 的 Lua 与输入通道。

v0 后端只承诺已经真机验证过的能力：
- 方块读写走 base WorldChannel（LuaWorldChannel 的 setBlockAll + 回读）；
- 玩家位置读取与传送走 UGC `Player:GetHostUin` / `Actor:GetPosition` / `Actor:SetPosition`；
- 时间 `World:GetHours/SetHours`、天气 `GetBiomeGroup/GetGroupWeather/SetGroupWeather`、
  刷怪锁 `GetWorldCreateMobRule/SetWorldCreateMobRule`、房间光照 `GetLightByPos/SetLightByPos`
  （光照备份与刷怪/时间备份同样暂存在同会话 Lua `_G`，结束/删除时还原）；
仍需鼠标闭环的项（yaw/pitch/look_at）不会伪造成功，会在返回值里明确标 `pending_real_game` 并带 warning。
"""
from __future__ import annotations

import asyncio
import math
import re
from typing import Any

from mwce_base.channels import ChannelError

from .errors import TestEnvError


def extract_ugc_text(res: Any) -> str:
    """从 mwrc exec_lua / bridge.ugc 的多种返回形态里取文本。"""
    if res is None:
        return ""
    if isinstance(res, str):
        return res
    if isinstance(res, dict):
        rv = res.get("returns")
        if isinstance(rv, list):
            return "\n".join("" if x is None else str(x) for x in rv)
        if rv is not None:
            return str(rv)
        for k in ("result", "text", "output", "message"):
            if k in res and res[k] is not None:
                return extract_ugc_text(res[k])
        return ""
    if isinstance(res, (list, tuple)):
        return "\n".join("" if x is None else str(x) for x in res)
    return str(res)


def _to_num(text: Any) -> float | int | None:
    s = str(text or "").strip()
    if not s or s.lower() in ("nil", "none", "false", "err"):
        return None
    try:
        v = float(s)
    except Exception:
        return None
    if not math.isfinite(v):
        return None
    return int(v) if v.is_integer() else v


def _parse_kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in (text or "").split("|"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _lua_num(v: Any) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            raise TestEnvError("invalid_param", f"非有限数字不能传给 Lua: {v!r}")
        return repr(float(v))
    raise TestEnvError("invalid_type", f"需要数字，收到 {v!r}")


def _to_pos(vals: list[Any]) -> list[float | int] | None:
    out: list[float | int] = []
    for v in vals:
        n = _to_num(v)
        if n is None:
            return None
        out.append(n)
    return out if len(out) >= 3 else None


class GameSessionBackend:
    """基于 GameSession 的真实后端。"""

    def __init__(self, session: Any, *, name: str = "mwce_env") -> None:
        self.session = session
        self.name = name

    async def _ugc(self, code: str, tag: str) -> str:
        try:
            res = await self.session.lua.ugc(code, name=f"{self.name}_{tag}")
        except ChannelError as exc:
            raise TestEnvError(
                exc.kind or "lua_failed",
                f"UGC Lua 调用失败: {exc.message or exc}",
                hint=exc.hint or "确认游戏处于试玩态且 mwrc 已注入",
                detail=dict(exc.detail),
            ) from exc
        except TestEnvError:
            raise
        except Exception as exc:
            raise TestEnvError("lua_failed", f"UGC Lua 调用异常: {type(exc).__name__}: {str(exc)[:300]}") from exc
        return extract_ugc_text(res).strip()

    async def read_player_pos(self) -> list[float | int]:
        code = (
            "local okU, u = pcall(function() return Player:GetHostUin() end)\n"
            "if not okU or u == nil then return 'ERR:no_uin' end\n"
            "local okP, x, y, z = pcall(function() return Actor:GetPosition(u) end)\n"
            "if not okP or x == nil or y == nil or z == nil then return 'ERR:no_pos:' .. tostring(x) end\n"
            "return 'OK|' .. tostring(x) .. '|' .. tostring(y) .. '|' .. tostring(z)\n"
        )
        text = await self._ugc(code, "player_pos")
        if not text.startswith("OK|"):
            raise TestEnvError(
                "player_pos_unavailable",
                f"读取玩家坐标失败: {text[:240] or '空返回'}",
                hint="确认已进入试玩态且 mwrc exec_lua(mode=ugc) 可用",
            )
        pos = _to_pos(text.split("|")[1:4])
        if pos is None:
            raise TestEnvError("player_pos_unavailable", f"玩家坐标响应无法解析: {text[:200]}")
        return pos

    async def world_identity(self) -> dict[str, Any]:
        code = (
            "local w = World\n"
            "if not w then return 'ERR:no_world' end\n"
            "local ok, id = pcall(function() return w:GetHostWorldId() end)\n"
            "if not ok then return 'ERR:' .. tostring(id) end\n"
            "if id == nil then return 'ERR:nil_id' end\n"
            "return 'OK|' .. tostring(id)\n"
        )
        try:
            text = await self._ugc(code, "world_id")
        except TestEnvError as exc:
            return {"ok": False, "world_id": None, "warnings": [exc.message]}
        if not text.startswith("OK|"):
            return {"ok": False, "world_id": None, "warnings": [f"world_identity: {text[:200]}"]}
        return {"ok": True, "world_id": text.split("|", 1)[1].strip(), "warnings": []}

    async def teleport_player(self, pos: Any) -> dict[str, Any]:
        if not isinstance(pos, (list, tuple)) or len(pos) < 3:
            raise TestEnvError("invalid_param", f"teleport 目标坐标非法: {pos!r}")
        x, y, z = (_lua_num(v) for v in pos[:3])
        code = (
            "local okU, u = pcall(function() return Player:GetHostUin() end)\n"
            "if not okU or u == nil then return 'ERR:no_uin' end\n"
            f"local ok, r = Actor:SetPosition(u, {x}, {y}, {z})\n"
            "if ok == false then return 'ERR:set_failed:' .. tostring(r) end\n"
            "local okP, nx, ny, nz = pcall(function() return Actor:GetPosition(u) end)\n"
            "if not okP or nx == nil then return 'OK|readback_failed' end\n"
            "return 'OK|' .. tostring(nx) .. '|' .. tostring(ny) .. '|' .. tostring(nz)\n"
        )
        text = await self._ugc(code, "teleport")
        out: dict[str, Any] = {"ok": text.startswith("OK|"), "requested": [float(v) if isinstance(v, float) else v for v in pos[:3]], "detail": text[:240]}
        if text.startswith("OK|"):
            parts = text.split("|")
            actual = _to_pos(parts[1:4]) if len(parts) >= 4 else None
            out["actual"] = actual
            out["readback"] = actual is not None
        return out

    async def spawn_creature(self, pos: Any, mob_id: int, count: int = 1) -> dict[str, Any]:
        """真机生成生物：World:SpawnCreature(x,y,z,mobid,num,true)，回读 objid 存活与位置。"""
        if not isinstance(pos, (list, tuple)) or len(pos) < 3:
            raise TestEnvError("invalid_param", f"生物生成坐标非法: {pos!r}")
        x, y, z = (_lua_num(v) for v in pos[:3])
        mid = _lua_num(int(mob_id))
        num = _lua_num(int(count))
        code = (
            "local ok, objs = pcall(function() return World:SpawnCreature(" + f"{x},{y},{z},{mid},{num},true" + ") end)\n"
            "if not ok then return 'ERR:spawn_failed:' .. tostring(objs) end\n"
            "if type(objs) ~= 'table' then return 'ERR:no_ids:' .. tostring(objs) end\n"
            "local parts = {}\n"
            "for i, id in ipairs(objs) do\n"
            "  local okp, px, py, pz = pcall(function() return Actor:GetPosition(id) end)\n"
            "  local oka, ex = pcall(function() return Actor:IsExist(id) end)\n"
            "  local posstr = (okp and px ~= nil) and (tostring(px)..','..tostring(py)..','..tostring(pz)) or 'nil,nil,nil'\n"
            "  parts[#parts+1] = tostring(id)..':'..posstr..':'..tostring(oka and ex or false)\n"
            "end\n"
            "return 'OK|' .. table.concat(parts, '|')\n"
        )
        text = await self._ugc(code, "spawn_creature")
        if not text.startswith("OK|"):
            raise TestEnvError(
                "entity_spawn_failed",
                f"生成生物失败(mob={mob_id}, pos={[x,y,z]}): {text[:240] or '空返回'}",
                hint="确认游戏处于试玩态且生物 id/坐标合法",
                detail={"mob_id": int(mob_id), "pos": [x, y, z], "detail": text[:240]},
            )
        body = text[3:].strip()
        objids: list[int] = []
        positions: list[list[float | int]] = []
        alive: list[bool] = []
        for part in body.split("|") if body else []:
            if not part:
                continue
            pieces = part.split(":")
            if len(pieces) < 3:
                continue
            oid_n = _to_num(pieces[0])
            if oid_n is None:
                continue
            objids.append(int(oid_n))
            pos_vals = _to_pos(pieces[1].split(","))
            positions.append(pos_vals or [])
            alive.append(str(pieces[2]).strip().lower() == "true")
        return {
            "ok": bool(objids),
            "objids": objids,
            "positions": positions,
            "alive": alive,
            "requested": {"mob_id": int(mob_id), "count": int(count), "pos": [float(v) if isinstance(v, float) else v for v in pos[:3]]},
            "raw": text[:300],
        }

    async def despawn_creatures(self, objids: list[Any]) -> dict[str, Any]:
        """移除运行时生成的生物：按 objid 调 World:DespawnActor，并回读是否已消失。"""
        ids: list[int] = []
        for x in objids or []:
            try:
                n = int(x)
            except Exception:
                continue
            if n not in ids:
                ids.append(n)
        if not ids:
            return {"ok": True, "items": [], "warnings": []}
        id_list = ",".join(str(i) for i in ids)
        code = (
            f"local ids = {{{id_list}}}\n"
            "local parts = {}\n"
            "for _, id in ipairs(ids) do\n"
            "  local oka, ex = pcall(function() return Actor:IsExist(id) end)\n"
            "  if oka and ex == false then\n"
            "    parts[#parts+1] = tostring(id)..':absent'\n"
            "  else\n"
            "    local okd, r = pcall(function() return World:DespawnActor(id) end)\n"
            "    local oka2, ex2 = pcall(function() return Actor:IsExist(id) end)\n"
            "    local gone = (oka2 and ex2 == false)\n"
            "    if not gone and ((not okd) or r == false) then\n"
            "      pcall(function() return GameObject:Destroy(id) end)\n"
            "      local oka3, ex3 = pcall(function() return Actor:IsExist(id) end)\n"
            "      gone = (oka3 and ex3 == false)\n"
            "    end\n"
            "    parts[#parts+1] = tostring(id)..':'..(gone and 'despawned' or 'failed')\n"
            "  end\n"
            "end\n"
            "return 'OK|' .. table.concat(parts, '|')\n"
        )
        text = await self._ugc(code, "despawn_creatures")
        if not text.startswith("OK|"):
            raise TestEnvError(
                "entity_cleanup_failed",
                f"移除生物失败: {text[:240] or '空返回'}",
                hint="确认游戏仍在线；可重试 env end / env delete",
                detail={"objids": ids, "detail": text[:240]},
            )
        items: list[dict[str, Any]] = []
        failed = 0
        unknown = text[3:].strip()
        raw_parts = unknown.split("|") if unknown else []
        for part in raw_parts:
            if ":" not in part:
                continue
            oid_s, status = part.split(":", 1)
            oid_n = _to_num(oid_s)
            if oid_n is None:
                continue
            item = {"objid": int(oid_n), "status": status.strip()}
            items.append(item)
            if item["status"] == "failed":
                failed += 1
        return {"ok": failed == 0, "items": items, "warnings": [f"{failed} 个生物未能确认移除"] if failed else []}

    async def list_creatures_in_area(self, outer_world: Any) -> dict[str, Any]:
        """查询环境外包盒范围内的全部生物 objid（Area:GetAllCreaturesInAreaRange）。"""
        box = outer_world or {}
        mn = box.get("min") if isinstance(box, dict) else None
        mx = box.get("max") if isinstance(box, dict) else None
        if not (
            isinstance(mn, (list, tuple)) and len(mn) == 3
            and isinstance(mx, (list, tuple)) and len(mx) == 3
        ):
            raise TestEnvError("invalid_param", f"外包盒范围非法: {outer_world!r}")
        code = (
            "local ok, ids = pcall(function() return Area:GetAllCreaturesInAreaRange("
            + f"{{x={int(mn[0])},y={int(mn[1])},z={int(mn[2])}}},"
            + f"{{x={int(mx[0])},y={int(mx[1])},z={int(mx[2])}}}" + ") end)\n"
            "if not ok then return 'ERR:area_query_failed:' .. tostring(ids) end\n"
            "local out = {}\n"
            "for _, id in ipairs(ids or {}) do table.insert(out, tostring(id)) end\n"
            "return 'OK|' .. table.concat(out, ',')\n"
        )
        text = await self._ugc(code, "list_creatures_in_area")
        if not text.startswith("OK|"):
            raise TestEnvError(
                "area_creature_query_failed",
                f"查询环境外包盒生物失败: {text[:240] or '空返回'}",
                hint="确认游戏处于试玩态且 UGC Area 接口可用；不会因此跳过已登记生物清理",
                detail={"outer_world": box, "detail": text[:240]},
            )
        body = text[3:].strip()
        objids: list[int] = []
        for part in body.split(",") if body else []:
            part = part.strip()
            n = _to_num(part)
            if n is None:
                continue
            oid = int(n)
            if oid not in objids:
                objids.append(oid)
        return {"ok": True, "objids": objids, "raw": text[:300]}

    async def creature_status(self, objids: list[Any]) -> dict[str, Any]:
        """回读指定 objid 是否仍存在（Actor:IsExist），供 env use 判断是否需要补生成。"""
        ids: list[int] = []
        for x in objids or []:
            try:
                n = int(x)
            except Exception:
                continue
            if n not in ids:
                ids.append(n)
        if not ids:
            return {"ok": True, "items": [], "alive_ids": [], "absent_ids": [], "warnings": []}
        id_list = ",".join(str(i) for i in ids)
        code = (
            f"local ids = {{{id_list}}}\n"
            "local parts = {}\n"
            "for _, id in ipairs(ids) do\n"
            "  local oka, ex = pcall(function() return Actor:IsExist(id) end)\n"
            "  local alive = (oka and ex == true)\n"
            "  parts[#parts+1] = tostring(id)..':'..(alive and 'alive' or 'absent')\n"
            "end\n"
            "return 'OK|' .. table.concat(parts, '|')\n"
        )
        text = await self._ugc(code, "creature_status")
        if not text.startswith("OK|"):
            raise TestEnvError(
                "creature_status_failed",
                f"查询生物存活状态失败: {text[:240] or '空返回'}",
                hint="确认游戏仍在线；可稍后重试 env use",
                detail={"objids": ids, "detail": text[:240]},
            )
        items: list[dict[str, Any]] = []
        alive_ids: list[int] = []
        absent_ids: list[int] = []
        body = text[3:].strip()
        for part in body.split("|") if body else []:
            if ":" not in part:
                continue
            oid_s, status = part.split(":", 1)
            oid_n = _to_num(oid_s)
            if oid_n is None:
                continue
            oid = int(oid_n)
            alive = status.strip().lower() == "alive"
            items.append({"objid": oid, "alive": alive, "status": "alive" if alive else "absent"})
            (alive_ids if alive else absent_ids).append(oid)
        return {"ok": True, "items": items, "alive_ids": alive_ids, "absent_ids": absent_ids, "warnings": []}

    async def capture_baseline(self, context: dict[str, Any] | None = None) -> dict[str, Any]:
        warnings: list[str] = []
        baseline: dict[str, Any] = {
            "available": True,
            "player_pos": None,
            "world_id": None,
            "time": None,
            "weather": None,
            "moblock": {"backed_up": False},
            "time_speed": {"restore_to": 1, "captured": False},
            "lighting": {"captured": False},
            "ui": None,
            "test_params": None,
            "warnings": warnings,
        }
        ident = await self.world_identity()
        if ident.get("ok"):
            baseline["world_id"] = ident.get("world_id")
        else:
            warnings.extend(ident.get("warnings") or [])
        try:
            pos = await self.read_player_pos()
            baseline["player_pos"] = pos
        except TestEnvError as exc:
            warnings.append(exc.message)
            pos = None
        gx = int(math.floor(float(pos[0]))) if pos else 0
        gz = int(math.floor(float(pos[2]))) if pos else 0
        code = (
            "local w = World\n"
            "if not w then return 'ERR:no_world' end\n"
            "local function shallow_deepcopy(t)\n"
            "  if type(t) ~= 'table' then return t end\n"
            "  local r = {}\n"
            "  for k, v in pairs(t) do r[k] = shallow_deepcopy(v) end\n"
            "  return r\n"
            "end\n"
            "local out = {}\n"
            "local okH, h = pcall(function() return w:GetHours() end)\n"
            "out[#out+1] = 'hours=' .. (okH and tostring(h) or 'ERR')\n"
            f"local okG, g = pcall(function() return w:GetBiomeGroup({gx},{gz}) end)\n"
            "out[#out+1] = 'group=' .. (okG and tostring(g) or 'ERR')\n"
            "if okG and g ~= nil then\n"
            "  local okW, wid = pcall(function() return w:GetGroupWeather(g) end)\n"
            "  out[#out+1] = 'weather=' .. (okW and tostring(wid) or 'ERR')\n"
            "else\n"
            "  out[#out+1] = 'weather=ERR'\n"
            "end\n"
            "local okR, rule = pcall(function() return w:GetWorldCreateMobRule() end)\n"
            "local backed = false\n"
            "if okR and type(rule) == 'table' then\n"
            "  _G.__MWCE_ENV_MOB_BACKUP = shallow_deepcopy(rule)\n"
            "  backed = (_G.__MWCE_ENV_MOB_BACKUP ~= nil)\n"
            "end\n"
            "out[#out+1] = 'mob=' .. tostring(backed)\n"
            "return 'OK|' .. table.concat(out, '|')\n"
        )
        try:
            text = await self._ugc(code, "baseline")
        except TestEnvError as exc:
            warnings.append(exc.message)
            return baseline
        if not text.startswith("OK|"):
            warnings.append(f"捕获全局状态失败: {text[:200] or '空返回'}")
            return baseline
        kv = _parse_kv(text[3:])
        h = _to_num(kv.get("hours"))
        if h is not None:
            baseline["time"] = {"hour": h}
        else:
            warnings.append("读取世界时间失败")
        g = _to_num(kv.get("group"))
        wid = _to_num(kv.get("weather"))
        if g is not None and wid is not None:
            baseline["weather"] = {"group": g, "id": wid}
        else:
            warnings.append("读取群组天气失败")
        backed = str(kv.get("mob")).strip().lower() == "true"
        baseline["moblock"] = {"backed_up": backed}
        if not backed:
            warnings.append("未能备份刷怪规则（GetWorldCreateMobRule 不可用），稍后不会主动锁刷怪")
        return baseline

    async def apply_state(self, state_plan: dict[str, Any], spec: Any) -> dict[str, Any]:
        items: dict[str, Any] = {}
        warnings: list[str] = []
        applied_any = False
        problem = False

        # 时间
        hour = getattr(getattr(spec, "time", None), "hour", None)
        if hour is not None:
            code = (
                "local w = World\n"
                "if not w then return 'ERR:no_world' end\n"
                f"local ok, ret = pcall(function() return w:SetHours({_lua_num(int(hour))}) end)\n"
                "if not ok or ret == false then return 'ERR:set_failed:' .. tostring(ret) end\n"
                "local ok2, now = pcall(function() return w:GetHours() end)\n"
                "return 'OK|now=' .. (ok2 and tostring(now) or 'ERR')\n"
            )
            try:
                text = await self._ugc(code, "set_time")
                if text.startswith("OK|"):
                    now = _to_num(_parse_kv(text[3:]).get("now"))
                    ok = now == hour or now is None
                    items["time.hour"] = {"status": "applied" if ok else "failed", "requested": hour, "now": now}
                    if ok:
                        applied_any = True
                    else:
                        problem = True
                        warnings.append(f"设置时间 {hour} 后回读为 {now}")
                else:
                    problem = True
                    warnings.append(f"设置时间失败: {text[:160]}")
                    items["time.hour"] = {"status": "failed", "requested": hour, "detail": text[:200]}
            except TestEnvError as exc:
                problem = True
                warnings.append(exc.message)
                items["time.hour"] = {"status": "failed", "requested": hour, "detail": exc.message}
        else:
            items["time.hour"] = {"status": "skipped", "requested": None}

        # 时间冻结
        freeze = getattr(getattr(spec, "time", None), "freeze", None)
        if freeze is True:
            code = (
                "local w = World\n"
                "if not w then return 'ERR:no_world' end\n"
                "local ok, ret = pcall(function() return w:SetTimeVanishingSpeed(0) end)\n"
                "if not ok or ret == false then return 'ERR:set_failed:' .. tostring(ret) end\n"
                "return 'OK'\n"
            )
            try:
                text = await self._ugc(code, "freeze_time")
                if text.startswith("OK"):
                    items["time.freeze"] = {"status": "applied_best_effort", "frozen": True}
                    applied_any = True
                    warnings.append("已调用 World:SetTimeVanishingSpeed(0) 冻结时间；无读取接口，还原时假设默认 1 并尝试设回")
                else:
                    problem = True
                    warnings.append(f"冻结时间失败: {text[:160]}")
                    items["time.freeze"] = {"status": "failed", "detail": text[:200]}
            except TestEnvError as exc:
                problem = True
                warnings.append(exc.message)
                items["time.freeze"] = {"status": "failed", "detail": exc.message}
        elif freeze is False:
            items["time.freeze"] = {"status": "skipped", "note": "time.freeze=false，不改时间流速"}
        else:
            items["time.freeze"] = {"status": "skipped", "requested": None}

        # 天气
        weather = getattr(spec, "weather", None)
        if weather is not None:
            code = (
                "local w = World\n"
                "if not w then return 'ERR:no_world' end\n"
                "local okU, u = pcall(function() return Player:GetHostUin() end)\n"
                "if not okU or u == nil then return 'ERR:no_uin' end\n"
                "local okP, px, _, pz = pcall(function() return Actor:GetPosition(u) end)\n"
                "if not okP or px == nil or pz == nil then return 'ERR:no_pos' end\n"
                "local g = w:GetBiomeGroup(math.floor(px), math.floor(pz))\n"
                "local okO, old = pcall(function() return w:GetGroupWeather(g) end)\n"
                f"local ok, r = pcall(function() return w:SetGroupWeather(g, {_lua_num(int(weather))}) end)\n"
                "local okN, now = pcall(function() return w:GetGroupWeather(g) end)\n"
                "return 'OK|g=' .. tostring(g) .. '|old=' .. tostring(old) .. '|ok=' .. tostring(ok and r ~= false) .. '|now=' .. tostring(now)\n"
            )
            try:
                text = await self._ugc(code, "set_weather")
                if text.startswith("OK|"):
                    kv = _parse_kv(text[3:])
                    now = _to_num(kv.get("now"))
                    ok = str(kv.get("ok")).lower() == "true" and (now == weather or now is None)
                    items["weather"] = {"status": "applied" if ok else "failed", "requested": weather,
                                        "group": _to_num(kv.get("g")), "old": _to_num(kv.get("old")), "now": now}
                    if ok:
                        applied_any = True
                    else:
                        problem = True
                        warnings.append(f"设置天气 {weather} 失败或回读不一致: now={now}")
                else:
                    problem = True
                    warnings.append(f"设置天气失败: {text[:160]}")
                    items["weather"] = {"status": "failed", "requested": weather, "detail": text[:200]}
            except TestEnvError as exc:
                problem = True
                warnings.append(exc.message)
                items["weather"] = {"status": "failed", "requested": weather, "detail": exc.message}
        else:
            items["weather"] = {"status": "skipped", "requested": None}

        # 刷怪锁
        moblock = bool(getattr(spec, "moblock", True))
        if moblock:
            code = (
                "local w = World\n"
                "if not w then return 'ERR:no_world' end\n"
                "local b = _G.__MWCE_ENV_MOB_BACKUP\n"
                "if type(b) ~= 'table' then return 'ERR:no_backup' end\n"
                "local function cp(t)\n"
                "  if type(t) ~= 'table' then return t end\n"
                "  local r = {}\n"
                "  for k, v in pairs(t) do r[k] = cp(v) end\n"
                "  return r\n"
                "end\n"
                "local cur = cp(b)\n"
                "local groups, zeroed = 0, 0\n"
                "for _, glist in pairs(cur) do\n"
                "  groups = groups + 1\n"
                "  if type(glist) == 'table' then\n"
                "    for _, it in pairs(glist) do\n"
                "      if type(it) == 'table' and it.weight ~= nil then it.weight = 0; zeroed = zeroed + 1 end\n"
                "    end\n"
                "  end\n"
                "end\n"
                "local ok, r = pcall(function() return w:SetWorldCreateMobRule(cur) end)\n"
                "return 'OK|ok=' .. tostring(ok and r ~= false) .. '|groups=' .. tostring(groups) .. '|zeroed=' .. tostring(zeroed)\n"
            )
            try:
                text = await self._ugc(code, "lock_mobs")
                if text.startswith("OK|"):
                    kv = _parse_kv(text[3:])
                    ok = str(kv.get("ok")).lower() == "true"
                    items["moblock"] = {"status": "applied" if ok else "failed", "enabled": True,
                                        "groups": _to_num(kv.get("groups")), "zeroed": _to_num(kv.get("zeroed"))}
                    if ok:
                        applied_any = True
                    else:
                        problem = True
                        warnings.append("SetWorldCreateMobRule 返回失败")
                elif text.startswith("ERR:no_backup"):
                    problem = True
                    items["moblock"] = {"status": "not_applied", "enabled": True, "reason": "no_backup"}
                    warnings.append("未能备份刷怪规则，未主动锁刷怪（不做无法还原的状态修改）")
                else:
                    problem = True
                    items["moblock"] = {"status": "failed", "enabled": True, "detail": text[:200]}
                    warnings.append(f"锁刷怪失败: {text[:160]}")
            except TestEnvError as exc:
                problem = True
                items["moblock"] = {"status": "failed", "enabled": True, "detail": exc.message}
                warnings.append(exc.message)
        else:
            items["moblock"] = {"status": "noop", "enabled": False, "note": "moblock=false 不主动锁刷怪"}

        # 房间光照：World:GetLightByPos / SetLightByPos 已真机验证（0..15 点光源，按距离衰减）
        lighting = getattr(spec, "lighting", None)
        lmode = getattr(lighting, "mode", "auto") if lighting is not None else "auto"
        llevel = getattr(lighting, "level", None) if lighting is not None else None
        if lmode == "off":
            items["lighting"] = {"status": "noop", "mode": "off", "note": "故意制造黑暗环境；不补光"}
        else:
            lplan = state_plan.get("lighting") if isinstance(state_plan, dict) else None
            room = lplan.get("room_world") if isinstance(lplan, dict) else None
            room_min = room.get("min") if isinstance(room, dict) else None
            room_max = room.get("max") if isinstance(room, dict) else None
            target = int(llevel) if llevel is not None else (12 if lmode == "auto" else None)
            if (
                target is None
                or not isinstance(room_min, (list, tuple)) or len(room_min) < 3
                or not isinstance(room_max, (list, tuple)) or len(room_max) < 3
            ):
                problem = True
                items["lighting"] = {
                    "status": "failed", "mode": lmode, "level": llevel, "reason": "missing_room_world",
                    "note": "state_plan.lighting.room_world 缺失，无法定位房间内部",
                }
                warnings.append("房间光照未应用：state_plan 缺少房间内部坐标")
            else:
                try:
                    x0, y0, z0 = (int(room_min[0]), int(room_min[1]), int(room_min[2]))
                    x1, y1, z1 = (int(room_max[0]), int(room_max[1]), int(room_max[2]))
                    target = max(0, min(15, int(target)))
                    fixed = lmode == "fixed"
                    apply_code = (
                        "local w = World\n"
                        "if not w then return 'ERR:no_world' end\n"
                        "local bak = _G.__MWCE_ENV_LIGHT_BACKUP\n"
                        "if type(bak) ~= 'table' then bak = {}; _G.__MWCE_ENV_LIGHT_BACKUP = bak end\n"
                        "local function ck(x,y,z) return tostring(x)..','..tostring(y)..','..tostring(z) end\n"
                        "local setn, already, failed = 0, 0, 0\n"
                        f"for y={y0},{y1} do for z={z0},{z1} do for x={x0},{x1} do\n"
                        "  local okG, cur = pcall(function() return w:GetLightByPos(x,y,z) end)\n"
                        "  local curN = (okG and type(cur) == 'number') and cur or -1\n"
                        f"  local need = ({'true' if fixed else 'false'}) or (not okG) or (curN < {target})\n"
                        "  if need then\n"
                        "    local k = ck(x,y,z)\n"
                        "    if bak[k] == nil then bak[k] = {x, y, z, curN >= 0 and curN or 0} end\n"
                        f"    local okS, r = pcall(function() return w:SetLightByPos(x,y,z,{target}) end)\n"
                        "    if okS and r ~= false then setn = setn + 1 else failed = failed + 1 end\n"
                        "  else\n"
                        "    already = already + 1\n"
                        "  end\n"
                        "end end end\n"
                        "return 'OK|set='..setn..'|already='..already..'|failed='..failed..'|total='..(setn+already+failed)\n"
                    )
                    verify_code = (
                        "local w = World\n"
                        "if not w then return 'ERR:no_world' end\n"
                        "local n, minv, maxv = 0, nil, nil\n"
                        f"for y={y0},{y1} do for z={z0},{z1} do for x={x0},{x1} do\n"
                        "  local ok, cur = pcall(function() return w:GetLightByPos(x,y,z) end)\n"
                        "  if ok and type(cur) == 'number' then\n"
                        "    n = n + 1\n"
                        "    if minv == nil or cur < minv then minv = cur end\n"
                        "    if maxv == nil or cur > maxv then maxv = cur end\n"
                        "  end\n"
                        "end end end\n"
                        "return 'OK|n='..n..'|min='..tostring(minv)..'|max='..tostring(maxv)\n"
                    )
                    setn = already = failed = 0
                    total = 0
                    verified = False
                    minv = maxv = None
                    n_read = 0
                    attempts = 0
                    last_err = ""
                    for attempt in range(2):
                        attempts = attempt + 1
                        text = await self._ugc(apply_code, f"apply_lighting_{attempt + 1}")
                        if not text.startswith("OK|"):
                            last_err = f"apply_lighting 返回异常: {text[:160]}"
                            failed = max(failed, 1)
                            break
                        kv = _parse_kv(text[3:])
                        setn = int(_to_num(kv.get("set")) or 0)
                        already = int(_to_num(kv.get("already")) or 0)
                        failed = int(_to_num(kv.get("failed")) or 0)
                        total = int(_to_num(kv.get("total")) or (setn + already + failed))
                        if failed > 0:
                            last_err = f"有 {failed} 格 SetLightByPos 失败"
                            break
                        await asyncio.sleep(0.8)
                        vtext = await self._ugc(verify_code, f"verify_lighting_{attempt + 1}")
                        if not vtext.startswith("OK|"):
                            last_err = f"verify_lighting 返回异常: {vtext[:160]}"
                            continue
                        vkv = _parse_kv(vtext[3:])
                        n_read = int(_to_num(vkv.get("n")) or 0)
                        minv = _to_num(vkv.get("min"))
                        maxv = _to_num(vkv.get("max"))
                        if n_read <= 0 or minv is None or maxv is None:
                            last_err = f"回读光照无有效数据（n={n_read}）"
                            continue
                        if target == 0:
                            verified = maxv <= 0
                        else:
                            verified = minv >= target
                        if verified:
                            break
                        last_err = f"回读亮度未达标（min={minv}, max={maxv}, target={target}）"
                    if failed == 0 and verified:
                        items["lighting"] = {
                            "status": "applied", "mode": lmode, "level": llevel, "target_level": target,
                            "cells": total, "set": setn, "already": already, "failed": failed,
                            "attempts": attempts,
                            "readback": {"n": n_read, "min": minv, "max": maxv, "verified": True},
                        }
                        applied_any = True
                    else:
                        problem = True
                        items["lighting"] = {
                            "status": "failed", "mode": lmode, "level": llevel, "target_level": target,
                            "cells": total, "set": setn, "already": already, "failed": failed,
                            "attempts": attempts,
                            "readback": {"n": n_read, "min": minv, "max": maxv, "verified": False},
                            "detail": last_err[:200],
                        }
                        warnings.append(f"房间光照未达标: {last_err or '未知错误'}")
                except TestEnvError as exc:
                    problem = True
                    warnings.append(exc.message)
                    items["lighting"] = {"status": "failed", "mode": lmode, "detail": exc.message}

        if not items:
            status = "noop"
        elif any(x.get("status") in ("failed", "not_applied", "experimental_not_applied") for x in items.values()):
            status = "partial" if applied_any else "not_applied"
        elif applied_any:
            status = "applied"
        else:
            status = "noop"
        return {"status": status, "items": items, "warnings": warnings}

    async def restore_baseline(self, baseline: dict[str, Any], context: dict[str, Any] | None = None) -> dict[str, Any]:
        items: dict[str, Any] = {}
        warnings: list[str] = []
        applied_any = False
        problem = False
        baseline = baseline or {}

        time_info = baseline.get("time") if isinstance(baseline.get("time"), dict) else None
        if time_info and time_info.get("hour") is not None:
            hour = int(time_info["hour"])
            code = (
                "local w = World\n"
                "if not w then return 'ERR:no_world' end\n"
                f"local ok, ret = pcall(function() return w:SetHours({_lua_num(hour)}) end)\n"
                "if not ok or ret == false then return 'ERR:set_failed:' .. tostring(ret) end\n"
                "return 'OK'\n"
            )
            try:
                text = await self._ugc(code, "restore_time")
                if text.startswith("OK"):
                    items["time.hour"] = {"status": "applied", "restored": hour}
                    applied_any = True
                else:
                    problem = True
                    items["time.hour"] = {"status": "failed", "restored": hour, "detail": text[:200]}
                    warnings.append(f"还原时间失败: {text[:160]}")
            except TestEnvError as exc:
                problem = True
                items["time.hour"] = {"status": "failed", "detail": exc.message}
                warnings.append(exc.message)
        else:
            items["time.hour"] = {"status": "skipped", "note": "基线无时间记录"}

        weather_info = baseline.get("weather") if isinstance(baseline.get("weather"), dict) else None
        if weather_info and weather_info.get("group") is not None and weather_info.get("id") is not None:
            g, wid = int(weather_info["group"]), int(weather_info["id"])
            code = (
                "local w = World\n"
                "if not w then return 'ERR:no_world' end\n"
                f"local ok, ret = pcall(function() return w:SetGroupWeather({_lua_num(g)}, {_lua_num(wid)}) end)\n"
                "if not ok or ret == false then return 'ERR:set_failed:' .. tostring(ret) end\n"
                f"local okN, now = pcall(function() return w:GetGroupWeather({_lua_num(g)}) end)\n"
                "return 'OK|now=' .. (okN and tostring(now) or 'ERR')\n"
            )
            try:
                text = await self._ugc(code, "restore_weather")
                if text.startswith("OK"):
                    now = _to_num(_parse_kv(text[3:]).get("now"))
                    ok = now == wid or now is None
                    items["weather"] = {"status": "applied" if ok else "failed", "group": g, "restored": wid, "now": now}
                    if ok:
                        applied_any = True
                    else:
                        problem = True
                        warnings.append(f"还原天气后回读不一致: 期望 {wid} 实际 {now}")
                else:
                    problem = True
                    items["weather"] = {"status": "failed", "group": g, "restored": wid, "detail": text[:200]}
                    warnings.append(f"还原天气失败: {text[:160]}")
            except TestEnvError as exc:
                problem = True
                items["weather"] = {"status": "failed", "detail": exc.message}
                warnings.append(exc.message)
        else:
            items["weather"] = {"status": "skipped", "note": "基线无天气记录"}

        mob = baseline.get("moblock") if isinstance(baseline.get("moblock"), dict) else {}
        if mob.get("backed_up"):
            code = (
                "local w = World\n"
                "if not w then return 'ERR:no_world' end\n"
                "local b = _G.__MWCE_ENV_MOB_BACKUP\n"
                "if type(b) ~= 'table' then return 'ERR:no_backup' end\n"
                "local ok, r = pcall(function() return w:SetWorldCreateMobRule(b) end)\n"
                "if not ok or r == false then return 'ERR:set_failed:' .. tostring(r) end\n"
                "return 'OK'\n"
            )
            try:
                text = await self._ugc(code, "restore_mobs")
                if text.startswith("OK"):
                    items["moblock"] = {"status": "applied", "restored": True}
                    applied_any = True
                else:
                    problem = True
                    items["moblock"] = {"status": "failed", "detail": text[:200]}
                    warnings.append(f"还原刷怪规则失败: {text[:160]}")
            except TestEnvError as exc:
                problem = True
                items["moblock"] = {"status": "failed", "detail": exc.message}
                warnings.append(exc.message)
        else:
            items["moblock"] = {"status": "skipped", "note": "基线无刷怪规则备份"}

        # 只有本次实际冻结过时间才尝试恢复默认流速（无 getter，恢复值为假设）
        state_ctx = (context or {}).get("state") if isinstance(context, dict) else None
        freeze_item = None
        if isinstance(state_ctx, dict):
            its = state_ctx.get("items") if isinstance(state_ctx.get("items"), dict) else state_ctx
            if isinstance(its, dict):
                freeze_item = its.get("time.freeze")
        if isinstance(freeze_item, dict) and str(freeze_item.get("status", "")).startswith("applied"):
            code = (
                "local w = World\n"
                "if not w then return 'ERR:no_world' end\n"
                "local ok, ret = pcall(function() return w:SetTimeVanishingSpeed(1) end)\n"
                "if not ok or ret == false then return 'ERR:set_failed:' .. tostring(ret) end\n"
                "return 'OK'\n"
            )
            try:
                text = await self._ugc(code, "restore_time_speed")
                if text.startswith("OK"):
                    items["time.freeze"] = {"status": "applied_best_effort", "restored_speed": 1}
                    applied_any = True
                    warnings.append("时间流速已尝试设回 1（无读取接口，默认值未验证）")
                else:
                    problem = True
                    items["time.freeze"] = {"status": "failed", "detail": text[:200]}
                    warnings.append(f"恢复时间流速失败: {text[:160]}")
            except TestEnvError as exc:
                problem = True
                items["time.freeze"] = {"status": "failed", "detail": exc.message}
                warnings.append(exc.message)
        else:
            items["time.freeze"] = {"status": "skipped", "note": "本次未冻结时间"}

        # 房间光照备份还原
        code = (
            "local w = World\n"
            "if not w then return 'ERR:no_world' end\n"
            "local bak = _G.__MWCE_ENV_LIGHT_BACKUP\n"
            "if type(bak) ~= 'table' then return 'OK|restored=0|failed=0|none=true' end\n"
            "local restored, failed = 0, 0\n"
            "for _, info in pairs(bak) do\n"
            "  local ok, r = pcall(function() return w:SetLightByPos(info[1], info[2], info[3], info[4]) end)\n"
            "  if ok and r ~= false then restored = restored + 1 else failed = failed + 1 end\n"
            "end\n"
            "_G.__MWCE_ENV_LIGHT_BACKUP = nil\n"
            "return 'OK|restored='..restored..'|failed='..failed..'|none=false'\n"
        )
        try:
            text = await self._ugc(code, "restore_lighting")
            if text.startswith("OK|"):
                kv = _parse_kv(text[3:])
                restored = int(_to_num(kv.get("restored")) or 0)
                failed = int(_to_num(kv.get("failed")) or 0)
                none = str(kv.get("none")).strip().lower() == "true"
                if none:
                    items["lighting"] = {"status": "skipped", "restored": 0, "note": "没有需要还原的房间光照备份"}
                elif failed > 0:
                    problem = True
                    items["lighting"] = {"status": "failed", "restored": restored, "failed": failed}
                    warnings.append(f"还原房间光照有 {failed} 格失败")
                else:
                    items["lighting"] = {"status": "applied", "restored": restored}
                    applied_any = True
            else:
                problem = True
                items["lighting"] = {"status": "failed", "detail": text[:200]}
                warnings.append(f"还原房间光照失败: {text[:160]}")
        except TestEnvError as exc:
            problem = True
            items["lighting"] = {"status": "failed", "detail": exc.message}
            warnings.append(exc.message)

        status = "applied" if applied_any and not problem else ("partial" if applied_any else "noop")
        if problem and not applied_any:
            status = "failed"
        return {"status": status, "items": items, "warnings": warnings}

    async def apply_player_pose(self, context: dict[str, Any] | None = None) -> dict[str, Any]:
        context = context or {}
        player = context.get("player") if isinstance(context.get("player"), dict) else {}
        items: dict[str, Any] = {}
        warnings: list[str] = []
        mode = player.get("input_mode") or "crosshair"
        if mode == "cursor":
            inp = getattr(self.session, "input", None)
            if inp is not None and hasattr(inp, "cursor_release"):
                try:
                    await inp.cursor_release()
                    items["input_mode"] = {"status": "applied", "mode": "cursor"}
                except Exception as exc:
                    items["input_mode"] = {"status": "failed", "mode": "cursor", "detail": str(exc)[:200]}
                    warnings.append(f"切换光标态失败: {str(exc)[:160]}")
            else:
                items["input_mode"] = {"status": "not_applied", "mode": "cursor", "reason": "no_cursor_release"}
                warnings.append("输入通道不支持 cursor_release，光标态未应用")
        else:
            items["input_mode"] = {"status": "assumed", "mode": "crosshair", "note": "保持当前准星态；v0 不做自动捕获"}

        pose_pending = []
        if player.get("yaw") is not None:
            pose_pending.append("yaw")
            items["yaw"] = {"status": "pending_real_game", "value": player.get("yaw")}
        if player.get("pitch") is not None:
            pose_pending.append("pitch")
            items["pitch"] = {"status": "pending_real_game", "value": player.get("pitch")}
        if player.get("look_at_world") is not None:
            pose_pending.append("look_at")
            items["look_at"] = {"status": "pending_real_game", "target_world": player.get("look_at_world")}
        if pose_pending:
            warnings.append(
                "玩家朝向(" + ",".join(pose_pending) + ")需真机鼠标闭环；v0 仅记录声明，未自动对准"
            )
        status = "applied" if items.get("input_mode", {}).get("status") == "applied" and not pose_pending else "partial"
        if not items:
            status = "noop"
        return {"status": status, "items": items, "warnings": warnings}
