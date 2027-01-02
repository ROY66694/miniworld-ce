# -*- coding: utf-8 -*-
"""modgen.py v2 — 迷你世界 1.61（开发3.0）AI 模组生成闭环 CLI.

子命令（用 mwrc 的 venv python 跑）:
  state                              打印当前状态：isEditorMode + 世界上的脚本组件
  list                               列出世界上的脚本组件（uiid / displayName / runEnv / sourceType）
  check    --script F                只做静态检查：ComponentsMgr:CheckCmpCode（语法 + 必须 return table）
  run      --script F --name N ...   建/更新组件 → 挂世界并保存 → 试玩 → 读日志 → 自诊断 → 回编辑器
  heal     --script F --name N ...   run → 诊断 → (自动 fixer 或 人工) → 重试 的自修循环
  delete   --name N | --uiid ID      干净删除一个脚本组件（卸挂 + OnSaveEditData + 删资源索引）
  cleanup  --prefix modgen_          按 displayName 前缀批量删除
  world    info|get|box|set|fill|restore   minidive 世界真值通道：读/写/验证方块（不需要 11460 在线）
  world    get 212 73 800            读一格；box x0 y0 z0 x1 y1 z1 扫区域直方图
  world    set 212 73 800 104        放一格（带 journal，可 restore）；fill 批量填；restore --op OP 还原
  prefab   --action materials [--filter 图片]   列已导入图片 → 材质 id（8_s_xxx）
  prefab   --action create --name N --material 图片4|8_s_xxx|s_xxx   纯 MCP 秒建带材质自定义方块 prefab
  prefab   --action list|tree [--uuid U]
  texture  import --png F             UI 链路：导入 PNG → 新图片资源 → 自定义方块 prefab → 保存（~12.5s）
  modpack  list [--lib all|map]       列模组库（ModPacksDataManager.modPacksData[2]）
  modpack  create --name N --prefab U|名字 [--prefab ...] [--desc S]
                                      直调 modEditorToolInterface:createModForPlayer → data/ugc/mods/<uuid>.mod
  modpack  show --uuid U              包内资源 uuid 列表（GetModResList）
  modpack  delete --uuid U            删模组包（DeleteModPack + 列表刷新 + 删 .mod）
  注：create 会临时给全局 gFunc_copyWritePathFileOrDir 打补丁（本版本它拷文件只建空目录），
      改用能工作的 gFunc_copyPkgFile，否则包里 prefabs/**/<id>.uprefab 是空目录。

关键机制（详见 NOTES.md，逆向 + 实测得来）:
  * 脚本组件必须 run_env=only_run（OnlyRun=1），RunAndEdit(3) 在试玩里不会启动
  * 只驱动 OnStart + OnTick(dt)；OnUpdate 对脚本组件永不触发
  * 运行期错误 / print 都进 ScriptLog DebugCache，read_debug_log(grep=display_name) 读
  * error 条目 level_name=="error"，message 里带 [string "<uiid>"]:<行号>: <原因>
  * 进出试玩：编辑器 fgui "runModel" → 试玩左下角 fgui "m2_EditorBackBtn"
      → 暂停菜单 fgui "m2_btn_editMap" → 回编辑器
  * 状态判据：global lua UGCGetInst("WorldRuleMgr").isEditorMode （true=编辑器 false=试玩）
  * 卸载组件：global lua ComponentsMgr:RemoveComponent(uiid) + WorldRuleMgr:OnSaveEditData()
      + delete_asset(kind=resource, uuid=uiid, confirm=true)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

URL = os.environ.get("MW_MCP_URL", "http://127.0.0.1:11460/mcp")
from mwce_config import default_owid as _cfg_default_owid, OWID_HINT  # noqa: E402
import mwce_trigger  # noqa: E402
DEFAULT_OWID = _cfg_default_owid()   # 0 = 未配置（MWCE_OWID / <PKG>/config.local.json，见 config.example.json）
SCRIPT_TAG = "modgen"


def new_op_id(prefix="modgen"):
    """v1.8.0：生成唯一 operation id（不再依赖 minidive_link/mcp，离线单测和 world 都能直接调用）。"""
    import uuid
    return "%s_%s_%s" % (prefix, time.strftime("%Y%m%d_%H%M%S"), uuid.uuid4().hex[:8])


def log(*a):
    print(*a, file=sys.stderr, flush=True)


# --------------------------------------------------------------------------- #
# transport
# --------------------------------------------------------------------------- #
class ToolError(RuntimeError):
    def __init__(self, tool, code, message):
        super().__init__("%s [%s] %s" % (tool, code, message))
        self.tool = tool
        self.code = code
        self.message = message


class Bridge:
    def __init__(self, session):
        self.s = session

    async def raw(self, name, args, timeout=180.0):
        res = await asyncio.wait_for(self.s.call_tool(name, args), timeout=timeout)
        texts = [getattr(c, "text", None) for c in res.content]
        texts = [t for t in texts if t is not None]
        sc = getattr(res, "structuredContent", None)
        return bool(res.isError), "\n".join(texts), sc

    async def call(self, name, args):
        err, text, sc = await self.raw(name, args)
        if err:
            raise ToolError(name, "TOOL_ERROR", (text or "")[:900])
        if isinstance(sc, dict):
            if sc.get("success") is False:
                e = sc.get("error") or {}
                raise ToolError(name, e.get("code") or "ERROR",
                                e.get("message") or json.dumps(sc, ensure_ascii=False)[:600])
            if "result" in sc:
                return sc["result"]
            return sc
        try:
            return json.loads(text)
        except Exception:
            return {"_text": text}

    async def fgui(self, **kw):
        return await self.call("fgui", kw)

    async def lua(self, code):
        """exec_lua mode=global → returns 的字符串拼接"""
        r = await self.call("exec_lua", {"mode": "global", "code": code, "confirm": True})
        returns = r.get("returns") or []
        return "\n".join("" if x is None else str(x) for x in returns)

    async def ugc(self, code, name="modgen"):
        """exec_lua mode=ugc → UGC 脚本沙箱（Player:OpenUIView 之类 UGC API 要在这一层调）"""
        return await self.call("exec_lua", {"mode": "ugc", "code": code, "name": name})


def lua_str(s):
    """把 python 字符串编成 Lua 5.1 双引号字面量。"""
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif o < 32:
            out.append("\\%03d" % o)
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def lua_lit(v):
    """python 值 → Lua 表字面量（dict/list/str/int/float/bool/None）。"""
    if v is None:
        return "nil"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return lua_str(v)
    if isinstance(v, list):
        return "{" + ",".join(lua_lit(x) for x in v) + "}"
    if isinstance(v, dict):
        return "{" + ",".join("[%s]=%s" % (lua_str(str(k)), lua_lit(x)) for k, x in v.items()) + "}"
    return lua_str(str(v))


# --------------------------------------------------------------------------- #
# global-lua probes
# --------------------------------------------------------------------------- #
LUA_STATE = r'''
local w = UGCGetInst("WorldRuleMgr")
if not w then return "nil" end
local ok, v = pcall(function() return w.isEditorMode end)
if not ok then return "err:" .. tostring(v) end
return tostring(v)
'''

# 列「所有用户脚本/触发器组件」= ComponentsMgr.scriptInfo 里 isCanRemove==true（或 id 是 c/s+长数字）的条目。
# 第 6 列 attached：1=挂在世界对象上（世界组件）；0=不挂世界（界面脚本/ScriptDev 组件，例如 UI 工程侧「界面组件1」）。
# 坑（2026-12-27）：旧版只遍历 w.objects[1].components → UI 侧脚本组件（界面脚本）根本列不出来。
LUA_LIST = r'''
local w = UGCGetInst("WorldRuleMgr")
local cm = UGCGetInst("ComponentsMgr")
local o = w and w.objects and w.objects[1]
local att = (o and o.components) or {}
local rows = {}
for k, info in pairs((cm and cm.scriptInfo) or {}) do
  if type(info) == "table" then
    local id = tostring(k)
    local st = tostring(info.sourceType or "")
    if (st == "101" or st == "102") and (info.isCanRemove == true or id:match("^[cs]%d%d%d%d%d%d%d%d")) then
      rows[#rows + 1] = table.concat({
        id,
        tostring(info.displayName or ""),
        tostring(info.runEnv or ""),
        st,
        tostring(info.isCanRemove),
        (att[id] ~= nil or att[k] ~= nil) and "1" or "0",
      }, "\t")
    end
  end
end
table.sort(rows)
return table.concat(rows, "\n")
'''

LUA_CHECK = r'''
local cm = UGCGetInst("ComponentsMgr")
local code = %s
local ok, res = cm:CheckCmpCode(code)
if ok then return "OK" end
return "ERR\t" .. tostring(res)
'''

LUA_REMOVE = r'''
local id = %s
local w = UGCGetInst("WorldRuleMgr")
local cm = UGCGetInst("ComponentsMgr")
local ok1, r1 = pcall(function() return cm:RemoveComponent(id) end)
local o = w and w.objects and w.objects[1]
if o and o.components then o.components[id] = nil end
local ok2, r2 = pcall(function() return w:OnSaveEditData() end)
return "RemoveComponent=" .. tostring(ok1) .. " " .. tostring(r1) .. " | save=" .. tostring(ok2)
'''

# 把任意已创建的组件（含 trigger，s 开头）挂到世界节点并保存。
# 官方 create_script_component 的 attach_to_world 实现在
#   luascript.ugc.mcp.tools.ComponentAssetTools -> CreateComponent(upvalue 12 = AttachScriptToWorld)
# 这里沿 upvalue 链取出同一个 AttachScriptToWorld 直接调用（实测对 trigger uiid 也有效）。
LUA_ATTACH = r'''
local id = %s
local okm, m = pcall(require, "luascript.ugc.mcp.tools.ComponentAssetTools")
if not okm or type(m) ~= "table" then return "ERR\trequire: " .. tostring(m) end
local run = m.create_script_component and m.create_script_component.run
if type(run) ~= "function" then return "ERR\tno create_script_component.run" end
local okc, _upname, cc = pcall(debug.getupvalue, run, 1)
if not okc or type(cc) ~= "function" then return "ERR\tno CreateComponent upvalue" end
local att
for i = 1, 24 do
  local n, v = debug.getupvalue(cc, i)
  if n == nil then break end
  if n == "AttachScriptToWorld" then att = v break end
end
if type(att) ~= "function" then return "ERR\tAttachScriptToWorld not found" end
local ok, r = pcall(att, id)
if not ok then return "ERR\t" .. tostring(r) end
if type(r) ~= "table" then return "OK\t" .. tostring(r) end
local bits = {}
for k, v in pairs(r) do bits[#bits + 1] = tostring(k) .. "=" .. tostring(v) end
table.sort(bits)
return "OK\t" .. table.concat(bits, " ")
'''


LUA_OPEN_VC = r'''
local uiid = %s
local vc = GetInst("VisualCodeInterface")
if not vc then return "ERR\tno VisualCodeInterface" end
local ok, err = pcall(function()
  vc:OpenVisualCode({fromId=1, actorType=1003, sourceType=102, uiid=uiid, callback=function() end})
end)
if not ok then return "ERR\t" .. tostring(err) end
return "OK"
'''

LUA_SAVE_WS = r'''
local wm = GetInst("VCWorkSpaceMgr")
local mw = wm and wm.MainWorkspace
if type(mw) ~= "table" then return "ERR\tno mw" end
mw.modifyTime = os.time()
local ok, err = pcall(function() return wm:SaveMainWorkspace() end)
return "OK\tsave=" .. tostring(ok) .. "\t" .. tostring(err):sub(1, 120)
'''

# 触发器构建：spec = {event={id,args}, actions={{id,args}...}}
# 完全按 NOTES.md「触发器数据层打通」验证过的流程：
#   VCWorkSpaceMgr.MainWorkspace → cls:new()+InitFromTable 造块 → nextBlock 串链 → arg.value/valuetype → SaveMainWorkspace
LUA_TRIGGER_BUILD = r'''
local spec = __SPEC__
local wm = GetInst("VCWorkSpaceMgr")
local dm = GetInst("VisualCodeDataManager")
local bm = GetInst("VCBlockMgr")
local mw = wm and wm.MainWorkspace
if type(mw) ~= "table" or type(mw.blockDB) ~= "table" then return "ERR\tMainWorkspace 未加载" end

-- 空触发器组件的 workspace 里一个方块都没有，不能从 blockDB 里取样；直接向 workspace 要一个 VCBlock 实例取类。
local okp, probe = pcall(function() return mw:NewBlock() end)
local cls = okp and type(probe) == "table" and getmetatable(probe) and getmetatable(probe).__index or nil
if type(cls) ~= "table" then
  return "ERR\t拿不到 VCBlock 类（mw:NewBlock 失败: " .. tostring(probe) .. "）"
end

local used = {}
for k in pairs(mw.blockDB) do used[tostring(k)] = true end
local base = tostring(os.time())
local seq = 0
local function newid()
  while true do
    seq = seq + 1
    local id = "v" .. base .. string.format("%05d", 52000 + seq)
    if not used[id] then used[id] = true return id end
  end
end

local function build_block(defId, argspec)
  local def = dm:GetBlockDef(defId)
  if type(def) ~= "table" then return nil, "no def " .. tostring(defId) end
  local bid = newid()
  local msgs = {}
  for _, m in ipairs(def.messages or {}) do
    local nm = { msg = m.msg }
    if m.args then
      nm.args = {}
      for _, a in ipairs(m.args) do
        local na = {
          id = newid(), parentId = bid, type = a.type, leftorright = a.leftorright or 1,
          switch = true, messages = {}, arrange = {}, comments = {}, paramid = a.paramid,
        }
        if a.check then na.check = a.check end
        if a.checktype then na.checktype = a.checktype end
        if a.enumid then na.enumid = a.enumid end
        if a.valuetype then na.valuetype = a.valuetype end
        nm.args[#nm.args + 1] = na
      end
    end
    msgs[#msgs + 1] = nm
  end
  local tbl = {
    ID = def.ID, name = def.name, type = def.type, blockType = def.blockType, Type = def.Type,
    LeftRightSign = def.LeftRightSign or 0, switch = true, arrange = {}, comments = {}, extraParam = {},
    id = bid, x = 0, y = 0, messages = msgs,
  }
  if def.type == "EVENT" then
    tbl.eventName = def.eventName or ""
    tbl.Icon = def.Icon
    tbl.nextStatement = def.nextStatement or "Input"
    tbl.preStatement = def.preStatement or "Null"
    if def.UISetName then tbl.extraParam = { ["1"] = def.UISetName } end
  else
    tbl.actionName = def.actionName
  end
  local nb = cls:new()
  nb.workspace = mw
  local ok, err = pcall(function() return nb:InitFromTable(tbl) end)
  if not ok then return nil, "InitFromTable: " .. tostring(err) end
  if argspec then
    local args = nb.messages and nb.messages[1] and nb.messages[1].args
    if args then
      for _, a in ipairs(args) do
        local v = argspec[tostring(a.paramid)]
        if v == nil then v = argspec[a.paramid] end
        if v ~= nil then
          a.value = v
          if type(v) == "string" then a.valuetype = a.valuetype or 1
          elseif type(v) == "number" then a.valuetype = a.valuetype or 2 end
        end
      end
    end
  end
  return nb
end

-- 清空旧内容（事件块、动作块、参数块全部重建）
mw.blockDB = {}
mw.topBlockDB = {}
mw.arrange = { eventTopBlocks = {}, normalTopBlocks = {}, scale = 1, alreadyArrange = true }

local ev, err = build_block(spec.event.id, spec.event.args)
if not ev then return "ERR\tevent: " .. tostring(err) end
mw.blockDB[ev.id] = ev
for _, m in ipairs(ev.messages or {}) do for _, a in ipairs(m.args or {}) do mw.blockDB[a.id] = a end end
mw.topBlockDB[ev.id] = ev
mw.arrange.eventTopBlocks = { ev.id }

local prev = ev
local ids = {}
for _, act in ipairs(spec.actions or {}) do
  local b, err2 = build_block(act.id, act.args)
  if not b then return "ERR\taction: " .. tostring(err2) end
  mw.blockDB[b.id] = b
  for _, m in ipairs(b.messages or {}) do for _, a in ipairs(m.args or {}) do mw.blockDB[a.id] = a end end
  prev.nextBlock = b
  prev = b
  ids[#ids + 1] = b.id
end

local ok, err3 = pcall(function() return wm:SaveMainWorkspace() end)
if not ok then return "ERR\tsave: " .. tostring(err3) end

-- 读回验证
local path = wm.curParam and wm.curParam.wsPath
local flen, hasId = -1, false
if path then
  local ok4, txt = pcall(function() return bm:ReadFile(path) end)
  if ok4 and type(txt) == "string" then
    flen = #txt
    hasId = txt:find(ev.id, 1, true) ~= nil
  end
end
return "OK\tevent=" .. ev.id .. "\tactions=" .. table.concat(ids, ",") .. "\tfileLen=" .. tostring(flen) .. "\thasEventId=" .. tostring(hasId)
'''


async def get_state(b):
    try:
        return (await b.lua(LUA_STATE) or "").strip()
    except ToolError as e:
        return "err:" + e.message[:120]


async def list_components(b):
    txt = await b.lua(LUA_LIST) or ""
    rows = []
    for line in txt.splitlines():
        parts = line.split("\t")
        if len(parts) >= 5 and parts[0][:1] in ("c", "s") and parts[0][1:].isdigit():
            st = parts[3]
            attached = (len(parts) > 5 and parts[5] == "1")
            rows.append({
                "uiid": parts[0],
                "display_name": parts[1],
                "run_env": parts[2],
                "source_type": st,
                "kind": "trigger" if st == "102" else "script",
                "can_remove": parts[4],
                "attached": attached,
                "scope": "world" if attached else "ui",
            })
    # 挂世界的排前面（cmd_trigger / heal 之类按顺序取第一个时优先世界组件）
    rows.sort(key=lambda r: (0 if r.get("attached") else 1, r["uiid"]))
    return rows


async def check_code(b, code):
    out = (await b.lua(LUA_CHECK % lua_str(code)) or "").strip()
    if out.startswith("OK"):
        return {"ok": True, "message": ""}
    if out.startswith("ERR\t"):
        return {"ok": False, "message": out.split("\t", 1)[1] if "\t" in out else out}
    if out.startswith("ERR"):
        return {"ok": False, "message": out[3:].strip()}
    return {"ok": False, "message": out or "(empty CheckCmpCode response)"}


# --------------------------------------------------------------------------- #
# 静态检查（Python 侧，不碰游戏）：专抓「不报语法错、但运行时静默失败」的写法
# --------------------------------------------------------------------------- #
def _lua_blank_comments_strings(code):
    """把 Lua 源码里的注释/字符串替换成等长空白（保留换行），方便按正则扫「代码」而不是注释里的示例。"""
    out = list(code)
    n = len(code)
    i = 0

    def blank(a, b):
        for k in range(a, min(b, n)):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        c = code[i]
        # 长注释/长字符串 --[[ ... ]] / [[ ... ]] / [==[ ... ]==]
        if c == "-" and code.startswith("--", i):
            m = re.match(r"--\[(=*)\[", code[i:])
            if m:
                eq = m.group(1)
                end = code.find("]" + eq + "]", i + len(m.group(0)))
                end = n if end < 0 else end + len(eq) + 2
                blank(i, end)
                i = end
                continue
            j = code.find("\n", i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
            continue
        m = re.match(r"\[(=*)\[", code[i:])
        if m:
            eq = m.group(1)
            end = code.find("]" + eq + "]", i + len(m.group(0)))
            end = n if end < 0 else end + len(eq) + 2
            blank(i, end)
            i = end
            continue
        if c in ("'", '"'):
            q = c
            j = i + 1
            while j < n:
                if code[j] == "\\":
                    j += 2
                    continue
                if code[j] == q or code[j] == "\n":
                    j += 1
                    break
                j += 1
            blank(i, j)
            i = j
            continue
        i += 1
    return "".join(out)


_SCRIPT_METHOD_DEF_RE = re.compile(r"\bfunction\s+Script\s*[:.]\s*([A-Za-z_]\w*)\s*\(")
_SCRIPT_FIELD_DEF_RE = re.compile(r"\bScript\s*\.\s*([A-Za-z_]\w*)\s*=(?!=)")
_SCRIPT_CALL_RE = re.compile(r"(?<![\w.:])Script\s*:\s*([A-Za-z_]\w*)\s*\(")
_COMPONENT_API = {
    "PushCustomEvent", "AddCustomEvent", "AddTriggerEvent", "RemoveTriggerEvent",
    "DoTaskInTime", "DoPeriodicTask", "OpenUIView", "HideUIView",
}


def static_check_lua(code):
    """Lua 源码静态检查（返回 issues 列表，每条 {severity, line, rule, message, hint}）。

    规则（来自 2026-12-27 真实踩坑）：
      * script-method-on-Script：`Script:Foo(...)` —— Script 是组件「定义表」，不是运行实例；
        在它身上调 PushCustomEvent / AddCustomEvent 等组件方法不报错但**静默无效**（外面套 pcall 更是一点提示都没有）。
        正确写法：OnStart 里 `live = self`（self 才是运行实例），之后 `live:Foo(...)` / `self:Foo(...)`。
      * pcall-swallow：把 `Script:Foo()` 包在 pcall 里 → 额外提醒「pcall 会吞错」。
      * custom-event-no-live：用了 PushCustomEvent/AddCustomEvent 却没有 `live = self` 保存实例 → 提醒。
    """
    issues = []
    if not code:
        return issues
    masked = _lua_blank_comments_strings(code)
    lines = code.splitlines()

    def line_of(pos):
        return code.count("\n", 0, pos) + 1

    defined = set(_SCRIPT_METHOD_DEF_RE.findall(masked)) | set(_SCRIPT_FIELD_DEF_RE.findall(masked))
    for m in _SCRIPT_CALL_RE.finditer(masked):
        name = m.group(1)
        if name in defined:
            continue      # 文件里自己定义的 Script:Name 方法，正常调用
        ln = line_of(m.start())
        src_line = lines[ln - 1].strip() if 0 < ln <= len(lines) else ""
        in_pcall = "pcall" in src_line or ("pcall" in (lines[ln - 2] if ln >= 2 else ""))
        hint = ("改法：`local live = nil` → `function Script:OnStart() live = self ... end` → "
                "之后一律 `live:%s(...)`（self 才是运行实例；Script 表只是定义）。" % name)
        if name in _COMPONENT_API:
            hint += " 外面套 pcall 也救不了：失败是静默的，连错误都收不到。"
        issues.append({
            "severity": "error", "line": ln, "rule": "script-method-on-Script",
            "message": "第 %d 行：`Script:%s(...)` —— 不能对 Script 表调用组件方法（静默失败）" % (ln, name),
            "hint": hint, "code": src_line[:200],
            "in_pcall": bool(in_pcall),
        })
    if re.search(r"\bPushCustomEvent\b|\bAddCustomEvent\b", masked):
        if not re.search(r"\b\w+\s*=\s*self\b", masked) and "Script:OnStart" in masked:
            issues.append({
                "severity": "warning", "line": 0, "rule": "custom-event-no-live",
                "message": "代码里用了跨组件自定义事件，但没有在 OnStart 里把 self 存起来（如 `live = self`）",
                "hint": "OnStart 外/普通函数里发事件只能拿到定义表 Script，必须 `live = self` 再用 `live:PushCustomEvent(...)`。",
            })
    return issues


# --------------------------------------------------------------------------- #
# fgui helpers
# --------------------------------------------------------------------------- #
def _match_score(m):
    s = 0
    if m.get("visible"):
        s += 2
    if m.get("touchable"):
        s += 2
    if m.get("click_ref") and m.get("click_ref") == m.get("ref"):
        s += 1
    np = (m.get("name_path") or "")
    if "guide" in np.lower():
        s -= 5
    return s


async def click_node(b, name, quiet=False):
    """find a FGUI node by name and click that node itself (by ref). Returns path or None."""
    try:
        d = await b.fgui(action="find", name=name, limit=20)
    except ToolError:
        if quiet:
            return None
        raise
    ms = d.get("matches") or []
    if not ms:
        return None
    m = sorted(ms, key=_match_score, reverse=True)[0]
    tgt = {"ref": m.get("ref"), "path": m.get("path")}
    try:
        await b.fgui(action="act", op="click", target=tgt)
    except ToolError as e:
        if quiet:
            return None
        raise
    return m.get("path")


async def ensure_editor(b, timeout=60.0):
    """保证处于编辑器（isEditorMode=true）。返回 (ok, steps)."""
    steps = []
    deadline = time.time() + timeout
    last_click = 0.0
    while time.time() < deadline:
        st = await get_state(b)
        if st == "true":
            return True, steps
        if st == "nil":
            await asyncio.sleep(0.8)
            continue
        # 试玩中 (false) 或未知：若暂停菜单的「编辑地图」在 → 点它；否则点左下角返回 → 打开暂停菜单
        if time.time() - last_click >= 2.5:
            last_click = time.time()
            p = await click_node(b, "m2_btn_editMap", quiet=True)
            if p:
                steps.append("clicked m2_btn_editMap (%s)" % p)
            else:
                p = await click_node(b, "m2_EditorBackBtn", quiet=True)
                if p:
                    steps.append("clicked m2_EditorBackBtn (%s)" % p)
        await asyncio.sleep(0.5)
    return False, steps


# --------------------------------------------------------------------------- #
# debug-log helpers
# --------------------------------------------------------------------------- #
ERR_RE = re.compile(r'\[string "(?P<chunk>[^"]*)"\]:(?P<line>\d+):\s*(?P<msg>[^\n]*)')


# Lua print/log 多参时尾巴常挂 ",nil,nil"（log("[我的界面/组件]...") 就变成 "[我的界面/组件]...,nil,nil"）→ 只去尾部的 nil 噪声
_NIL_TAIL_RE = re.compile(r"(?:\s*[,\t]\s*nil)+\s*$")


def clean_log_msg(msg):
    return _NIL_TAIL_RE.sub("", msg or "")


_MSG_TS_RE = re.compile(r"[\[(](\d{1,2}):(\d{2}):(\d{2})(?:\.(\d{1,3}))?[\])]")


def msg_ts_seconds(raw):
    """从脚本日志消息里的 [(HH:MM:SS.mmm)] 抠出「当日秒数」(float)；抠不到返回 None。
    P1-4：游戏 read_debug_log 返回的脚本条目没有 timestamp（table.sort 当 0 排 → 组间乱序），
    时间戳只藏在消息文本里，客户端只能靠它把日志排回真实时间顺序。"""
    m = _MSG_TS_RE.search(raw or "")
    if not m:
        return None
    try:
        h, mi, s = int(m.group(1)), int(m.group(2)), int(m.group(3))
        ms = int((m.group(4) or "0").ljust(3, "0"))
        return h * 3600 + mi * 60 + s + ms / 1000.0
    except Exception:
        return None


def flatten_log(lg):
    """把 read_debug_log 的分组结果摊平成条目列表，并按时间升序排好（P1-3/4）。

    排序键：消息里带 [(HH:MM:SS.mmm)] 的按时间戳升序；没有时间戳的（触发器组等）排在后面保持原顺序。
    """
    flat = []
    for g in (lg.get("entries") or []):
        for e in (g.get("entries") or []):
            raw = e.get("message") or ""
            flat.append({
                "level": e.get("level"),
                "level_name": e.get("level_name") or "",
                "message": clean_log_msg(raw),
                "raw_message": raw,
                "param": e.get("param"),
                "defid": e.get("defid"),
                "cmp_name": g.get("cmp_name"),
                "cmpid": g.get("cmpid"),
                "script_type": g.get("script_type"),
                "ts": msg_ts_seconds(raw),
                "group_timestamp": g.get("timestamp"),
            })
    # stable sort：有时间戳的在前按 ts 升序；没时间戳的保持原顺序垫后
    flat.sort(key=lambda x: (0, x["ts"]) if x.get("ts") is not None else (1, 0.0))
    return flat


def entry_matches_component(e, display_names=(), cmp_ids=()):
    """日志条目是否属于指定组件：cmpid 命中 或 cmp_name 命中。"""
    cid = str(e.get("cmpid") or "")
    if cid and cid in cmp_ids:
        return True
    nm = (e.get("cmp_name") or "")
    if nm and nm in display_names:
        return True
    return False


def is_system_script_entry(e):
    """脚本组件 print 的日志在 read_debug_log 里归到 `cmp_name=cmpid="system"` 组（script_type=script）。
    这一组没有组件 id 可分辨来源，只能靠消息里的标记（display_name / name / --log-tag）。"""
    if str(e.get("cmpid") or "") != "system" and str(e.get("cmp_name") or "") != "system":
        return False
    st = str(e.get("script_type") or "").lower()
    return (not st) or st == "script"


def entry_matches_tag(e, tags):
    """消息里含任一标记（大小写不敏感子串）。"""
    msg = (e.get("message") or "").lower()
    return any(t and t.lower() in msg for t in tags)


def pick_component_entries(all_entries, display_name, cmp_ids=(), log_tags=()):
    """从全量日志里挑出属于本组件的条目（纯函数，便于单测）。

    1) 组件 id 命中 或 cmp_name==display_name（触发器组件）；
    2) 脚本组件 print 在 system 组：按 log_tags（display_name/name/--log-tag）大小写不敏感匹配；
    3) 兜底：全量日志里消息含 display_name 的条目。
    """
    cmp_ids = set(str(x) for x in (cmp_ids or []) if x)
    mine = [e for e in all_entries if entry_matches_component(e, (display_name,), cmp_ids)]
    if not mine and log_tags:
        sys_entries = [e for e in all_entries if is_system_script_entry(e)]
        marked = [e for e in sys_entries if entry_matches_tag(e, log_tags)]
        if marked:
            mine = marked
    if not mine and display_name:
        # 兜底：个别版本 cmp_name 与 displayName 对不上 → 退回老的「message 里含 displayName」判定
        mine = [e for e in all_entries if display_name.lower() in (e.get("message") or "").lower()]
    return mine


def entry_text(e):
    """触发器日志的 message 是模板（输出%1%2），实际值在 param —— 拼在一起用于 expects 匹配。"""
    s = e.get("message") or ""
    p = e.get("param")
    if p is not None:
        try:
            s += " " + json.dumps(p, ensure_ascii=False)
        except Exception:
            s += " " + str(p)
    return s


def is_error_entry(e):
    return (e.get("level") or 0) >= 3 or (e.get("level_name") or "").lower() == "error"


def parse_error_msg(msg):
    m = ERR_RE.search(msg or "")
    if m:
        return {"chunk": m.group("chunk"), "line": int(m.group("line")), "message": m.group("msg").strip()}
    return {"message": (msg or "").strip()[:500]}


def error_hints(msg):
    m = (msg or "").lower()
    hints = []
    if "attempt to index" in m:
        hints.append("对 nil 取了字段/下标：确认该变量已赋值；编辑器侧 API 在脚本组件的 UGC 环境里常常不存在(返回 nil)。")
        hints.append("用 if x then ... end 包一层，或先 print(tostring(x)) 看看它是什么。")
    elif "attempt to call" in m:
        hints.append("调用了 nil/非函数值：检查拼写；确认该 API 在 UGC 沙箱里可用。")
    elif "attempt to compare" in m:
        hints.append("比较了不兼容类型（nil 与 number？）——先 tonumber() 或判空。")
    elif "attempt to perform arithmetic" in m:
        hints.append("算术运算遇到 nil/非数字——先 tonumber(x) or 0。")
    elif "attempt to concatenate" in m:
        hints.append("字符串拼接遇到 nil/table——用 tostring()。")
    elif "expected" in m or "unexpected symbol" in m or "near" in m:
        hints.append("语法错误：看 line 附近括号/end/引号是否配对。")
    elif "stack overflow" in m:
        hints.append("递归过深/死循环。")
    return hints


def build_diagnosis(entries, expects, last_timeout):
    errors = [e for e in entries if is_error_entry(e)]
    if errors:
        info = parse_error_msg(errors[0]["message"])
        return {
            "phase": "runtime",
            "line": info.get("line"),
            "message": info.get("message"),
            "errors": [parse_error_msg(e["message"]) for e in errors],
            "hints": error_hints(info.get("message") or ""),
        }
    if not entries:
        return {
            "phase": "no_output",
            "message": "等了 %ss 没抓到该组件的任何日志：OnStart 可能没被调用。" % last_timeout,
            "hints": [
                "确认 openFnArgs 有 OnStart = true；",
                "确认 runEnv == 1 (only_run)；",
                "脚本组件的 print 日志会被游戏归到 cmp_name=cmpid=\"system\" 组（没有组件 id）：按 display_name / name 做大小写不敏感匹配；"
                "print 里不含名字时，给 run 加 --log-tag <print 里的固定标记>（如 --log-tag MWTEST）。",
            ],
        }
    joined = "\n".join(e["message"] for e in entries)
    if expects:
        missing = [x for x in expects if x not in joined]
        if missing:
            return {
                "phase": "expect_missing",
                "error_kind": "expect_assertion",
                "message": ("组件已部署并进入试玩，但 --expect 期望的子串没有出现在该组件的 print 日志里"
                            "（注意：Chat:SendSystemMsg 聊天栏消息不会进调试日志）"),
                "missing": missing,
                "got": [e["message"][:300] for e in entries[:30]],
                "hints": [
                    "--expect 只比对调试日志里该组件日志 message 的原文（尾部 ,nil 噪声已自动去掉）；"
                    "Chat:SendSystemMsg 只显示在聊天栏，不会出现在 read_debug_log 里 → 断言要用 print() 或 --log-tag。",
                    "注意全角/半角、空格、大小写。",
                    "建议 print 里带上 displayName 或固定标记（如 print(\"世界组件 BF_MAIN_START_OK\")）："
                    "既方便 --expect，也方便用 read_debug_log(grep=displayName) 单独看某个组件的日志。",
                ],
            }
    return None


async def poll_logs(b, display_name, expects, timeout, cmp_ids=None, settle=0.7, log_tags=None):
    """读「全量」调试日志 → 按组件过滤。

    匹配顺序（P1-10/P1-12 + 1.4.0 真机修）：
      1) 组件 id 命中 或 cmp_name==display_name（触发器组件走这条）；
      2) 脚本组件：游戏把 print 全归到 cmp_name=cmpid="system"、script_type=script 组，
         这组里没有组件 id → 用标记在消息里做大小写不敏感子串匹配
         （display_name、name、--log-tag 都算；如 mwtest 打印的 "[MWTEST] …"）；
      3) 老兜底：全量日志里消息含 display_name 的条目。
    返回 (mine, all_entries)。
    """
    cmp_ids = set(str(x) for x in (cmp_ids or []) if x)
    tags = [t for t in (log_tags or []) if t]
    deadline = time.time() + timeout
    mine, all_entries = [], []
    satisfied = False
    first_hit = None
    while True:
        lg = await b.call("read_debug_log", {"limit": 500})
        all_entries = flatten_log(lg)
        mine = pick_component_entries(all_entries, display_name, cmp_ids, tags)
        errors = [e for e in mine if is_error_entry(e)]
        joined = "\n".join(e["message"] for e in mine)
        satisfied = all(x in joined for x in expects) if expects else bool(mine)
        if errors:
            break
        if satisfied:
            if first_hit is None:
                first_hit = time.time()
            if time.time() - first_hit >= settle:
                break
        if time.time() >= deadline:
            break
        await asyncio.sleep(0.5)
    return mine, all_entries


# --------------------------------------------------------------------------- #
# 调 mwctl（窗口/光标/键盘）+ 打开 UI 的小工具（P1-8/9/11、P2-13 用）
# --------------------------------------------------------------------------- #
def _mwctl_path():
    """找 mwctl.py：仓库布局 <root>/scripts/mwctl.py、开发机布局 <root>/mwctl.py（modgen 的上一级），以及 cwd 下。"""
    here = os.path.dirname(os.path.abspath(__file__))
    cwd = os.getcwd()
    for c in (os.path.join(here, "..", "scripts", "mwctl.py"),
              os.path.join(here, "..", "mwctl.py"),
              os.path.join(here, "mwctl.py"),
              os.path.join(here, "scripts", "mwctl.py"),
              os.path.join(cwd, "mwctl.py"),
              os.path.join(cwd, "scripts", "mwctl.py")):
        c = os.path.normpath(c)
        if os.path.exists(c):
            return c
    return None


_MWCTL_PY = None


def _mwctl_python():
    """mwctl 需要 PIL：优先用 PATH 里带 PIL 的 python（mwrc 的 venv 里没有 PIL），退回 sys.executable。"""
    global _MWCTL_PY
    if _MWCTL_PY:
        return _MWCTL_PY
    cands = []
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


def _mwctl(*argv, quiet=False, timeout=40):
    """跑一次 scripts/mwctl.py 子命令，返回 (ok, stdout 文本)。vdesk 在跑时 mwctl 会自己转发进子会话。"""
    exe = _mwctl_path()
    if not exe:
        return False, "mwctl.py not found"
    try:
        r = subprocess.run([_mwctl_python(), "-X", "utf8", exe] + [str(a) for a in argv],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
        out = (r.stdout or "").strip()
        err = (r.stderr or "").strip()
        # rc==0 时只要 stdout（stderr 是会话降级警告之类的噪声）；失败才把 stderr 拼上
        blob = (out if (r.returncode == 0 and out) else (out + ("\n" + err if err else "")).strip()).strip()
        if r.returncode != 0 and not quiet:
            log("[mwctl %s] rc=%s %s" % (" ".join(map(str, argv)), r.returncode, blob[:300]))
        return r.returncode == 0, (blob[-200:] if blob else "")
    except Exception as exc:
        if not quiet:
            log("[mwctl %s] 异常: %s" % (" ".join(map(str, argv)), exc))
        return False, "mwctl error: %s" % str(exc)[:120]


def _mwctl_full(*argv, timeout=60):
    """v1.7.0：跑 mwctl 并返回完整 (rc, stdout, stderr)——不截断，供 play.shot 等需要结构化输出用。"""
    exe = _mwctl_path()
    if not exe:
        return 127, "", "mwctl.py not found"
    try:
        r = subprocess.run([_mwctl_python(), "-X", "utf8", exe] + [str(a) for a in argv],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
        return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
    except Exception as exc:
        return 1, "", "mwctl error: %s" % exc


def _parse_json_output(text):
    """从 mwctl --json 的输出里取 JSON 对象（容忍前面有会话/告警文本行；取最后一个可解析对象）。"""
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
    last = None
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


def _play_shot_payload(tag, ok, data, err):
    """v1.7.0：把 mwctl snap --json 的结果转成 play.shot 的结构化字段（纯函数，不截断路径）。"""
    shot = {"ok": bool(ok), "tag": tag}
    if isinstance(data, dict):
        shot["path"] = data.get("path")
        shot["width"] = data.get("width", data.get("w"))
        shot["height"] = data.get("height", data.get("h"))
        shot["foreground"] = data.get("window_foreground", data.get("foreground"))
        shot["frame_age_ms"] = data.get("frame_age_ms")
        if data.get("captured_at") is not None:
            shot["captured_at"] = data.get("captured_at")
        if data.get("error"):
            shot["error"] = data.get("error")
    if (not ok) and not shot.get("error"):
        shot["error"] = (err or "mwctl snap 失败")[:400]
    return shot


def _mwctl_snap_json(tag, timeout=60):
    """v1.7.0：mwctl snap <tag> --json → (ok, data, error)。不截断路径；字段与 mwctl --json 一致。"""
    rc, out, err = _mwctl_full("snap", str(tag), "--json", timeout=timeout)
    data = _parse_json_output(out)
    if rc == 0 and isinstance(data, dict) and data.get("path"):
        return True, data, None
    detail = "\n".join(x for x in (out, err) if x).strip()
    if isinstance(data, dict) and data.get("error"):
        detail = str(data.get("error"))
    return False, data if isinstance(data, dict) else None, detail or ("mwctl snap rc=%s" % rc)


async def open_ui_view(b, uiid, uin=None):
    """试玩中直接给玩家开 UI 工程（exec_lua mode=ugc → Player:OpenUIView）。"""
    code = (
        'local P = Player\n'
        'if not P then return "ERR: Player nil" end\n'
        'local u = %s\n'
        'if u == nil then u = P:GetHostUin() end\n'
        'local ok, r = P:OpenUIView(u, %s)\n'
        'return "OPEN ok=" .. tostring(ok) .. " r=" .. tostring(r) .. " uin=" .. tostring(u)\n'
    ) % (lua_lit(uin) if uin is not None else "nil", lua_str(uiid))
    try:
        res = await b.ugc(code, name="modgen_open_ui")
    except ToolError as e:
        return {"ok": False, "uiid": uiid, "error": e.message[:300]}
    rv = res.get("returns") if isinstance(res, dict) else None
    detail = ""
    if isinstance(rv, list) and rv:
        detail = str(rv[0])
    elif isinstance(rv, str):
        detail = rv
    ok = ("ok=false" not in detail.lower()) and ("ERR" not in detail)
    return {"ok": ok, "uiid": uiid, "detail": detail or json.dumps(res, ensure_ascii=False)[:200]}


def send_chat_text(text, gap=0.35):
    """试玩里用 mwctl 真按键发一条聊天：Enter → 输入 → Enter。返回 (ok, 说明)。"""
    ok1, o1 = _mwctl("key", "enter", quiet=True)
    time.sleep(gap)
    ok2, o2 = _mwctl("type", text, quiet=True)
    time.sleep(gap * 0.7)
    ok3, o3 = _mwctl("key", "enter", quiet=True)
    ok = bool(ok2)
    return ok, ("type=%s | %s" % ("ok" if ok2 else "FAIL", (o2 or o3 or o1 or "")[:120]))


_CHAT_CONTRACT = None


def _chat_contract():
    """加载 tools/chat_contract.py（契约编解码/解析；仓库布局与安装布局都在 <PKG>/tools 下）。"""
    global _CHAT_CONTRACT
    if _CHAT_CONTRACT is not None:
        return _CHAT_CONTRACT
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    for rel in (os.path.join("..", "tools", "chat_contract.py"),
                os.path.join("..", "scripts", "chat_contract.py"),
                "chat_contract.py"):
        p = os.path.normpath(os.path.join(here, rel))
        if os.path.exists(p):
            spec = importlib.util.spec_from_file_location("mwce_chat_contract", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _CHAT_CONTRACT = mod
            return mod
    raise RuntimeError("找不到 chat_contract.py（应在 <PKG>/tools/chat_contract.py）")


async def _read_player_pos_md(timeout=8.0):
    """试玩前记下玩家坐标（minidive）。返回 (pos_list, error_text)。"""
    try:
        from minidive_link import open_minidive

        async def _go():
            async with open_minidive() as md:
                return list(await md.player_pos())

        pos = await asyncio.wait_for(_go(), timeout=timeout)
        return [int(v) for v in pos[:3]], None
    except Exception as e:
        return None, "%s: %s" % (type(e).__name__, str(e)[:200])


async def _set_ugc_player_pos(b, pos):
    """试玩中用 UGC Lua 把玩家放回指定坐标：local u=Player:GetHostUin(); Actor:SetPosition(u,x,y,z)。
    （2026-12-27 实测：Player:GetHostUin()、Actor:SetPosition(u,x,y,z) 在 exec_lua mode=ugc 可用）"""
    x, y, z = [int(round(float(v))) for v in pos[:3]]
    code = (
        'local P = Player\n'
        'if not P then return "ERR: Player nil" end\n'
        'local u = P:GetHostUin()\n'
        'if u == nil then return "ERR: no host uin" end\n'
        'local ok, r = Actor:SetPosition(u, %d, %d, %d)\n'
        'return "SETPOS ok=" .. tostring(ok) .. " r=" .. tostring(r) .. " uin=" .. tostring(u)\n'
    ) % (x, y, z)
    try:
        res = await b.ugc(code, name="modgen_keep_pos")
    except ToolError as e:
        return False, e.message[:300]
    rv = res.get("returns") if isinstance(res, dict) else None
    detail = str(rv[0]) if isinstance(rv, list) and rv else (str(rv) if rv else "")
    ok = ("ERR" not in detail) and ("ok=false" not in detail.lower())
    return ok, detail or json.dumps(res, ensure_ascii=False)[:200]


# --------------------------------------------------------------------------- #
# v1.2.0：瞄准 / 点击方块 —— UGC 实况闭环（读真实朝向 + 准星命中，不靠猜）
#   实测（2026-12-27，试玩态）：Player:GetHostUin()、Actor:GetPosition(u)、
#   Player:GetRayOriginPos(u)、Actor:GetFaceYaw(u)/GetFacePitch(u)、
#   Player:GetAimPos(u)（返回准星命中的方块整数坐标；编辑器态为空）、
#   Block:GetBlockID(x,y,z) 都可用。Actor:SetFaceYaw/Pitch 会被相机覆盖 → 必须 mwctl relmove。
#   朝向约定：yaw=-180 → +Z、yaw=-90 → +X；pitch 正 = 低头。
#   灵敏度非恒定（系统鼠标加速）→ 每轮用实测 Δ角/px 更新增益，闭环直到准星命中。
# --------------------------------------------------------------------------- #
LUA_AIM_STATE = r'''
local okU, u = pcall(function() return Player:GetHostUin() end)
if not okU or u == nil then return "NOUIN" end
local okP, px, py, pz = pcall(function() return Actor:GetPosition(u) end)
if not okP or px == nil then return "ERRPOS:" .. tostring(px) end
local okR, ox, oy, oz = pcall(function() return Player:GetRayOriginPos(u) end)
if not okR or ox == nil then ox, oy, oz = px, py + 1.62, pz end
local okY, yaw = pcall(function() return Actor:GetFaceYaw(u) end)
if not okY or yaw == nil then return "ERRYAW:" .. tostring(yaw) end
local okT, pitch = pcall(function() return Actor:GetFacePitch(u) end)
if not okT or pitch == nil then return "ERRPITCH:" .. tostring(pitch) end
local aim, bid = "nil", ""
local okA, ax, ay, az = pcall(function() return Player:GetAimPos(u) end)
if okA and ax ~= nil and ay ~= nil and az ~= nil then
  ax, ay, az = math.floor(ax), math.floor(ay), math.floor(az)
  aim = tostring(ax) .. "," .. tostring(ay) .. "," .. tostring(az)
  local okB, id = pcall(function() return Block:GetBlockID(ax, ay, az) end)
  if okB and id ~= nil then bid = tostring(id) end
end
return table.concat({
  tostring(u),
  string.format("%.3f,%.3f,%.3f", px, py, pz),
  string.format("%.4f,%.4f,%.4f", ox, oy, oz),
  string.format("%.4f", yaw),
  string.format("%.4f", pitch),
  aim, bid,
}, "|")
'''

# mwctl 设计坐标（1296×759 客户区 + 窗口偏移 8,31）里的客户区中心 = 准星落点
CENTER_DESIGN = (648, 391)


def _wrap180(a):
    return (a + 180.0) % 360.0 - 180.0


def _clampf(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


async def ugc_aim_state(b):
    """读一次 UGC 实况状态 → (state, err)。

    state = {uin, pos[3], eye[3], yaw, pitch, aim[3]|None, aim_block_id}
    编辑器态 Player:GetAimPos 返回空 → aim=None（无法确认准星命中）。
    """
    try:
        res = await b.ugc(LUA_AIM_STATE, name="modgen_aim_state")
    except ToolError as e:
        return None, e.message[:300]
    except Exception as e:
        return None, "%s: %s" % (type(e).__name__, str(e)[:200])
    rv = res.get("returns") if isinstance(res, dict) else None
    if isinstance(rv, list) and rv:
        txt = str(rv[0])
    elif rv is None:
        txt = ""
    else:
        txt = str(rv)
    if not txt:
        return None, "empty returns: " + json.dumps(res, ensure_ascii=False)[:200]
    if txt.startswith("NOUIN"):
        return None, "UGC 里拿不到 Player:GetHostUin()（可能不在试玩态 / 还没进世界）"
    if txt.startswith("ERR"):
        return None, txt[:200]
    p = txt.split("|")
    if len(p) < 6:
        return None, "unexpected: " + txt[:200]
    try:
        pos = [float(x) for x in p[1].split(",")]
        eye = [float(x) for x in p[2].split(",")]
        yaw, pitch = float(p[3]), float(p[4])
        aim = None
        if p[5] != "nil" and "," in p[5]:
            aim = [int(round(float(x))) for x in p[5].split(",")]
    except Exception as e:
        return None, "parse %s: %s" % (e, txt[:160])
    return {"uin": p[0], "pos": pos, "eye": eye, "yaw": yaw, "pitch": pitch,
            "aim": aim, "aim_block_id": ((p[6] or None) if len(p) > 6 else None)}, None


def _aim_errors(st, target_center):
    """按 眼位→方块中心 算目标 yaw/pitch 与当前误差（度）。"""
    ex, ey, ez = target_center
    dx, dy, dz = ex - st["eye"][0], ey - st["eye"][1], ez - st["eye"][2]
    t_yaw = math.degrees(math.atan2(-dx, -dz))            # yaw=-180 → +Z；yaw=-90 → +X
    t_pitch = math.degrees(math.atan2(-dy, math.hypot(dx, dz)))  # pitch 正 = 低头
    return t_yaw, t_pitch, _wrap180(t_yaw - st["yaw"]), t_pitch - st["pitch"], (dx, dy, dz)


async def aim_to_block(b, tx, ty, tz, *, rounds=8, deg_per_px=0.165, steps=8,
                       max_step=160, settle=0.35, dry_run=False, move_to=None):
    """闭环把准星对准方块 (tx,ty,tz)：读 UGC 实况 → 算误差 → mwctl relmove → 读回校正增益，直到
    Player:GetAimPos == 目标方块坐标。返回结果 dict（ok=True 即准星已命中该方块）。
    v1.5.0：可传 move_to=(x,y,z) 先 Actor:SetPosition 传送到无遮挡站位；连续 3 轮被同一邻格挡住就早停并报 blocked_by。"""
    target = [int(tx), int(ty), int(tz)]
    tc = (tx + 0.5, ty + 0.5, tz + 0.5)      # 瞄准方块中心
    out = {"ok": False, "hit": False, "mode": "ugc-closed-loop", "target": target,
           "rounds": 0, "history": [], "hint": None}
    def _note_landing():
        mt = out.get("move_to")
        pl = out.get("player")
        if isinstance(mt, dict) and isinstance(pl, list) and len(pl) >= 3:
            tgt = mt.get("target") or []
            mt["landed_player"] = pl
            if len(tgt) == 3:
                mt["landed_delta"] = [round(pl[i] - tgt[i], 3) for i in range(3)]
                if any(abs(pl[i] - tgt[i]) > 0.01 for i in range(3)):
                    mt["landing_note"] = (
                        "SetPosition 的目标坐标是 target；落地后的实际坐标见 landed_player/player"
                        "（Y 差值 %.3f 通常是重力/碰撞落地，不是传送失败）" % (pl[1] - tgt[1])
                    )
            if out.get("landing_foot_block_id") is not None:
                mt["landed_foot_block_id"] = out.get("landing_foot_block_id")
                mt["landing_foot_block_coords"] = out.get("landing_foot_block_coords")
                mt["landing_foot_note"] = (
                    "落点脚下方块 id=%s（若为火把/非实心方块会挡准星，可换 --move-to/--stand-offset 站位）"
                    % out.get("landing_foot_block_id")
                )

    if move_to is not None:
        okm, detail = await _set_ugc_player_pos(b, move_to)
        out["move_to"] = {
            "target": [int(v) for v in move_to[:3]],
            "requested": [int(v) for v in move_to[:3]],
            "ok": bool(okm), "detail": detail,
            "note": "target 是传给 Actor:SetPosition 的坐标；player_after_setpos=调用后立即读回，"
                    "player=之后瞄准时的物理落地坐标（Y 可能因重力/碰撞低于 target）",
        }
        if not okm:
            out["error"] = "传送到站位 %s 失败: %s" % (list(move_to[:3]), detail)
            out["hint"] = "确认当前在试玩态（Actor:SetPosition 只在试玩里可用）"
            return out
        st_imm, err_imm = await ugc_aim_state(b)
        if st_imm is not None:
            out["player_after_setpos"] = [round(v, 3) for v in st_imm["pos"]]
        elif err_imm:
            out["player_after_setpos_error"] = err_imm[:160]
        await asyncio.sleep(0.6)
    st, err = await ugc_aim_state(b)
    if st is None:
        out["error"] = "读 UGC 状态失败: %s" % err
        out["hint"] = "world aim 需要在「试玩·准星模式」里跑（编辑器态 Player:GetAimPos 为空）"
        return out
    if move_to is not None and "player_after_setpos" not in out:
        out["player_after_setpos"] = [round(v, 3) for v in st["pos"]]
    if move_to is not None:
        try:
            fx = int(math.floor(st["pos"][0]))
            fy = int(math.floor(st["pos"][1])) - 1
            fz = int(math.floor(st["pos"][2]))
            fcode = ('local id = Block:GetBlockID(%d,%d,%d)\n'
                     'if id == nil then return "nil" end\n'
                     'return tostring(id)\n') % (fx, fy, fz)
            fres = await b.ugc(fcode, name="modgen_foot_block")
            frets = fres.get("returns") if isinstance(fres, dict) else None
            fid = str(frets[0]).strip() if isinstance(frets, list) and frets else ""
            if fid and fid != "nil":
                out["landing_foot_block_id"] = fid
                out["landing_foot_block_coords"] = [fx, fy, fz]
        except Exception:
            pass
    gx = gy = float(deg_per_px or 0.165)
    out["deg_per_px"] = [round(gx, 4), round(gy, 4)]
    hist = out["history"]
    max_rounds = max(1, int(rounds or 1))
    max_step = max(8, int(max_step or 160))
    blocked_streak = 0
    blocked_last = None
    for rnd in range(1, max_rounds + 1):
        t_yaw, t_pitch, e_yaw, e_pitch, (dx, dy, dz) = _aim_errors(st, tc)
        rec = {"round": rnd, "yaw": round(st["yaw"], 3), "pitch": round(st["pitch"], 3),
               "err_yaw": round(e_yaw, 3), "err_pitch": round(e_pitch, 3),
               "aim": st["aim"], "aim_block_id": st.get("aim_block_id")}
        out.update({"player": [round(v, 3) for v in st["pos"]],
                    "eye": [round(v, 3) for v in st["eye"]],
                    "yaw": round(st["yaw"], 3), "pitch": round(st["pitch"], 3),
                    "target_yaw": round(t_yaw, 3), "target_pitch": round(t_pitch, 3),
                    "err_yaw": round(e_yaw, 3), "err_pitch": round(e_pitch, 3),
                    "aim_pos": st["aim"], "aim_block_id": st.get("aim_block_id"),
                    "dist": round(math.sqrt(dx * dx + dy * dy + dz * dz), 3),
                    "rounds": rnd})
        _note_landing()
        if st["aim"] == target:
            rec["result"] = "hit"
            hist.append(rec)
            out["ok"] = True
            out["hit"] = True
            out["hint"] = None
            return out
        # v1.5.0：连续被同一邻格挡住 → 早停并给出遮挡物，不再空转 8 轮
        if st["aim"] is not None and isinstance(st["aim"], (list, tuple)) and len(st["aim"]) >= 3:
            cur_blocked = tuple(int(v) for v in st["aim"][:3])
            if cur_blocked == blocked_last:
                blocked_streak += 1
            else:
                blocked_last = cur_blocked
                blocked_streak = 1
            if blocked_streak >= 3:
                rec["result"] = "blocked"
                hist.append(rec)
                out["blocked_by"] = {"coords": list(cur_blocked),
                                     "block_id": st.get("aim_block_id")}
                out["error"] = ("准星连续 %d 轮被方块 %s 遮挡在坐标 %s，到不了目标 %s"
                                % (blocked_streak, st.get("aim_block_id") or "?",
                                   list(cur_blocked), target))
                out["hint"] = ("先用 `modgen world stand <x> <y> <z>` 或给 aim/click-block 加 "
                               "--move-to / --stand-offset 换到无遮挡站位（例如目标上方/侧面一格）")
                return out
        else:
            blocked_streak, blocked_last = 0, None
        # 按当前误差换算像素增量（yaw/pitch 正 → 鼠标往右/往下）
        px = int(round(e_yaw / gx))
        py = int(round(e_pitch / gy))
        px = max(-max_step, min(max_step, px))
        py = max(-max_step, min(max_step, py))
        if px == 0 and abs(e_yaw) > 0.05:
            px = 1 if e_yaw > 0 else -1
        if py == 0 and abs(e_pitch) > 0.05:
            py = 1 if e_pitch > 0 else -1
        rec["px"], rec["py"] = px, py
        if dry_run:
            rec["result"] = "dry-run"
            hist.append(rec)
            out["dry_run"] = True
            out["ok"] = False
            out["hint"] = "dry-run：只读实况并算目标角/第一轮像素，没动鼠标"
            return out
        if st["aim"] is None and abs(e_yaw) <= 1.0 and abs(e_pitch) <= 1.0:
            rec["result"] = "in-tol-no-aimpos"
            hist.append(rec)
            out["error"] = "角度已对准，但 Player:GetAimPos 为空（不在试玩态？），无法确认准星命中"
            out["hint"] = "在编辑器点「试玩」进游戏后再跑（mwctl info 的 state 应为 play）"
            return out
        okm, om = _mwctl("relmove", str(px), str(py), "--steps", str(int(steps or 8)), quiet=True)
        if not okm:
            rec["result"] = "relmove-fail"
            rec["detail"] = (om or "")[:160]
            hist.append(rec)
            out["error"] = "mwctl relmove 失败: %s" % (om or "")[:160]
            out["hint"] = "确认 vdesk 在跑、游戏在子会话里；mwctl info 看 captured 是否 True"
            return out
        time.sleep(max(0.05, float(settle if settle is not None else 0.35)))
        st2, err2 = await ugc_aim_state(b)
        if st2 is None:
            rec["result"] = "readback-fail"
            hist.append(rec)
            out["error"] = "relmove 后读 UGC 状态失败: %s" % err2
            return out
        dyaw = _wrap180(st2["yaw"] - st["yaw"])
        dpitch = st2["pitch"] - st["pitch"]
        rec["dyaw"], rec["dpitch"] = round(dyaw, 3), round(dpitch, 3)
        rec["after_aim"] = st2["aim"]
        # 同号才说明方向对，才更新增益（clamp 0.05~0.8 °/px）
        if abs(px) >= 6 and dyaw * px > 0:
            gx = _clampf(dyaw / px, 0.05, 0.8)
        if abs(py) >= 6 and dpitch * py > 0:
            gy = _clampf(dpitch / py, 0.05, 0.8)
        rec["gain"] = [round(gx, 4), round(gy, 4)]
        hist.append(rec)
        st = st2
        out["deg_per_px"] = [round(gx, 4), round(gy, 4)]
        out["player"] = [round(v, 3) for v in st["pos"]]
        out["eye"] = [round(v, 3) for v in st["eye"]]
        out["yaw"] = round(st["yaw"], 3)
        out["pitch"] = round(st["pitch"], 3)
        out["err_yaw"] = round(_wrap180(t_yaw - st["yaw"]), 3)
        out["err_pitch"] = round(t_pitch - st["pitch"], 3)
        out["aim_pos"] = st["aim"]
        out["aim_block_id"] = st.get("aim_block_id")
        _note_landing()
    # 轮次用完仍未命中
    out["ok"] = False
    out["hit"] = False
    if st["aim"] is None:
        out["error"] = "没拿到 Player:GetAimPos —— 不在试玩态（编辑器里没有准星命中）"
        out["hint"] = "先在编辑器点「试玩」进游戏（mwctl info 的 state 应为 play）；world aim 只在试玩准星模式可用"
    else:
        out["blocked_by"] = {"coords": st["aim"], "block_id": st.get("aim_block_id")}
        out["error"] = ("转了 %d 轮还没命中目标方块（准星现在对着 %s，方块 %s）"
                        % (max_rounds, st["aim"], st.get("aim_block_id") or "?"))
        out["hint"] = ("可能：目标被方块 %s 挡住 / 超出射线距离 / 增益漂移；"
                       "可用 `modgen world stand` 或 --move-to/--stand-offset 换站位，或加大 --rounds/调小 --max-step"
                       % (st.get("aim_block_id") or "?"))
    return out


def _move_to_from_args(args, target):
    """v1.5.0：--move-to 直接给站位；--stand-offset 相对目标方块加偏移；都不给返回 None。"""
    mt = getattr(args, "move_to", None)
    off = getattr(args, "stand_offset", None)
    if mt and off:
        return None, "--move-to 和 --stand-offset 只能给一个"
    if mt:
        return [int(v) for v in mt[:3]], None
    if off:
        return [int(target[i]) + int(off[i]) for i in range(3)], None
    return None, None


async def cmd_world_stand(b, args):
    """v1.5.0：`modgen world stand X Y Z`，试玩中把玩家传送到指定站位（UGC Actor:SetPosition）。"""
    pos = [int(v) for v in args.coords[:3]]
    ok, detail = await _set_ugc_player_pos(b, pos)
    out = {"ok": bool(ok), "via": "ugc", "move_to": pos, "detail": detail}
    if not ok:
        out["error"] = "传送玩家失败: %s" % detail
        out["hint"] = "world stand 只在试玩态可用（编辑器里没有 host 玩家实体）"
        return out
    await asyncio.sleep(0.4)
    st, err = await ugc_aim_state(b)
    if st is not None:
        out["player"] = [round(v, 3) for v in st.get("pos", [])]
        out["player_after_setpos"] = out["player"]
        out["landed_delta"] = [round(out["player"][i] - pos[i], 3) for i in range(min(3, len(out["player"])))]
    elif err:
        out["state_warning"] = err
    return out


async def cmd_world_aim(b, args):
    """`modgen world aim X Y Z`（v1.2.0）：UGC 实况闭环对准方块；v1.5.0 支持 --move-to/--stand-offset。"""
    tx, ty, tz = args.coords
    move_to, merr = _move_to_from_args(args, [tx, ty, tz])
    if merr:
        return {"ok": False, "error": merr}
    out = await aim_to_block(b, tx, ty, tz,
                             rounds=getattr(args, "rounds", 8),
                             deg_per_px=getattr(args, "deg_per_px", 0.165),
                             steps=getattr(args, "steps", 8),
                             max_step=getattr(args, "max_step", 160),
                             settle=getattr(args, "settle", 0.35),
                             dry_run=getattr(args, "dry_run", False),
                             move_to=move_to)
    out["via"] = "ugc"
    return out


async def _with_bridge(fn):
    """v1.8.0：临时开一个 11460 mwrc 会话执行 fn(Bridge)（仅 world 自定义方块/id-map 用）。"""
    async with streamablehttp_client(URL) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await fn(Bridge(session))


def _parse_world_block_probe(txt):
    """解析 global Lua CurWorld:getBlockID/getBlockData 的 'id|data' 返回。"""
    s = str(txt or "").strip()
    if not s or s.startswith("ERR:"):
        return None
    if "|" not in s:
        return None
    sid, sdata = s.split("|", 1)
    sid = sid.strip()
    sdata = sdata.strip()
    if sid in ("", "nil", "false"):
        return None
    try:
        bid = int(sid) if re.fullmatch(r"-?\d+", sid) else sid
    except Exception:
        bid = sid
    try:
        data = int(float(sdata))
    except Exception:
        data = 0
    return {"id": bid, "data": data}


async def world_block_probe(b, x, y, z):
    """只读探测一格方块（global CurWorld，绕过 minidive 静态方块表，支持自定义方块）。"""
    code = (
        'local w = _G.CurWorld\n'
        'if not w then return "ERR:no_world" end\n'
        'local ok1, id = pcall(function() return w:getBlockID(%d,%d,%d) end)\n'
        'local ok2, dt = pcall(function() return w:getBlockData(%d,%d,%d) end)\n'
        'if not ok1 or not ok2 then return "ERR:" .. tostring(id) .. ":" .. tostring(dt) end\n'
        'return tostring(id) .. "|" .. tostring(dt)\n'
    ) % (int(x), int(y), int(z), int(x), int(y), int(z))
    try:
        txt = await b.lua(code)
    except Exception:
        return None
    return _parse_world_block_probe(txt)


def _world_custom_ops_dir():
    env = (os.environ.get("MWCE_WORLD_OPS_DIR") or "").strip()
    if env:
        return env
    base = (os.environ.get("LOCALAPPDATA") or "").strip()
    if base:
        return os.path.join(base, "MWCE", "world_ops")
    return os.path.join(tempfile.gettempdir(), "MWCE", "world_ops")


def _valid_op_id(op):
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", str(op or "")))


def _custom_journal_path(op):
    return os.path.join(_world_custom_ops_dir(), str(op) + ".json")


def _load_custom_journal(op):
    if not _valid_op_id(op):
        return None
    p = _custom_journal_path(op)
    if not os.path.isfile(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            rec = json.load(f)
        if isinstance(rec, dict) and rec.get("engine") == "mwce_custom":
            rec["_journal_path"] = p
            return rec
    except Exception:
        return None
    return None


def _write_custom_journal(rec):
    p = rec.get("_journal_path") or _custom_journal_path(rec["operation_id"])
    os.makedirs(os.path.dirname(p), exist_ok=True)
    rec = dict(rec)
    rec.pop("_journal_path", None)
    rec["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    tmp = p + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rec, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)
    return p


def _custom_lua_rows(rows):
    parts = []
    for r in rows:
        parts.append("{%d,%d,%d,%d,%d,%d,%d}" % (
            int(r["x"]), int(r["y"]), int(r["z"]), int(r["id"]), int(r.get("data", 0)),
            int(r["expected_id"]), int(r.get("expected_data", 0))))
    return "{" + ",".join(parts) + "}"


async def _world_custom_lua_write(b, rows):
    """v1.8.0：绕过 minidive 静态方块表的受控写入（global CurWorld:setBlockAll，带逐格前置校验）。"""
    code = (
        'local w = _G.CurWorld\n'
        'if not w then return "ERR:no_world" end\n'
        'local rows = %s\n'
        'for _, r in ipairs(rows) do\n'
        '  local ok1, id = pcall(function() return w:getBlockID(r[1],r[2],r[3]) end)\n'
        '  local ok2, dt = pcall(function() return w:getBlockData(r[1],r[2],r[3]) end)\n'
        '  if not ok1 or not ok2 or tonumber(id) ~= r[6] or tonumber(dt) ~= r[7] then\n'
        '    return "MISMATCH:" .. r[1] .. "," .. r[2] .. "," .. r[3] .. ":" .. tostring(id) .. "/" .. tostring(dt)\n'
        '  end\n'
        'end\n'
        'for _, r in ipairs(rows) do\n'
        '  local ok, err = pcall(function() w:setBlockAll(r[1],r[2],r[3],r[4],r[5]) end)\n'
        '  if not ok then return "WRITE_FAIL:" .. tostring(err) end\n'
        'end\n'
        'return "OK"\n'
    ) % _custom_lua_rows(rows)
    txt = (await b.lua(code) or "").strip()
    if txt != "OK":
        raise RuntimeError("mwce_custom_lua: %s" % (txt[:300] or "empty result"))
    return "OK"


async def _world_prefab_id_map(b, owid=None):
    """当前世界已注册 prefab：数值 cfgId ↔ 字符串 UUID ↔ prefab 名。"""
    owid_val = int(owid) if owid not in (None, "") else 0
    owid_source = "arg" if owid_val > 0 else "current_world"
    if owid_val <= 0:
        # v1.8.0：优先读「当前正在编辑/试玩的世界」owid；config 里的默认 owid 可能还是旧世界
        try:
            txt = await b.lua(
                'local g = UGCGetInst("UGCMgr")\n'
                'if g and g.GetCurOwid then return tostring(g:GetCurOwid()) end\n'
                'return ""\n')
            m = re.search(r"-?\d+", str(txt or ""))
            if m and int(m.group(0)) > 0:
                owid_val = int(m.group(0))
                owid_source = "current_world"
        except Exception:
            pass
    if owid_val <= 0:
        owid_val = int(DEFAULT_OWID or 0)
        owid_source = "config_default"
    if owid_val <= 0:
        return {"ok": False, "error_kind": "owid_missing",
                "error": "无法确定当前世界 owid（config.local.json 未配置，且游戏 getCurOwid 读不到）",
                "hint": "在 config.local.json 配 owid，或给命令加 --owid"}
    try:
        r = await b.call("list_prefabs", {"owid": owid_val, "limit": 1000})
    except Exception as exc:
        return {"ok": False, "error_kind": "id_map_failed",
                "error": "mwrc list_prefabs 失败: %s" % str(exc)[:300],
                "hint": "确认 mwrc(11460) 在线且游戏已进入编辑器/试玩"}
    prefabs = [p for p in (r.get("prefabs") or []) if isinstance(p, dict) and p.get("uuid")]
    uuids = [str(p.get("uuid")) for p in prefabs]
    ids = {}
    if uuids:
        code = (
            'local em = ModPackEditorMgr:GetInstancePtr()\n'
            'local uuids = %s\n'
            'local out = {}\n'
            'for _, u in ipairs(uuids) do\n'
            '  local ok, v = pcall(function() return em:GetAllocatedId(u) end)\n'
            '  if ok and v ~= nil then out[#out + 1] = u .. "\\t" .. tostring(v) end\n'
            'end\n'
            'return table.concat(out, "\\n")\n'
        ) % lua_lit(uuids)
        try:
            txt = await b.lua(code)
        except Exception as exc:
            return {"ok": False, "error_kind": "id_map_failed",
                    "error": "读取 GetAllocatedId 失败: %s" % str(exc)[:300],
                    "hint": "确认 ModPackEditorMgr 可用（进世界编辑器/试玩）"}
        for ln in str(txt or "").splitlines():
            if "\t" not in ln:
                continue
            u, v = ln.split("\t", 1)
            try:
                iv = int(float(v.strip()))
            except Exception:
                continue
            if iv > 0:
                ids[u.strip()] = iv
    entries = []
    for p in prefabs:
        u = str(p.get("uuid"))
        cfg = ids.get(u)
        if cfg is None:
            continue
        entries.append({
            "id": int(cfg), "uuid": u, "name": p.get("name") or "",
            "classType": p.get("classType"), "saved": p.get("saved"),
            "kind": "block" if (p.get("classType") == 5 or u.startswith("r0_")) else "prefab",
        })
    entries.sort(key=lambda e: (e["id"], e["uuid"]))
    by_id = {str(e["id"]): {"uuid": e["uuid"], "name": e["name"], "classType": e["classType"]}
             for e in entries}
    return {"ok": True, "owid": owid_val, "owid_source": owid_source, "count": len(entries),
            "entries": entries, "by_id": by_id}


async def resolve_world_block_id(b, raw, owid=None):
    """把 numeric id / prefab UUID / prefab 名 解析成 {ok,id,uuid,prefab_name,resolved_from}。"""
    s = str(raw).strip()
    if re.fullmatch(r"-?\d+", s):
        return {"ok": True, "id": int(s), "resolved_from": "numeric"}
    pm = await _world_prefab_id_map(b, owid)
    if not pm.get("ok"):
        return pm
    entries = pm["entries"]
    for e in entries:
        if e["uuid"] == s:
            return {"ok": True, "id": e["id"], "uuid": e["uuid"], "prefab_name": e["name"],
                    "resolved_from": "prefab_uuid", "id_map_owid": pm.get("owid")}
    # prefab 名：先精确（大小写不敏感），再唯一子串
    low = s.lower()
    exact = [e for e in entries if str(e.get("name") or "") == s]
    if not exact:
        exact = [e for e in entries if str(e.get("name") or "").lower() == low]
    if len(exact) == 1:
        e = exact[0]
        return {"ok": True, "id": e["id"], "uuid": e["uuid"], "prefab_name": e["name"],
                "resolved_from": "prefab_name", "id_map_owid": pm.get("owid")}
    if len(exact) > 1:
        return {"ok": False, "error_kind": "ambiguous_prefab",
                "error": "prefab 名 %r 对应多个条目: %s" % (
                    s, ", ".join("%s(%s)" % (e["name"], e["uuid"]) for e in exact)),
                "hint": "改用完整 prefab UUID；`modgen world id-map` 可列全部"}
    sub = [e for e in entries if low in str(e.get("name") or "").lower()]
    if len(sub) == 1:
        e = sub[0]
        return {"ok": True, "id": e["id"], "uuid": e["uuid"], "prefab_name": e["name"],
                "resolved_from": "prefab_name_substr", "id_map_owid": pm.get("owid")}
    if len(sub) > 1:
        return {"ok": False, "error_kind": "ambiguous_prefab",
                "error": "prefab 名子串 %r 匹配多个条目: %s" % (
                    s, ", ".join("%s(%s)" % (e["name"], e["uuid"]) for e in sub)),
                "hint": "改用完整名字或 prefab UUID；`modgen world id-map` 可列全部",
                "candidates": [{"id": e["id"], "uuid": e["uuid"], "name": e["name"]} for e in sub]}
    return {"ok": False, "error_kind": "unknown_block_id",
            "error": "找不到方块/prefab: %s" % s,
            "hint": "用 `modgen world id-map` 查看 数值 id ↔ prefab UUID ↔ 名字 对照，或直接传 UUID/数值 id",
            "available": [{"id": e["id"], "uuid": e["uuid"], "name": e["name"]} for e in entries]}


async def resolve_world_arg_id(raw, owid=None):
    s = str(raw).strip()
    if re.fullmatch(r"-?\d+", s):
        return {"ok": True, "id": int(s), "resolved_from": "numeric"}
    return await _with_bridge(lambda b: resolve_world_block_id(b, s, owid))


async def _world_custom_apply_verified(md, b, op, token, rows, kind="set"):
    """写自定义方块并落独立 journal；返回 (res, record)。失败抛 RuntimeError。"""
    if not _valid_op_id(op):
        raise RuntimeError("非法 operation id: %r（只允许字母数字 _ . -，≤128）" % (op,))
    entries = []
    for r in rows:
        entries.append({
            "x": int(r["x"]), "y": int(r["y"]), "z": int(r["z"]),
            "before_id": int(r["expected_id"]), "before_data": int(r.get("expected_data", 0)),
            "target_id": int(r["id"]), "target_data": int(r.get("data", 0)),
        })
    rec = {"engine": "mwce_custom", "schema": 1, "operation_id": op,
           "world_token": token, "kind": kind,
           "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
           "status": "prepared", "rows": entries, "via": "mwrc_global_curworld",
           "_journal_path": _custom_journal_path(op)}
    path = _write_custom_journal(rec)
    try:
        await _world_custom_lua_write(b, rows)
    except Exception as exc:
        rec["status"] = "failed"
        rec["error"] = str(exc)[:500]
        _write_custom_journal(rec)
        raise
    res = {"operation_id": op, "status": "storage_verified", "written_this_call": len(rows),
           "journal": path, "via": "mwce_custom_lua", "guarded": True, "custom_blocks": True}
    rec["status"] = "lua_written"
    _write_custom_journal(rec)
    return res, rec


async def _world_custom_restore(md, b, op):
    """还原 MWCE 自定义方块写入 journal；返回与 md.restore 类似结构。"""
    rec = _load_custom_journal(op)
    token = await md.token()
    if rec.get("world_token") and token != rec.get("world_token"):
        return {"op": op, "status": "world_mismatch", "via": "mwce_custom_lua",
                "journal": rec.get("_journal_path"),
                "error": "world_token 不一致（世界会话切换过），拒绝还原"}
    rows = rec.get("rows") or []
    if not rows:
        return {"op": op, "status": "restored_id_data", "written_this_call": 0,
                "via": "mwce_custom_lua", "journal": rec.get("_journal_path")}
    coords = [(r["x"], r["y"], r["z"]) for r in rows]
    cur = await md.read(coords)
    cur_by = {(b0["x"], b0["y"], b0["z"]): b0 for b0 in cur["blocks"]}
    conflicts = []
    rows_back = []
    for r in rows:
        c = cur_by.get((r["x"], r["y"], r["z"]))
        if c is None:
            conflicts.append({"coord": [r["x"], r["y"], r["z"]], "why": "missing readback"})
            continue
        ok_before = int(c["id"]) == int(r["before_id"]) and int(c.get("data", 0)) == int(r["before_data"])
        ok_target = int(c["id"]) == int(r["target_id"]) and int(c.get("data", 0)) == int(r["target_data"])
        if not (ok_before or ok_target):
            conflicts.append({"coord": [r["x"], r["y"], r["z"]],
                              "current": {"id": c["id"], "data": c.get("data", 0)},
                              "before": {"id": r["before_id"], "data": r["before_data"]},
                              "target": {"id": r["target_id"], "data": r["target_data"]}})
            continue
        if not ok_before:
            rows_back.append({"x": r["x"], "y": r["y"], "z": r["z"],
                              "id": r["before_id"], "data": r["before_data"],
                              "expected_id": c["id"], "expected_data": c.get("data", 0)})
    if conflicts:
        return {"op": op, "status": "conflict", "conflicts": conflicts[:12],
                "via": "mwce_custom_lua", "journal": rec.get("_journal_path"),
                "error": "目标格被其他操作改动过，拒绝覆盖"}
    written = 0
    if rows_back:
        await _world_custom_lua_write(b, rows_back)
        written = len(rows_back)
    back = await md.read(coords)
    back_by = {(b0["x"], b0["y"], b0["z"]): b0 for b0 in back["blocks"]}
    ok = all(int(back_by[r]["id"]) == int(before["before_id"])
             and int(back_by[r].get("data", 0)) == int(before["before_data"])
             for r, before in zip(coords, rows))
    if ok:
        rec["status"] = "restored_id_data"
        rec["restored_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _write_custom_journal(rec)
    return {"op": op, "status": "restored_id_data" if ok else "verification_failed",
            "written_this_call": written, "via": "mwce_custom_lua",
            "journal": rec.get("_journal_path")}


async def cmd_world_click_block(b, args):
    """`modgen world click-block X Y Z`（v1.2.0）：先对准方块 → 对屏幕中心真点一下 → 可选日志断言。
    v1.5.0：支持 --move-to/--stand-offset；瞄准被挡时把 blocked_by 提到顶层并给出明确遮挡信息。
    v1.8.0（P0-3）：vdesk 捕获态下默认交互改右键；显式左键默认拒绝（--allow-vdesk-left 才放行），
    --safe 禁左键；点击后至少 1s 复查目标方块，非空气变空气则 block_broken=true；支持 --shot TAG。"""
    tx, ty, tz = (getattr(args, "coords", None) or getattr(args, "coordinates", None)
                  or getattr(args, "target", None))
    target = [int(tx), int(ty), int(tz)]
    try:
        si = session_info()
    except Exception:
        si = {}
    vdesk = bool(si.get("vdesk"))
    btn_arg = getattr(args, "button", None)
    button_defaulted = False
    if not btn_arg:
        btn = "right" if vdesk else "left"
        button_defaulted = True
    else:
        btn = str(btn_arg)
    safe_mode = bool(getattr(args, "safe", False))
    allow_vdesk_left = bool(getattr(args, "allow_vdesk_left", False))
    out = {"ok": False, "target": target, "button": btn, "click_design": list(CENTER_DESIGN),
           "button_defaulted": button_defaulted, "safe": safe_mode, "vdesk": vdesk}
    if si.get("game_session") is not None:
        out["game_session"] = si.get("game_session")
    if vdesk and btn == "left":
        out["vdesk_left_click_unreliable"] = True
    shot_tag = getattr(args, "shot", None) if getattr(args, "cmd", None) == "world" else None

    async def maybe_shot():
        if not shot_tag:
            return
        ok_s, sdata, serr = _mwctl_snap_json(shot_tag)
        out["shot"] = _play_shot_payload(shot_tag, ok_s, sdata, serr)

    if not getattr(args, "no_aim", False):
        move_to, merr = _move_to_from_args(args, target)
        if merr:
            out["stage"] = "args"
            out["error"] = merr
            await maybe_shot()
            return out
        aim = await aim_to_block(b, tx, ty, tz,
                                 rounds=args.rounds, deg_per_px=args.deg_per_px,
                                 steps=args.steps, max_step=args.max_step,
                                 settle=args.settle, dry_run=getattr(args, "dry_run", False),
                                 move_to=move_to)
        out["aim"] = aim
        if not aim.get("ok"):
            out["stage"] = "aim"
            if aim.get("blocked_by"):
                out["blocked_by"] = aim["blocked_by"]
                out["error"] = "瞄准被挡：%s" % (aim.get("error") or "准星被邻格挡住")
            else:
                out["error"] = "瞄准未命中：%s" % (aim.get("error") or "准星不在目标方块上")
            out["hint"] = aim.get("hint")
            if aim.get("landing_foot_block_id") is not None:
                out["landing_foot_block_id"] = aim.get("landing_foot_block_id")
                out["landing_foot_block_coords"] = aim.get("landing_foot_block_coords")
            await maybe_shot()
            return out
        if getattr(args, "dry_run", False):
            out["ok"] = True
            out["dry_run"] = True
            out["note"] = "dry-run：只瞄准不点击"
            return out

    # P0-3：vdesk 捕获态左键会误挖/丢事件 —— 在真正鼠标点击前拦截
    if safe_mode and btn == "left":
        out["clicked"] = False
        out["stage"] = "safe-left-refused"
        out["error"] = "--safe 禁止左键点击（防止误挖方块）"
        out["hint"] = "交互请改用 `--button right`（或 mwctl click ... --interact）"
        await maybe_shot()
        return out
    if vdesk and btn == "left" and not allow_vdesk_left:
        out["clicked"] = False
        out["stage"] = "vdesk-left-refused"
        out["vdesk_left_click_unreliable"] = True
        out["error"] = "vdesk 捕获态下左键可能被当攻击/未送达并挖掉目标方块，已拒绝执行"
        out["hint"] = "改用 `--button right`（默认 vdesk 已自动右键）；确需左键加 `--allow-vdesk-left`（有挖方块风险）"
        await maybe_shot()
        return out
    if vdesk and btn == "left":
        out["warning"] = "vdesk 捕获态左键可能被当攻击/未送达；已按 --allow-vdesk-left 放行并会检查方块是否被挖"

    pre = await world_block_probe(b, tx, ty, tz)
    if pre is not None:
        out["target_before"] = pre
    expects = list(getattr(args, "expect_log", None) or [])
    if expects:
        # 先清空调试日志缓存，避免旧日志把断言误判成通过
        try:
            await b.call("read_debug_log", {"limit": 1, "clear": True})
            out["logs_cleared"] = True
        except Exception as exc:
            out["logs_cleared"] = False
            out["logs_clear_error"] = str(exc)[:160]
    cx, cy = CENTER_DESIGN
    cargv = ["click", str(int(cx)), str(int(cy)), "--allow-captured"]
    if btn == "right":
        cargv.append("--right")
    okc, oc = _mwctl(*cargv, quiet=True)
    out["clicked"] = bool(okc)
    out["click_detail"] = (oc or "")[:200]
    if not okc:
        out["stage"] = "click"
        out["error"] = "mwctl click 失败: %s" % (oc or "")[:200]
        out["hint"] = "确认游戏在试玩·准星捕获态（mwctl info）；vdesk 在跑"
        await maybe_shot()
        return out
    wait_s = max(0.0, float(getattr(args, "wait", 0.8) or 0.0))
    time.sleep(wait_s)
    st2, e2 = await ugc_aim_state(b)
    if st2 is not None:
        out["after"] = {"aim_pos": st2.get("aim"), "aim_block_id": st2.get("aim_block_id"),
                        "yaw": round(st2["yaw"], 3), "pitch": round(st2["pitch"], 3)}
    else:
        out["after_error"] = e2
    # P0-3：点击后至少 1s 再读一次目标方块，发现被挖掉立即报警
    remain = max(0.0, 1.0 - wait_s)
    if remain:
        time.sleep(remain)
    post = await world_block_probe(b, tx, ty, tz)
    if post is not None:
        out["target_after"] = post
    block_broken = False
    if pre is not None and post is not None:
        pre_id = pre.get("id")
        post_id = post.get("id")
        if pre_id not in (None, 0) and post_id == 0:
            block_broken = True
    out["block_broken"] = bool(block_broken)
    ok = True
    if block_broken:
        ok = False
        out["stage"] = "block_broken"
        out["error"] = "点击后目标方块 %s 从 %s 变成空气（被挖掉了）" % (
            target, out.get("target_before", {}).get("id"))
        out["hint"] = ("vdesk 捕获态优先用 --button right 交互；方块可用 `modgen world set %d %d %d <prefab UUID/名字>` "
                       "或 `modgen world restore --op <op>` 恢复" % (tx, ty, tz))
    if expects:
        async def _read_expects():
            try:
                lg = await b.call("read_debug_log", {"limit": 500})
                flat = flatten_log(lg)
                buf_ = _log_buffer_state(lg, flat)
                texts_ = [entry_text(e) for e in flat]
            except Exception as exc:
                return None, [], [], [], "读调试日志失败: %s" % str(exc)[:200]
            matched_, missing_ = [], []
            for need in expects:
                hits = [t for t in texts_ if need in t]
                if hits:
                    matched_.append({"expect": need, "hit": True, "count": len(hits),
                                     "sample": hits[-1][:220]})
                else:
                    missing_.append(need)
            return buf_, matched_, missing_, texts_, None

        buf, matched, missing, texts, lerr = await _read_expects()
        if lerr:
            out["stage"] = "log"
            out["error"] = lerr
            out["hint"] = "确认游戏里调试日志「全量监控」开着"
            await maybe_shot()
            return out
        out.update(buf)
        out["matched_logs"] = matched
        out["missing_logs"] = missing
        # v1.9.2：vdesk 捕获态右键偶发丢事件（clicked=true 但日志一条都没有）；
        # 仅当空日志且用默认右键时补点一次，避免对已触发的机器重复交互。
        if (missing and not block_broken and vdesk and btn == "right"
                and int(out.get("total_messages") or 0) == 0):
            time.sleep(0.35)
            okc2, oc2 = _mwctl(*cargv, quiet=True)
            out["click_retry"] = {"attempted": True, "clicked": bool(okc2),
                                  "detail": (oc2 or "")[:160]}
            if okc2:
                time.sleep(max(wait_s, 0.5))
                buf2, matched2, missing2, texts2, lerr2 = await _read_expects()
                if not lerr2:
                    buf, matched, missing, texts = buf2, matched2, missing2, texts2
                    out.update(buf)
                    out["matched_logs"] = matched
                    out["missing_logs"] = missing
                    out["click_retry"]["matched"] = len(matched)
        if missing:
            ok = False
            out["stage"] = "expect-log"
            out["error"] = "点完没在调试日志里找到: %s" % " | ".join(missing)
            hint = ("看 out['after'] 准星是否还在目标上；或在界面/方块脚本关键分支补 print；"
                    "下面 logs_tail 是清空后新产生的最后几条日志")
            if vdesk and btn == "left":
                hint += "；vdesk 捕获态下左键可能被当攻击/未送达，先试 --button right（或 mwctl click ... --interact）"
            if buf.get("buffer_full"):
                hint += "；" + _LOG_BUFFER_FULL_HINT
            aim0 = out.get("aim") or {}
            if aim0.get("landing_foot_block_id") is not None:
                hint += "；落点脚下方块 id=%s，若为火把/非实心方块会挡准星，可换 --move-to/--stand-offset" % (
                    aim0.get("landing_foot_block_id"),)
            out["hint"] = hint
            out["logs_tail"] = [t[:200] for t in texts[-12:]]
        else:
            out.pop("error", None)
            out.pop("hint", None)
            out.pop("stage", None)
            out.pop("logs_tail", None)
    out["ok"] = ok
    await maybe_shot()
    return out


async def hide_all_ui_views(b):
    """v1.5.0：对当前世界所有 UI 工程调 Player:HideUIView（清掉试玩自动恢复的上次 UI）。
    v1.8.0：附带 items（uiid/name/record/source）标注来源；list 返回的本就是当前地图工程。"""
    try:
        r = await b.call("ui_project", {"action": "list", "include_templates": False})
    except ToolError as e:
        return {"ok": False, "error": "ui_project list failed: " + e.message[:200]}
    ids = []
    items = []
    for p in (r.get("projects") or []):
        pid = p.get("uiid") or p.get("uuid")
        if pid and str(pid) not in ids:
            pid_s = str(pid)
            ids.append(pid_s)
            items.append({"uiid": pid_s, "name": p.get("name"), "record": p.get("record"),
                          "source": "current_map"})
    if not ids:
        return {"ok": True, "uiids": [], "items": [], "scope": "current_map", "detail": "no UI projects"}
    code = (
        'local P = Player\n'
        'if not P then return "ERR: Player nil" end\n'
        'local u = P:GetHostUin()\n'
        'if u == nil then return "ERR: no host uin" end\n'
        'local ids = %s\n'
        'local out = {}\n'
        'for _, id in ipairs(ids) do\n'
        '  local ok, ret = pcall(function() return P:HideUIView(u, id) end)\n'
        '  out[#out + 1] = id .. "=" .. tostring(ok) .. ":" .. tostring(ret)\n'
        'end\n'
        'return table.concat(out, " | ")\n'
    ) % lua_lit(ids)
    try:
        res = await b.ugc(code, name="modgen_fresh_ui")
    except ToolError as e:
        return {"ok": False, "uiids": ids, "items": items, "scope": "current_map",
                "error": e.message[:300]}
    rv = res.get("returns") if isinstance(res, dict) else None
    detail = str(rv[0]) if isinstance(rv, list) and rv else (str(rv) if rv else "")
    leftovers = [it["uiid"] for it in items if str(it.get("name") or "").startswith("mwce_")]
    out = {"ok": "ERR" not in detail, "uiids": ids, "items": items,
           "scope": "current_map", "detail": detail[:500]}
    if leftovers:
        out["leftover_test_uiids"] = leftovers
        out["source_note"] = "来源均为当前地图 UI 工程（ui_project list record）；mwce_ 前缀为历史测试工程残留"
    return out


async def _hide_ui_view(b, uiid, uin=None):
    """v1.9.1：单个 UI 工程 Player:HideUIView（workbench down 关闭预开的 UI；与 ui test-open --close 同实现）。"""
    code = ('local P = Player\nif not P then return "ERR: Player nil" end\n'
            'local u = %s\nif u == nil then u = P:GetHostUin() end\n'
            'local ok, r = P:HideUIView(u, %s)\n'
            'return "HIDE ok=" .. tostring(ok) .. " r=" .. tostring(r) .. "\\n"\n') % (
        lua_lit(uin) if uin is not None else "nil", lua_str(uiid))
    try:
        res = await b.ugc(code, name="modgen_hide_ui")
    except ToolError as e:
        return {"ok": False, "uiid": uiid, "error": e.message[:300]}
    rv = res.get("returns") if isinstance(res, dict) else None
    detail = str(rv[0]) if isinstance(rv, list) and rv else (str(rv) if rv else "")
    ok = ("ERR" not in detail) and ("ok=false" not in detail.lower())
    out = {"ok": ok, "uiid": uiid, "detail": detail[:300]}
    if not ok:
        out["error"] = detail[:300] or "HideUIView 失败"
    return out


# --------------------------------------------------------------------------- #
# do_run: create-or-update → attach → playtest → read logs → diagnose → back
# --------------------------------------------------------------------------- #
async def do_run(b, code, *, name, display_name=None, owid=DEFAULT_OWID, expects=None,
                 timeout=20.0, keep_playing=False, force_new=False,
                 release_cursor=True, open_ui=None, send_chat=None, recent_logs=15,
                 allow_static=False, ignore_other_errors=False, keep_pos=False, log_tags=None,
                 fresh_ui=False):
    display_name = display_name or name
    expects = list(expects or [])
    send_chat = list(send_chat or [])
    # 脚本组件 print 归 system 组：display_name、name、--log-tag 都是消息标记候选
    tags = []
    for t in [display_name, name] + list(log_tags or []):
        if t and t not in tags:
            tags.append(t)
    rep = {
        "name": name, "display_name": display_name, "uiid": None, "created": None,
        "deployed": False, "ok": False, "steps": [], "diagnosis": None,
        "log_messages": [], "errors": [], "duration_s": 0.0,
    }
    t0 = time.time()

    try:
        # 1a) Python 侧静态检查（专抓 Script:xxx 静默陷阱；不碰世界，最快）
        s_issues = static_check_lua(code)
        rep["static_issues"] = s_issues
        s_errs = [x for x in s_issues if x.get("severity") == "error"]
        if s_errs and not allow_static:
            rep["diagnosis"] = {
                "phase": "static",
                "message": s_errs[0]["message"],
                "issues": s_errs,
                "hints": [x.get("hint") for x in s_errs if x.get("hint")],
            }
            rep["steps"].append("static_check -> FAIL (%d issue)" % len(s_errs))
            return _finish(rep, t0)

        # 1b) 游戏侧语法检查（语法 + 必须 return table）
        chk = await check_code(b, code)
        if not chk["ok"]:
            rep["diagnosis"] = {"phase": "syntax", "message": chk["message"],
                                "hints": error_hints(chk["message"])}
            rep["steps"].append("CheckCmpCode -> FAIL")
            return _finish(rep, t0)

        # 2) 必须在编辑器
        st = await get_state(b)
        rep["state_before"] = st
        if st != "true":
            ok, steps = await ensure_editor(b)
            rep["steps"].extend(steps)
            if not ok:
                rep["diagnosis"] = {"phase": "not_in_editor",
                                    "message": "回不到编辑器状态 (isEditorMode=%s)" % st}
                return _finish(rep, t0)

        # 3) 建 or 更新（幂等：按 displayName 找已有组件；只认挂世界的，别误改 UI 脚本）
        comps = await list_components(b)
        match = [c for c in comps if c["display_name"] == display_name and c.get("attached", True)]
        base = {"kind": "script", "owid": owid, "name": name, "display_name": display_name,
                "component_scope": "world", "run_env": "only_run", "code": code}

        if match and not force_new:
            uiid = match[0]["uiid"]
            rep["uiid"] = uiid
            rep["created"] = False
            try:
                await b.call("component_code", {"action": "save", "component_id": uiid,
                                                "content": code, "check": True})
                rep["steps"].append("updated code via component_code save (%s)" % uiid)
            except ToolError as e:
                rep["diagnosis"] = {"phase": "syntax", "message": e.message,
                                    "hints": error_hints(e.message)}
                return _finish(rep, t0)
            att_args = dict(base)
            att_args["uiid"] = uiid
            att_args["attach_to_world"] = True
            try:
                att = await b.call("create_component", att_args)
                rep["attached"] = bool(att.get("attached_to_world"))
                rep["world_saved"] = bool(att.get("world_saved"))
                rep["steps"].append("re-attach uiid -> attached=%s saved=%s"
                                    % (rep["attached"], rep["world_saved"]))
            except ToolError as e:
                # 已挂着的组件 attach 失败不致命：已经是世界节点成员，接着试玩
                rep["attach_error"] = e.message
                rep["steps"].append("re-attach failed (keep going): %s" % e.message[:300])
        else:
            created = await b.call("create_component", base)
            comp = created.get("component") or {}
            uiid = comp.get("uiid") or comp.get("id") or comp.get("uuid")
            if not uiid:
                rep["diagnosis"] = {"phase": "create_failed",
                                    "message": json.dumps(created, ensure_ascii=False)[:600]}
                return _finish(rep, t0)
            rep["uiid"] = uiid
            rep["created"] = True
            rep["steps"].append("created component %s" % uiid)
            att_args = dict(base)
            att_args["uiid"] = uiid
            att_args["attach_to_world"] = True
            att = await b.call("create_component", att_args)
            rep["attached"] = bool(att.get("attached_to_world"))
            rep["world_saved"] = bool(att.get("world_saved"))
            rep["steps"].append("attach uiid -> attached=%s saved=%s"
                                % (rep["attached"], rep["world_saved"]))

        # v1.5.0：组件已建/已更新并尝试挂世界 → 后续任何失败都属于「已部署但运行/断言失败」
        rep["deployed"] = True
        rep["deployment_stage"] = "created" if rep.get("created") else "updated"

        # 4) 窗口归位（P2-13：窗口被莫名缩小 → 设计坐标全歪）+ 清日志缓存 → 进试玩
        okw, ow = _mwctl("fixwin", quiet=True)
        rep["steps"].append("mwctl fixwin -> %s" % (ow or "skip"))
        # P2-①：--keep-pos：点试玩前记下玩家坐标（试玩会把玩家重置到出生点/相机）
        _saved_pos, _pos_err = (None, None)
        if keep_pos:
            _saved_pos, _pos_err = await _read_player_pos_md()
            rep["steps"].append("keep-pos save -> %s %s" % (_saved_pos or "FAIL", _pos_err or ""))
        try:
            await b.call("read_debug_log", {"limit": 1, "clear": True})
        except ToolError as e:
            rep["steps"].append("clear log failed (ignored): " + e.message[:120])

        path = await click_node(b, "runModel")
        rep["steps"].append("click runModel -> %s" % path)
        if not path:
            rep["diagnosis"] = {"phase": "ui", "message": "找不到 runModel 按钮"}
            return _finish(rep, t0)

        entered = False
        dl = time.time() + 30
        retried = False
        while time.time() < dl:
            st = await get_state(b)
            if st == "false":
                entered = True
                break
            if not retried and time.time() > t0 + 8:
                retried = True
                p2 = await click_node(b, "runModel", quiet=True)
                rep["steps"].append("retry click runModel -> %s" % p2)
            await asyncio.sleep(0.5)
        rep["entered_playtest"] = entered
        if not entered:
            rep["diagnosis"] = {"phase": "playtest_not_started",
                                "message": "点了 runModel 但 30s 内 isEditorMode 没变 false"}
            return _finish(rep, t0)

        # 4.5) 进试玩后：先让窗口归位（缩放归零）→ 释放光标（P1-8/9：openShowMouse 对脚本开的 UI 不生效，
        #      必须按 ` 切到「光标态」才点得到按钮；不释放的话 mwctl 坐标点下去会被当成视角移动）
        if keep_pos:
            if _saved_pos is not None:
                okp, detail = await _set_ugc_player_pos(b, _saved_pos)
                rep["keep_pos"] = {"pos": _saved_pos, "restored": okp, "detail": detail[:240]}
                rep["steps"].append("keep-pos SetPosition(%s) -> ok=%s %s" % (_saved_pos, okp, detail[:120]))
            else:
                rep["keep_pos"] = {"pos": None, "restored": False, "error": _pos_err}
        if fresh_ui:
            rep["fresh_ui"] = await hide_all_ui_views(b)
            rep["steps"].append("fresh-ui HideUIView -> ok=%s %s"
                                % (rep["fresh_ui"].get("ok"),
                                   (rep["fresh_ui"].get("detail") or rep["fresh_ui"].get("error") or "")[:160]))
        if release_cursor:
            okc, oc = _mwctl("cursor", "release", quiet=True)
            rep["steps"].append("mwctl cursor release -> %s" % (oc or ("ok" if okc else "skip")))
        if open_ui:
            rep["open_ui"] = await open_ui_view(b, open_ui)
            rep["steps"].append("open-ui %s -> ok=%s %s"
                                % (open_ui, rep["open_ui"].get("ok"),
                                   (rep["open_ui"].get("detail") or rep["open_ui"].get("error") or "")[:120]))
        for msg in send_chat:
            okm, om = send_chat_text(msg)
            rep["steps"].append("send-chat %r -> ok=%s %s" % (msg, okm, om))

        # 5) 轮询日志：全量日志 → 按 组件 id / cmp_name 过滤；脚本组件 print 在 system 组 → 按标记（display_name/name/--log-tag）匹配
        entries, all_entries = await poll_logs(b, display_name, expects, timeout, cmp_ids=[uiid], log_tags=tags)
        rep["log_messages"] = [e["message"] for e in entries]
        rep["errors"] = [parse_error_msg(e["message"]) for e in entries if is_error_entry(e)]
        joined = "\n".join(rep["log_messages"])
        satisfied = all(x in joined for x in expects) if expects else bool(entries)
        rep["expects"] = expects
        rep["expects_ok"] = satisfied

        # 5.1) P1-12：所有脚本组件（含界面脚本）的错误 + 最后 N 条日志一起带回来
        all_errors = [
            dict(parse_error_msg(e["message"]), cmp_name=e.get("cmp_name"), cmpid=e.get("cmpid"),
                 raw=(e.get("raw_message") or "")[:300])
            for e in all_entries if is_error_entry(e)
        ]
        rep["all_errors"] = all_errors
        other_errors = [x for x in all_errors if str(x.get("cmpid")) != str(uiid)]
        rep["other_component_errors"] = other_errors
        rn = max(0, int(recent_logs or 0))
        rep["recent_logs"] = [
            {"cmp_name": e.get("cmp_name"), "cmpid": e.get("cmpid"), "level": e.get("level_name"),
             "message": (e.get("message") or "")[:300], "param": e.get("param")}
            for e in all_entries[:rn]
        ]
        rep["total_log_entries"] = len(all_entries)

        diag = build_diagnosis(entries, expects, timeout)
        if diag is None and other_errors and not ignore_other_errors:
            diag = {
                "phase": "other_component_error",
                "message": "主组件没报错/expect 也满足，但其他脚本组件（如界面脚本）有报错 %d 条" % len(other_errors),
                "errors": other_errors[:10],
                "hints": [
                    "看 all_errors / recent_logs 里的 cmp_name（如「界面组件1」= UI 脚本）定位；",
                    "只关心主组件时加 --ignore-other-errors。",
                ],
            }
        rep["diagnosis"] = diag
        rep["phase"] = diag.get("phase") if diag else "passed"
        if diag and diag.get("error_kind"):
            rep["error_kind"] = diag.get("error_kind")
        rep["ok"] = diag is None

        # 6) 退出试玩 → 编辑器
        if not keep_playing:
            ok, steps = await ensure_editor(b)
            rep["steps"].extend(steps)
            rep["back_to_editor"] = ok
        return _finish(rep, t0)
    finally:
        pass


def _finish(rep, t0):
    rep["duration_s"] = round(time.time() - t0, 2)
    return rep


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #
async def _world_brief(timeout=8.0):
    """best-effort 拿 minidive 的玩家坐标/世界信息（失败不抛，返回 {'error': ...}）。"""
    try:
        from minidive_link import open_minidive

        async def _go():
            async with open_minidive() as md:
                pos = await md.player_pos()
                st = await md.status()
                wi = None
                try:
                    wi = await md.world_info()
                except Exception:
                    wi = None
                return {"player": list(pos), "world_token": st.get("world_token"), "world_info": wi}

        return await asyncio.wait_for(_go(), timeout=timeout)
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, str(e)[:200])}


async def cmd_state(b, args):
    st = await get_state(b)
    comps = await list_components(b)
    # v1.5.0：区分「挂世界的组件」和「UI 界面脚本（ScriptDev，正常就不挂世界）」
    ui_scripts = []
    for c in comps:
        if c.get("kind") == "script" and not c.get("attached"):
            c["role"] = "ui_script"
            ui_scripts.append({"uiid": c.get("uiid"), "display_name": c.get("display_name")})
        elif c.get("kind") == "trigger":
            c["role"] = "trigger"
        elif c.get("attached"):
            c["role"] = "world_script"
        else:
            c["role"] = "unattached_script"
    out = {"state": st, "editor": st == "true", "count": len(comps), "components": comps,
           "world_component_count": sum(1 for c in comps if c.get("attached")),
           "ui_script_count": len(ui_scripts), "ui_scripts": ui_scripts,
           "component_notes": ("attached=false 的 script 组件是 UI 工程界面脚本（ScriptDev，正常不挂世界对象，"
                               "不是没挂上）；界面脚本读写用 `modgen ui-script get/save`。"),
           "owid": int(getattr(args, "owid", 0) or 0) or None}
    # P2-⑤：带上当前玩家坐标（minidive）。只在「游戏和本命令在同一会话」或 --with-world 时尝试，
    # 免得游戏在 vdesk 子会话时每次 state 都白等一次超时。
    same_session = False
    try:
        same_session = _proc_session_id() in (_game_process_sessions() or [])
    except Exception:
        same_session = False
    if getattr(args, "with_world", False) or same_session:
        wi = await _world_brief()
        out["player"] = wi.get("player")
        if wi.get("error"):
            out["player_error"] = wi["error"]
        if wi.get("world_token"):
            out["world_token"] = wi["world_token"]
        if wi.get("world_info") is not None:
            out["world_info"] = wi["world_info"]
    else:
        out["player"] = None
        out["player_note"] = ("游戏不在本命令所在会话（vdesk 里请用 `modgen world info` 拿玩家坐标）；"
                              "加 --with-world 可强制尝试 minidive")
    return out


def _log_entry_sig(e):
    return (e.get("ts"), e.get("cmpid"), e.get("cmp_name"), e.get("message"), str(e.get("param")))


def _logs_baseline(entries):
    cnt = {}
    for e in entries:
        sig = _log_entry_sig(e)
        cnt[sig] = cnt.get(sig, 0) + 1
    return cnt


def _new_log_entries(seen, entries):
    """对比已见签名计数，挑出 entries 里多出来的新条目（纯函数，便于单测）。"""
    left = dict(seen or {})
    out = []
    for e in entries:
        sig = _log_entry_sig(e)
        c = left.get(sig, 0)
        if c > 0:
            left[sig] = c - 1
        else:
            out.append(e)
    return out


def _filter_logs(flat, args):
    comp = getattr(args, "component", None)
    if comp:
        c = str(comp).lower()
        flat = [e for e in flat
                if c in str(e.get("cmp_name") or "").lower() or c in str(e.get("cmpid") or "").lower()]
    grep = getattr(args, "grep", None)
    if grep:
        flat = [e for e in flat if grep in (e.get("message") or "") or grep in entry_text(e)]
    lv = getattr(args, "level", None)
    if lv:
        need = {"print": 1, "warn": 2, "error": 3}.get(str(lv).lower(), 1)
        flat = [e for e in flat if (e.get("level") or 0) >= need]
    return flat


_LOGS_GREP_ZERO_HINT = (
    "0 条匹配：聊天栏/Toast 不进入调试日志，请用 print 输出需要断言的标记"
    "（Chat:SendSystemMsg 等聊天栏消息不会出现在 read_debug_log 里；并确认调试面板已开「全量监控」）。"
)

_LOG_BUFFER_LIMIT = 200
_LOG_BUFFER_FULL_HINT = (
    "调试日志已满 200 条（游戏侧缓冲上限），新日志可能已被静默丢弃；"
    "先运行 `modgen logs --clear` 清空旧日志再继续断言。"
)


def _log_buffer_state(lg, flat=None):
    """v1.8.0（P1-1）：read_debug_log 返回满 200 组/200 条时给出缓冲满标记。"""
    groups = len((lg or {}).get("entries") or [])
    if flat is None:
        flat = flatten_log(lg or {})
    total = len(flat)
    full = (total >= _LOG_BUFFER_LIMIT) or (groups >= _LOG_BUFFER_LIMIT)
    return {"total_groups": groups, "total_messages": total,
            "buffer_limit": _LOG_BUFFER_LIMIT,
            "buffer_full": bool(full), "truncated": bool(full)}


def _append_hint(out, extra):
    if not extra:
        return
    prev = out.get("hint")
    out["hint"] = ((prev + " ") if prev else "") + extra


async def _cmd_logs_watch(b, args):
    """v1.5.0：--wait-new / --follow。先记下当前匹配日志，轮询 read_debug_log，只返回新出现的条目。
    v1.6.0：--follow 改为真流式——每发现新条目立刻以 NDJSON 打到 stdout（每行 {"event":"log",...}），
    结束后再输出最终汇总 JSON（不写 --out 时也这样）。
    v1.8.0：缓冲已满 200 条时直接报错（error_kind=log_buffer_full），不把满缓冲误报成「没新日志」。"""
    follow = bool(getattr(args, "follow", False))
    wait_new = bool(getattr(args, "wait_new", False))
    interval = max(0.1, float(getattr(args, "interval", 0.5) or 0.5))
    timeout = float(getattr(args, "timeout", 15.0) or 15.0)
    watch_name = "follow" if follow else "wait-new"
    t0 = time.time()
    try:
        lg = await b.call("read_debug_log", {"limit": 500})
    except ToolError as e:
        return {"ok": False, "error": e.message[:400],
                "hint": "游戏内调试日志没开：先在调试面板打开「全量监控」并触发一次脚本。"}
    init_flat = flatten_log(lg)
    init_buf = _log_buffer_state(lg, init_flat)
    if init_buf["buffer_full"]:
        out = {"ok": False, "watch": watch_name, "error_kind": "log_buffer_full",
               "error": "调试日志缓冲已满（%d 条/200），新日志可能已被丢弃，无法可靠等待新日志" % init_buf["total_messages"],
               "hint": _LOG_BUFFER_FULL_HINT, "waited": 0.0, "new_count": 0, "returned": 0, "entries": []}
        out.update(init_buf)
        return out
    seen = _logs_baseline(_filter_logs(init_flat, args))
    collected = []
    streamed = 0
    timed_out = False
    buf_state = dict(init_buf)
    while True:
        remain = timeout - (time.time() - t0)
        if remain <= 0:
            timed_out = True
            break
        await asyncio.sleep(min(interval, remain))
        try:
            lg = await b.call("read_debug_log", {"limit": 500})
        except ToolError as e:
            return {"ok": False, "error": e.message[:400], "streamed": streamed,
                    "watch": watch_name}
        flat_all = flatten_log(lg)
        buf_state = _log_buffer_state(lg, flat_all)
        if buf_state["buffer_full"] and not collected:
            out = {"ok": False, "watch": watch_name, "error_kind": "log_buffer_full",
                   "error": "调试日志缓冲在等待期间已满（%d 条/200），新日志可能已被丢弃" % buf_state["total_messages"],
                   "hint": _LOG_BUFFER_FULL_HINT, "waited": round(time.time() - t0, 2),
                   "new_count": 0, "returned": 0, "entries": [], "streamed": streamed}
            out.update(buf_state)
            return out
        filt = _filter_logs(flat_all, args)
        new = _new_log_entries(seen, filt)
        for e in new:
            sig = _log_entry_sig(e)
            seen[sig] = seen.get(sig, 0) + 1
            collected.append(e)
            if follow:
                ev = {"event": "log", "seq": streamed + 1, "waited": round(time.time() - t0, 2)}
                ev.update(_log_entry_public(e))
                print(json.dumps(ev, ensure_ascii=False), flush=True)
                streamed += 1
        if buf_state["buffer_full"] and collected:
            break
        if wait_new and not follow and collected:
            break
    tail = int(getattr(args, "tail", 50) or 0)
    shown = collected[-tail:] if tail > 0 else collected
    out = {
        "ok": bool(collected) if (wait_new and not follow) else True,
        "watch": watch_name,
        "timed_out": timed_out and not collected,
        "waited": round(time.time() - t0, 2),
        "new_count": len(collected), "returned": len(shown),
        "entries": [_log_entry_public(e) for e in shown],
    }
    out.update(buf_state)
    if follow:
        out["streamed"] = streamed
        out["stream_format"] = "ndjson"
        out["stream_note"] = "新日志已逐条实时输出为 NDJSON 行（event=log）；本对象是结束时汇总。"
    if buf_state["buffer_full"]:
        out["hint"] = _LOG_BUFFER_FULL_HINT
    if wait_new and not follow and not collected:
        out["error"] = "等了 %.1fs 没有出现新的匹配日志" % timeout
        _append_hint(out, "确认游戏在前台未暂停（mwctl focus），或用 --grep/--component 放宽过滤条件。")
    if not collected and getattr(args, "grep", None):
        _append_hint(out, _LOGS_GREP_ZERO_HINT)
    return out


async def cmd_logs(b, args):
    """P1-3/4：读游戏内真实脚本调试日志（ScriptLog 缓存，read_debug_log）。
    游戏侧返回的条目组间乱序（脚本条目没有 timestamp，table.sort 当 0 排）、limit 也不是 tail 语义。
    这里一次拉满 500 组 → flatten_log 按消息里的 [(HH:MM:SS.mmm)] 排序 → 过滤 → 取最后 N 条。
    v1.5.0：--wait-new / --follow 轮询等待新日志。"""
    if getattr(args, "wait_new", False) or getattr(args, "follow", False):
        return await _cmd_logs_watch(b, args)
    try:
        lg = await b.call("read_debug_log", {"limit": 500})
    except ToolError as e:
        return {"ok": False, "error": e.message[:400],
                "hint": "游戏内调试日志没开：先在调试面板打开「全量监控」并触发一次脚本，再读日志。"}
    total_groups = len(lg.get("entries") or [])
    flat_all = flatten_log(lg)
    buf_state = _log_buffer_state(lg, flat_all)
    total = len(flat_all)
    flat = _filter_logs(flat_all, args)
    matched = len(flat)
    tail = int(getattr(args, "tail", 50) or 0)
    shown = flat[-tail:] if tail > 0 else flat
    cleared = False
    if getattr(args, "clear", False):
        try:
            await b.call("read_debug_log", {"limit": 1, "clear": True})
            cleared = True
        except ToolError:
            cleared = False
    out = {
        "ok": True, "debug_enabled": True,
        "total_groups": total_groups, "total_messages": total, "matched": matched, "returned": len(shown),
        "tail": tail if tail > 0 else None, "cleared": cleared,
        "entries": [{
            "time": e.get("ts"), "level": e.get("level_name"), "cmp_name": e.get("cmp_name"),
            "cmpid": e.get("cmpid"), "script_type": e.get("script_type"),
            "message": e.get("message"), "param": e.get("param"),
        } for e in shown],
    }
    out.update(buf_state)
    if getattr(args, "clear", False):
        out["cleared_count"] = total if cleared else 0
        out["cleared_groups"] = total_groups if cleared else 0
        out["entries_are_before_clear"] = True
        if cleared:
            out["clear_note"] = "entries 是清空前读到的最后 N 条；游戏内调试日志缓存已清空（cleared_count=%d）" % total
    if buf_state["buffer_full"]:
        _append_hint(out, _LOG_BUFFER_FULL_HINT)
    if getattr(args, "grep", None) and matched == 0:
        _append_hint(out, _LOGS_GREP_ZERO_HINT)
    return out


async def cmd_list(b, args):
    comps = await list_components(b)
    return {"count": len(comps), "components": comps}


async def cmd_check(b, args):
    code = read_text(args.script)
    res = dict(await check_code(b, code))
    issues = static_check_lua(code)
    res["static_errors"] = [x for x in issues if x.get("severity") == "error"]
    res["static_warnings"] = [x for x in issues if x.get("severity") == "warning"]
    if res["static_errors"]:
        res["ok"] = False
        extra = "; ".join(x["message"] for x in res["static_errors"][:3])
        res["message"] = ((res.get("message") or "") + " | " + extra).strip(" |")
    return res


async def cmd_run(b, args):
    code = read_text(args.script)
    rep = await do_run(b, code, name=args.name, display_name=args.display_name,
                       owid=args.owid, expects=args.expect, timeout=args.timeout,
                       keep_playing=args.keep_playing, force_new=args.new,
                       release_cursor=(not getattr(args, "no_release_cursor", False)),
                       open_ui=getattr(args, "open_ui", None),
                       send_chat=getattr(args, "send_chat", None),
                       recent_logs=getattr(args, "recent_logs", 15),
                       allow_static=getattr(args, "allow_static", False),
                       ignore_other_errors=getattr(args, "ignore_other_errors", False),
                       keep_pos=getattr(args, "keep_pos", False),
                       log_tags=getattr(args, "log_tag", None),
                       fresh_ui=getattr(args, "fresh_ui", False))
    return rep


async def cmd_play(b, args):
    """v1.6.0：组合冒烟命令。
    编辑器态自动点「试玩」进入 → fixwin → --fresh-ui 隐藏残留 UI → mwctl ensure-play 切到准星捕获态
    → （有 --target）可先 --move-to/--stand-offset 换站位，再 world click-block → --expect-log 断言
    → mwctl snap 截图 → 默认留在试玩；加 --back-to-editor 才退出。
    已在试玩态（isEditorMode=false）则跳过「进入试玩」，直接做后面的步骤。
    不带 --target 时只做：进试玩→清 UI→切准星→(可选)传送/等日志断言→截图，可用于 UI/流程冒烟。
    """
    t0 = time.time()
    steps = []
    out = {"ok": False, "action": "play", "steps": steps}
    target = [int(v) for v in args.target] if getattr(args, "target", None) else None
    if target:
        out["target"] = target
    move_to = getattr(args, "move_to", None)
    stand_offset = getattr(args, "stand_offset", None)
    if stand_offset and not target:
        out["error"] = "--stand-offset 需要同时给 --target X Y Z（偏移相对目标方块计算）"
        out["duration_s"] = round(time.time() - t0, 2)
        return out
    if move_to and stand_offset:
        out["error"] = "--move-to 和 --stand-offset 只能给一个"
        out["duration_s"] = round(time.time() - t0, 2)
        return out
    script_path = getattr(args, "script", None)
    script_name = getattr(args, "name", None)
    if bool(script_path) != bool(script_name):
        out["error"] = "v1.7.0：--script 和 --name 必须同时给（先部署脚本再冒烟），例如 `modgen play --script a.lua --name demo --shot smoke`"
        out["duration_s"] = round(time.time() - t0, 2)
        return out
    # v1.8.0（P1-2）：already_playing 固定表示「整条命令开始前是否已在试玩态」；
    # state_before 表示「进入 play/冒烟阶段前（可选部署之后）的即时状态」；entered_playtest 表示本次调用是否触发了进试玩。
    try:
        state_initial = await get_state(b)
    except Exception:
        state_initial = None
    was_playing_before = (state_initial == "false")
    out["state_initial"] = state_initial
    out["was_playing_before_deploy"] = was_playing_before
    out["already_playing"] = was_playing_before
    deploy_entered = False
    out["deploy_entered_playtest"] = False

    async def take_shot():
        if not getattr(args, "shot", None):
            return None
        ok_s, sdata, serr = _mwctl_snap_json(args.shot)
        out["shot"] = _play_shot_payload(args.shot, ok_s, sdata, serr)
        steps.append("snap %s -> %s" % (args.shot, "ok" if ok_s else "FAIL"))
        return ok_s

    def finish(ok=None):
        if ok is not None:
            out["ok"] = bool(ok)
        out["duration_s"] = round(time.time() - t0, 2)
        return out

    # v1.7.0：可选先部署脚本（--script F --name N），省掉 run + play 两轮进出试玩
    if script_path and script_name:
        if not os.path.isfile(script_path):
            out["stage"] = "deploy"
            out["error"] = "脚本文件不存在: %s" % os.path.abspath(script_path)
            return finish(False)
        try:
            with open(script_path, "r", encoding="utf-8-sig") as f:
                code = f.read()
        except Exception as exc:
            out["stage"] = "deploy"
            out["error"] = "读取脚本失败: %s" % exc
            return finish(False)
        dep_timeout = float(getattr(args, "deploy_timeout", 2.0) or 2.0)
        dep_t0 = time.time()
        dep = await do_run(
            b, code, name=script_name, display_name=script_name,
            owid=getattr(args, "owid", DEFAULT_OWID) or DEFAULT_OWID,
            expects=[], timeout=dep_timeout, keep_playing=True,
            release_cursor=False, recent_logs=8, fresh_ui=False,
        )
        dep["deploy_wall_s"] = round(time.time() - dep_t0, 2)
        out["deploy"] = dep
        deploy_entered = bool(dep.get("entered_playtest"))
        out["deploy_entered_playtest"] = deploy_entered
        diag = dep.get("diagnosis") if isinstance(dep.get("diagnosis"), dict) else {}
        phase = diag.get("phase") if isinstance(diag, dict) else None
        fatal_deploy = (not dep.get("deployed")) or (phase not in (None, "no_output", "no_logs", "no_log"))
        out["deploy_fatal"] = bool(fatal_deploy)
        steps.append("deploy %s -> %s" % (script_name, "FAIL" if fatal_deploy else "ok"))
        if fatal_deploy:
            out["stage"] = "deploy"
            out["error"] = dep.get("error") or (diag.get("summary") if isinstance(diag, dict) else None) \
                or "脚本部署/运行失败（见 deploy）"
            errs = dep.get("errors") or []
            if errs:
                out["deploy_errors"] = errs[:5]
            return finish(False)
        _mwctl("fixwin", quiet=True)

    st = await get_state(b)
    out["state_before"] = st
    enter_clicked = False
    if st == "true":
        _mwctl("fixwin", quiet=True)
        try:
            await b.call("read_debug_log", {"limit": 1, "clear": True})
        except ToolError:
            pass
        path = await click_node(b, "runModel")
        steps.append("click runModel -> %s" % path)
        if not path:
            out["stage"] = "enter-play"
            out["error"] = "找不到/点不到编辑器里的试玩按钮（runModel）"
            return finish(False)
        enter_t0 = time.time()
        deadline = enter_t0 + float(getattr(args, "enter_timeout", 30.0) or 30.0)
        entered, retried = False, False
        while time.time() < deadline:
            st2 = await get_state(b)
            if st2 == "false":
                entered = True
                break
            if not retried and time.time() > enter_t0 + 8:
                retried = True
                p2 = await click_node(b, "runModel", quiet=True)
                steps.append("retry click runModel -> %s" % p2)
            await asyncio.sleep(0.5)
        enter_clicked = entered
        if not entered:
            out["entered_playtest"] = False
            out["stage"] = "enter-play"
            out["error"] = "点了 runModel 但 %.0fs 内 isEditorMode 没变 false" % float(getattr(args, "enter_timeout", 30.0) or 30.0)
            return finish(False)
        _mwctl("fixwin", quiet=True)
    elif st == "false":
        out.pop("already_playing", None)  # 统一在末尾按「命令开始前」语义写入
    else:
        out["entered_playtest"] = False
        out["stage"] = "state"
        out["error"] = "当前不在编辑器或试玩态（isEditorMode=%s）；先在编辑器里打开世界" % st
        return finish(False)
    out["entered_playtest"] = bool(deploy_entered or enter_clicked)
    out["already_playing"] = bool(was_playing_before)
    out["was_playing_before_deploy"] = bool(was_playing_before)
    out["state_before_deploy"] = state_initial
    out["state_before_play_phase"] = st
    out["already_playing_after_deploy"] = (st == "false")

    if getattr(args, "fresh_ui", True):
        fu = await hide_all_ui_views(b)
        out["fresh_ui"] = fu
        steps.append("fresh-ui -> ok=%s %s" % (fu.get("ok"), (fu.get("detail") or fu.get("error") or "")[:120]))

    if getattr(args, "capture", True):
        et = float(getattr(args, "ensure_timeout", 15.0) or 15.0)
        rt = int(getattr(args, "retries", 4) or 4)
        ok_ep, ep = _mwctl("ensure-play", "--timeout", str(et), "--retries", str(rt),
                           quiet=True, timeout=max(40.0, et + 15.0))
        out["ensure_play"] = {"ok": bool(ok_ep), "detail": ep}
        steps.append("ensure-play -> %s" % ("ok" if ok_ep else "FAIL"))
        if not ok_ep:
            out["stage"] = "ensure-play"
            out["error"] = "mwctl ensure-play 失败（没切到准星捕获态）: %s" % (ep or "")[:200]
            out["hint"] = "确认游戏在前台试玩；残留 UI 可加 --fresh-ui，或手动 mwctl ensure-play 看细节"
            await take_shot()
            return finish(False)

    if target:
        cb = await cmd_world_click_block(b, args)
        out["click_block"] = cb
        steps.append("click-block %s -> %s%s" % (
            target, "ok" if cb.get("ok") else "FAIL",
            (" @" + str(cb.get("stage"))) if cb.get("stage") else ""))
        if not cb.get("ok"):
            out["stage"] = cb.get("stage") or "click-block"
            out["error"] = cb.get("error") or "点方块失败"
            if cb.get("hint"):
                out["hint"] = cb.get("hint")
            if cb.get("blocked_by"):
                out["blocked_by"] = cb.get("blocked_by")
            await take_shot()
            return finish(False)
    else:
        if move_to:
            ok_m, detail = await _set_ugc_player_pos(b, [int(v) for v in move_to])
            await asyncio.sleep(0.4)
            out["stand"] = {"ok": bool(ok_m), "move_to": list(move_to), "detail": detail}
            steps.append("stand %s -> %s" % (list(move_to), "ok" if ok_m else "FAIL"))
            if not ok_m:
                out["stage"] = "stand"
                out["error"] = "传送玩家失败: %s" % detail
                await take_shot()
                return finish(False)
        expects = list(getattr(args, "expect_log", None) or [])
        if expects:
            try:
                await b.call("read_debug_log", {"limit": 1, "clear": True})
                out["logs_cleared"] = True
            except Exception as exc:
                out["logs_cleared"] = False
                out["logs_clear_error"] = str(exc)[:160]
            await asyncio.sleep(max(0.0, float(getattr(args, "wait", 0.8) or 0.0)))
            try:
                lg = await b.call("read_debug_log", {"limit": 500})
                texts = [entry_text(e) for e in flatten_log(lg)]
            except Exception as exc:
                out["stage"] = "log"
                out["error"] = "读调试日志失败: %s" % str(exc)[:200]
                await take_shot()
                return finish(False)
            matched, missing = _match_log_expects(texts, expects)
            out["matched_logs"], out["missing_logs"] = matched, missing
            if missing:
                out["stage"] = "expect-log"
                out["error"] = "没在调试日志里找到: %s" % " | ".join(missing)
                out["logs_tail"] = [t[:200] for t in texts[-12:]]
                await take_shot()
                return finish(False)

    await take_shot()
    if getattr(args, "back_to_editor", False):
        # v1.7.0：--back-to-editor 前先释放准星捕获；否则光标锁在 3D 视角里，click_node 点不到暂停/编辑按钮
        _mwctl("cursor", "release", quiet=True)
        ok_b, bsteps = await ensure_editor(b)
        steps.extend(bsteps)
        out["back_to_editor"] = ok_b
    out["ok"] = True
    return finish(True)


async def _chat_send_words(b, words, seq=None, timeout=8.0, dry_run=False):
    """往聊天框发一条 mw 指令给 mwtest 并等 [MWTEST] RSP（cmd_chat / cmd_testenv 共用）。"""
    cc = _chat_contract()
    words = list(words or [])
    if not words:
        return {"ok": False, "error": "用法：modgen chat <cmd> [args...]，如 modgen chat ping / modgen chat sky 5 150"}
    cmd, cargs = words[0], [str(x) for x in words[1:]]
    seq = seq if seq is not None else (int(time.time()) % 1000000)
    try:
        chat = cc.build_chat(seq, cmd, *cargs)
    except Exception as e:
        return {"ok": False, "error": "编码失败: %s" % e, "seq": seq, "cmd": cmd, "args": cargs}
    out = {"ok": False, "seq": seq, "cmd": cmd, "args": cargs, "chat": chat}
    if dry_run:
        out["ok"] = True
        out["dry_run"] = True
        return out
    ok_send, detail = send_chat_text(chat)
    out["send"] = {"ok": bool(ok_send), "detail": detail}
    if not ok_send:
        out["error"] = "聊天发送失败（mwctl type 失败）: %s" % detail
        return out
    t0 = time.time()
    deadline = t0 + float(timeout)
    rsp, rsp_raw = None, ""
    lines = []
    while True:
        try:
            lg = await b.call("read_debug_log", {"limit": 500})
            entries = flatten_log(lg)
        except ToolError as e:
            out["error"] = "read_debug_log 失败: %s" % e.message[:200]
            return out
        lines = []
        rsp, rsp_raw = None, ""
        for e in entries:
            msg = e.get("message") or ""
            if "[MWTEST]" not in msg:
                continue
            lines.append(msg)
            p = cc.parse_line(msg)
            if p and p.get("kind") == "rsp" and str(p.get("seq")) == str(seq):
                rsp, rsp_raw = p, msg   # flatten_log 按时间升序：同 seq 取最后一条（最新）
        if rsp is not None:
            break
        if time.time() >= deadline:
            break
        await asyncio.sleep(0.4)
    out["waited_s"] = round(time.time() - t0, 2)
    if rsp is None:
        out["error"] = "等了 %ss 没等到 [MWTEST] RSP seq=%s（mwtest 在跑吗？聊天发出去了吗？）" % (timeout, seq)
        out["mwtest_tail"] = lines[-8:]
        return out
    out["status"] = rsp.get("status")
    out["data"] = rsp.get("data")
    out["raw"] = rsp.get("raw")
    out["rsp_line"] = rsp_raw
    out["ok"] = (rsp.get("status") == "OK")
    if not out["ok"]:
        out["error"] = "mwtest 回了 ERR: %s" % (rsp.get("data") or {}).get("msg")
    return out


async def cmd_chat(b, args):
    """1.4.0：往聊天框发一条 `mw` 指令给测试模组 mwtest，等 `[MWTEST] RSP <seq>` 并解码（一步到位）。

    聊天框从输入到脚本收到走的是「真按键」（mwctl key enter → type → key enter），
    RSP 从调试日志 read_debug_log 里捞（脚本 print 都在 system 组，直接按消息全量翻）。
    """
    seq = args.seq if getattr(args, "seq", None) is not None else (int(time.time()) % 1000000)
    return await _chat_send_words(b, getattr(args, "words", None), seq=seq,
                                  timeout=args.timeout, dry_run=bool(getattr(args, "dry_run", False)))


def _testenv_backup_path():
    p = os.environ.get("MWCE_TESTENV_BACKUP")
    if p:
        return p
    la = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(la, "MWCE", "logs", "testenv_last.json")


def _testenv_read_backup():
    p = _testenv_backup_path()
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f), p
    except Exception:
        return None, p


def _testenv_write_backup(path, data):
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True, None
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, str(e)[:200])


def _testenv_pos_parts(pos):
    """ping 的 pos 可能是 'x,y,z' 字符串或数字；拆成 3 个字符串坐标。"""
    if isinstance(pos, (list, tuple)) and len(pos) >= 3:
        return [str(pos[0]), str(pos[1]), str(pos[2])]
    if pos is None:
        return None
    parts = str(pos).replace(" ", "").split(",")
    if len(parts) < 3:
        return None
    return parts[:3]


async def cmd_testenv(b, args):
    """v1.8.0：测试环境一条龙（依赖已部署的 mwtest 测试模组）。
    正常：确认 mwtest 已部署 → ping 记基线并备份 → 依次 sky / time / weather / moblock → 末尾 ping 复核。
    --restore：读上次备份，恢复 刷怪锁(若曾锁) / 玩家坐标 / 时间 / 天气。
    --dry-run：不碰游戏，只输出每条要发的聊天指令（测试/审阅用）。
    """
    out = {"ok": False, "action": "testenv", "steps": [], "changed": []}
    timeout = float(getattr(args, "timeout", 8.0) or 8.0)
    dry = bool(getattr(args, "dry_run", False))
    restore = bool(getattr(args, "restore", False))
    cc = _chat_contract()

    def plan_chat(cmd, *cargs, seq=1):
        try:
            return {"cmd": cmd, "args": [str(x) for x in cargs],
                    "chat": cc.build_chat(seq, cmd, *[str(x) for x in cargs])}
        except Exception as e:
            return {"cmd": cmd, "args": [str(x) for x in cargs], "error": str(e)}

    # --- 组装要执行的指令 ---
    seq_base = (int(time.time() * 1000) % 500000) * 2 + 100
    seq_i = [0]

    def next_seq():
        seq_i[0] += 1
        return seq_base + seq_i[0]

    if restore:
        bk, bk_path = _testenv_read_backup()
        out["backup_path"] = bk_path
        if not bk:
            out["error_kind"] = "no_testenv_backup"
            out["error"] = "没有找到测试环境备份文件: %s" % bk_path
            out["hint"] = "先用 `modgen testenv sky ...`（或任意修改时间的 testenv 命令）建立备份；备份会记录当时的坐标/时间/天气"
            return out
        orig = bk.get("original") or bk.get("baseline") or {}
        acts = []
        if bk.get("moblock_locked"):
            acts.append(("moblock", ["off"]))
        pos = _testenv_pos_parts(orig.get("pos"))
        if pos:
            acts.append(("tp", pos))
        if orig.get("hours") is not None:
            acts.append(("time", [str(orig["hours"])]))
        if orig.get("weather") is not None:
            acts.append(("weather", [str(orig["weather"])]))
        if dry:
            out["ok"] = True
            out["dry_run"] = True
            out["plan"] = [plan_chat(c, *a, seq=next_seq()) for c, a in acts]
            return out
    else:
        acts = []
        if not getattr(args, "no_sky", False):
            acts.append(("sky", [str(getattr(args, "size", 5)), str(getattr(args, "alt", 150)),
                                  str(getattr(args, "block", "auto"))]))
        if getattr(args, "time", None) is not None:
            acts.append(("time", [str(args.time)]))
        if getattr(args, "weather", None) is not None:
            acts.append(("weather", [str(args.weather)]))
        if getattr(args, "moblock", None) in ("on", "off"):
            acts.append(("moblock", [str(args.moblock)]))
        if not acts:
            out["ok"] = False
            out["error_kind"] = "nothing_to_do"
            out["error"] = "没有指定任何动作（--no-sky 时至少给 --time / --weather / --moblock 之一）"
            return out
        if dry:
            out["ok"] = True
            out["dry_run"] = True
            out["plan"] = [plan_chat(c, *a, seq=next_seq()) for c, a in acts]
            return out

    # --- 真实执行：先确认 mwtest 已部署（不自动添加，避免污染用户世界） ---
    try:
        comps = await list_components(b)
    except Exception as e:
        out["error_kind"] = "list_components_failed"
        out["error"] = "读取组件列表失败: %s: %s" % (type(e).__name__, str(e)[:200])
        return out
    has_test = any(c.get("display_name") == "mwtest" for c in (comps or []))
    out["mwtest_deployed"] = bool(has_test)
    if not has_test:
        tpath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testmod.lua")
        out["error_kind"] = "mwtest_not_deployed"
        out["error"] = "当前世界没有部署 mwtest 测试模组，testenv 不会自动添加组件"
        out["hint"] = ("先部署：`modgen run --script %s --name mwtest --keep-playing --timeout 8 --log-tag MWTEST`"
                       "（部署后留在试玩态再跑 testenv）" % tpath)
        return out

    async def do(cmd, cargs, seq=None):
        r = await _chat_send_words(b, [cmd] + list(cargs), seq=seq or next_seq(), timeout=timeout)
        ok = bool(r.get("ok"))
        step = {"cmd": cmd, "args": list(cargs), "ok": ok,
                "seq": r.get("seq"), "chat": r.get("chat")}
        if ok:
            step["data"] = r.get("data")
        else:
            step["error"] = r.get("error") or "mwtest 无应答"
            if r.get("status"):
                step["status"] = r.get("status")
            if r.get("mwtest_tail"):
                step["mwtest_tail"] = r.get("mwtest_tail")
        out["steps"].append(step)
        return ok, r

    # ping 基线
    okp, rp = await do("ping", [])
    if not okp:
        out["stage"] = "ping"
        out["error_kind"] = "mwtest_no_response"
        out["error"] = "mwtest 没有应答 ping：%s" % (rp.get("error") or "")
        out["hint"] = ("确认游戏在试玩态、mwtest 是在当前试玩里启动的（重新 run --script ... --name mwtest --keep-playing），"
                       "并确认聊天框可用（mwctl type/enter）")
        return out
    baseline = rp.get("data") or {}
    out["baseline"] = baseline

    if restore:
        # 逐条恢复；失败项保留在 steps 并汇总
        for cmd, cargs in acts:
            ok, r = await do(cmd, cargs)
            if ok:
                out["changed"].append("%s %s" % (cmd, " ".join(cargs)))
            else:
                out.setdefault("warnings", []).append("%s %s 恢复失败: %s" % (cmd, " ".join(cargs), r.get("error")))
        bk_path = out.get("backup_path") or _testenv_backup_path()
        try:
            bk2 = json.load(open(bk_path, "r", encoding="utf-8"))
        except Exception:
            bk2 = {}
        bk2["restored_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        bk2["moblock_locked"] = False
        bk2["last_restore"] = {"changed": list(out["changed"]), "warnings": out.get("warnings", [])}
        okw, errw = _testenv_write_backup(bk_path, bk2)
        out["backup_updated"] = bool(okw)
        if not okw:
            out["backup_update_error"] = errw
        out["ok"] = all(s.get("ok") for s in out["steps"]) if out["steps"] else False
        # 末尾 ping 复核
        okf, rf = await do("ping", [])
        if okf:
            out["final"] = rf.get("data")
        else:
            out.setdefault("warnings", []).append("恢复后复核 ping 失败: %s" % (rf.get("error") or ""))
        out["ok"] = bool(out["ok"] and all(s.get("ok") for s in out["steps"] if s.get("cmd") != "ping"))
        return out

    # 正常：读/合并备份后执行
    old_bk, bk_path = _testenv_read_backup()
    out["backup_path"] = bk_path
    keep_orig = None
    old_locked = False
    if old_bk and not old_bk.get("restored_at"):
        keep_orig = old_bk.get("original") or old_bk.get("baseline")
        old_locked = bool(old_bk.get("moblock_locked"))
    original = keep_orig or baseline
    record = {"saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
              "baseline": baseline, "original": original,
              "moblock_locked": old_locked, "changed": list(out["changed"])}
    okw, errw = _testenv_write_backup(bk_path, record)
    out["backup_saved"] = bool(okw)
    if not okw:
        out["backup_error"] = errw

    for cmd, cargs in acts:
        ok, r = await do(cmd, cargs)
        if ok:
            out["changed"].append("%s %s" % (cmd, " ".join(cargs)))
        else:
            out["stage"] = cmd
            out["error_kind"] = "testenv_step_failed"
            out["error"] = "testenv 步骤失败: %s %s -> %s" % (cmd, " ".join(cargs), r.get("error") or "")
            out["hint"] = "前面的步骤已生效（见 steps/changed）；可 `modgen testenv --restore` 还原到基线"
            # 仍把已生效的 moblock 状态记录进备份，便于 restore 时解锁
            if old_locked or any(x.startswith("moblock on") for x in out["changed"]):
                record["moblock_locked"] = True
            record["changed"] = list(out["changed"])
            _testenv_write_backup(bk_path, record)
            return out

    if any(x.startswith("moblock on") for x in out["changed"]):
        record["moblock_locked"] = True
    elif any(x.startswith("moblock off") for x in out["changed"]):
        record["moblock_locked"] = False
    record["changed"] = list(out["changed"])
    okw2, errw2 = _testenv_write_backup(bk_path, record)
    out["backup_updated"] = bool(okw2)
    if not okw2:
        out["backup_update_error"] = errw2

    # 末尾 ping 复核
    okf, rf = await do("ping", [])
    if okf:
        out["final"] = rf.get("data")
    else:
        out.setdefault("warnings", []).append("末尾复核 ping 失败: %s" % (rf.get("error") or ""))
    out["ok"] = True  # 所有动作步骤均成功；末尾 ping 失败仅记 warning
    out["summary"] = ("基线=pos:%s hours:%s weather:%s → 已执行 %s；还原用 `modgen testenv --restore`"
                      % (baseline.get("pos"), baseline.get("hours"), baseline.get("weather"),
                         ", ".join(out["changed"])))
    return out


_ENV_PRESETS = None


def _env_presets_module():
    """加载 tools/env_presets.py（声明式测试工位；仓库布局与安装布局都在 <PKG>/tools 下）。"""
    global _ENV_PRESETS
    if _ENV_PRESETS is not None:
        return _ENV_PRESETS
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    for rel in (os.path.join("..", "tools", "env_presets.py"),
                os.path.join("..", "scripts", "env_presets.py")):
        p = os.path.normpath(os.path.join(here, rel))
        if os.path.isfile(p):
            spec = importlib.util.spec_from_file_location("mwce_env_presets", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _ENV_PRESETS = mod
            return mod
    raise RuntimeError("找不到 tools/env_presets.py（安装包不完整？）")


def _workbench_backup_path():
    p = os.environ.get("MWCE_WORKBENCH_BACKUP")
    if p:
        return p
    la = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(la, "MWCE", "logs", "workbench_last.json")


def _workbench_read_backup():
    p = _workbench_backup_path()
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f), p
    except Exception:
        return None, p


def _workbench_write_backup(path, data):
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True, None
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, str(e)[:200])


def _wb_preview_steps(cc, steps):
    """dry-run：给可发聊天指令的步骤补上编码后的 chat 预览（坐标占位符步骤只留 args）。"""
    out = []
    for i, st in enumerate(steps, 1):
        item = dict(st)
        cmd = st.get("cmd")
        args = list(st.get("args") or [])
        if cmd == "mwp":
            try:
                sub = args[0] if args else "list"
                rest = args[1:]
                item["chat"] = _tp_build_chat(i, sub, *((rest + [None, None])[:2]))
            except Exception as e:
                item["chat_error"] = str(e)
        elif cmd and not any("<" in str(a) for a in args):
            try:
                item["chat"] = cc.build_chat(i, cmd, *args)
            except Exception as e:
                item["chat_error"] = str(e)
        out.append(item)
    return out


async def _workbench_up(b, args, timeout=None):
    """workbench up：按预设造工位并保存备份；含 TEST_PARAMS 覆盖登记。"""
    ep = _env_presets_module()
    cc = _chat_contract()
    name = getattr(args, "preset", None)
    timeout = float(timeout or getattr(args, "timeout", 8.0) or 8.0)
    out = {"ok": False, "action": "workbench", "subaction": "up", "preset": name,
           "steps": [], "changed": []}
    if not name:
        out["error_kind"] = "usage_error"
        out["error"] = "用法：modgen workbench up <preset> [--param k=v ...] [--test-param KEY=VALUE ...]"
        out["hint"] = "可用预设：`modgen workbench list`"
        return out
    try:
        ov = ep.parse_param_pairs(getattr(args, "param", None))
        preset, params = ep.resolve_preset(name, ov)
        tps = ep.parse_test_params(getattr(args, "test_param", None))
    except Exception as e:
        out["error_kind"] = "invalid_param"
        out["error"] = str(e)
        out["hint"] = "用 `modgen workbench show %s` 看可用参数与默认值" % name
        return out

    dry = bool(getattr(args, "dry_run", False))
    if dry or b is None:
        plan = ep.plan_preview(preset, params, tps)
        plan["steps"] = _wb_preview_steps(cc, plan["steps"])
        out.update({"ok": True, "dry_run": True, "params": params, "plan": plan,
                    "layout": plan["layout"], "steps": plan["steps"],
                    "relaxed_params": plan["relaxed_params"]})
        out["summary"] = "dry-run：预设 %s 将执行 %d 步（未连游戏）" % (name, len(plan["steps"]))
        if plan["relaxed_params"]:
            out["relaxed_notice"] = "本次计划使用 TEST_PARAMS 放宽: " + ", ".join(
                "%s=%s" % (x["key"], x["value"]) for x in plan["relaxed_params"])
        return out

    # v1.9.2：真机实测捕获态下聊天注入更容易丢消息；先释放准星（run 会在点击前重新 ensure-play）
    _release_cursor_if_captured(b)

    # --- 确认真实游戏里部署了 mwtest ---
    try:
        comps = await list_components(b)
    except Exception as e:
        out["error_kind"] = "list_components_failed"
        out["error"] = "读取组件列表失败: %s: %s" % (type(e).__name__, str(e)[:200])
        return out
    has_test = any(c.get("display_name") == "mwtest" for c in (comps or []))
    out["mwtest_deployed"] = bool(has_test)
    if not has_test:
        tpath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testmod.lua")
        out["error_kind"] = "mwtest_not_deployed"
        out["error"] = "当前世界没有部署 mwtest 测试模组，workbench 不会自动添加组件"
        out["hint"] = ("先部署：`modgen run --script %s --name mwtest --keep-playing --timeout 8 --log-tag MWTEST`"
                       "（部署后留在试玩态再跑 workbench）" % tpath)
        return out

    seq_base = (int(time.time() * 1000) % 500000) * 2 + 100
    seq_i = [0]

    def next_seq():
        seq_i[0] += 1
        return seq_base + seq_i[0]

    # --- ping 基线 ---
    rp = await _workbench_chat(b, ["ping"], next_seq(), timeout)
    okp = bool(rp.get("ok"))
    if not okp:
        out["stage"] = "ping"
        out["error_kind"] = "mwtest_no_response"
        out["error"] = "mwtest 没有应答 ping：%s" % (rp.get("error") or "")
        out["hint"] = ("确认游戏在试玩态、mwtest 在当前试玩里启动（重新 run --script ... --name mwtest --keep-playing），"
                       "并确认聊天框可用（mwctl type/enter）")
        return out
    baseline = rp.get("data") or {}
    out["baseline"] = baseline
    pos_parts = _testenv_pos_parts(baseline.get("pos"))
    if not pos_parts:
        out["stage"] = "ping"
        out["error_kind"] = "bad_baseline_pos"
        out["error"] = "ping 没有返回可用坐标：%r" % (baseline.get("pos"),)
        return out
    try:
        cx = int(math.floor(float(pos_parts[0])))
        cz = int(math.floor(float(pos_parts[2])))
        top = int(params.get("alt", 150))
    except Exception as e:
        out["error_kind"] = "bad_baseline_pos"
        out["error"] = "解析基线坐标失败: %s" % e
        return out

    plan = ep.build_plan(preset, params, center=[cx, top, cz], test_params=tps)

    # --- 备份：若上一轮工位还没 down，保留它的 original 基线 ---
    old_bk, bk_path = _workbench_read_backup()
    out["backup_path"] = bk_path
    keep_orig = None
    old_locked = False
    old_tps = {}
    if old_bk and not old_bk.get("restored_at"):
        keep_orig = old_bk.get("original") or old_bk.get("baseline")
        old_locked = bool(old_bk.get("moblock_locked"))
        old_tps = dict(old_bk.get("test_params") or {})
    original = keep_orig or baseline
    merged_tps = dict(old_tps)
    merged_tps.update(tps)
    record = {"saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
              "baseline": baseline, "original": original, "preset": name,
              "params": params, "layout": plan["layout"], "placed": [],
              "moblock_locked": old_locked, "test_params": merged_tps,
              "changed": [], "ui_opened": None}

    async def do_cmd(cmd, cargs):
        r = await _workbench_chat(b, [cmd] + list(cargs), next_seq(), timeout)
        ok = bool(r.get("ok"))
        data = r.get("data") if ok else None
        step = {"op": cmd, "cmd": cmd, "args": list(cargs), "ok": ok, "seq": r.get("seq"),
                "chat": r.get("chat")}
        if ok:
            step["data"] = data
        else:
            step["error"] = r.get("error") or "mwtest 无应答"
            if r.get("status"):
                step["status"] = r.get("status")
        out["steps"].append(step)
        return ok, r, data, step

    # 先写一次备份，保证中途失败也可 down
    okw, errw = _workbench_write_backup(bk_path, record)
    out["backup_saved"] = bool(okw)
    if not okw:
        out["backup_error"] = errw

    for st in plan["steps"]:
        op = st.get("op")
        if op == "ui_open":
            uiid = st["args"][0]
            rr = await open_ui_view(b, uiid)
            step = {"op": op, "ok": bool(rr.get("ok")), "uiid": uiid, "detail": rr.get("detail")}
            if not rr.get("ok"):
                step["error"] = rr.get("detail") or rr.get("error") or "OpenUIView 失败"
            out["steps"].append(step)
            if not step["ok"]:
                out["stage"] = "ui_open"
                out["error_kind"] = "workbench_step_failed"
                out["error"] = "预打开 UI 失败: %s" % step["error"]
                out["hint"] = "确认 UI 工程 uiid 属于当前世界；前面步骤已生效，可 `modgen workbench down` 还原"
                record["changed"] = list(out["changed"])
                _workbench_write_backup(bk_path, record)
                return out
            record["ui_opened"] = uiid
            out["changed"].append("ui_open %s" % uiid)
            continue

        if op == "test_param":
            # v1.9.1：TEST_PARAMS 必须走 mwp 协议到被测脚本的 test_params.lua，并等 [TEST] RSP 确认；
            # 不再误发到 mwtest 自己的 param 调试表（那样脚本里的 TP:get() 根本收不到）。
            targs = list(st.get("args") or [])
            tsub = targs[0] if targs else "set"
            tk = targs[1] if len(targs) > 1 else ""
            tv = targs[2] if len(targs) > 2 else ""
            pseq = next_seq()
            try:
                tchat = _tp_build_chat(pseq, tsub, tk, tv)
            except Exception as e:
                out["steps"].append({"op": "test_param", "cmd": "mwp", "ok": False,
                                     "args": targs, "error": str(e)})
                out["stage"] = "test_param"
                out["error_kind"] = "invalid_param"
                out["error"] = "TEST_PARAMS 参数非法: %s" % e
                out["hint"] = "key/value 不能为空或含空白；value 为数字时会自动 alpha 编码"
                record["changed"] = list(out["changed"])
                _workbench_write_backup(bk_path, record)
                return out
            tr = await _tp_rpc(b, pseq, tchat, timeout)
            tstep = {"op": "test_param", "cmd": "mwp", "args": targs, "ok": bool(tr.get("ok")),
                     "seq": pseq, "chat": tchat}
            if not tr.get("ok"):
                tstep["error"] = tr.get("error") or "TEST_PARAMS 无回执"
                tstep["error_kind"] = tr.get("error_kind")
                out["steps"].append(tstep)
                out["stage"] = "test_param"
                out["error_kind"] = tr.get("error_kind") or "workbench_step_failed"
                out["error"] = "TEST_PARAMS 放宽失败: %s=%s -> %s" % (tk, tv, tr.get("error") or "")
                out["hint"] = tr.get("hint") or (
                    "被测脚本需内嵌 modgen/test_params.lua，初始化 MWCE_TestParams({...}) 并 TP:attach(self)；"
                    "前面的步骤已生效，可 `modgen workbench down` 还原")
                record["changed"] = list(out["changed"])
                _workbench_write_backup(bk_path, record)
                return out
            if tr.get("data") is not None:
                tstep["data"] = tr.get("data")
            if tr.get("rsp") is not None:
                tstep["rsp"] = tr.get("rsp")
            out["steps"].append(tstep)
            out["changed"].append("test_param %s=%s" % (tk, tv))
            continue

        cmd = st.get("cmd")
        cargs = list(st.get("args") or [])
        ok, r, data, step = await do_cmd(cmd, cargs)
        if ok and op == "place":
            want = int(params["block"])
            now = (data or {}).get("now")
            if now is not None and str(now) != str(want):
                ok = False
                step["ok"] = False
                step["error"] = "place 回读不一致：期望 id=%s，实际 %s" % (want, now)
        if ok and op == "sky":
            placed = (data or {}).get("placed")
            reused = (data or {}).get("reused")
            placed_zero = placed is not None and str(placed) == "0"
            reused_nz = reused is not None and str(reused) != "0"
            if placed_zero and not reused_nz:
                ok = False
                step["ok"] = False
                step["error"] = "sky 平台没有放下任何方块（placed=0；上方被非同类方块占用）"
            elif placed_zero and reused_nz:
                out.setdefault("warnings", []).append(
                    "sky 复用已有平台方块 reused=%s（上次 down 留下的高空平台可复用）" % reused)
        if ok:
            out["changed"].append("%s %s" % (cmd, " ".join(cargs)))
            if op == "place" and data is not None:
                record["placed"].append({
                    "pos": [int(cargs[1]), int(cargs[2]), int(cargs[3])], "block": int(cargs[0]),
                    "before": data.get("was"), "after": data.get("now")})
            if op == "moblock" and cargs and cargs[0] == "on":
                record["moblock_locked"] = True
            if op == "moblock" and cargs and cargs[0] == "off":
                record["moblock_locked"] = False
        else:
            out["stage"] = op or cmd
            out["error_kind"] = "workbench_step_failed"
            out["error"] = "workbench 步骤失败: %s %s -> %s" % (cmd, " ".join(cargs), step.get("error") or "")
            out["hint"] = "前面已生效的步骤见 steps/changed；可 `modgen workbench down` 还原到基线"
            record["changed"] = list(out["changed"])
            _workbench_write_backup(bk_path, record)
            return out

    record["changed"] = list(out["changed"])
    okw2, errw2 = _workbench_write_backup(bk_path, record)
    out["backup_updated"] = bool(okw2)
    if not okw2:
        out["backup_update_error"] = errw2

    rf = await _chat_send_words(b, ["ping"], seq=next_seq(), timeout=timeout)
    okf = bool(rf.get("ok"))
    if okf:
        out["final"] = rf.get("data")
    else:
        out.setdefault("warnings", []).append("末尾复核 ping 失败: %s" % (rf.get("error") or ""))

    out["ok"] = True
    out["params"] = params
    out["layout"] = plan["layout"]
    out["placed"] = record["placed"]
    out["relaxed_params"] = plan["relaxed_params"]
    if plan["relaxed_params"]:
        out["relaxed_notice"] = "本次运行使用 TEST_PARAMS 放宽: " + ", ".join(
            "%s=%s" % (x["key"], x["value"]) for x in plan["relaxed_params"])
    target = plan["layout"].get("target")
    out["summary"] = ("工位 %s 就绪：%s；目标方块=%s%s；还原用 `modgen workbench down`"
                      % (name, ", ".join(out["changed"]) or "无", target or "无",
                         "；TEST_PARAMS 放宽 %d 项" % len(plan["relaxed_params"]) if plan["relaxed_params"] else ""))
    return out


def _release_cursor_if_captured(b=None):
    """v1.9.2：真机实测捕获态下聊天注入更容易丢消息；仅在 captured=True 时切换为自由光标
    （mwctl cursor release 是切换键，重复按会把光标重新捕获，必须先看 info）。
    单测里的 _FakeBridge 带 mwce_fake=True，不触发真实 mwctl。"""
    if b is not None and getattr(b, "mwce_fake", False):
        return False, ""
    try:
        _, info = _mwctl("info", quiet=True, timeout=15)
        info = info or ""
        # 真机输出格式：`光标: (x,y)  捕获(captured): True  clip=...`；兼容无「捕获」前缀的旧格式
        if "captured): True" in info or "captured: True" in info:
            return _mwctl("cursor", "release", quiet=True)
    except Exception:
        pass
    return False, ""


async def _workbench_chat(b, words, seq, timeout):
    """v1.9.2：workbench 专用聊天调用——真机偶发首次 Enter/type 丢失（聊天框没开或刚点完方块失焦），
    每次发送前若处于捕获态先按 ~ 释放（mwctl cursor release 是切换键）；无回执时 0.6s 后重发一次。"""
    _release_cursor_if_captured(b)
    r = await _chat_send_words(b, words, seq=seq, timeout=timeout)
    if (not r.get("ok") and r.get("waited_s") is not None and not r.get("rsp_line")
            and not r.get("status")):
        log("[workbench] %s 首次无应答，0.6s 后重发一次" % " ".join(map(str, words)))
        _release_cursor_if_captured(b)
        await asyncio.sleep(0.6)
        r2 = await _chat_send_words(b, words, seq=seq, timeout=timeout)
        if r2.get("ok") or r2.get("rsp_line") or r2.get("status"):
            r2["retried_after_timeout"] = True
            return r2
        r["retry_attempted"] = True
        r["retry_error"] = r2.get("error")
    return r


async def _workbench_down(b, args=None, timeout=None):
    """workbench down / --restore：按备份还原玩家位置/时间/天气/刷怪锁/预开的 UI，并清 TEST_PARAMS（mwtest param + 被测脚本 mwp）。"""
    ep = _env_presets_module()
    cc = _chat_contract()
    timeout = float(timeout or getattr(args, "timeout", 8.0) or 8.0)
    dry = bool(getattr(args, "dry_run", False))
    out = {"ok": False, "action": "workbench", "subaction": "down", "steps": [], "changed": []}
    bk, bk_path = _workbench_read_backup()
    out["backup_path"] = bk_path
    if not bk:
        out["error_kind"] = "no_workbench_backup"
        out["error"] = "没有找到工位备份文件: %s" % bk_path
        out["hint"] = "先 `modgen workbench up <preset>` 或 `modgen workbench run <preset>`"
        return out
    if bk.get("restored_at") and not dry:
        out["error_kind"] = "already_restored"
        out["error"] = "上一轮工位已在 %s 还原；若要重新造工位用 workbench up/run" % bk.get("restored_at")
        out["hint"] = "备份仍保留在 backup_path，可用 --dry-run 查看上次还原计划"
        return out
    orig = bk.get("original") or bk.get("baseline") or {}
    acts = []
    if bk.get("moblock_locked"):
        acts.append({"kind": "mw", "cmd": "moblock", "args": ["off"]})
    if bk.get("ui_opened"):
        acts.append({"kind": "ui_close", "uiid": bk.get("ui_opened")})
    pos = _testenv_pos_parts(orig.get("pos"))
    if pos:
        acts.append({"kind": "mw", "cmd": "tp", "args": pos})
    if orig.get("hours") is not None:
        acts.append({"kind": "mw", "cmd": "time", "args": [str(orig["hours"])]})
    if orig.get("weather") is not None:
        acts.append({"kind": "mw", "cmd": "weather", "args": [str(orig["weather"])]})
    acts.append({"kind": "mw", "cmd": "param", "args": ["clear"]})
    if bk.get("test_params"):
        # 被测脚本内嵌的 test_params.lua 不认 mwtest 的 param 表，必须单独 mwp clear 并等 [TEST] RSP
        acts.append({"kind": "mwp", "cmd": "clear", "args": []})
    out["preset"] = bk.get("preset")
    out["relaxed_params"] = [{"key": k, "value": v} for k, v in (bk.get("test_params") or {}).items()]

    seq_base = (int(time.time() * 1000) % 500000) * 2 + 100
    seq_i = [0]

    def next_seq():
        seq_i[0] += 1
        return seq_base + seq_i[0]

    if dry or b is None:
        out["ok"] = True
        out["dry_run"] = True
        plan = []
        for a in acts:
            if a["kind"] == "mw":
                c, ar = a["cmd"], list(a["args"])
                plan.append({"cmd": c, "args": ar, "chat": cc.build_chat(next_seq(), c, *ar)})
            elif a["kind"] == "mwp":
                sq = next_seq()
                plan.append({"cmd": "mwp", "args": ["clear"], "seq": sq, "chat": _tp_build_chat(sq, "clear")})
            else:
                plan.append({"cmd": "ui_close", "uiid": a["uiid"], "chat": None})
        out["plan"] = plan
        out["note"] = "dry-run：不连游戏，只生成还原指令计划"
        return out

    # v1.9.2：down 常在 click-block 的捕获态之后立刻跑，先释放准星再发聊天，避免 Enter 被游戏吞掉
    _release_cursor_if_captured(b)

    try:
        comps = await list_components(b)
    except Exception as e:
        out["error_kind"] = "list_components_failed"
        out["error"] = "读取组件列表失败: %s: %s" % (type(e).__name__, str(e)[:200])
        return out
    has_test = any(c.get("display_name") == "mwtest" for c in (comps or []))
    out["mwtest_deployed"] = bool(has_test)
    if not has_test:
        out["error_kind"] = "mwtest_not_deployed"
        out["error"] = "当前世界没有部署 mwtest 测试模组，无法通过聊天通道还原工位"
        out["hint"] = "重新部署 mwtest 后再执行 workbench down；原始基线仍在备份里"
        return out

    rp = await _workbench_chat(b, ["ping"], next_seq(), timeout)
    if not rp.get("ok"):
        out["stage"] = "ping"
        out["error_kind"] = "mwtest_no_response"
        out["error"] = "mwtest 没有应答 ping：%s" % (rp.get("error") or "")
        return out
    out["baseline_before_down"] = rp.get("data") or {}

    for a in acts:
        if a["kind"] == "ui_close":
            uiid = a["uiid"]
            rr = await _hide_ui_view(b, uiid)
            step = {"cmd": "ui_close", "uiid": uiid, "ok": bool(rr.get("ok")),
                    "detail": rr.get("detail") or rr.get("error")}
            if step["ok"]:
                out["changed"].append("ui_close %s" % uiid)
            else:
                step["error"] = rr.get("error") or rr.get("detail") or "HideUIView 失败"
                out.setdefault("warnings", []).append("ui_close %s 还原失败: %s" % (uiid, step["error"]))
            out["steps"].append(step)
            continue
        if a["kind"] == "mwp":
            tseq = next_seq()
            tchat = _tp_build_chat(tseq, "clear")
            rr = await _tp_rpc(b, tseq, tchat, timeout)
            step = {"cmd": "mwp", "sub": "clear", "args": [], "ok": bool(rr.get("ok")),
                    "seq": tseq, "chat": tchat}
            if rr.get("ok"):
                if rr.get("data") is not None:
                    step["data"] = rr.get("data")
                if rr.get("rsp") is not None:
                    step["rsp"] = rr.get("rsp")
                out["changed"].append("mwp clear")
            else:
                step["error"] = rr.get("error") or "mwp clear 无回执"
                step["error_kind"] = rr.get("error_kind")
                out.setdefault("warnings", []).append("mwp clear 还原失败: %s" % step["error"])
            out["steps"].append(step)
            continue
        cmd, cargs = a["cmd"], list(a["args"])
        r = await _workbench_chat(b, [cmd] + cargs, next_seq(), timeout)
        step = {"cmd": cmd, "args": cargs, "ok": bool(r.get("ok")), "seq": r.get("seq"),
                "chat": r.get("chat")}
        if r.get("ok"):
            step["data"] = r.get("data")
            out["changed"].append("%s %s" % (cmd, " ".join(cargs)))
        else:
            step["error"] = r.get("error") or "mwtest 无应答"
            out.setdefault("warnings", []).append("%s %s 还原失败: %s" % (cmd, " ".join(cargs), step["error"]))
        out["steps"].append(step)

    all_ok = all(s.get("ok") for s in out["steps"])
    if all_ok:
        bk["restored_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    else:
        # 部分失败不写 restored_at，备份保持可重试；已成功的子项按实际结果清除
        bk.pop("restored_at", None)
    if any(s.get("cmd") == "moblock" and s.get("ok") for s in out["steps"]):
        bk["moblock_locked"] = False
    if any(s.get("cmd") == "ui_close" and s.get("ok") for s in out["steps"]):
        bk["ui_opened"] = None
    bk["last_restore"] = {"changed": list(out["changed"]), "warnings": out.get("warnings", []), "ok": all_ok}
    okw, errw = _workbench_write_backup(bk_path, bk)
    out["backup_updated"] = bool(okw)
    if not okw:
        out["backup_update_error"] = errw

    rf = await _workbench_chat(b, ["ping"], next_seq(), timeout)
    if rf.get("ok"):
        out["final"] = rf.get("data")
    else:
        out.setdefault("warnings", []).append("还原后复核 ping 失败: %s" % (rf.get("error") or ""))
    out["ok"] = all_ok
    out["restored"] = all_ok
    if bk.get("placed"):
        out["leftover_platform"] = {
            "note": "高空平台/目标方块留在高空（避免误写回地面）；玩家/时间/天气/刷怪锁/OPEN的UI/TEST_PARAMS 已还原",
            "placed": bk.get("placed"), "layout": bk.get("layout")}
    if all_ok:
        out["summary"] = "已还原 %s（%s）" % (bk.get("preset"), ", ".join(out["changed"]) or "无动作")
    else:
        out["summary"] = ("还原未完成 %s：部分步骤失败（备份保留，可重试 `modgen workbench down`；见 warnings）"
                          % bk.get("preset"))
    return out


async def cmd_workbench(b, args):
    """v1.9.0 声明式测试工位：list / show / up / run / down。"""
    ep = _env_presets_module()
    action = getattr(args, "action", None)
    out = {"ok": False, "action": "workbench", "subaction": action}
    if action == "list":
        items = []
        for p in ep.list_presets():
            v = ep.default_view(p)
            v["defaults"] = {k: spec.get("default") for k, spec in (p.get("params") or {}).items()}
            items.append(v)
        out.update({"ok": True, "count": len(items), "presets": items,
                    "usage": "modgen workbench show <preset>；modgen workbench up <preset> [--param k=v]；modgen workbench run <preset> [--param k=v] [--expect-log X] [--shot]；modgen workbench down"})
        return out
    if action == "show":
        name = getattr(args, "preset", None)
        if not name:
            out["error_kind"] = "usage_error"
            out["error"] = "用法：modgen workbench show <preset>"
            return out
        try:
            preset = ep.get_preset(name)
            _, params = ep.resolve_preset(name, {})
        except Exception as e:
            out["error_kind"] = "unknown_preset"
            out["error"] = str(e)
            return out
        out.update({"ok": True, "preset": ep.default_view(preset), "defaults": params,
                    "example": "modgen workbench up %s" % name})
        return out
    if action == "down":
        return await _workbench_down(b, args)
    if action == "up":
        return await _workbench_up(b, args)
    if action == "run":
        name = getattr(args, "preset", None)
        if not name:
            out["error_kind"] = "usage_error"
            out["error"] = "用法：modgen workbench run <preset> [--param k=v] [--test-param K=V] [--expect-log X] [--shot]"
            return out
        if getattr(args, "dry_run", False) or b is None:
            up = await _workbench_up(None, args)
            up["subaction"] = "run"
            if up.get("ok"):
                layout = up.get("layout") or {}
                up["run_plan"] = {
                    "click": ("modgen auto: ensure-play → world click-block %s → expect-log → shot → down"
                              % (layout.get("target") or "无目标方块")),
                    "target": layout.get("target"),
                    "after_run": "down（自动还原；--keep 可保留工位）",
                }
            return up
        up = await _workbench_up(b, args, timeout=getattr(args, "timeout", 8.0))
        out.update({"preset": name, "up": up, "relaxed_params": up.get("relaxed_params", []),
                    "relaxed_notice": up.get("relaxed_notice")})
        if not up.get("ok"):
            out["ok"] = False
            out["error_kind"] = up.get("error_kind") or "workbench_up_failed"
            out["error"] = up.get("error") or "workbench up 失败"
            out["hint"] = up.get("hint")
            return out
        layout = up.get("layout") or {}
        target = layout.get("target")
        keep = bool(getattr(args, "keep", False))
        core_ok = True
        if target:
            if not getattr(args, "no_ensure_play", False) and not layout.get("ui"):
                ok_ep, o_ep = _mwctl("ensure-play", quiet=True, timeout=30)
                out["ensure_play"] = {"ok": bool(ok_ep), "detail": (o_ep or "")[:200]}
            click_args = argparse.Namespace(
                cmd="world", coords=target, coordinates=target, target=target, no_aim=False, dry_run=False,
                rounds=int(getattr(args, "rounds", 8)),
                deg_per_px=float(getattr(args, "deg_per_px", 0.165)),
                steps=int(getattr(args, "steps", 8)),
                max_step=int(getattr(args, "max_step", 160)),
                settle=float(getattr(args, "settle", 0.35)),
                move_to=None, stand_offset=None,
                button=getattr(args, "button", None),
                safe=bool(getattr(args, "safe", False)),
                allow_vdesk_left=bool(getattr(args, "allow_vdesk_left", False)),
                wait=float(getattr(args, "wait", 0.8)),
                expect_log=list(getattr(args, "expect_log", None) or []),
                shot=getattr(args, "shot", None))
            click_out = await cmd_world_click_block(b, click_args)
            out["click"] = click_out
            if click_out.get("shot"):
                out["shot"] = click_out.get("shot")
            core_ok = bool(click_out.get("ok"))
        else:
            if getattr(args, "expect_log", None):
                out.setdefault("warnings", []).append(
                    "无目标方块的预设不执行点击/--expect-log 断言；--expect-log 已忽略（可用 modgen logs --grep）")
            shot_tag = getattr(args, "shot", None)
            if shot_tag:
                ok_s, sdata, serr = _mwctl_snap_json(shot_tag)
                shot = _play_shot_payload(shot_tag, ok_s, sdata, serr)
                out["shot"] = shot
                core_ok = bool(shot.get("ok"))
            else:
                core_ok = True
        if keep:
            out["down"] = {"skipped": True, "note": "--keep：保留工位，稍后手动 `modgen workbench down`"}
            down_ok = True
        else:
            down = await _workbench_down(b, args, timeout=getattr(args, "timeout", 8.0))
            out["down"] = down
            down_ok = bool(down.get("ok"))
        out["ok"] = bool(up.get("ok") and core_ok and down_ok)
        if not out["ok"]:
            if not core_ok and not out.get("error_kind"):
                out["error_kind"] = (out.get("click") or {}).get("error_kind") or "workbench_run_failed"
                out["error"] = (out.get("click") or {}).get("error") or "工位已造好但点击/断言/截图失败"
                out["hint"] = (out.get("click") or {}).get("hint") or "看 out.click；工位还原结果见 out.down"
            elif not down_ok and not out.get("error_kind"):
                out["error_kind"] = down.get("error_kind") or "workbench_down_failed"
                out["error"] = down.get("error") or "测试完成但工位还原失败"
                out["hint"] = "看 out.down；可稍后重试 `modgen workbench down`"
        out["summary"] = "workbench run %s：%s" % (name, "OK" if out["ok"] else "失败（见 error/click/down）")
        return out
    out["error_kind"] = "usage_error"
    out["error"] = "用法：modgen workbench list | show <preset> | up <preset> | run <preset> | down"
    return out


def _tp_numeric(s):
    return bool(re.fullmatch(r"-?\d+(?:\.\d+)?", str(s)))


def _tp_encode_value(v):
    """TEST_PARAMS 值编码：纯数字 -> n + alpha（nbf=15）；其它词原样（不能含空白）。"""
    s = str(v)
    if _tp_numeric(s):
        out = []
        for ch in s:
            if ch.isdigit():
                out.append(chr(ord("a") + int(ch)))
            elif ch == "-":
                out.append("k")
            elif ch == ".":
                out.append("l")
        return "n" + "".join(out)
    if not s or re.search(r"\s", s):
        return None
    return s


def _tp_build_chat(seq, sub, key=None, value=None):
    cc = _chat_contract()
    parts = ["mwp", cc.encode_number(seq), str(sub)]
    if key is not None:
        k = str(key)
        if not k or re.search(r"\s", k):
            raise ValueError("TEST_PARAMS key 不能为空或含空白：%r" % key)
        parts.append(k)
    if value is not None:
        ev = _tp_encode_value(value)
        if ev is None:
            raise ValueError("TEST_PARAMS value 不能含空白：%r" % (value,))
        parts.append(ev)
    return " ".join(parts)


async def _tp_rpc(b, seq, chat, timeout=8.0, retries=1):
    """v1.9.1：发送一条 mwp 聊天并轮询 [TEST] RSP <enc_seq>；cmd_testparams 与 workbench 共用。
    v1.9.2：真机发现聊天注入偶发丢消息（type 成功但游戏没收到 PlayerInputContent），
    首次无回执时 0.6s 后用同一 seq 重发一次（set/list/clear 都幂等）。"""
    enc_seq = _chat_contract().encode_number(seq)
    timeout = float(timeout or 8.0)
    out = {"ok": False, "seq": seq, "chat": chat}
    marker = "[TEST] RSP " + enc_seq + " "
    rsp_line = None
    attempts = 0
    t0 = time.time()
    while attempts <= int(retries or 0) and rsp_line is None:
        attempts += 1
        ok_send, detail = send_chat_text(chat)
        out["send"] = {"ok": bool(ok_send), "detail": detail}
        if not ok_send:
            out["error_kind"] = "send_failed"
            out["error"] = "聊天发送失败（mwctl type 失败）: %s" % detail
            return out
        deadline = time.time() + timeout
        while True:
            try:
                lg = await b.call("read_debug_log", {"limit": 500})
                entries = flatten_log(lg)
            except ToolError as e:
                out["error_kind"] = "read_log_failed"
                out["error"] = "read_debug_log 失败: %s" % e.message[:200]
                return out
            for e in entries:
                msg = e.get("message") or ""
                if marker in msg:
                    rsp_line = msg[msg.index(marker):].strip()
            if rsp_line:
                break
            if time.time() >= deadline:
                break
            await asyncio.sleep(0.4)
        if rsp_line is None and attempts <= int(retries or 0):
            log("[tp_rpc] %s 首次无回执，0.6s 后重发一次" % chat)
            await asyncio.sleep(0.6)
    out["waited_s"] = round(time.time() - t0, 2)
    if attempts > 1:
        out["attempts"] = attempts
    if not rsp_line:
        out["error_kind"] = "testparams_no_response"
        out["error"] = "等了 %ss 没等到 [TEST] RSP %s（模组脚本内嵌 test_params.lua 并调用 TP:attach(self) 了吗？）" % (
            round(timeout * attempts, 2), enc_seq)
        out["hint"] = "把 modgen/test_params.lua 内容放进模组脚本，初始化 MWCE_TestParams({...}) 并 TP:attach(self)；也可先用 modgen testparams set <key> <value> --dry-run 看聊天文本"
        return out
    out["rsp_line"] = rsp_line
    tail = rsp_line[len(marker):].strip()
    if tail.startswith("OK"):
        out["ok"] = True
        body = tail[2:].strip()
        out["data"] = {}
        for tok in body.split():
            if "=" in tok:
                k, v = tok.split("=", 1)
                out["data"][k] = v
        out["rsp"] = body
    else:
        out["error_kind"] = "testparams_err"
        out["error"] = tail
        out["status"] = "ERR"
    return out


async def cmd_testparams(b, args):
    """v1.9.0：TEST_PARAMS 条件降级——发 mwp set/list/clear 给模组内嵌的 test_params.lua 并等 [TEST] RSP。"""
    action = getattr(args, "action", None)
    out = {"ok": False, "action": "testparams", "subaction": action}
    key = getattr(args, "key", None)
    value = getattr(args, "value", None)
    if action == "set" and (key is None or value is None):
        out["error_kind"] = "usage_error"
        out["error"] = "用法：modgen testparams set <key> <value>"
        return out
    if action == "list" and (key or value):
        out["error_kind"] = "usage_error"
        out["error"] = "用法：modgen testparams list"
        return out
    seq = getattr(args, "seq", None)
    if seq is None:
        seq = int(time.time() * 1000) % 90000 + 1000
    try:
        if action == "set":
            chat = _tp_build_chat(seq, "set", key, value)
        elif action == "clear":
            chat = _tp_build_chat(seq, "clear", key if key else None, None)
        else:
            chat = _tp_build_chat(seq, "list")
    except Exception as e:
        out["error_kind"] = "invalid_param"
        out["error"] = str(e)
        return out
    out.update({"seq": seq, "key": key, "value": value, "chat": chat})
    if getattr(args, "dry_run", False):
        out["ok"] = True
        out["dry_run"] = True
        out["hint"] = "把这段 chat 发到游戏聊天框（或省略 --dry-run 让 modgen 真发并等 [TEST] RSP）"
        return out
    timeout = float(getattr(args, "timeout", 8.0) or 8.0)
    out.update(await _tp_rpc(b, seq, chat, timeout))
    return out


async def cmd_delete(b, args):
    comps = await list_components(b)
    uiid = args.uiid
    if not uiid:
        match = [c for c in comps if c["display_name"] == args.name]
        if not match:
            return {"ok": False, "error": "component not found: %s" % args.name, "components": comps}
        uiid = match[0]["uiid"]
    out = await b.lua(LUA_REMOVE % lua_str(uiid))
    res = {"uiid": uiid, "lua": out}
    try:
        d = await b.call("delete_asset", {"kind": "resource", "uuid": uiid, "confirm": True})
        res["delete_asset"] = d
    except ToolError as e:
        res["delete_asset_error"] = e.message[:300]
    res["ok"] = True
    res["remaining"] = await list_components(b)
    return res


async def cmd_attach(b, args):
    """把组件挂到世界节点并保存（script / trigger 均可用）。"""
    comps = await list_components(b)
    uiid = args.uiid
    if not uiid:
        match = [c for c in comps if c["display_name"] == args.name]
        if not match:
            return {"ok": False, "error": "component not found: %s" % args.name, "components": comps}
        uiid = match[0]["uiid"]
    out = (await b.lua(LUA_ATTACH % lua_str(uiid)) or "").strip()
    ok = out.startswith("OK")
    res = {"ok": ok, "uiid": uiid, "raw": out}
    if "\t" in out:
        body = out.split("\t", 1)[1]
        if ok:
            d = {}
            for tok in body.split():
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    d[k] = (v == "true") if v in ("true", "false") else v
            res["attach"] = d
        else:
            res["error"] = body
    return res


async def cmd_cleanup(b, args):
    comps = await list_components(b)
    targets = [c for c in comps if c["display_name"].startswith(args.prefix)]
    removed = []
    for c in targets:
        out = await b.lua(LUA_REMOVE % lua_str(c["uiid"]))
        try:
            await b.call("delete_asset", {"kind": "resource", "uuid": c["uiid"], "confirm": True})
        except ToolError as e:
            pass
        removed.append({"uiid": c["uiid"], "display_name": c["display_name"], "lua": out})
    return {"removed": removed, "remaining": await list_components(b)}


async def cmd_heal(b, args):
    code = read_text(args.script)
    script_abs = os.path.abspath(args.script)
    workdir = args.workdir or os.path.join(os.path.dirname(script_abs), "heal_" + args.name)
    os.makedirs(workdir, exist_ok=True)
    history = []
    final = None
    last_code = code

    for rnd in range(1, args.rounds + 1):
        log("[heal] round %d/%d  name=%s" % (rnd, args.rounds, args.name))
        rep = await do_run(b, code, name=args.name, display_name=args.display_name,
                           owid=args.owid, expects=args.expect, timeout=args.timeout,
                           keep_playing=False, force_new=(args.new and rnd == 1))
        history.append(rep)
        if rep["ok"]:
            final = {"ok": True, "rounds": rnd, "history": history, "request": None}
            break

        # 写请求（给 fixer / 给 AI 看）
        req = {
            "round": rnd,
            "name": args.name,
            "display_name": args.display_name or args.name,
            "script": script_abs,
            "code": code,
            "diagnosis": rep.get("diagnosis"),
            "log_messages": rep.get("log_messages", []),
            "errors": rep.get("errors", []),
            "steps": rep.get("steps", []),
            "expects": args.expect or [],
        }
        req_path = os.path.join(workdir, "request_round%d.json" % rnd)
        write_text(req_path, json.dumps(req, ensure_ascii=False, indent=2))
        write_text(os.path.join(workdir, "round%d.lua" % rnd), code)

        if not args.fixer:
            final = {"ok": False, "need_fix": True, "rounds": rnd, "request": req_path,
                     "diagnosis": rep.get("diagnosis"), "history": history}
            break

        out_lua = os.path.join(workdir, "round%d.fixed.lua" % rnd)
        if os.path.exists(out_lua):
            os.remove(out_lua)
        cmdline = '%s "%s" "%s"' % (args.fixer, req_path, out_lua)
        log("[heal] fixer: " + cmdline)
        p = subprocess.run(cmdline, shell=True, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if p.stdout:
            log("[fixer stdout] " + p.stdout.strip()[:1500])
        if p.stderr:
            log("[fixer stderr] " + p.stderr.strip()[:1500])
        if p.returncode != 0 or not os.path.exists(out_lua):
            final = {"ok": False, "error": "fixer failed rc=%s" % p.returncode,
                     "rounds": rnd, "request": req_path, "history": history}
            break
        newcode = read_text(out_lua)
        if newcode.strip() == code.strip():
            final = {"ok": False, "error": "fixer produced no change",
                     "rounds": rnd, "request": req_path, "history": history}
            break
        code = newcode
        last_code = code

    if final is None:
        final = {"ok": False, "error": "rounds exhausted", "rounds": args.rounds,
                 "request": None, "history": history}

    final_path = os.path.join(workdir, "final.lua")
    write_text(final_path, last_code)
    final["workdir"] = workdir
    final["final_code"] = final_path
    return final


# --------------------------------------------------------------------------- #
# trigger（触发器数据层生成：spec → blocks → save → playtest → log verify）
# --------------------------------------------------------------------------- #
def cmd_trigger_offline(args):
    """trigger 的离线子命令：blocks（查目录）/ validate（校验 spec）。"""
    action = getattr(args, "trigger_cmd", None) or "apply"
    if action == "blocks":
        try:
            catalog = mwce_trigger.load_catalog(getattr(args, "catalog", None))
        except mwce_trigger.TriggerCatalogError as e:
            return {"ok": False, "error_kind": "catalog_unavailable", "error": str(e)}
        stats = mwce_trigger.catalog_stats(catalog)
        meta = {
            "schema": catalog.get("schema"), "captured_at": catalog.get("captured_at"),
            "source": catalog.get("source"), "stats": stats,
        }
        block_id = getattr(args, "block_id", None)
        if block_id is not None:
            detail = mwce_trigger.get_block_detail(catalog, block_id)
            if not detail:
                return {"ok": False, "error_kind": "unknown_block",
                        "error": "积木目录里没有 id=%s" % block_id,
                        "hint": "用 `modgen trigger blocks --search 关键词` 查可用积木 id", "catalog": meta}
            return {"ok": True, "catalog": meta, "block": detail}
        try:
            out = mwce_trigger.list_blocks(
                catalog, category=getattr(args, "block_type", None),
                search=getattr(args, "search", None), limit=getattr(args, "limit", 50),
            )
        except ValueError as e:
            return {"ok": False, "error_kind": "invalid_category", "error": str(e)}
        out["ok"] = True
        out["catalog"] = meta
        return out
    if action == "validate":
        spec_path = getattr(args, "spec", None)
        if not spec_path:
            return {"ok": False, "error_kind": "spec_required", "error": "缺少 --spec spec.json"}
        try:
            spec = mwce_trigger.read_spec_file(spec_path)
        except mwce_trigger.TriggerSpecError as e:
            return {"ok": False, "error_kind": e.kind, "error": e.message}
        try:
            catalog = mwce_trigger.load_catalog(getattr(args, "catalog", None))
        except mwce_trigger.TriggerCatalogError as e:
            return {"ok": False, "error_kind": "catalog_unavailable", "error": str(e)}
        val = mwce_trigger.validate_spec(spec, catalog)
        out = dict(val)
        out["spec"] = spec_path
        out["catalog"] = {
            "schema": catalog.get("schema"), "captured_at": catalog.get("captured_at"),
            "stats": mwce_trigger.catalog_stats(catalog),
        }
        return out
    return {"ok": False, "error_kind": "unsupported_action",
            "error": "trigger %s 需要在线执行" % action}


# --------------------------------------------------------------------------- #
# trigger（触发器数据层生成：spec → blocks → save → playtest → log verify）
# --------------------------------------------------------------------------- #
async def _ensure_trigger_component(b, args):
    """找现成触发器组件（--uiid / --name / 第一个），没有就自动创建并挂到世界。"""
    try:
        comps = await list_components(b)
    except Exception as e:
        return {"ok": False, "error_kind": "list_components_failed", "error": str(e)[:300]}
    trig = [c for c in comps if c.get("kind") == "trigger"]
    info = None
    uiid = getattr(args, "uiid", None)
    name = getattr(args, "name", None)
    if uiid:
        m = [c for c in trig if c["uiid"] == uiid]
        if not m:
            return {"ok": False, "error_kind": "trigger_not_found",
                    "error": "找不到 uiid=%s 的触发器组件" % uiid,
                    "trigger_components": [{"uiid": c["uiid"], "display_name": c["display_name"]} for c in trig]}
        info = {"ok": True, "uiid": m[0]["uiid"], "display_name": m[0]["display_name"],
                "attached": bool(m[0].get("attached")), "created": False}
    elif name:
        m = [c for c in trig if c["display_name"] == name]
        if not m:
            return {"ok": False, "error_kind": "trigger_not_found",
                    "error": "找不到 display_name=%s 的触发器组件" % name,
                    "trigger_components": [{"uiid": c["uiid"], "display_name": c["display_name"]} for c in trig]}
        info = {"ok": True, "uiid": m[0]["uiid"], "display_name": m[0]["display_name"],
                "attached": bool(m[0].get("attached")), "created": False}
    elif trig:
        attached = [c for c in trig if c.get("attached")]
        # 多个触发器时默认选 uiid 最大的（最新创建/挂上的），避免写到更早的测试组件里。
        pick = max(attached or trig, key=lambda c: c["uiid"])
        info = {"ok": True, "uiid": pick["uiid"], "display_name": pick["display_name"],
                "attached": bool(pick.get("attached")), "created": False}
    else:
        if getattr(args, "no_create", False):
            return {"ok": False, "error_kind": "no_trigger_component",
                    "error": "世界组件里没有 kind=trigger 的触发器组件（--no-create 禁止自动创建）",
                    "hint": "去掉 --no-create，或先用 create_component kind=trigger 建一个"}
        cname = (getattr(args, "create_name", None) or "modgen_trigger").strip() or "modgen_trigger"
        try:
            r = await b.call("create_component", {
                "kind": "trigger", "name": cname, "display_name": cname,
                "component_scope": "world", "open_editor": True,
            })
        except Exception as e:
            return {"ok": False, "error_kind": "create_component_failed",
                    "error": "create_component(kind=trigger) 失败：%s" % str(e)[:300]}
        comp = (r or {}).get("component") or {}
        new_uiid = comp.get("uiid") or comp.get("id") or comp.get("uuid")
        if not new_uiid:
            return {"ok": False, "error_kind": "create_component_failed",
                    "error": "create_component 返回里没有 component.uiuid",
                    "response": str(r)[:500]}
        info = {"ok": True, "uiid": new_uiid,
                "display_name": comp.get("display_name") or comp.get("name") or cname,
                "attached": bool(comp.get("attached")), "created": True,
                "requested_name": cname}
        await asyncio.sleep(0.5)

    if not info.get("attached"):
        try:
            out = (await b.lua(LUA_ATTACH % lua_str(info["uiid"])) or "").strip()
        except Exception as e:
            out = "ERR\t" + str(e)
        info["attach_out"] = out[:400]
        if not out.startswith("OK"):
            info["ok"] = False
            info["error_kind"] = "attach_failed"
            info["error"] = "挂接触发器组件到世界失败：%s" % out[:300]
            return info
        info["attached"] = True
    return info


async def _cmd_trigger_refresh(b, args):
    rep = {"ok": False, "steps": []}
    st = await get_state(b)
    if st != "true":
        ok, steps = await ensure_editor(b)
        rep["steps"].extend(steps)
        if not ok:
            rep["error_kind"] = "not_in_editor"
            rep["error"] = "not in editor (state=%s)" % st
            return rep
    comp = await _ensure_trigger_component(b, args)
    rep["component"] = comp
    if comp.get("created"):
        rep["steps"].append("created trigger component %s" % comp.get("uiid"))
    if comp.get("attach_out"):
        rep["steps"].append("attach: %s" % comp["attach_out"][:120])
    if not comp.get("ok"):
        rep["error_kind"] = comp.get("error_kind", "component_failed")
        rep["error"] = comp.get("error")
        return rep
    uiid = comp["uiid"]
    rep["uiid"] = uiid

    p = await click_node(b, "closeBtn", quiet=True)
    if p:
        rep["steps"].append("closed already-open screen: %s" % p)
        await asyncio.sleep(0.8)
    out = (await b.lua(LUA_OPEN_VC % lua_str(uiid)) or "").strip()
    if not out.startswith("OK"):
        rep["error_kind"] = "open_vc_failed"
        rep["error"] = "OpenVisualCode failed: " + out[:300]
        return rep
    rep["steps"].append("opened VisualCode")
    await asyncio.sleep(1.5)

    def _progress(done, total, _got):
        if done == total or done % 360 == 0:
            rep["steps"].append("dump defs %d/%d" % (done, total))

    try:
        res = await mwce_trigger.refresh_catalog_from_game(
            b, path=getattr(args, "catalog", None), progress=_progress)
    except Exception as e:
        rep["error_kind"] = "catalog_refresh_failed"
        rep["error"] = str(e)[:500]
        return rep
    rep["catalog"] = res
    rep["ok"] = bool(res.get("ok"))
    p = await click_node(b, "closeBtn", quiet=True)
    if p:
        rep["steps"].append("closed VisualCode")
    await asyncio.sleep(0.5)
    return rep


async def _cmd_trigger_apply(b, args):
    rep = {"ok": False, "steps": []}
    if not getattr(args, "spec", None):
        rep["error_kind"] = "spec_required"
        rep["error"] = "缺少 --spec spec.json（用法：modgen trigger apply --spec spec.json）"
        return rep
    try:
        spec = mwce_trigger.read_spec_file(args.spec)
    except mwce_trigger.TriggerSpecError as e:
        rep["error_kind"] = e.kind
        rep["error"] = e.message
        return rep

    # 0) 先用本地积木目录离线校验；目录缺失时退化为不校验（不阻塞旧 spec）
    catalog = mwce_trigger.load_catalog(required=False)
    if catalog:
        val = mwce_trigger.validate_spec(spec, catalog)
        rep["validation"] = {k: val.get(k) for k in ("ok", "valid", "errors", "warnings", "summary")}
        rep["validation"]["catalog_captured_at"] = catalog.get("captured_at")
        if not val.get("ok"):
            rep["error_kind"] = "spec_invalid"
            rep["error"] = "spec 校验失败：%d 个错误（详见 validation.errors）" % len(val.get("errors") or [])
            return rep
    else:
        rep["validation"] = {"ok": True, "skipped": True, "reason": "catalog_missing"}

    st = await get_state(b)
    if st != "true":
        ok, steps = await ensure_editor(b)
        rep["steps"].extend(steps)
        if not ok:
            rep["error_kind"] = "not_in_editor"
            rep["error"] = "not in editor (state=%s)" % st
            return rep

    # 0.5) 找触发器组件；没有就自动建一个并挂到世界
    comp = await _ensure_trigger_component(b, args)
    rep["component"] = comp
    if comp.get("created"):
        rep["steps"].append("created trigger component %s" % comp.get("uiid"))
    if comp.get("attach_out"):
        rep["steps"].append("attach: %s" % comp["attach_out"][:120])
    if not comp.get("ok"):
        rep["error_kind"] = comp.get("error_kind", "component_failed")
        rep["error"] = comp.get("error")
        return rep
    uiid = comp["uiid"]
    rep["uiid"] = uiid

    # 1) 若 VisualCode 界面已开着，先关；再打开（加载 MainWorkspace）
    p = await click_node(b, "closeBtn", quiet=True)
    if p:
        rep["steps"].append("closed already-open screen: %s" % p)
        await asyncio.sleep(0.8)
    out = (await b.lua(LUA_OPEN_VC % lua_str(uiid)) or "").strip()
    if not out.startswith("OK"):
        rep["error"] = "OpenVisualCode failed: " + out[:300]
        return rep
    rep["steps"].append("opened VisualCode")
    await asyncio.sleep(1.5)

    # 2) 造块 + 串链 + 写值 + SaveMainWorkspace
    out = (await b.lua(LUA_TRIGGER_BUILD.replace("__SPEC__", lua_lit(spec))) or "").strip()
    rep["build"] = out[:600]
    if not out.startswith("OK"):
        rep["error"] = "build failed: " + out[:600]
        return rep
    rep["steps"].append("built + saved")

    # 3) 关 → 重开 → 再保存 → 关（冲刷编译缓存，实测必要）
    await asyncio.sleep(0.4)
    p1 = await click_node(b, "closeBtn", quiet=True)
    await asyncio.sleep(1.0)
    out = (await b.lua(LUA_OPEN_VC % lua_str(uiid)) or "").strip()
    await asyncio.sleep(1.5)
    out2 = (await b.lua(LUA_SAVE_WS) or "").strip()
    await asyncio.sleep(0.4)
    p2 = await click_node(b, "closeBtn", quiet=True)
    await asyncio.sleep(1.0)
    rep["steps"].append("flush: close=%s reopen=%s resave=%s close=%s" %
                        (bool(p1), out[:30], out2[:60], bool(p2)))

    if args.skip_playtest:
        rep["ok"] = True
        return rep

    # 4) 试玩
    try:
        await b.call("read_debug_log", {"limit": 1, "clear": True})
    except ToolError:
        pass
    path = await click_node(b, "runModel")
    if not path:
        rep["error"] = "runModel click failed / not found"
        return rep
    entered = False
    dl = time.time() + 30.0
    while time.time() < dl:
        if (await get_state(b)) == "false":
            entered = True
            break
        await asyncio.sleep(0.5)
    rep["entered_playtest"] = entered
    if not entered:
        rep["error"] = "playtest did not start"
        return rep
    await asyncio.sleep(args.wait)

    # 5) 回编辑器 → 读日志 → expect
    ok, steps = await ensure_editor(b)
    rep["steps"].extend(steps)
    await asyncio.sleep(1.0)
    lg = await b.call("read_debug_log", {"limit": 200})
    entries = flatten_log(lg)
    texts = [entry_text(e) for e in entries]
    rep["log_count"] = len(entries)
    rep["log_texts"] = texts[:80]
    expects = args.expect if args.expect else (spec.get("expect") or [])
    joined = "\n".join(texts)
    missing = [x for x in expects if x not in joined]
    rep["expects"] = expects
    rep["expects_missing"] = missing
    rep["ok"] = (not missing) and (len(entries) > 0 if not expects else True)
    return rep


async def cmd_trigger(b, args):
    action = getattr(args, "trigger_cmd", None) or "apply"
    if action in ("blocks", "validate"):
        return cmd_trigger_offline(args)
    if action == "refresh":
        return await _cmd_trigger_refresh(b, args)
    if action == "apply":
        return await _cmd_trigger_apply(b, args)
    return {"ok": False, "error_kind": "unsupported_action",
            "error": "未知 trigger 子命令：%s" % action}


# --------------------------------------------------------------------------- #
# blueprint / prefab / shot （③ 资源目录探测的封装）
# --------------------------------------------------------------------------- #
async def cmd_blueprint(b, args):
    if args.bp_cmd == "list":
        r = await b.call("list_blueprints", {"limit": 300})
        bps = r.get("blueprints") or []
        kw = (args.filter or "").strip()
        if kw:
            bps = [x for x in bps if kw in (x.get("name") or "") or kw in (x.get("key") or "")]
        return {
            "ok": True,
            "total": r.get("total"),
            "count": len(bps),
            "blueprints": [{
                "name": x.get("name"), "key": x.get("key"), "dim": x.get("dim"),
                "type": x.get("blueprint_type"), "dim_loaded": x.get("dim_loaded"),
            } for x in bps],
        }
    # place
    a = {"blueprint_type": args.type or "official"}
    if args.name:
        a["name"] = args.name
    if args.key:
        a["key"] = args.key
    a["x"] = args.x
    a["y"] = args.y
    a["z"] = args.z
    if args.rotate is not None:
        a["rotate"] = args.rotate
    if args.mirror:
        a["mirrorX"] = True
    if args.replace_all:
        a["replaceAll"] = True
    tries = []
    placed = False
    r = {}
    for _ in range(12):
        r = await b.call("place_blueprint", a)
        tries.append({"ok": r.get("ok"), "placed": r.get("placed"), "pending": r.get("pending")})
        if r.get("placed") is True:
            placed = True
            break
        await asyncio.sleep(1.5)
    bpd = r.get("blueprint") or {}
    return {
        "ok": placed, "placed": placed, "tries": tries,
        "name": bpd.get("name"), "key": bpd.get("key"), "dim": bpd.get("dim"),
        "position": {"x": args.x, "y": args.y, "z": args.z},
    }


async def _resolve_material(b, spec, owid):
    """把 材质 id(8_s_xxx) / 图片 uuid(s_xxx) / 图片名(如 图片4) → 材质 id "8_s_xxx".
    实测（NOTES ⑨）：图片资源有 c_ 和 s_ 两份，材质 id = "8_" + s_ 那份的 uuid。"""
    spec = (spec or "").strip()
    if not spec:
        return None, {"via": "empty"}
    if spec.startswith("8_s_"):
        return spec, {"via": "material_id"}
    if spec.startswith("s_") and spec[2:].isdigit():
        return "8_" + spec, {"via": "image_uuid"}
    r = await b.call("list_resources", {"owid": owid, "name": spec, "limit": 100})
    res = r.get("resources") or []
    if not res:
        r = await b.call("list_resources", {"owid": owid, "name_contains": spec, "limit": 100})
        res = r.get("resources") or []
    cands = [e for e in res if str(e.get("uuid") or "").startswith("s_")]
    if not cands:
        cands = [e for e in res if str(e.get("assetType")) == "5"]
    if not cands:
        return None, {"via": "none",
                      "candidates": [{"uuid": e.get("uuid"), "name": e.get("name")} for e in res[:10]]}
    e = cands[0]
    return "8_" + str(e["uuid"]), {"via": "name", "image_uuid": e.get("uuid"),
                                    "name": e.get("name"), "matched": len(cands)}


def _find_prefab_uuid(r):
    if not isinstance(r, dict):
        return None
    for k in ("uuid", "prefab_uuid", "prefabUuid"):
        if r.get(k):
            return r[k]
    for k in ("prefab", "result", "data"):
        v = r.get(k)
        if isinstance(v, dict):
            u = _find_prefab_uuid(v)
            if u:
                return u
    return None


async def create_block_prefab(b, owid, name, material=None, block_kind="model", do_save=True):
    """MCP 快路径（不碰 UI，秒级）建自定义方块 prefab（NOTES ⑨）：
       create_prefab(source=block) → array_op set_member(Model.materialGroup[1].material)
       → prefab_session save → get_prefab_tree 回读校验。"""
    t0 = time.time()
    steps = []
    try:
        r = await b.call("create_prefab", {"source": "block", "block_kind": block_kind,
                                            "name": name, "owid": owid, "save": True, "validate": True})
    except ToolError as exc:
        return {"ok": False, "stage": "create_prefab", "error": str(exc), "elapsed": round(time.time() - t0, 2)}
    uuid = _find_prefab_uuid(r)
    steps.append({"step": "create_prefab", "ok": bool(uuid), "uuid": uuid,
                  "template_id": r.get("requested_template_id")})
    if not uuid:
        return {"ok": False, "stage": "create_prefab", "raw": r, "elapsed": round(time.time() - t0, 2)}

    if material:
        try:
            ao = await b.call("array_op", {"action": "set_member", "prefab_uuid": uuid, "owid": owid,
                                           "node_path": "0", "component_name": "Model",
                                           "property_name": "materialGroup", "index": 1,
                                           "member_name": "material", "value": material})
            applied = bool(ao.get("applied")) if isinstance(ao, dict) else False
        except ToolError as exc:
            return {"ok": False, "stage": "array_op", "error": str(exc), "uuid": uuid,
                    "elapsed": round(time.time() - t0, 2)}
        steps.append({"step": "array_op set_member", "ok": applied})
        if not applied:
            return {"ok": False, "stage": "array_op", "uuid": uuid, "raw": ao,
                    "elapsed": round(time.time() - t0, 2)}

    saved = None
    if do_save:
        try:
            sv = await b.call("prefab_session", {"action": "save", "uuid": uuid, "owid": owid})
            saved = bool(sv.get("saved"))
            steps.append({"step": "prefab_session save", "ok": saved, "bytes": sv.get("bytes")})
        except ToolError as exc:
            return {"ok": False, "stage": "prefab_session save", "error": str(exc), "uuid": uuid,
                    "elapsed": round(time.time() - t0, 2)}

    verified = None
    if material:
        try:
            tr = await b.call("get_prefab_tree", {"uuid": uuid, "owid": owid})
            verified = material in json.dumps(tr, ensure_ascii=False)
            steps.append({"step": "get_prefab_tree verify", "ok": verified})
        except ToolError as exc:
            steps.append({"step": "get_prefab_tree verify", "ok": False, "error": str(exc)[:200]})

    ok = (not do_save or saved is not False) and (verified is not False)
    return {"ok": bool(ok), "uuid": uuid, "name": name, "kind": block_kind,
            "material": material, "verified": verified, "saved": saved,
            "elapsed": round(time.time() - t0, 2), "steps": steps}


ITEM_KINDS = ["mess", "tool", "bow", "projectile_item", "food", "equipment", "gun"]


async def create_item_prefab(b, owid, name, item_kind, icon=None, props=None, do_save=True):
    """MCP 快路径建道具 prefab（NOTES ⑮）：
       create_prefab(source=item, item_kind) → 取根节点 uuid → node_component set
       （ItemEdit: name/desc/stackMax/customicon/icon/...）→ prefab_session save → get_prefab_tree 回读校验。
       icon: 图片资源 uuid（s_xxx；传 8_s_xxx 会自动去掉 8_ 前缀）。"""
    t0 = time.time()
    steps = []
    try:
        r = await b.call("create_prefab", {"source": "item", "item_kind": item_kind, "name": name,
                                            "owid": owid, "save": True, "validate": True})
    except ToolError as exc:
        return {"ok": False, "stage": "create_prefab", "error": str(exc), "elapsed": round(time.time() - t0, 2)}
    uuid = _find_prefab_uuid(r)
    steps.append({"step": "create_prefab", "ok": bool(uuid), "uuid": uuid,
                  "template_id": r.get("requested_template_id") if isinstance(r, dict) else None})
    if not uuid:
        return {"ok": False, "stage": "create_prefab", "raw": r, "elapsed": round(time.time() - t0, 2)}

    try:
        tr = await b.call("get_prefab_tree", {"uuid": uuid, "owid": owid})
    except ToolError as exc:
        return {"ok": False, "stage": "get_prefab_tree", "error": str(exc), "uuid": uuid,
                "elapsed": round(time.time() - t0, 2)}
    node_uuid = (((tr or {}).get("tree") or {}).get("root") or {}).get("uuid")
    if not node_uuid:
        return {"ok": False, "stage": "get_prefab_tree", "error": "no root.uuid", "uuid": uuid,
                "elapsed": round(time.time() - t0, 2)}

    to_set = {"name": name}
    to_set.update(props or {})
    if icon:
        to_set["customicon"] = True
        to_set["icon"] = icon[2:] if icon.startswith("8_") else icon
    for k, v in to_set.items():
        try:
            await b.call("node_component", {"action": "set", "owid": owid, "prefab_uuid": uuid,
                                            "node_uuid": node_uuid, "component_name": "ItemEdit",
                                            "property_name": k, "value": v})
        except ToolError as exc:
            return {"ok": False, "stage": "node_component set %s" % k, "error": str(exc), "uuid": uuid,
                    "elapsed": round(time.time() - t0, 2)}
    steps.append({"step": "node_component set ItemEdit", "ok": True, "props": sorted(to_set)})

    saved = None
    if do_save:
        try:
            sv = await b.call("prefab_session", {"action": "save", "uuid": uuid, "owid": owid})
            saved = bool(sv.get("saved"))
            ss = sv.get("save_status") if isinstance(sv.get("save_status"), dict) else {}
            steps.append({"step": "prefab_session save", "ok": saved, "bytes": sv.get("bytes"),
                          "ready": ss.get("ready"), "cfgId": ss.get("cfgId")})
        except ToolError as exc:
            return {"ok": False, "stage": "prefab_session save", "error": str(exc), "uuid": uuid,
                    "elapsed": round(time.time() - t0, 2)}

    verified = None
    try:
        tr2 = await b.call("get_prefab_tree", {"uuid": uuid, "owid": owid})
        s = json.dumps(tr2, ensure_ascii=False)
        checks = [str(to_set[k]) in s for k in ("icon", "desc") if k in to_set]
        verified = all(checks) if checks else True
        steps.append({"step": "get_prefab_tree verify", "ok": verified})
    except ToolError as exc:
        steps.append({"step": "get_prefab_tree verify", "ok": False, "error": str(exc)[:200]})

    ok = (not do_save or saved is not False) and (verified is not False)
    return {"ok": bool(ok), "uuid": uuid, "name": name, "kind": "item", "item_kind": item_kind,
            "icon": to_set.get("icon"), "props": sorted(to_set), "verified": verified, "saved": saved,
            "elapsed": round(time.time() - t0, 2), "steps": steps}


async def cmd_prefab(b, args):
    act = args.action
    if act == "tree":
        if not args.uuid:
            return {"ok": False, "error": "--uuid required for action=tree"}
        return await b.call("get_prefab_tree", {"owid": args.owid, "uuid": args.uuid})

    if act == "materials":
        r = await b.call("list_resources", {"owid": args.owid, "assetType": 5, "limit": 500})
        res = r.get("resources") or []
        mats = []
        kw = (getattr(args, "filter", None) or "").strip()
        for e in res:
            u = str(e.get("uuid") or "")
            if not u.startswith("s_"):
                continue
            nm = e.get("name") or ""
            if kw and kw not in nm and kw not in u:
                continue
            mats.append({"name": nm, "uuid": u, "material": "8_" + u})
        return {"ok": True, "total": len(mats), "materials": mats}

    if act == "create":
        kind = getattr(args, "kind", None) or ("item" if getattr(args, "item_kind", None) else "model")
        name = getattr(args, "name", None) or ("modgen_item" if kind == "item" else "modgen_block")
        if kind == "item":
            item_kind = getattr(args, "item_kind", None)
            if not item_kind:
                return {"ok": False, "stage": "args",
                        "error": "--kind item 需要 --item-kind（%s）" % "|".join(ITEM_KINDS)}
            if item_kind not in ITEM_KINDS:
                return {"ok": False, "stage": "args", "error": "未知 --item-kind: %s" % item_kind,
                        "valid": ITEM_KINDS}
            icon_id = None
            icon_info = None
            icon_spec = getattr(args, "icon", None) or getattr(args, "material", None)
            if icon_spec:
                mat_id, icon_info = await _resolve_material(b, icon_spec, args.owid)
                if not mat_id:
                    return {"ok": False, "stage": "resolve_icon",
                            "error": "找不到图标图片: %s" % icon_spec, "info": icon_info}
                icon_id = mat_id[2:] if mat_id.startswith("8_") else mat_id
            props = {}
            if getattr(args, "desc", None) is not None:
                props["desc"] = args.desc
            if getattr(args, "stack", None) is not None:
                props["stackMax"] = args.stack
            raw_props = getattr(args, "props", None)
            if raw_props:
                try:
                    props.update(json.loads(raw_props))
                except Exception as exc:
                    return {"ok": False, "stage": "args", "error": "--props 不是合法 JSON: %s" % exc}
            res = await create_item_prefab(b, args.owid, name, item_kind, icon=icon_id, props=props,
                                            do_save=not getattr(args, "no_save", False))
            res["icon_info"] = icon_info
            return res
        mat_id = None
        mat_info = None
        if not getattr(args, "no_material", False) and getattr(args, "material", None):
            mat_id, mat_info = await _resolve_material(b, args.material, args.owid)
            if not mat_id:
                return {"ok": False, "stage": "resolve_material", "error": "找不到材质: %s" % args.material,
                        "info": mat_info}
        res = await create_block_prefab(b, args.owid, name, material=mat_id,
                                        block_kind=kind,
                                        do_save=not getattr(args, "no_save", False))
        res["material_info"] = mat_info
        return res

    r = await b.call("list_prefabs", {"owid": args.owid})
    return {
        "ok": True,
        "total": r.get("total"),
        "prefabs": [{
            "uuid": p.get("uuid"), "name": p.get("name"), "nodecount": p.get("nodecount"),
            "classType": p.get("classType"), "saved": p.get("saved"), "source": p.get("source"),
        } for p in (r.get("prefabs") or [])],
    }


async def cmd_shot(b, args):
    # v1.8.0（P1-5）：--tag/--name 走 mwctl snap（结构化 path/foreground/frame_age_ms，且不会截断路径）；
    # 不带 tag 保留旧的 fgui shot 行为（兼容已有调用）
    tag = getattr(args, "tag", None) or getattr(args, "name", None)
    if tag:
        ok_s, sdata, serr = _mwctl_snap_json(tag)
        out = _play_shot_payload(tag, ok_s, sdata, serr)
        out["via"] = "mwctl_snap"
        return out
    r = await b.call("fgui", {"action": "shot", "inline": False})
    p = r.get("path")
    return {"ok": bool(p), "path": p, "width": r.get("width"), "height": r.get("height"), "via": r.get("via")}


# --------------------------------------------------------------------------- #
# ui —— 自定义 UI（CustomUI / UGC 3.0 界面工程）整条链路
#   * 工程：ui_project create（可套内置模板）/ list / save / close / open_editor
#   * 节点：ui_node add（支持 children 一次加整棵子树）/ move / get；ui_set（node/component）
#   * 资源：list_editor_catalog ui_type / ui_image
#   * 显示：试玩里脚本 Player:OpenUIView(uin, uiid) 打开、Player:HideUIView 关闭
#         （实测返回 true 不校验 uiid，必须用 fgui snapshot 的 DeveloperUIRoot 子树或 shot 核验）
#   * 坑 1：ui_node add 要求「编辑器里开着该工程」+「root 有 children」→ 空白工程先套模板再改
#   * 坑 2：试玩退出后 UI 编辑器模型会掉（get_ui_tree 报 C++ exception）→ 调一次 open_editor 重新附上
#   * 坑 3：keep_open 必须配 open_editor=true（无头 keep_open 被拒）
# --------------------------------------------------------------------------- #
UI_TEMPLATES = ["dialog_panel", "hud_status_panel", "shop_panel", "evaluation_panel",
                "quest_tracker", "inventory_panel", "skill_bar", "scoreboard_panel",
                "status_panel", "tutorial_popup", "simple"]
UI_TYPES = ["texture", "label", "button", "input", "richtext", "progressbar",
            "scrollpane", "grid", "gloader3d", "spine", "beacon", "component",
            "minigold", "touch"]


def _ui_tree_lines(node, depth=0, out=None):
    if out is None:
        out = []
    pad = "  " * depth
    line = "%s- [%s] %s id=%s x=%s y=%s %sx%s" % (
        pad, node.get("uiTypeName") or node.get("uiType"), node.get("name"), node.get("id"),
        node.get("x"), node.get("y"), node.get("width"), node.get("height"))
    if node.get("text") not in (None, ""):
        line += " text=%r" % node.get("text")
    if node.get("resId") not in (None, ""):
        line += " resId=%r" % node.get("resId")
    out.append(line)
    for c in node.get("children") or []:
        _ui_tree_lines(c, depth + 1, out)
    return out


async def _ui_open_tree(b, uiid):
    """读工程的界面树；模型掉了（C++ exception）就 open_editor 重新附上再读。返回 (tree|None, note)。"""
    note = None
    for attempt in (0, 1):
        try:
            t = await b.call("get_ui_tree", {"uiid": uiid})
            if isinstance(t, dict) and t.get("root"):
                return t, note
            note = str(t)[:200]
        except ToolError as e:
            note = e.message[:200]
        if attempt == 0:
            try:
                await b.call("ui_project", {"action": "open_editor", "uiid": uiid})
            except ToolError as e:
                return None, "open_editor failed: " + e.message[:200]
    return None, note


# ---- v1.5.0：UI 节点短 ID 解析 / autoSizeType 警告 / add 百分比默认值修正 ----
def _walk_ui_nodes(node, out=None):
    """深度遍历 get_ui_tree 的 root dict → 节点列表（纯函数，便于单测）。"""
    if out is None:
        out = []
    if not isinstance(node, dict):
        return out
    out.append(node)
    for c in node.get("children") or []:
        _walk_ui_nodes(c, out)
    return out


def _find_ui_node_matches(root, wanted):
    """按完整 id、`_12` 短 ID 或裸 `12` 查节点 → 匹配节点列表。
    只认 id，不按 name 匹配，避免同名节点误伤。"""
    w = str(wanted or "").strip()
    if not w:
        return []
    low = w.lstrip("_")
    matches = []
    for n in _walk_ui_nodes(root or {}):
        nid = str(n.get("id") or "")
        if not nid:
            continue
        if nid == w:
            matches.append(n)
        elif w.startswith("_"):
            if nid.endswith(w):
                matches.append(n)
        elif low and (nid.endswith("_" + low) or nid == low):
            matches.append(n)
    return matches


def _ui_attrs_of(r):
    """兼容 MCP ui_node get / ui_set 的几种返回层级，抠出 attrs dict（纯函数）。"""
    if not isinstance(r, dict):
        return {}
    if isinstance(r.get("attrs"), dict):
        return r["attrs"]
    res = r.get("result")
    if isinstance(res, dict):
        if isinstance(res.get("attrs"), dict):
            return res["attrs"]
        if any(k in res for k in ("_hasAutoSizeType", "uiTypeName", "horizontalAlign", "verticalAlign")):
            return res
    if any(k in r for k in ("_hasAutoSizeType", "uiTypeName", "horizontalAlign", "verticalAlign")):
        return r
    return {}


def _ui_brief_node(r, attrs, nid, warns):
    """v1.7.0：`ui get --brief` 的紧凑摘要（纯函数）——只留对齐/位置/尺寸/文本/警告，不输出 80+ 行 attrs。"""
    sources = []
    if isinstance(attrs, dict):
        sources.append(attrs)
    if isinstance(r, dict):
        res = r.get("result")
        if isinstance(res, dict):
            if isinstance(res.get("node"), dict):
                sources.append(res["node"])
            if isinstance(res.get("data"), dict):
                sources.append(res["data"])
            sources.append(res)
        if isinstance(r.get("node"), dict):
            sources.append(r["node"])
        sources.append(r)

    def pick(*keys):
        for src in sources:
            if not isinstance(src, dict):
                continue
            for k in keys:
                if k in src and src[k] is not None:
                    return src[k]
        return None

    return {
        "id": pick("id", "node_id") or nid,
        "text": pick("text", "title", "label"),
        "x": pick("x", "posX", "pos_x"),
        "y": pick("y", "posY", "pos_y"),
        "width": pick("width", "sizeW", "w"),
        "height": pick("height", "sizeH", "h"),
        "autoSizeType": pick("autoSizeType", "auto_size_type"),
        "horizontalAlign": pick("horizontalAlign", "horizontal_align"),
        "verticalAlign": pick("verticalAlign", "vertical_align"),
        "warnings": warns,
    }


def _ui_node_warnings(attrs, node_id=None, uiid=None):
    """预检 label 的「设置成功但不渲染」陷阱：autoSizeType 未启用时对齐可能贴左上角（纯函数）。"""
    warnings = []
    if not isinstance(attrs, dict):
        return warnings
    has_auto = attrs.get("_hasAutoSizeType")
    if has_auto is False:
        cmd = "modgen ui setcomp --uiid %s --node %s --property autoSizeType --value 3" % (
            uiid or "<uiid>", node_id or "<node>")
        warnings.append(
            "该 label 未启用 autoSizeType（_hasAutoSizeType:false）：horizontalAlign/verticalAlign 设置成功但渲染仍可能贴左上角。"
            "先执行 `%s`，再 ui save。" % cmd)
    return warnings


def _ui_normalize_add_spec(spec, notes=None):
    """v1.5.0：ui add 的新节点默认 posXIsPer/posYIsPer/widthIsPer/heightIsPer=true。
    给的是数值 x/y/width/height 且没显式写 *IsPer 时，自动补 *IsPer=false（像素语义）。返回原 spec。"""
    if notes is None:
        notes = []
    if not isinstance(spec, dict):
        return spec
    attrs = spec.get("attrs")
    if isinstance(attrs, dict):
        pairs = (("x", "posXIsPer"), ("y", "posYIsPer"),
                 ("width", "widthIsPer"), ("height", "heightIsPer"))
        for key, flag in pairs:
            v = attrs.get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and flag not in attrs:
                attrs[flag] = False
                notes.append("%s=%s → %s=false" % (key, v, flag))
    for ch in spec.get("children") or []:
        _ui_normalize_add_spec(ch, notes)
    return spec


# ---- v1.6.0：ui add 新 label 默认沿用模板同类 label 的 autoSizeType ----
UI_LABEL_AUTOSIZE_FALLBACK = 3


def _ui_type_name(n):
    """节点 dict 的类型名归一化（label/texture/...，纯函数）。"""
    if not isinstance(n, dict):
        return ""
    return str(n.get("uiTypeName") or n.get("uiType") or "").strip().lower()


def _ui_spec_has_label(spec):
    """--type / --children 的 JSON 里是否含 label 节点（纯函数）。"""
    if not isinstance(spec, dict):
        return False
    t = str(spec.get("ui_type") or spec.get("type") or spec.get("uiTypeName")
            or spec.get("uiType") or "").strip().lower()
    if t == "label":
        return True
    return any(_ui_spec_has_label(c) for c in (spec.get("children") or []))


def _ui_pick_label_style(rows, fallback=None):
    """从已有 label 行里挑默认 autoSizeType。优先模板里已启用 autoSizeType 的同类 label；
    都没有（或读不到 attrs）时回退 fallback。rows: [{node_id,name,attrs}]（纯函数）。"""
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        attrs = r.get("attrs")
        if not isinstance(attrs, dict):
            continue
        has_auto = attrs.get("_hasAutoSizeType", attrs.get("hasAutoSizeType"))
        av = attrs.get("autoSizeType")
        if has_auto is True and av is not None:
            try:
                val = int(av)
            except Exception:
                continue
            return {"autoSizeType": val, "source": "template",
                    "from_node_id": r.get("node_id"), "from_name": r.get("name")}
    if fallback is not None:
        return {"autoSizeType": int(fallback), "source": "fallback",
                "from_node_id": None, "from_name": None}
    return None


def _log_entry_public(e):
    """日志条目 → 对外统一精简结构（summary 与 --follow 流式事件共用，纯函数）。"""
    return {"time": e.get("ts"), "level": e.get("level_name"), "cmp_name": e.get("cmp_name"),
            "cmpid": e.get("cmpid"), "script_type": e.get("script_type"),
            "message": e.get("message"), "param": e.get("param")}


def _match_log_expects(texts, expects):
    """在一组日志文本里按子串断言；返回 (matched, missing)。纯函数。"""
    matched, missing = [], []
    for need in list(expects or []):
        hits = [t for t in texts if need in t]
        if hits:
            matched.append({"expect": need, "hit": True, "count": len(hits),
                            "sample": hits[-1][:220]})
        else:
            missing.append(need)
    return matched, missing


def _looks_full_ui_node_id(s):
    s = str(s or "")
    return ("-" in s and "_" in s and len(s) > 16)


async def _resolve_ui_node_id(b, uiid, node):
    """把 `_12` 这类短节点 ID 自动补全成 get_ui_tree 里的完整 ID。
    返回 (full_id|None, error|None)。完整 ID 直接原样返回，不多一次 MCP 调用。"""
    if node is None or str(node).strip() == "":
        return node, "缺少节点 ID"
    s = str(node).strip()
    if _looks_full_ui_node_id(s):
        return s, None
    tree, note = await _ui_open_tree(b, uiid)
    if not tree:
        return None, "无法读取 UI 树来解析短节点 ID %r: %s" % (s, note or "get_ui_tree 失败")
    ms = _find_ui_node_matches(tree.get("root") or {}, s)
    if len(ms) == 1:
        return ms[0].get("id"), None
    if not ms:
        return None, "UI 树里找不到节点 %r（可先 modgen ui tree --uiid %s 看完整 ID）" % (s, uiid)
    return None, "节点 %r 匹配到多个 ID: %s（请写完整 ID）" % (s, [n.get("id") for n in ms])


# ---- 缺口 2~7 的补全脚本（global-Lua 直调 UIEditorResolver / UIEditorModel，实测见 NOTES ⑰）----
UI_ANCHOR_LUA = r'''
local R = require("luascript.ugc.mcp.tools.UIEditorResolver")
local ok, model = pcall(R.ResolveModelFresh, %s)
if not ok or not model then return "ERR\tNO_MODEL\t" .. tostring(model) end
local node = R.FindNode(model, %s)
if not node then return "ERR\tNO_NODE" end
local out = {}
local function try(label, fn) local ok2, err = pcall(fn) out[#out + 1] = label .. "=" .. tostring(ok2) .. (ok2 and "" or (":" .. tostring(err))) end
%s
return table.concat(out, " | ")
'''

# v1.5.0：ui raw-lua 逃生口（自动 ResolveModelFresh + FindNode；snippet 里可直接用 model / node / R）
UI_RAW_LUA = r'''
local R = require("luascript.ugc.mcp.tools.UIEditorResolver")
local ok, model = pcall(R.ResolveModelFresh, %s)
if not ok or not model then return "ERR\tNO_MODEL\t" .. tostring(model) end
local node = R.FindNode(model, %s)
if not node then return "ERR\tNO_NODE" end
local fn = function()
%s
end
local ok2, ret = pcall(fn)
if not ok2 then return "ERR\t" .. tostring(ret) end
return "OK\t" .. tostring(ret)
'''

UI_OPT_LUA = r'''
local R = require("luascript.ugc.mcp.tools.UIEditorResolver")
local ok, model = pcall(R.ResolveModelFresh, %s)
if not ok or not model then return "ERR\tNO_MODEL\t" .. tostring(model) end
local out = {}
local function try(label, fn) local ok2, err = pcall(fn) out[#out + 1] = label .. "=" .. tostring(ok2) .. (ok2 and "" or (":" .. tostring(err))) end
local function g(label, fn) local ok3, v = pcall(fn) out[#out + 1] = label .. "=" .. (ok3 and tostring(v) or "ERR") end
%s
%s
return table.concat(out, " | ")
'''

UI_DUP_LUA = r'''
local R = require("luascript.ugc.mcp.tools.UIEditorResolver")
local ok, model = pcall(R.ResolveModelFresh, %s)
if not ok or not model then return "ERR\tNO_MODEL\t" .. tostring(model) end
local src = model:getNodeById(%s)
if not src then return "ERR\tNO_NODE" end
local okc, rc = pcall(model.CopyNodeInfoToPasteboard, model, %s)
local pb = model.pasteboardInfo
if type(pb) ~= "table" then return "ERR\tCOPY_FAILED\t" .. tostring(rc) end
local state = nil
for _, v in pairs(pb.nodeStates or {}) do state = v break end
if state == nil then return "ERR\tNO_STATE" end
local parentId = %s
if parentId == "" then parentId = pb.parentId end
local parent = model:getNodeById(parentId)
if not parent then return "ERR\tNO_PARENT\t" .. tostring(parentId) end
local before = {}
for _, c in ipairs(parent.children or {}) do before[c.id] = true end
local okp, errp = pcall(model.PasteNode, model, state, parentId)
local newId = nil
for _, c in ipairs(parent.children or {}) do if not before[c.id] then newId = c.id end end
if not newId then return "ERR\tPASTE_FAILED\t" .. tostring(errp) end
return "OK\t" .. tostring(newId) .. "\t" .. tostring(errp or "")
'''


def _flag_on(v):
    return str(v).strip().lower() in ("1", "on", "true", "yes", "开")


# ---- 自定义 UI 贴图本地导入（缺口4）：UGCMapResourceImport 的三步本地导入通道 ----
# 与 UI 编辑器「上传图片 → 本地选图」完全同一条链路：PrepareImportTask → (PNG 放到 task.pngFilePath)
# → PickPicTaskFileOk → PickPicTaskSetNameOk。只把原生 Windows 选图弹窗换成由 Python 直接拷贝 PNG。
UI_IMG_LIST_LUA = r"""
local mgr = UGCGetInst("UGCMapResourceMgr")
if not mgr then return "ERR\tNO_MGR" end
local cm = mgr:GetCurMap()
if not cm then return "ERR\tNO_MAP" end
local ok, list = pcall(function() return cm:GetInfosByAssetType(UgcAssetType.TEXTURE) end)
if not ok then return "ERR\tLIST_FAILED\t" .. tostring(list) end
local out = {}
for _, info in ipairs(list or {}) do
  out[#out + 1] = table.concat({ tostring(info.id), tostring(info.name or ""), tostring(info.width or 0),
                                 tostring(info.height or 0), tostring(info.resourceSize or 0) }, "\t")
end
return "OK\t" .. table.concat(out, "\n")
"""

UI_IMG_PREP_LUA = r"""
local imp = UGCGetInst("UGCMapResourceImport")
if not imp then return "ERR\tNO_IMPORT" end
local ok, task = pcall(function() return imp:PrepareImportTask(UgcAssetType.TEXTURE) end)
if not ok or type(task) ~= "table" then return "ERR\tPREPARE_FAILED\t" .. tostring(task) end
task.folderIndex = 0
task.pngFilePath = task.filePath .. ".png"
task.gifFilePath = task.filePath .. ".gif"
task.fromPicSelector = true
task.callBack = function(status, t) _G.__mg_img_cb = status end
_G.__mg_img_task = task
_G.__mg_img_cb = nil
return "OK\t" .. tostring(task.filePath) .. "\t" .. tostring(task.logicId)
"""

UI_IMG_START_LUA = r"""
local g = _G.__mg_img_task
if not g then return "ERR\tNO_TASK" end
local imp = UGCGetInst("UGCMapResourceImport")
if not imp then return "ERR\tNO_IMPORT" end
_G.__mg_img_cb = nil
imp._pickUpPicTask = g
local ok, err = pcall(function() imp:PickPicTaskFileOk() end)
if not ok then return "ERR\tSTART_FAILED\t" .. tostring(err) end
return "OK\t" .. tostring(_G.__mg_img_cb)
"""

UI_IMG_STATUS_LUA = r"""
local g = _G.__mg_img_task
if not g then return "ERR\tNO_TASK" end
return "OK\t" .. tostring(_G.__mg_img_cb) .. "\t" .. tostring(g.width) .. "\t" .. tostring(g.height) .. "\t" .. tostring(g.name)
"""

UI_IMG_NAME_LUA = r"""
local g = _G.__mg_img_task
if not g then return "ERR\tNO_TASK" end
local imp = UGCGetInst("UGCMapResourceImport")
if not imp then return "ERR\tNO_IMPORT" end
_G.__mg_img_cb = nil
local ok, err = pcall(function() imp:PickPicTaskSetNameOk(%s) end)
if not ok then return "ERR\tNAME_FAILED\t" .. tostring(err) end
return "OK\t" .. tostring(_G.__mg_img_cb) .. "\t" .. tostring(g.logicId)
"""

UI_IMG_SETTLE_LUA = r"""
local mgr = UGCGetInst("UGCMapResourceMgr")
if not mgr then return "ERR\tNO_MGR" end
local ok, err = pcall(function() mgr:SaveCurMap() end)
return "OK\t" .. tostring(ok) .. "\t" .. tostring(err)
"""

# v1.14.0：UI 工程 → 界面 ScriptDev 的官方数据绑定（不点 UI 编辑器顶栏「脚本」按钮）
# 绑定关系存在 UIObjectMgr._uiProjects[uiid] 这个场景树节点上：CreateComponent(scriptId) 后
# OnSaveEditData(uiid) + pUIProject:Save() 落盘；试玩打开该 UI 时会自动启动组件、派发 UIButtonClick。
UI_SCRIPT_BOUND_MAP_LUA = r"""
local out = {}
local uo = UGCGetInst("UIObjectMgr")
local map = uo and uo._uiProjects
if type(map) == "table" then
  for uid, node in pairs(map) do
    local ok, d = pcall(function()
      local t = {}
      node:SerializeTo(t, SceneTreeDefine.SerializeType.NormalSerialize)
      return t
    end)
    if ok and type(d) == "table" and type(d.components) == "table" then
      for _, c in ipairs(d.components) do
        local name = type(c) == "table" and c.name or nil
        if name and tostring(name):sub(1, 1) == "c" then
          out[#out + 1] = tostring(uid) .. "\t" .. tostring(name)
        end
      end
    end
  end
end
return table.concat(out, "\n")
"""

UI_SCRIPT_BIND_LUA = r"""
local uid = __UIID__
local disp = __DISP__
local want_sid = __SID__
local force = __FORCE__
local uo = UGCGetInst("UIObjectMgr")
local node = uo and uo._uiProjects and uo._uiProjects[uid]
if type(node) ~= "table" then return "ERR\tui_project_not_loaded\t" .. tostring(uid) end
local existing = {}
local okd, d = pcall(function()
  local t = {}
  node:SerializeTo(t, SceneTreeDefine.SerializeType.NormalSerialize)
  return t
end)
if okd and type(d) == "table" and type(d.components) == "table" then
  for _, c in ipairs(d.components) do
    local name = type(c) == "table" and c.name or nil
    if name and tostring(name):sub(1, 1) == "c" then existing[#existing + 1] = tostring(name) end
  end
end
local sid = want_sid
local created = false
if (not sid or sid == "") and (not force) and #existing > 0 then
  return "EXISTS\t" .. table.concat(existing, ",")
end
local cm = UGCGetInst("ComponentsMgr")
if not sid or sid == "" then
  sid = GetInst("UGCCommon"):CreateTriggerScriptID()
  local selectType = {ObjType.UI}
  local ok1, e1 = pcall(function() cm:AddMapScriptInfo(sid, ComponentSourceType.ScriptDev, selectType, disp) end)
  if not ok1 then return "ERR\tadd_script_info\t" .. tostring(e1) .. "\t" .. tostring(sid) end
  local ok2, e2 = pcall(function() cm:CreateScriptDefalutFile(sid, selectType, disp) end)
  if not ok2 then return "ERR\tcreate_default_file\t" .. tostring(e2) .. "\t" .. tostring(sid) end
  created = true
else
  local info = cm and cm.scriptInfo and cm.scriptInfo[sid]
  if not info then return "ERR\tscript_not_found\t" .. tostring(sid) end
end
local already = false
for _, id in ipairs(existing) do if id == sid then already = true end end
if not already then
  local okc, ec = pcall(function() return node:CreateComponent(sid) end)
  if not okc then return "ERR\tcreate_component\t" .. tostring(ec) .. "\t" .. tostring(sid) end
end
pcall(function() uo:SetUICmpRef(sid, uid, true) end)
local save_parts = {}
local ok1, r1 = pcall(function() return uo:OnSaveEditData(uid) end)
save_parts[#save_parts + 1] = "tree=" .. tostring(ok1 and r1 ~= false)
local ok2, r2 = pcall(function() return uo:OnSaveEditData() end)
save_parts[#save_parts + 1] = "scene=" .. tostring(ok2 and r2 ~= false)
local okp, rp = true, nil
local mm = GetInst("UIEditorModelManager")
local m = mm and mm:getCurOpenModel()
if m and m.data and m.data.pUIProject then okp, rp = pcall(function() return m.data.pUIProject:Save() end) end
save_parts[#save_parts + 1] = "proj=" .. tostring(okp and rp ~= false)
return "OK\t" .. tostring(sid) .. "\t" .. tostring(created) .. "\t" .. tostring(already) .. "\t" .. table.concat(save_parts, ",")
"""

# PickUpPicStatus（luascript/ugc/resource/ugcmapresourceimport.lua 实测 dump）
IMG_STATUS_HINT = {
    "0": "成功", "1": "待命名", "2": "完成", "3": "取消/没选到文件", "4": "图片内容已存在(md5 重复)",
    "5": "图片加载失败", "6": "文件太大", "7": "宽高不符合要求", "8": "图片正在上传",
    "9": "贴图宽高异常", "10": "总容量超限", "11": "已有导入任务在跑", "12": "不是音效文件",
    "13": "CubeMap 尺寸错误",
}


def _to_int(v):
    try:
        return int(float(v))
    except Exception:
        return None


def _parse_img_list(txt):
    """解析 UI_IMG_LIST_LUA 返回：OK\\tid\\tname\\tw\\th\\tsize(\\n 多行)。"""
    if not isinstance(txt, str) or not txt.startswith("OK\t"):
        return None
    rows = []
    for line in txt[3:].split("\n"):
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        rows.append({"id": parts[0].strip(), "name": parts[1].strip(), "width": _to_int(parts[2]),
                     "height": _to_int(parts[3]), "size": _to_int(parts[4])})
    return rows


def _game_home_dir(owid=None):
    """迷你世界用户数据根（= %APPDATA%\\miniworddata*\\data 的上一级）。
    global Lua 里 gFunc_* 的 stdio 路径与 task.filePath（"data/ugc/resource/assets/pic/temp/xxx.uasset"）
    都以这层为根；优先挑含 w<owid> 的，其次含 ugc 的。"""
    import glob as _glob
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    datas = [p for p in _glob.glob(os.path.join(base, "miniworddata*", "data")) if os.path.isdir(p)]
    if not datas:
        return None
    owid = owid or DEFAULT_OWID
    for p in datas:
        if os.path.isdir(os.path.join(p, "w%s" % owid)):
            return os.path.dirname(p)
    for p in datas:
        if os.path.isdir(os.path.join(p, "ugc")):
            return os.path.dirname(p)
    return os.path.dirname(datas[0])


# =========================================================================== #
# cmd_ui：UI 编辑器（开发3.0 CustomUI）的工程 / 节点 / 交互 / 贴图操作
# =========================================================================== #
def _ui_script_candidates(comps):
    """UI 侧脚本组件 = 不挂世界对象的 script（kind==script 且 attached==False）。"""
    return [c for c in comps if c.get("kind") == "script" and not c.get("attached", True)]


def _parse_ui_bound_map(txt):
    """解析 UI_SCRIPT_BOUND_MAP_LUA 输出（每行 uid\\tscriptId）。返回 {uid: [sid, ...]}。"""
    out = {}
    if not isinstance(txt, str):
        return out
    for line in txt.splitlines():
        parts = line.strip().split("\t")
        if len(parts) < 2 or not parts[1].startswith("c"):
            continue
        out.setdefault(parts[0], [])
        if parts[1] not in out[parts[0]]:
            out[parts[0]].append(parts[1])
    return out


async def _ui_bound_map(b):
    """读当前内存里各 UI 工程场景树节点真正绑定的界面脚本 id（best-effort）。"""
    try:
        return _parse_ui_bound_map(await b.lua(UI_SCRIPT_BOUND_MAP_LUA))
    except Exception:
        return {}


async def _find_ui_script_component(b, comps, uiid=None, script_id=None):
    """找 UI 工程对应的「界面脚本」（ScriptDev 组件）。返回 (comp_or_None, matched_by)。

    匹配顺序：--script-id 直接用 → UIObjectMgr 场景树节点实际绑定的组件（bound）
    → id 前缀 c<uiid 的 uid 段> → 读候选组件源码找里面出现的 uiid 字符串 → 只有一个候选用它。
    """
    if script_id:
        c = next((x for x in comps if x["uiid"] == script_id), None)
        return (c or {"uiid": script_id, "display_name": "?", "kind": "script", "attached": False}), "script-id"
    if not uiid:
        return None, "no-uiid"
    by_id = {c["uiid"]: c for c in comps}
    bound = (await _ui_bound_map(b)).get(str(uiid)) or []
    for sid in bound:
        if sid in by_id and by_id[sid].get("kind") == "script" and not by_id[sid].get("attached", True):
            return by_id[sid], "bound"
    cands = _ui_script_candidates(comps)
    base = str(uiid).split("-")[0]
    hit = [c for c in cands if base and c["uiid"].startswith("c" + base)]
    if hit:
        return hit[0], ("id-prefix" if len(hit) == 1 else "id-prefix(multi)")
    for c in cands:
        try:
            r = await b.call("component_code", {"action": "get", "component_id": c["uiid"]})
        except ToolError:
            continue
        # 注意：Bridge.call 对 structuredContent{"result": "<代码>"} 会直接拆出字符串
        code = r if isinstance(r, str) else ((r or {}).get("result") or "")
        if isinstance(code, str) and uiid in code:
            return c, "code-ref"
    if len(cands) == 1:
        return cands[0], "only-one"
    return None, "unknown"


def _parse_opt_txt(txt):
    """把 'label=value | label2=value2' 解析成 dict。"""
    d = {}
    if not isinstance(txt, str):
        return d
    for part in txt.split("|"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        if "(" in k:
            continue    # `setOpenShowMouse(True)=true` 这种 setter 回显，不是选项值
        d[k.strip()] = v.strip()
    return d


async def cmd_ui(b, args):
    act = args.ui_cmd or "list"

    if act == "templates":
        return {"ok": True, "templates": UI_TEMPLATES}
    if act == "types":
        return {"ok": True, "ui_types": UI_TYPES}

    if act == "images":
        a = {"section": "ui_image", "limit": args.limit or 40}
        if args.category:
            a["category"] = args.category
        if args.name_contains:
            a["name_contains"] = args.name_contains
        if args.offset:
            a["offset"] = args.offset
        r = await b.call("list_editor_catalog", a)
        return {"ok": True, "result": r}

    if act == "list":
        r = await b.call("ui_project", {"action": "list", "include_templates": bool(args.include_templates)})
        projects = r.get("projects") or []
        # P1-6：把每个 UI 工程对应的「界面脚本」（ScriptDev 组件，不挂世界）也带出来
        try:
            comps = await list_components(b)
        except Exception:
            comps = []
        ui_scripts = [c for c in comps if c.get("kind") == "script" and not c.get("attached", True)]
        ui_script_ids = {c["uiid"] for c in ui_scripts}
        bound_map = await _ui_bound_map(b)
        bound_uiids_by_script = {}
        for _u, _sids in bound_map.items():
            for _sid in _sids:
                bound_uiids_by_script.setdefault(_sid, [])
                if _u not in bound_uiids_by_script[_sid]:
                    bound_uiids_by_script[_sid].append(_u)
        for p in projects:
            pid = str(p.get("uiid") or p.get("uuid") or "")
            base = pid.split("-")[0]
            prefix = [c["uiid"] for c in ui_scripts
                      if base and c["uiid"].startswith("c" + base)]
            bound = [sid for sid in bound_map.get(pid, []) if sid in ui_script_ids]
            p["script_components"] = list(dict.fromkeys(bound + prefix))
            p["bound_script_components"] = bound
        return {"ok": True, "editor_open": r.get("editor_open"), "total": r.get("total"),
                "projects": projects,
                "ui_script_components": [{"uiid": c["uiid"], "display_name": c["display_name"],
                                          "bound_uiids": bound_uiids_by_script.get(c["uiid"], [])}
                                         for c in ui_scripts],
                "hint": "界面脚本 = 独立 ScriptDev 组件（不挂世界对象，世界 list 看不到）。"
                        "projects[].script_components 优先取场景树节点实际绑定的组件，再补 id 前缀匹配；"
                        "配不上时用 `ui-script get --uiid <UI工程uiid>`（会读实际绑定/源码 uiid 自动找）或 --script-id 指定。",
                "raw_keys": list(r.keys())[:8]}

    if act == "create":
        a = {"action": "create", "name": args.name}
        if args.template:
            a["template"] = args.template
        if args.open_editor:
            a["open_editor"] = True
        if args.keep_open:
            a["keep_open"] = True
        if args.no_bind:
            a["bind_to_scene"] = False
        r = await b.call("ui_project", a)
        proj = r.get("ui_project") or {}
        uiid = proj.get("uiid") or proj.get("uuid") or r.get("uiid")
        return {"ok": bool(uiid), "uiid": uiid, "name": args.name, "template": args.template,
                "opened_editor": r.get("opened_editor"), "kept_open": r.get("kept_open"),
                "node_count": (r.get("ui_template") or {}).get("node_count"), "result": r}

    if act == "img-list":
        rows = _parse_img_list(await b.lua(UI_IMG_LIST_LUA))
        if rows is None:
            return {"ok": False, "action": "img-list", "error": "读取地图图片库失败"}
        for r in rows:
            r["resId"] = "8_" + r["id"]
        return {"ok": True, "action": "img-list", "count": len(rows), "images": rows}

    if act == "img-import":
        if not args.png:
            return {"ok": False, "error": "ui img-import 需要 --png <本地图片路径>"}
        src = os.path.abspath(os.path.expanduser(args.png))
        if not os.path.isfile(src):
            return {"ok": False, "error": "找不到图片文件: %s" % src}
        home = _game_home_dir()
        if not home:
            return {"ok": False, "error": "找不到迷你世界数据目录（%APPDATA%\\miniworddata*\\data）"}
        st = await get_state(b)
        if st != "true":
            ok, steps = await ensure_editor(b)
            if not ok:
                return {"ok": False, "error": "需要先在编辑器里（当前 state=%s）" % st, "steps": steps}
        resolved_img_node = None
        if args.uiid and args.node:
            # v1.6.0：img-import --node 也接受 _12 短 ID（先解析，避免图片入库后才发现节点找不到）
            resolved_img_node, nerr = await _resolve_ui_node_id(b, args.uiid, args.node)
            if nerr:
                return {"ok": False, "action": "img-import", "stage": "node", "error": nerr}
        before = _parse_img_list(await b.lua(UI_IMG_LIST_LUA))
        if before is None:
            return {"ok": False, "action": "img-import", "stage": "list", "error": "读取地图图片库失败（当前不在世界/编辑器上下文？）"}
        before_ids = {r["id"] for r in before}
        # 第1步：PrepareImportTask 建任务，拿到 data/ugc/.../temp/s_xxx.uasset 这个相对路径
        pre = await b.lua(UI_IMG_PREP_LUA)
        if not (isinstance(pre, str) and pre.startswith("OK\t")):
            return {"ok": False, "action": "img-import", "stage": "prepare", "error": "PrepareImportTask 失败: %s" % str(pre)[:200]}
        pp = pre.split("\t")
        rel = pp[1].strip() if len(pp) > 1 else ""
        if not rel:
            return {"ok": False, "action": "img-import", "stage": "prepare", "error": "PrepareImportTask 没返回 filePath: %s" % str(pre)[:200]}
        # 第2步：Python 直接把 PNG 拷到 <数据根>\<task.filePath>.png（等价于弹窗选图的 ON_IMAGE_PICKED）
        dst = os.path.join(home, rel.replace("/", os.sep) + ".png")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        start = await b.lua(UI_IMG_START_LUA)
        if not (isinstance(start, str) and start.startswith("OK\t")):
            return {"ok": False, "action": "img-import", "stage": "start", "error": "PickPicTaskFileOk 失败: %s" % str(start)[:200]}
        # 等异步回调：cb=1(NeedName) 才进入命名；其余非 0 值是失败
        cb, w, h = "", "", ""
        for _ in range(40):
            stat = await b.lua(UI_IMG_STATUS_LUA)
            if isinstance(stat, str) and stat.startswith("OK\t"):
                sp = stat.split("\t")
                cb = sp[1].strip() if len(sp) > 1 else ""
                w = sp[2].strip() if len(sp) > 2 else ""
                h = sp[3].strip() if len(sp) > 3 else ""
                if cb in IMG_STATUS_HINT:
                    break
            await asyncio.sleep(0.25)
        if cb != "1":
            return {"ok": False, "action": "img-import", "stage": "import", "status": cb,
                    "error": "导入未到命名阶段（status=%s %s）" % (cb or "?", IMG_STATUS_HINT.get(cb, "未知状态"))}
        # 第3步：命名入库（PickPicTaskSetNameOk → 加密落盘 + 写进当前地图资源表）
        name = args.name or ("ui_" + os.path.splitext(os.path.basename(src))[0])
        named = await b.lua(UI_IMG_NAME_LUA % lua_str(name))
        if not (isinstance(named, str) and named.startswith("OK\t")):
            return {"ok": False, "action": "img-import", "stage": "name", "error": "PickPicTaskSetNameOk 失败: %s" % str(named)[:200]}
        nparts = named.split("\t")
        final_cb = nparts[1].strip() if len(nparts) > 1 else ""
        logic_id = nparts[2].strip() if len(nparts) > 2 else ""
        if final_cb != "0":
            return {"ok": False, "action": "img-import", "stage": "name", "status": final_cb,
                    "error": "图片入库失败（status=%s %s）" % (final_cb or "?", IMG_STATUS_HINT.get(final_cb, "未知状态"))}
        # 入库后资源表里的 id 会先短暂等于 logicId，随后才变成正式 id（s_<uin>_<serverId>，= 落盘文件名）；
        # 必须等它稳定，否则把 8_<logicId> 写进节点编辑器解析不了（画布不刷新）。
        ent, settled, iters = None, False, 0
        for i in range(40):  # 最多 ~10s
            iters = i + 1
            after = _parse_img_list(await b.lua(UI_IMG_LIST_LUA)) or []
            fresh = [r for r in after if r["id"] not in before_ids]
            cand = [r for r in fresh if r["name"] == name] or fresh
            if cand:
                ent = cand[-1]
                if ent["id"] != logic_id:
                    settled = True
                    break
            if i == 4:       # ~1s 还没变：催一次地图资源保存
                try:
                    await b.lua(UI_IMG_SETTLE_LUA)
                except Exception:
                    pass
            await asyncio.sleep(0.25)
        if ent is None:
            return {"ok": False, "action": "img-import", "stage": "lookup", "logicId": logic_id,
                    "error": "入库后在地图图片库里没找到新图片"}
        res_id = "8_" + ent["id"]
        out = {"ok": True, "action": "img-import", "source": src, "name": ent["name"], "id": ent["id"],
               "resId": res_id, "width": ent["width"], "height": ent["height"], "size": ent["size"],
               "logicId": logic_id, "idSettled": settled, "settleIters": iters, "tempPng": dst}
        if args.uiid and args.node:
            nid = resolved_img_node or args.node
            r = await b.call("ui_set", {"target": "node", "uiid": args.uiid, "node_id": nid,
                                        "props": {"resId": res_id}})
            out["node"] = nid
            out["node_input"] = args.node
            out["applied"] = r.get("applied")
            if not args.no_save:
                sv = await b.call("ui_project", {"action": "save", "uiid": args.uiid})
                out["saved"] = sv.get("saved")
        return out

    # ---- ui-script get/save/create/bind：UI 界面脚本（ScriptDev 组件）读写 CLI（P1-6）----
    if act == "ui-script":
        sub = getattr(args, "ui_script_cmd", None) or "get"
        t_uiid = getattr(args, "uiid", None)
        if sub in ("create", "bind"):
            if not t_uiid:
                return {"ok": False, "action": "ui-script", "ui_script_cmd": sub,
                        "error": "ui-script %s 需要 --uiid <UI工程uiid>" % sub}
            bind_sid = getattr(args, "script_id", None)
            if sub == "bind" and not bind_sid:
                return {"ok": False, "action": "ui-script", "ui_script_cmd": "bind",
                        "error": "ui-script bind 需要 --script-id <ScriptDev组件id c...>"}
            fpath = getattr(args, "file", None)
            src, code, issues = "", None, []
            if fpath:
                src = os.path.abspath(os.path.expanduser(fpath))
                if not os.path.isfile(src):
                    return {"ok": False, "action": "ui-script", "ui_script_cmd": sub,
                            "error": "找不到文件: %s" % fpath}
                code = read_text(src)
                issues = static_check_lua(code)
                errs = [x for x in issues if x.get("severity") == "error"]
                if errs and not getattr(args, "allow_static", False):
                    return {"ok": False, "action": "ui-script", "ui_script_cmd": sub,
                            "component_id": None, "file": src, "static_issues": issues,
                            "error": "静态检查未通过：%s（确认要写就加 --allow-static）" % errs[0]["message"]}
            try:
                r_open = await b.call("ui_project", {"action": "open_editor", "uiid": t_uiid})
            except ToolError as e:
                return {"ok": False, "action": "ui-script", "ui_script_cmd": sub, "uiid": t_uiid,
                        "error": "打开 UI 编辑器失败: %s" % e.message[:400]}
            disp = getattr(args, "display_name", None) or "界面脚本"
            lua_code = (UI_SCRIPT_BIND_LUA
                        .replace("__UIID__", lua_str(t_uiid))
                        .replace("__DISP__", lua_str(disp))
                        .replace("__SID__", lua_str(bind_sid or ""))
                        .replace("__FORCE__", "true" if getattr(args, "force", False) else "false"))
            try:
                raw = await b.lua(lua_code)
            except ToolError as e:
                return {"ok": False, "action": "ui-script", "ui_script_cmd": sub, "uiid": t_uiid,
                        "error": "UI 脚本绑定调用失败: %s" % e.message[:500]}
            parts = str(raw or "").strip().split("\t")
            if parts and parts[0] == "EXISTS":
                bound = [x for x in (parts[1].split(",") if len(parts) > 1 else []) if x]
                return {"ok": True, "action": "ui-script", "ui_script_cmd": sub, "uiid": t_uiid,
                        "component_id": bound[0] if bound else None, "existing": True, "created": False,
                        "already_bound": True, "bound_scripts": bound,
                        "opened_editor": r_open.get("opened_editor") or r_open.get("opened"),
                        "hint": "该 UI 工程已绑定界面脚本；改代码用 `ui-script save --uiid <uiid> --file x.lua`，"
                                "确实要再加一个用 --force。"}
            if not parts or parts[0] != "OK":
                return {"ok": False, "action": "ui-script", "ui_script_cmd": sub, "uiid": t_uiid,
                        "error_kind": parts[1] if len(parts) > 1 else "unknown",
                        "error": "；".join(parts[1:]) or str(raw)[:400]}
            sid = parts[1]
            created = len(parts) > 2 and parts[2] == "true"
            already_bound = len(parts) > 3 and parts[3] == "true"
            save_detail = parts[4] if len(parts) > 4 else ""
            try:
                comps2 = await list_components(b)
            except Exception:
                comps2 = []
            comp2 = next((c for c in comps2 if c.get("uiid") == sid), None)
            out = {"ok": True, "action": "ui-script", "ui_script_cmd": sub, "uiid": t_uiid,
                   "component_id": sid, "display_name": comp2.get("display_name") if comp2 else disp,
                   "created": created, "already_bound": already_bound, "existing": not created,
                   "bound": True, "listed": comp2 is not None, "save": save_detail,
                   "opened_editor": r_open.get("opened_editor") or r_open.get("opened")}
            if code is not None:
                out.update({"file": src, "bytes": len(code.encode("utf-8")), "static_issues": issues})
                try:
                    r = await b.call("component_code", {"action": "save", "component_id": sid,
                                                        "content": code,
                                                        "check": not getattr(args, "no_check", False)})
                except ToolError as e:
                    out["ok"] = False
                    out["error"] = "组件已创建并绑定，但写代码失败: %s" % e.message[:500]
                    return out
                res = r.get("result") if isinstance(r, dict) else r
                out["saved"] = r.get("saved", True) if isinstance(r, dict) else True
                out["result"] = res if isinstance(res, str) else json.dumps(r, ensure_ascii=False)[:400]
            return out
        comps = await list_components(b)
        s_id = getattr(args, "script_id", None)
        comp, how = await _find_ui_script_component(b, comps, t_uiid, s_id)
        if comp is None:
            cands = [{"uiid": c["uiid"], "display_name": c["display_name"]} for c in _ui_script_candidates(comps)]
            return {"ok": False, "action": "ui-script", "ui_script_cmd": sub,
                    "error": "没找到 UI 工程 %s 对应的界面脚本组件（ScriptDev）；用 --script-id 直接指定，或从 candidates 里挑" % t_uiid,
                    "candidates": cands}
        sid = comp["uiid"]
        if sub == "get":
            try:
                r = await b.call("component_code", {"action": "get", "component_id": sid})
            except ToolError as e:
                return {"ok": False, "action": "ui-script", "ui_script_cmd": "get", "error": e.message[:400]}
            code = r if isinstance(r, str) else ((r or {}).get("result") if isinstance(r, dict) else r)
            code = "" if code is None else (code if isinstance(code, str) else str(code))
            out = {"ok": True, "action": "ui-script", "ui_script_cmd": "get",
                   "component_id": sid, "display_name": comp.get("display_name"), "matched_by": how,
                   "bytes": len(code.encode("utf-8")), "lines": len(code.splitlines()),
                   "static_issues": static_check_lua(code)}
            fpath = getattr(args, "file", None)
            if fpath:
                dst = os.path.abspath(os.path.expanduser(fpath))
                d = os.path.dirname(dst)
                if d:
                    os.makedirs(d, exist_ok=True)
                write_text(dst, code)
                out["file"] = dst
            else:
                out["code"] = code
            return out
        # save
        fpath = getattr(args, "file", None)
        src = os.path.abspath(os.path.expanduser(fpath)) if fpath else ""
        if not src or not os.path.isfile(src):
            return {"ok": False, "action": "ui-script", "ui_script_cmd": "save", "error": "找不到文件: %s" % (fpath or "(空)")}
        code = read_text(src)
        issues = static_check_lua(code)
        errs = [x for x in issues if x.get("severity") == "error"]
        out = {"ok": False, "action": "ui-script", "ui_script_cmd": "save", "component_id": sid,
               "display_name": comp.get("display_name"), "matched_by": how, "file": src,
               "static_issues": issues, "bytes": len(code.encode("utf-8"))}
        if errs and not getattr(args, "allow_static", False):
            out["error"] = ("静态检查未通过：%s（确认要写就加 --allow-static）" % errs[0]["message"])
            return out
        try:
            r = await b.call("component_code", {"action": "save", "component_id": sid,
                                                "content": code,
                                                "check": not getattr(args, "no_check", False)})
        except ToolError as e:
            out["error"] = e.message[:500]
            return out
        res = r.get("result") if isinstance(r, dict) else r
        out["ok"] = True
        out["saved"] = r.get("saved", True) if isinstance(r, dict) else True
        out["result"] = res if isinstance(res, str) else json.dumps(r, ensure_ascii=False)[:400]
        return out

    # ---- ui test-open：试玩中直接 Player:OpenUIView / HideUIView + 截图（P1-11）----
    if act == "test-open":
        t_uiid = getattr(args, "uiid", None)
        if not t_uiid:
            return {"ok": False, "error": "ui test-open 需要 --uiid"}
        st = await get_state(b)
        if st == "true":
            return {"ok": False, "action": "test-open", "uiid": t_uiid,
                    "error": "现在在编辑器里（isEditorMode=true）：先进试玩（modgen run --keep-playing）再跑本命令"}
        if getattr(args, "close", False):
            code = ('local P = Player\nif not P then return "ERR: Player nil" end\n'
                    'local u = %s\nif u == nil then u = P:GetHostUin() end\n'
                    'local ok, r = P:HideUIView(u, %s)\n'
                    'return "HIDE ok=" .. tostring(ok) .. " r=" .. tostring(r) .. "\\n"\n') % (
                lua_lit(args.uin) if getattr(args, "uin", None) is not None else "nil", lua_str(t_uiid))
            try:
                res = await b.ugc(code, name="modgen_hide_ui")
            except ToolError as e:
                return {"ok": False, "action": "test-open", "uiid": t_uiid, "error": e.message[:300]}
            return {"ok": True, "action": "test-open", "uiid": t_uiid, "hidden": True, "raw": res}
        res = await open_ui_view(b, t_uiid, uin=getattr(args, "uin", None))
        out = {"ok": res.get("ok"), "action": "test-open", "uiid": t_uiid, "open": res,
               "note": "脚本 Player:OpenUIView 打开的 UI 不受 openShowMouse 影响：要先用 mwctl cursor release 释放光标才点得到按钮。"}
        if res.get("ok") and not getattr(args, "no_shot", False):
            await asyncio.sleep(0.8)
            try:
                sh = await b.call("fgui", {"action": "shot", "inline": False})
                out["shot"] = sh.get("path")
            except ToolError as e:
                out["shot_error"] = e.message[:200]
        return out

    uiid = getattr(args, "uiid", None)
    if not uiid:
        return {"ok": False, "error": "ui %s 需要 --uiid" % act}

    if act == "tree":
        t, note = await _ui_open_tree(b, uiid)
        if not t:
            return {"ok": False, "uiid": uiid, "error": note or "get_ui_tree failed"}
        root = t.get("root") or {}
        lines = _ui_tree_lines(root)
        return {"ok": True, "uiid": uiid, "nodecount": t.get("nodecount"), "lines": lines,
                "note": note, **({"root": root} if args.json_tree else {})}

    if act == "add":
        if not args.type:
            return {"ok": False, "error": "ui add 需要 --type（如 label/texture/button）"}
        a = {"action": "add", "uiid": uiid, "ui_type": args.type}
        if args.parent:
            pid, perr = await _resolve_ui_node_id(b, uiid, args.parent)
            if perr:
                return {"ok": False, "action": "add", "error": perr}
            a["parent_id"] = pid
        if args.name:
            a["name"] = args.name
        auto_per_flags = []
        children_has_label = False
        attrs_obj = {}
        children_list = []
        if args.attrs:
            try:
                attrs_obj = json.loads(args.attrs)
            except Exception as exc:
                return {"ok": False, "error": "--attrs 不是合法 JSON: %s" % exc}
            _ui_normalize_add_spec({"attrs": attrs_obj}, auto_per_flags)
            a["attrs"] = attrs_obj
        if args.children:
            raw = args.children
            if raw.startswith("@"):
                raw = read_text(raw[1:])
            try:
                child_obj = json.loads(raw)
            except Exception as exc:
                return {"ok": False, "error": "--children 不是合法 JSON: %s" % exc}
            if isinstance(child_obj, list):
                children_list = child_obj
                for ch in child_obj:
                    _ui_normalize_add_spec(ch, auto_per_flags)
                    if _ui_spec_has_label(ch):
                        children_has_label = True
            else:
                children_list = [child_obj]
                _ui_normalize_add_spec(child_obj, auto_per_flags)
                children_has_label = _ui_spec_has_label(child_obj)
            a["children"] = child_obj

        # v1.6.0：加 label 时默认沿用模板里同类 label 的 autoSizeType（避免新节点 _hasAutoSizeType:false
        # 导致 horizontalAlign/verticalAlign 设置成功但渲染仍贴左上角）；读不到模板时回退 3。
        # 同时记录 add 前节点 id：add 后用来定位新节点并补做 *IsPer（ui_node add 不认这些 flag）。
        want_label_style = (str(args.type).strip().lower() == "label" or children_has_label)
        label_style = None
        before_label_ids = set()
        need_tree_before = ((want_label_style and not getattr(args, "no_default_label_style", False))
                            or bool(auto_per_flags))
        if need_tree_before:
            t_before, _tn = await _ui_open_tree(b, uiid)
            rows = []
            if t_before:
                nodes_before = _walk_ui_nodes(t_before.get("root") or {})
                before_label_ids = {str(n.get("id")) for n in nodes_before if n.get("id")}
                if want_label_style and not getattr(args, "no_default_label_style", False):
                    for n in nodes_before:
                        if _ui_type_name(n) != "label":
                            continue
                        attrs = {}
                        try:
                            g = await b.call("ui_node", {"action": "get", "uiid": uiid, "node_id": n.get("id")})
                            attrs = _ui_attrs_of(g)
                        except ToolError:
                            pass
                        rows.append({"node_id": n.get("id"), "name": n.get("name"), "attrs": attrs})
            if want_label_style and not getattr(args, "no_default_label_style", False):
                label_style = _ui_pick_label_style(rows, fallback=UI_LABEL_AUTOSIZE_FALLBACK)
                if label_style is None:
                    label_style = {"autoSizeType": UI_LABEL_AUTOSIZE_FALLBACK, "source": "fallback",
                                   "from_node_id": None, "from_name": None}

        try:
            r = await b.call("ui_node", a)
        except ToolError as exc:
            return {"ok": False, "action": "add", "error": "ui_node add 失败: %s" % exc.message[:300],
                    "hint": "如果提示 UI editor is not open，先 `modgen ui open --uiid %s` 再 add。" % uiid}
        out = {"ok": True, "action": "add", "result": r}
        if auto_per_flags:
            out["auto_percent_flags"] = auto_per_flags
            out["note"] = ("数值型 x/y/width/height 已自动补 *IsPer=false（像素语义）；"
                           "如本来就要百分比定位，请在 attrs 里显式写 *_IsPer:true。")
        t_after = None
        new_nodes = []
        if auto_per_flags or (want_label_style and label_style):
            t_after, _tn2 = await _ui_open_tree(b, uiid)
            if t_after:
                for n in _walk_ui_nodes(t_after.get("root") or {}):
                    if str(n.get("id")) not in before_label_ids:
                        new_nodes.append(n)

        if auto_per_flags:
            # ui_node add 忽略 attrs 里的 *IsPer flag（真机 1.6.0 实测仍为 true）→ add 后用 Lua anchor setter 补
            specs = []
            def _push_spec(spec):
                if not isinstance(spec, dict):
                    return
                specs.append(spec)
                for c in (spec.get("children") or []):
                    _push_spec(c)
            root_spec = {"ui_type": args.type, "name": args.name, "attrs": attrs_obj}
            _push_spec(root_spec)
            for ch in children_list:
                _push_spec(ch)
            # add 后树顺序 = 先根后子树；数量对得上按序配，否则按 name 配
            pairs = []
            if len(specs) == len(new_nodes):
                pairs = list(zip(new_nodes, specs))
            else:
                by_name = {}
                for sp in specs:
                    nm = sp.get("name")
                    if nm:
                        by_name.setdefault(nm, []).append(sp)
                used = set()
                for n in new_nodes:
                    cand = by_name.get(n.get("name")) or []
                    sp = next((x for x in cand if id(x) not in used), None)
                    if sp is not None:
                        used.add(id(sp))
                        pairs.append((n, sp))
            applied_flags = []
            flag_errs = []
            setter_map = (("posXIsPer", "SetPosXIsPer"), ("posYIsPer", "SetPosYIsPer"),
                          ("widthIsPer", "SetWidthIsPer"), ("heightIsPer", "SetHeightIsPer"))
            for n, sp in pairs:
                sp_attrs = sp.get("attrs") or {}
                lines = []
                names = []
                for key, setter in setter_map:
                    if isinstance(sp_attrs.get(key), bool):
                        lines.append('try("%s", function() node:%s(%s) end)' % (
                            key, setter, "true" if sp_attrs[key] else "false"))
                        names.append("%s=%s" % (key, sp_attrs[key]))
                if not lines:
                    continue
                nid = n.get("id")
                try:
                    txt = await b.lua(UI_ANCHOR_LUA % (lua_str(uiid), lua_str(nid), "\n".join(lines)))
                    ok_flag = (isinstance(txt, str) and not txt.startswith("ERR") and "=false" not in txt)
                    if ok_flag:
                        applied_flags.append({"node_id": nid, "flags": names, "detail": txt[:120]})
                    else:
                        flag_errs.append("%s: %s" % (nid, str(txt)[:160]))
                except ToolError as exc:
                    flag_errs.append("%s: %s" % (nid, exc.message[:160]))
            out["auto_percent_applied"] = applied_flags
            if flag_errs:
                out["auto_percent_errors"] = flag_errs

        if want_label_style and label_style:
            applied_labels, skipped_labels, style_errors = [], [], []
            new_labels = [n for n in new_nodes if _ui_type_name(n) == "label"]
            if not new_labels:
                style_errors.append("add 后读不到新增的 label 节点（get_ui_tree 失败或树没刷新）")
            for n in new_labels:
                nid = n.get("id")
                attrs = {}
                try:
                    g = await b.call("ui_node", {"action": "get", "uiid": uiid, "node_id": nid})
                    attrs = _ui_attrs_of(g)
                except ToolError:
                    pass
                if attrs.get("_hasAutoSizeType") is True:
                    skipped_labels.append({"node_id": nid, "reason": "already_enabled",
                                           "autoSizeType": attrs.get("autoSizeType")})
                    continue
                av = int(label_style["autoSizeType"])
                snippet = 'try("autoSizeType(%d)", function() node:SetAutoSizeType(%d) end)' % (av, av)
                try:
                    txt = await b.lua(UI_ANCHOR_LUA % (lua_str(uiid), lua_str(nid), snippet))
                    ok_style = (isinstance(txt, str) and not txt.startswith("ERR")
                                and "=false" not in txt)
                    if ok_style:
                        applied_labels.append({"node_id": nid, "autoSizeType": av, "detail": txt[:120]})
                    else:
                        style_errors.append("%s: %s" % (nid, str(txt)[:160]))
                except ToolError as exc:
                    style_errors.append("%s: %s" % (nid, exc.message[:160]))
            out["default_label_style"] = {
                "autoSizeType": label_style["autoSizeType"], "source": label_style["source"],
                "from_node_id": label_style.get("from_node_id"), "from_name": label_style.get("from_name"),
                "applied_to": applied_labels, "skipped": skipped_labels, "errors": style_errors,
            }
            if applied_labels:
                out["note"] = ((out.get("note") + " ") if out.get("note") else "") + (
                    "已按模板同类 label 启用 autoSizeType=%s（新 label 否则对齐可能不生效）；改完记得 ui save。"
                    % label_style["autoSizeType"])
        return out

    if act == "set":
        if not args.node or not args.props:
            return {"ok": False, "error": "ui set 需要 --node 与 --props '{...}'"}
        nid, nerr = await _resolve_ui_node_id(b, uiid, args.node)
        if nerr:
            return {"ok": False, "action": "set", "error": nerr}
        try:
            props = json.loads(args.props)
        except Exception as exc:
            return {"ok": False, "error": "--props 不是合法 JSON: %s" % exc}
        r = await b.call("ui_set", {"target": "node", "uiid": uiid, "node_id": nid, "props": props})
        return {"ok": True, "action": "set", "node_id": nid, "result": r}

    if act == "setcomp":
        if not args.node or not args.property:
            return {"ok": False, "error": "ui setcomp 需要 --node 与 --property"}
        nid, nerr = await _resolve_ui_node_id(b, uiid, args.node)
        if nerr:
            return {"ok": False, "action": "setcomp", "error": nerr}
        raw = args.value if args.value is not None else ""
        val = raw
        try:
            val = json.loads(raw)
        except Exception:
            pass
        prop = str(args.property or "").strip()
        prop_low = prop.lower()
        # v1.5.0：autoSizeType / textAlign 走 global-Lua 的 UIEditorNodeData setter
        # （MCP ui_set 不认这些属性，会报 unsupported property；而 label 不启用 autoSizeType 时对齐不生效）
        if prop_low in ("autosizetype", "auto_size_type", "autosize"):
            try:
                av = int(val)
            except Exception:
                return {"ok": False, "action": "setcomp", "error": "autoSizeType 需要整数（如 3）"}
            snippet = 'try("autoSizeType(%d)", function() node:SetAutoSizeType(%d) end)' % (av, av)
            txt = await b.lua(UI_ANCHOR_LUA % (lua_str(uiid), lua_str(nid), snippet))
            attrs = {}
            try:
                g = await b.call("ui_node", {"action": "get", "uiid": uiid, "node_id": nid})
                attrs = _ui_attrs_of(g)
            except ToolError:
                pass
            return {"ok": isinstance(txt, str) and not txt.startswith("ERR") and "=false" not in txt,
                    "action": "setcomp", "uiid": uiid, "node_id": nid,
                    "property": "autoSizeType", "value": av, "applied": txt,
                    "readback": {k: attrs.get(k) for k in ("_hasAutoSizeType", "autoSizeType",
                                                           "horizontalAlign", "verticalAlign") if k in attrs},
                    "note": "改完记得 modgen ui save（若当前在试玩，需重进试玩/重新 OpenUIView 才看得到）。"}
        if prop_low in ("textalign", "text_align"):
            vals = val
            if isinstance(vals, str):
                vals = [x.strip() for x in vals.replace("，", ",").split(",") if x.strip() != ""]
            if not isinstance(vals, (list, tuple)) or len(vals) != 2:
                return {"ok": False, "action": "setcomp",
                        "error": "textAlign 需要两个整数，如 --value '[1,1]' 或 --value '1,1'"}
            try:
                h, v = int(vals[0]), int(vals[1])
            except Exception:
                return {"ok": False, "action": "setcomp", "error": "textAlign 两个值都要是整数"}
            snippet = 'try("textAlign(%d,%d)", function() node:SetTextAlign(%d, %d) end)' % (h, v, h, v)
            txt = await b.lua(UI_ANCHOR_LUA % (lua_str(uiid), lua_str(nid), snippet))
            return {"ok": isinstance(txt, str) and not txt.startswith("ERR") and "=false" not in txt,
                    "action": "setcomp", "uiid": uiid, "node_id": nid,
                    "property": "textAlign", "value": [h, v], "applied": txt}
        try:
            r = await b.call("ui_set", {"target": "component", "uiid": uiid, "node_id": nid,
                                        "property": prop, "value": val})
        except ToolError as e:
            return {"ok": False, "action": "setcomp", "uiid": uiid, "node_id": nid,
                    "property": prop, "error": e.message[:400],
                    "hint": "label 对齐不生效先试 --property autoSizeType --value 3；"
                            "任意 UIEditorNodeData 方法可用 `modgen ui raw-lua` 逃生。"}
        return {"ok": True, "action": "setcomp", "node_id": nid, "result": r}

    if act == "move":
        if not args.node or not args.to:
            return {"ok": False, "error": "ui move 需要 --node 与 --to（新父节点 id）"}
        nid, nerr = await _resolve_ui_node_id(b, uiid, args.node)
        if nerr:
            return {"ok": False, "action": "move", "error": nerr}
        tid, terr = await _resolve_ui_node_id(b, uiid, args.to)
        if terr:
            return {"ok": False, "action": "move", "error": terr}
        a = {"action": "move", "uiid": uiid, "node_id": nid, "new_parent_id": tid}
        if args.index is not None:
            a["index"] = args.index
        r = await b.call("ui_node", a)
        return {"ok": True, "action": "move", "node_id": nid, "to": tid, "result": r}

    if act == "save":
        r = await b.call("ui_project", {"action": "save", "uiid": uiid})
        return {"ok": True, "action": "save", "saved": r.get("saved"), "via": r.get("via")}

    if act == "open":
        r = await b.call("ui_project", {"action": "open_editor", "uiid": uiid})
        return {"ok": True, "action": "open", "opened_editor": r.get("opened_editor") or r.get("opened")}

    if act == "close":
        r = await b.call("ui_project", {"action": "close", "uiid": uiid})
        return {"ok": True, "action": "close", "closed": r.get("closed"), "saved": r.get("saved")}

    if act == "delete":
        if not args.confirm:
            return {"ok": False, "error": "ui delete 需要 --confirm（删 UI 工程不可恢复）"}
        r = await b.call("delete_asset", {"kind": "ui_project", "uuid": uiid, "confirm": True})
        return {"ok": True, "action": "delete", "result": r}

    if act == "get":
        if not args.node:
            return {"ok": False, "error": "ui get 需要 --node"}
        nid, nerr = await _resolve_ui_node_id(b, uiid, args.node)
        if nerr:
            return {"ok": False, "action": "get", "error": nerr}
        r = await b.call("ui_node", {"action": "get", "uiid": uiid, "node_id": nid})
        attrs = _ui_attrs_of(r)
        warns = _ui_node_warnings(attrs, node_id=nid, uiid=uiid)
        if getattr(args, "brief", False):
            brief = _ui_brief_node(r, attrs, nid, warns)
            res = {"ok": True, "action": "get", "uiid": uiid, "brief": True}
            res.update(brief)
            return res
        return {"ok": True, "action": "get", "uiid": uiid, "node_id": nid,
                "result": r, "warnings": warns}

    if act == "del-node":
        if not args.node:
            return {"ok": False, "error": "ui del-node 需要 --node"}
        if not args.confirm:
            return {"ok": False, "error": "ui del-node 需要 --confirm（删节点不可恢复）"}
        nid, nerr = await _resolve_ui_node_id(b, uiid, args.node)
        if nerr:
            return {"ok": False, "action": "del-node", "error": nerr}
        r = await b.call("delete_asset", {"kind": "ui_node", "uiid": uiid, "node_id": nid, "confirm": True})
        return {"ok": True, "action": "del-node", "uiid": uiid, "node_id": nid, "result": r}

    if act == "dup":
        if not args.node:
            return {"ok": False, "error": "ui dup 需要 --node"}
        nid, nerr = await _resolve_ui_node_id(b, uiid, args.node)
        if nerr:
            return {"ok": False, "action": "dup", "error": nerr}
        to_id = ""
        if args.to:
            to_id, terr = await _resolve_ui_node_id(b, uiid, args.to)
            if terr:
                return {"ok": False, "action": "dup", "error": terr}
        txt = await b.lua(UI_DUP_LUA % (lua_str(uiid), lua_str(nid), lua_str(nid), lua_str(to_id)))
        if not isinstance(txt, str) or not txt.startswith("OK\t"):
            return {"ok": False, "action": "dup", "error": "复制失败（需工程编辑器开着：先 ui open）", "raw": str(txt)[:500]}
        parts = txt.split("\t")
        new_id = parts[1].strip() if len(parts) > 1 else ""
        paste_note = parts[2].strip() if len(parts) > 2 else ""
        renamed = None
        if args.name and new_id:
            try:
                await b.call("ui_set", {"target": "node", "uiid": uiid, "node_id": new_id, "props": {"name": args.name}})
                renamed = args.name
            except ToolError as e:
                renamed = "ERR " + e.message[:160]
        # PasteNode 只写了模型状态；save→close→open 重开工程，视图节点才会被重建并落盘
        saved = reopened = None
        try:
            r = await b.call("ui_project", {"action": "save", "uiid": uiid})
            saved = r.get("saved")
            await b.call("ui_project", {"action": "close", "uiid": uiid})
            r2 = await b.call("ui_project", {"action": "open_editor", "uiid": uiid})
            reopened = r2.get("opened_editor") if r2.get("opened_editor") is not None else r2.get("opened")
        except ToolError as e:
            paste_note = (paste_note + " | reopen: " + e.message[:160]).strip(" |")
        return {"ok": True, "action": "dup", "uiid": uiid, "source_node": nid, "new_node_id": new_id,
                "renamed": renamed, "saved": saved, "reopened": reopened, "paste_note": paste_note}

    if act == "anchor":
        if not args.node:
            return {"ok": False, "error": "ui anchor 需要 --node"}
        nid, nerr = await _resolve_ui_node_id(b, uiid, args.node)
        if nerr:
            return {"ok": False, "action": "anchor", "error": nerr}
        lines = []
        if args.relation_h is not None:
            lines.append('try("relationH(1,%d)", function() node:SetRelation(1, %d) end)' % (args.relation_h, args.relation_h))
        if args.relation_v is not None:
            lines.append('try("relationV(2,%d)", function() node:SetRelation(2, %d) end)' % (args.relation_v, args.relation_v))
        if args.size_relation is not None:
            lines.append('try("sizeRelation(%d)", function() node:SetSizeRelation(%d) end)' % (args.size_relation, args.size_relation))
        if args.pivot_x is not None or args.pivot_y is not None:
            px = 0.5 if args.pivot_x is None else args.pivot_x
            py = 0.5 if args.pivot_y is None else args.pivot_y
            lines.append('try("pivot(%s,%s)", function() node:SetNodePivot(%s, %s) end)' % (px, py, px, py))
        for key, label, setter in (("pos_x_per", "posXIsPer", "SetPosXIsPer"), ("pos_y_per", "posYIsPer", "SetPosYIsPer"),
                                    ("w_per", "widthIsPer", "SetWidthIsPer"), ("h_per", "heightIsPer", "SetHeightIsPer")):
            v = getattr(args, key)
            if v is not None:
                lines.append('try("%s", function() node:%s(%s) end)' % (label, setter, lua_lit(_flag_on(v))))
        if not lines:
            return {"ok": False, "error": "ui anchor 至少给一个：--relation-h/--relation-v/--size-relation/--pivot-x/--pivot-y/--pos-x-per/--pos-y-per/--w-per/--h-per"}
        txt = await b.lua(UI_ANCHOR_LUA % (lua_str(uiid), lua_str(nid), "\n".join(lines)))
        # 回读
        attrs = {}
        try:
            g = await b.call("ui_node", {"action": "get", "uiid": uiid, "node_id": nid})
            attrs = _ui_attrs_of(g)
        except ToolError:
            pass
        keys = ("relation", "sizeRelation", "pivotX", "pivotY", "posXIsPer", "posYIsPer", "widthIsPer", "heightIsPer")
        return {"ok": isinstance(txt, str) and not txt.startswith("ERR") and "=false" not in txt,
                "action": "anchor", "uiid": uiid, "node_id": nid, "applied": txt,
                "readback": {k: attrs.get(k) for k in keys if k in attrs}}

    if act == "inspect":
        # v1.5.0：批量检查所有 label 的 autoSizeType / 对齐 / outlineSize，提前发现「设置成功但渲染不生效」
        t, note = await _ui_open_tree(b, uiid)
        if not t:
            return {"ok": False, "action": "inspect", "uiid": uiid, "error": note or "get_ui_tree failed"}
        nodes = _walk_ui_nodes(t.get("root") or {})
        labels = [n for n in nodes
                  if str(n.get("uiTypeName") or n.get("uiType") or "").lower() == "label"]
        rows, issues = [], []
        for n in labels:
            nid = n.get("id")
            attrs = {}
            try:
                g = await b.call("ui_node", {"action": "get", "uiid": uiid, "node_id": nid})
                attrs = _ui_attrs_of(g)
            except ToolError as e:
                issues.append({"node_id": nid, "issue": "get_failed", "message": e.message[:200]})
                continue
            has_auto = attrs.get("_hasAutoSizeType", attrs.get("hasAutoSizeType"))
            row = {
                "node_id": nid, "name": n.get("name"), "text": n.get("text"),
                "hasAutoSizeType": has_auto, "autoSizeType": attrs.get("autoSizeType"),
                "horizontalAlign": attrs.get("horizontalAlign"), "verticalAlign": attrs.get("verticalAlign"),
                "outlineSize": attrs.get("outlineSize"),
            }
            rows.append(row)
            if has_auto is False:
                issues.append({
                    "node_id": nid, "issue": "autoSizeType_disabled",
                    "message": "label 未启用 autoSizeType，horizontalAlign/verticalAlign 可能不生效（仍贴左上角）",
                    "fix": "modgen ui setcomp --uiid %s --node %s --property autoSizeType --value 3" % (uiid, nid),
                })
        return {"ok": True, "action": "inspect", "uiid": uiid, "nodecount": t.get("nodecount"),
                "label_count": len(labels), "issues": issues, "labels": rows,
                "note": note, "hint": "issues 为空 = 所有 label 的 autoSizeType 已启用；outlineSize/对齐值见 labels。"}

    if act == "style":
        # v1.5.0：常用 FGUI 样式一次改（autoSizeType/对齐走 Lua setter，fontSize/outlineSize 走 ui_set）
        if not getattr(args, "node", None):
            return {"ok": False, "action": "style", "error": "ui style 需要 --node"}
        nid, nerr = await _resolve_ui_node_id(b, uiid, args.node)
        if nerr:
            return {"ok": False, "action": "style", "error": nerr}
        want_auto = getattr(args, "auto_size", None)
        want_h = getattr(args, "align_h", None)
        want_v = getattr(args, "align_v", None)
        want_fs = getattr(args, "font_size", None)
        want_os = getattr(args, "outline_size", None)
        if all(v is None for v in (want_auto, want_h, want_v, want_fs, want_os)):
            return {"ok": False, "action": "style",
                    "error": "ui style 至少给一个：--auto-size/--align-h/--align-v/--font-size/--outline-size"}
        attrs = {}
        try:
            g = await b.call("ui_node", {"action": "get", "uiid": uiid, "node_id": nid})
            attrs = _ui_attrs_of(g)
        except ToolError:
            pass
        lua_lines, applied_parts = [], []
        if want_auto is not None:
            lua_lines.append('try("autoSizeType(%d)", function() node:SetAutoSizeType(%d) end)' % (int(want_auto), int(want_auto)))
        if want_h is not None or want_v is not None:
            hv = int(want_h) if want_h is not None else int(attrs.get("horizontalAlign") or 1)
            vv = int(want_v) if want_v is not None else int(attrs.get("verticalAlign") or 1)
            lua_lines.append('try("textAlign(%d,%d)", function() node:SetTextAlign(%d, %d) end)' % (hv, vv, hv, vv))
        if lua_lines:
            txt = await b.lua(UI_ANCHOR_LUA % (lua_str(uiid), lua_str(nid), "\n".join(lua_lines)))
            applied_parts.append(txt)
        comp_errors = {}
        for prop, val in (("fontSize", want_fs), ("outlineSize", want_os)):
            if val is not None:
                try:
                    await b.call("ui_set", {"target": "component", "uiid": uiid, "node_id": nid,
                                            "property": prop, "value": int(val)})
                    applied_parts.append("%s=%s" % (prop, val))
                except ToolError as e:
                    comp_errors[prop] = e.message[:240]
        saved = None
        if getattr(args, "save", False):
            try:
                r = await b.call("ui_project", {"action": "save", "uiid": uiid})
                saved = r.get("saved")
            except ToolError as e:
                comp_errors["save"] = e.message[:240]
        bad = any(isinstance(x, str) and x.startswith("ERR") for x in applied_parts) or any(
            isinstance(x, str) and "=false" in x for x in applied_parts) or bool(comp_errors)
        out = {"ok": not bad, "action": "style", "uiid": uiid, "node_id": nid,
               "applied": " | ".join(str(x) for x in applied_parts if x), "saved": saved}
        if comp_errors:
            out["component_errors"] = comp_errors
        if getattr(args, "save", False):
            out["note"] = "已保存；当前若在试玩中，需重进试玩/重新 OpenUIView 才看得到。"
        return out

    if act == "raw-lua":
        # v1.5.0：对 UIEditorNodeData 执行一段 Lua（snippet 内可直接用 model / node / R）
        if not getattr(args, "node", None):
            return {"ok": False, "action": "raw-lua", "error": "ui raw-lua 需要 --node"}
        nid, nerr = await _resolve_ui_node_id(b, uiid, args.node)
        if nerr:
            return {"ok": False, "action": "raw-lua", "error": nerr}
        code = getattr(args, "code", None)
        if getattr(args, "file", None):
            try:
                code = read_text(args.file)
            except Exception as e:
                return {"ok": False, "action": "raw-lua", "error": "读 --file 失败: %s" % e}
        if not code:
            return {"ok": False, "action": "raw-lua", "error": "ui raw-lua 需要 --code '<lua>' 或 --file <x.lua>"}
        txt = await b.lua(UI_RAW_LUA % (lua_str(uiid), lua_str(nid), code))
        ok = isinstance(txt, str) and txt.startswith("OK")
        out = {"ok": ok, "action": "raw-lua", "uiid": uiid, "node_id": nid, "applied": txt}
        if ok and getattr(args, "save", False):
            try:
                r = await b.call("ui_project", {"action": "save", "uiid": uiid})
                out["saved"] = r.get("saved")
            except ToolError as e:
                out["save_error"] = e.message[:240]
        return out

    if act in ("opt", "getopt"):
        opt_defs = (
            ("open_show_mouse", "setOpenShowMouse", "getOpenShowMouse"),
            ("open_other_close_me", "setOpenOherCloseMe", "getOpenOtherCloseMe"),
            ("mask", "setMaskSwitch", "getMaskSwitch"),
            ("mask_touch", "setMaskTouchSwitch", "getMaskTouchSwitch"),
        )
        sets, gets = [], []
        if act == "opt":
            for key, setter, getter in opt_defs:
                v = getattr(args, key)
                if v is not None:
                    sets.append('try("%s(%s)", function() model:%s(%s) end)' % (setter, _flag_on(v), setter, lua_lit(_flag_on(v))))
                    gets.append('g("%s", function() return model:%s() end)' % (getter, getter))
            if args.level is not None:
                sets.append('try("setLayerLevel(%d)", function() model:setLayerLevel(%d) end)' % (args.level, args.level))
                gets.append('g("getLayerLevel", function() return model:getLayerLevel() end)')
            if getattr(args, "system_level", None) is not None:
                lv = args.system_level
                sets.append('try("setSystemUILayerDefine(%d)", function() model:setSystemUILayerDefine(%d) end)' % (lv, lv))
                gets.append('g("GetSystemLayerDefine", function() return model:GetSystemLayerDefine() end)')
            if not sets:
                return {"ok": False, "error": "ui opt 至少给一个：--open-show-mouse/--open-other-close-me/--mask/--mask-touch/--level/--system-level"}
        else:   # getopt：只读不改（把全部开关读一遍）
            for key, setter, getter in opt_defs:
                gets.append('g("%s", function() return model:%s() end)' % (getter, getter))
            gets.append('g("getLayerLevel", function() return model:getLayerLevel() end)')
            gets.append('g("GetSystemLayerDefine", function() return model:GetSystemLayerDefine() end)')
        # 先读改前值（before），再写入 + 读改后值（after）→ 返回 before/after/changed（P2-15）
        before_txt = await b.lua(UI_OPT_LUA % (lua_str(uiid), "", "\n".join(gets)))
        before = _parse_opt_txt(before_txt)
        txt = await b.lua(UI_OPT_LUA % (lua_str(uiid), "\n".join(sets), "\n".join(gets)))
        after = _parse_opt_txt(txt)
        changed = {k: [before.get(k), after.get(k)] for k in after if k in before and before.get(k) != after.get(k)}
        if act == "getopt":
            return {"ok": isinstance(txt, str) and not txt.startswith("ERR"), "action": "getopt",
                    "uiid": uiid, "options": after, "raw": txt}
        saved = None
        try:
            r = await b.call("ui_project", {"action": "save", "uiid": uiid})
            saved = r.get("saved")
        except ToolError as e:
            saved = "ERR " + e.message[:160]
        return {"ok": isinstance(txt, str) and not txt.startswith("ERR"), "action": "opt", "uiid": uiid,
                "before": before, "after": after, "changed": changed,
                "applied": txt, "saved": saved,
                "note": "opt 已写入并 save；但当前正在跑的试玩不会立刻变 → 要重进试玩（或重新 OpenUIView 打开这个 UI）才生效。"}

    return {"ok": False, "error": "未知 ui 子命令: %s" % act}


async def cmd_texture(b, args):
    """texture import：资源库→新建自定义方块→材质→自定义→新建→填 PNG→应用→保存→回读验证。"""
    from teximport import import_texture
    if getattr(args, "tex_cmd", None) != "import":
        return {"ok": False, "error": "texture 子命令: import"}
    st = await get_state(b)
    if st != "true":
        ok, steps = await ensure_editor(b)
        if not ok:
            return {"ok": False, "error": "无法回到编辑器 (state=%s)" % st, "steps": steps}
    return await import_texture(b, args.png, owid=args.owid,
                                do_save=not args.no_save, close_ui=not args.keep_open)


# --------------------------------------------------------------------------- #
# modpack —— 模组包（.mod）创建/管理：直调 modEditorToolInterface（ModCreateFrame 同一套）
# --------------------------------------------------------------------------- #
MODPACK_CREATE_LUA = r'''
local out = {}
local function add(s) out[#out + 1] = tostring(s) end
local name = %s
local descText = %s
local prefabUuids = %s
local openEdit = %s
local openResource = %s
local openPublish = %s

local rdm = UGCGetInst("ResourceDataMgr")
local assetList, groups, order = {}, {}, {}
for _, u in ipairs(prefabUuids) do
  local rd = rdm:GetResDataByuuid(u)
  if not rd then add("ERR\tno_resdata " .. tostring(u)); return table.concat(out, "\n") end
  local fc = rd.firstClassify
  if not groups[fc] then
    groups[fc] = { firstClassifyID = fc, classifyStr = rd.firstClassifyString }
    order[#order + 1] = fc
  end
  table.insert(groups[fc], rd)
end
for _, fc in ipairs(order) do assetList[#assetList + 1] = groups[fc] end

local desc = {
  uin = AccountManager:getUin(),
  clientVer = GetClientInfo():GetClientVersion(),
  authorName = AccountManager:getNickName(),
  createTime = os.time(),
  modDesc = descText,
  iconUrl = "",
  openEdit = openEdit,
  openMapPublish = openPublish,
  openResource = openResource,
  modName = name,
}

-- 本版本 createModForPlayer 内部用 gFunc_copyWritePathFileOrDir 拷 prefab 文件会失败(只建空目录)；
-- 临时打补丁：先试 gFunc_copyPkgFile（能真正拷文件），失败再走原函数。
local origCopy = gFunc_copyWritePathFileOrDir
gFunc_copyWritePathFileOrDir = function (src, dst)
  local ok, r = pcall(gFunc_copyPkgFile, src, dst)
  if ok and r then return true end
  return origCopy(src, dst)
end
local ok, uuid = pcall(function ()
  return GetInst("modEditorToolInterface"):createModForPlayer(assetList, { {}, {}, {} }, {}, desc)
end)
gFunc_copyWritePathFileOrDir = origCopy

if not ok then add("ERR\tlua " .. tostring(uuid)); return table.concat(out, "\n") end
if not uuid or uuid == "" then add("ERR\tcreate_returned_nil"); return table.concat(out, "\n") end

pcall(function () GetInst("ModPacksDataManager"):ReloadModPackData() end)
local size = gFunc_getStdioFileSize("data/ugc/mods/" .. uuid .. ".mod")
local okR, rl = pcall(function () return GetInst("modEditorToolInterface"):GetModResList(uuid) end)
local resList = {}
if okR and type(rl) == "table" then
  for _, v in ipairs(rl) do resList[#resList + 1] = tostring(v) end
end
add("UUID\t" .. tostring(uuid))
add("MODSIZE\t" .. tostring(size))
add("RES\t" .. table.concat(resList, ","))
return table.concat(out, "\n")
'''

MODPACK_LIST_LUA = r'''
local mpdm = GetInst("ModPacksDataManager")
local mp = mpdm and mpdm.modPacksData
if not mp then return "ERR\tno_mpd" end
local lib = %s
local rows = {}
for _, d in ipairs(mp[lib] or {}) do
  rows[#rows + 1] = table.concat({
    tostring(d.ID), tostring(d.Name), tostring(d.Author), tostring(d.isOwner),
    tostring(d.Status), tostring(d.modVer), tostring(d.createTime), tostring(d.modifyTime),
    tostring(d.resId),
  }, "\t")
end
return table.concat(rows, "\n")
'''

MODPACK_DELETE_LUA = r'''
local uuid = %s
local mgr = ModPackEditorMgr:GetInstancePtr()
local ok, r = pcall(function () return mgr:DeleteModPack(0, uuid) end)
pcall(function () ModPackMgr:SaveModPackList(0) end)
pcall(function () ModPackMgr:LoadTotalMods() end)
pcall(function () GetInst("ModPacksDataManager"):ReloadModPackData() end)
-- 注：本版本 gFunc_deleteStdioFile / deleteFileByFullPath 对 .mod 文件无效（静默失败），
-- 所以这里只回读绝对路径，交给 Python 端删（os.remove / shutil.rmtree）。
local modRel = "data/ugc/mods/" .. uuid .. ".mod"
local dirRel = "data/ugc/mods/" .. uuid
local sz = gFunc_getStdioFileSize(modRel)
local absMod, absDir = "", ""
pcall(function () absMod = gFunc_ToPkgFullPath(modRel) or "" end)
pcall(function () absDir = gFunc_ToPkgFullPath(dirRel) or "" end)
return table.concat({ tostring(ok and r), tostring(sz or -1), absMod, absDir }, "\t")
'''

MODPACK_RESLIST_LUA = r'''
local uuid = %s
local ok, rl = pcall(function () return GetInst("modEditorToolInterface"):GetModResList(uuid) end)
if not ok or type(rl) ~= "table" then return "ERR\t" .. tostring(rl) end
local rows = {}
for _, v in ipairs(rl) do rows[#rows + 1] = tostring(v) end
return table.concat(rows, "\n")
'''


def _mp_row(line):
    p = line.split("\t")
    p += [""] * (9 - len(p))
    return {"uuid": p[0], "name": p[1], "author": p[2], "isOwner": p[3] == "true",
            "status": p[4], "modVer": p[5], "createTime": p[6], "modifyTime": p[7], "resId": p[8]}


async def _resolve_prefab_arg(b, owid, s):
    """prefab 参数：uuid（含 _ 且以 r 开头）直接用；UI 工程 uiid（纯数字-数字）也直接放行；
    否则按名字在 list_prefabs 里找，再按名字在 ui_project list 里找。"""
    import re as _re
    if s.startswith("r") and "_" in s and len(s) > 12:
        return s, None
    if _re.match(r"^\d{8,}-\d+$", s):
        return s, "ui_project"
    r = await b.call("list_prefabs", {"owid": owid})
    hit = [p for p in (r.get("prefabs") or []) if p.get("name") == s or p.get("uuid") == s]
    if not hit:
        hit = [p for p in (r.get("prefabs") or []) if s.lower() in str(p.get("name") or "").lower()]
    if len(hit) == 1:
        return hit[0].get("uuid"), hit[0].get("name")
    if not hit:
        # UI 工程（firstClassify=5 界面）也能进模组包：按工程名找
        try:
            up = await b.call("ui_project", {"action": "list", "include_templates": False})
            uh = [p for p in (up.get("projects") or []) if p.get("name") == s or p.get("uiid") == s or p.get("uuid") == s]
            if len(uh) == 1:
                return (uh[0].get("uiid") or uh[0].get("uuid")), uh[0].get("name")
            if uh:
                return None, uh
        except ToolError:
            pass
    return None, hit


async def cmd_modpack(b, args):
    mc = getattr(args, "mp_cmd", None)
    if not mc:
        return {"ok": False, "error": "modpack 子命令: list / create / show / delete"}

    if mc == "list":
        lib = 1 if getattr(args, "lib", "all") == "map" else 2
        txt = await b.lua(MODPACK_LIST_LUA % lua_lit(lib))
        mods = [_mp_row(x) for x in txt.splitlines() if x.strip() and not x.startswith("ERR\t")]
        return {"ok": True, "lib": "map" if lib == 1 else "all", "count": len(mods), "mods": mods}

    if mc == "create":
        uuids = []
        for s in (args.prefab or []):
            u, info = await _resolve_prefab_arg(b, args.owid, s)
            if not u:
                return {"ok": False, "stage": "resolve_prefab", "error": "找不到 prefab: %s" % s, "info": info}
            uuids.append(u)
        code = MODPACK_CREATE_LUA % (
            lua_str(args.name), lua_str(getattr(args, "desc", "") or ""), lua_lit(uuids),
            lua_lit(not getattr(args, "no_open_edit", False)),
            lua_lit(bool(getattr(args, "open_resource", False))),
            lua_lit(not getattr(args, "no_open_publish", False)),
        )
        txt = await b.lua(code)
        kv = {}
        for line in txt.splitlines():
            if "\t" in line:
                k, v = line.split("\t", 1)
                kv.setdefault(k, []).append(v)
            elif line.startswith("ERR"):
                return {"ok": False, "stage": "createModForPlayer", "error": line}
        uuid = (kv.get("UUID") or [""])[0]
        if not uuid:
            return {"ok": False, "stage": "createModForPlayer", "raw": txt[:1200]}
        res = (kv.get("RES") or [""])[0]
        modsize = (kv.get("MODSIZE") or ["-1"])[0]
        return {"ok": True, "uuid": uuid, "name": args.name, "prefabs": uuids,
                "mod_file": "data/ugc/mods/%s.mod" % uuid, "mod_size": int(modsize) if str(modsize).lstrip("-").isdigit() else modsize,
                "res_list": [x for x in res.split(",") if x]}

    if mc == "show":
        txt = await b.lua(MODPACK_RESLIST_LUA % lua_lit(args.uuid))
        if txt.startswith("ERR\t"):
            return {"ok": False, "error": txt}
        return {"ok": True, "uuid": args.uuid, "res_list": [x for x in txt.splitlines() if x.strip()]}

    if mc == "delete":
        txt = await b.lua(MODPACK_DELETE_LUA % lua_lit(args.uuid))
        p = (txt or "").split("\t")
        p += [""] * (4 - len(p))
        # 磁盘清理走 Python 端（游戏内删除 API 对 .mod 无效）；文件可能还被游戏占用，重试几次
        removed = {"mod_file": False, "work_dir": False}
        abs_mod = p[2].strip() if len(p) > 2 else ""
        abs_dir = p[3].strip() if len(p) > 3 else ""
        for key, path, is_dir in (("mod_file", abs_mod, False), ("work_dir", abs_dir, True)):
            if not path or not os.path.exists(path):
                removed[key] = bool(path and not os.path.exists(path))
                continue
            for _ in range(5):
                try:
                    if is_dir:
                        shutil.rmtree(path)
                    else:
                        os.remove(path)
                    removed[key] = True
                    break
                except Exception:
                    time.sleep(0.3)
        disk_left = [x for x in (abs_mod, abs_dir) if x and os.path.exists(x)]
        return {"ok": p[0] == "true" or not disk_left, "list_deleted": p[0] == "true",
                "uuid": args.uuid, "deleted": p[0] if p else txt,
                "mod_size_before": p[1] if len(p) > 1 else None,
                "disk_removed": removed, "disk_left": disk_left}

    return {"ok": False, "error": "未知 modpack 子命令: %s" % mc}


# --------------------------------------------------------------------------- #
# world —— minidive 世界真值数据通道（独立于 mwrc/11460，只要能连上游戏就行）
# --------------------------------------------------------------------------- #
def _box_coords(c0, c1):
    x0, y0, z0 = c0
    x1, y1, z1 = c1
    ya, yb = max(0, min(y0, y1)), min(255, max(y0, y1))
    return [(x, y, z)
            for x in range(min(x0, x1), max(x0, x1) + 1)
            for y in range(ya, yb + 1)
            for z in range(min(z0, z1), max(z0, z1) + 1)]


async def cmd_world_id_map(b, args):
    out = await _world_prefab_id_map(b, getattr(args, "owid", None))
    return out


async def cmd_world(md, args, bridge_factory=None):
    wc = args.world_cmd
    if wc == "info":
        st = await md.status()
        pos = await md.player_pos()
        try:
            wi = await md.world_info()
        except Exception as exc:  # 只是附加信息，失败不致命
            wi = {"error": str(exc)[:300]}
        return {"ok": bool(st.get("game_connected")), "player": list(pos),
                "world_token": st.get("world_token"), "journal_dir": st.get("journal_dir"),
                "world_info": wi}

    if wc == "get":
        c = args.coords
        if len(c) % 3:
            return {"ok": False, "error": "坐标要成组: x y z [x y z ...]"}
        pts = [(c[i], c[i + 1], c[i + 2]) for i in range(0, len(c), 3)]
        r = await md.read(pts)
        out = {"ok": True, "world_token": r["world_token"], "blocks": r["blocks"]}
        if getattr(args, "with_uuid", False):
            try:
                pm = await _with_bridge(lambda bb: _world_prefab_id_map(bb, getattr(args, "owid", None)))
                if pm.get("ok"):
                    by = {str(e["id"]): e for e in pm["entries"]}
                    for blk in out["blocks"]:
                        e = by.get(str(blk.get("id")))
                        blk["uuid"] = e["uuid"] if e else None
                        blk["prefab_name"] = e["name"] if e else None
                        blk["is_custom_prefab"] = bool(e and e.get("kind") == "block")
                    out["id_map"] = {"ok": True, "owid": pm.get("owid"), "count": pm.get("count")}
                else:
                    out["id_map"] = {"ok": False, "error_kind": pm.get("error_kind"),
                                     "error": pm.get("error"), "hint": pm.get("hint")}
            except Exception as exc:
                out["id_map"] = {"ok": False, "error": str(exc)[:240],
                                 "hint": "mwrc(11460) 不在线时无法查 prefab 映射；数值 id 仍可读"}
        return out

    if wc == "box":
        c = args.coords
        pts = _box_coords(c[:3], c[3:])
        dims = [abs(c[3] - c[0]) + 1, min(255, max(c[1], c[4])) - max(0, min(c[1], c[4])) + 1, abs(c[5] - c[2]) + 1]
        total_pts = len(pts)
        # P2-④：以前 > --max（默认 4096）直接报错。现在自动分块读（每块 ≤ --max，至少 512）；
        # 超过 --chunk-limit（默认 65536）才拒绝，并给出缩小范围/拆分的提示。
        chunk = max(512, int(getattr(args, "max", 4096) or 4096))
        limit = int(getattr(args, "chunk_limit", 65536) or 65536)
        if total_pts > limit:
            return {"ok": False, "error": "区域太大: %d 格 > 自动分块上限 %d（尺寸 %dx%dx%d）" % (
                        total_pts, limit, dims[0], dims[1], dims[2]),
                    "size": dims,
                    "hint": "缩小范围（如只扫有变化的那一层/那一小块），或把大区域拆成几块分别 world box；"
                            "确实要一次扫完可加 --chunk-limit %d" % total_pts}
        hist = {}
        total = 0
        token = None
        nchunks = 0
        for i in range(0, total_pts, chunk):
            r = await md.read(pts[i:i + chunk])
            token = r.get("world_token") or token
            nchunks += 1
            for b in r["blocks"]:
                k = (b["id"], b["data"])
                hist[k] = hist.get(k, 0) + 1
                total += 1
        air = hist.get((0, 0), 0)
        sent = sum(n for (i, _d), n in hist.items() if i == 4095)
        top = sorted(hist.items(), key=lambda kv: -kv[1])[:args.top]
        return {"ok": True, "size": dims, "total": total, "chunks": nchunks,
                "air": air, "unloaded_4095": sent, "non_air": total - air - sent,
                "histogram": [{"id": k[0], "data": k[1], "count": n} for k, n in top],
                "world_token": token}

    if wc == "set":
        x, y, z = args.coords
        cur = await md.read([(x, y, z)])
        token = cur["world_token"]
        cell = cur["blocks"][0]
        before = {"id": cell["id"], "data": cell["data"]}
        resolved = await resolve_world_arg_id(args.id, getattr(args, "owid", None))
        if not resolved.get("ok"):
            return {"ok": False, "stage": "world_set",
                    "error_kind": resolved.get("error_kind") or "unknown_block_id",
                    "error": resolved.get("error"),
                    "hint": resolved.get("hint"),
                    "before": before, "world_get": {"blocks": cur["blocks"]},
                    "available": resolved.get("available")}
        target_id = int(resolved["id"])
        op = args.op or os.environ.get("MODGEN_OP") or new_op_id("modgen_set")
        row = {"x": x, "y": y, "z": z, "id": target_id, "data": args.data,
               "expected_id": cell["id"], "expected_data": cell["data"]}
        res = None
        used_custom = False
        rec = None
        try:
            res = await md.apply(op, token, [row])
        except Exception as exc:
            msg = str(exc)
            if "Unknown block ID" not in msg:
                check = (await md.read([(x, y, z)]))["blocks"][0]
                return {"ok": False, "stage": "world_set", "error_kind": "apply_failed",
                        "error": "apply_block_batch 失败: %s" % msg[:400],
                        "hint": "先看 world_get 复核当前方块；若世界已切换/他人改动则重新 world get 后再设",
                        "op": op, "before": before, "world_get": {"blocks": [check]}}
            # P0-2：目标或前置方块是本世界自定义 prefab（minidive 静态表不认识）→ 走 global CurWorld 受控写入
            try:
                pm = await _with_bridge(lambda bb: _world_prefab_id_map(bb, getattr(args, "owid", None)))
            except Exception as pe:
                pm = {"ok": False, "error": "mwrc 连接失败: %s" % str(pe)[:240],
                      "hint": "自定义方块写入需要 mwrc(11460) 在线（global CurWorld）；先跑 mwrc\\start.ps1"}
            if not pm.get("ok"):
                check = (await md.read([(x, y, z)]))["blocks"][0]
                return {"ok": False, "stage": "world_set", "error_kind": "id_map_failed",
                        "error": "目标 %s 不在基础方块表，且无法读取世界 prefab 映射: %s" % (
                            target_id, pm.get("error")),
                        "hint": pm.get("hint") or "修复 mwrc 连接后重试，或用 `modgen world id-map` 查看映射",
                        "op": op, "before": before, "world_get": {"blocks": [check]}}
            entry = next((e for e in pm["entries"] if int(e["id"]) == target_id), None)
            if not entry:
                check = (await md.read([(x, y, z)]))["blocks"][0]
                return {"ok": False, "stage": "world_set", "error_kind": "unknown_block_id",
                        "error": "未知方块 ID %s（不在基础方块表，也不是本世界已注册自定义 prefab）" % target_id,
                        "hint": "用 `modgen world id-map` 查 数值 id ↔ prefab UUID ↔ 名字；"
                                "自定义方块请传 prefab UUID（r0_...）或 prefab 名",
                        "op": op, "before": before, "world_get": {"blocks": [check]},
                        "available_custom": [{"id": e["id"], "uuid": e["uuid"], "name": e["name"]}
                                             for e in pm["entries"]]}
            try:
                async def _do_custom(bb):
                    return await _world_custom_apply_verified(md, bb, op, token, [row], kind="set")
                res, rec = await _with_bridge(_do_custom)
                used_custom = True
                if not resolved.get("uuid"):
                    resolved = {"ok": True, "id": target_id, "uuid": entry["uuid"],
                                "prefab_name": entry["name"], "resolved_from": "id_map_auto"}
            except Exception as ce:
                check = (await md.read([(x, y, z)]))["blocks"][0]
                return {"ok": False, "stage": "world_set", "error_kind": "custom_write_failed",
                        "error": "自定义方块写入失败: %s" % str(ce)[:400],
                        "hint": "world_get 已附上当前方块复核；确认 mwrc 在线且目标格未被改动",
                        "op": op, "before": before, "world_get": {"blocks": [check]}}
        try:
            back = (await md.read([(x, y, z)]))["blocks"][0]
        except Exception as exc:
            return {"ok": False, "stage": "world_set", "error_kind": "readback_failed",
                    "error": "写入后读回失败: %s" % str(exc)[:300], "op": op, "apply": res,
                    "before": before}
        ok = (res.get("status") == "storage_verified" and back["id"] == target_id
              and back["data"] == args.data)
        if used_custom and rec is not None:
            rec["status"] = "storage_verified" if ok else "verification_failed"
            try:
                _write_custom_journal(rec)
            except Exception:
                pass
            if res is not None:
                res["status"] = rec["status"]
        out = {"ok": ok, "op": op, "via": "mwce_custom_lua" if used_custom else "minidive_batch",
               "before": before, "after": {"id": back["id"], "data": back["data"]},
               "apply": res, "world_get": {"blocks": [back]}}
        if resolved.get("uuid") or resolved.get("prefab_name"):
            out["resolved"] = resolved
        return out

    if wc == "fill":
        c = args.coords
        pts = _box_coords(c[:3], c[3:])
        r = await md.read(pts)
        token = r["world_token"]
        cells = r["blocks"]
        unloaded = sum(1 for b in cells if b["id"] == 4095)
        targets = [b for b in cells
                   if b["id"] != 4095 and (args.replace or (b["id"] == 0 and b["data"] == 0))]
        resolved = await resolve_world_arg_id(args.id, getattr(args, "owid", None))
        if not resolved.get("ok"):
            return {"ok": False, "stage": "world_fill",
                    "error_kind": resolved.get("error_kind") or "unknown_block_id",
                    "error": resolved.get("error"), "hint": resolved.get("hint"),
                    "box": len(cells), "targets": len(targets), "unloaded_skipped": unloaded,
                    "available": resolved.get("available")}
        target_id = int(resolved["id"])
        if args.dry_run:
            return {"ok": True, "dry_run": True, "box": len(cells), "targets": len(targets),
                    "unloaded_skipped": unloaded, "resolved": resolved}
        base_op = args.op or new_op_id("modgen_fill")
        ops = []
        recs = []
        pm_cache = {"done": False, "val": None}

        async def _get_pm_cached():
            if not pm_cache["done"]:
                pm_cache["val"] = await _with_bridge(
                    lambda bb: _world_prefab_id_map(bb, getattr(args, "owid", None)))
                pm_cache["done"] = True
            return pm_cache["val"]

        for i in range(0, len(targets), 256):
            batch = targets[i:i + 256]
            op = base_op if len(targets) <= 256 else "%s_%d" % (base_op, i // 256 + 1)
            rows = [{"x": b["x"], "y": b["y"], "z": b["z"], "id": target_id, "data": args.data,
                     "expected_id": b["id"], "expected_data": b["data"]} for b in batch]
            try:
                res = await md.apply(op, token, rows)
                ops.append({"op": op, "cells": len(batch), "status": res.get("status"),
                            "via": "minidive_batch"})
            except Exception as exc:
                if "Unknown block ID" not in str(exc):
                    return {"ok": False, "stage": "world_fill", "error_kind": "apply_failed",
                            "error": "apply_block_batch 失败（op=%s）: %s" % (op, str(exc)[:400]),
                            "hint": "前面的 ops 可能已写入；先 world get/box 复核，再重试剩余区域",
                            "ops": ops, "targets": len(targets), "unloaded_skipped": unloaded}
                try:
                    pm = await _get_pm_cached()
                except Exception as pe:
                    pm = {"ok": False, "error": str(pe)[:240], "hint": "确认 mwrc(11460) 在线"}
                if not pm.get("ok"):
                    return {"ok": False, "stage": "world_fill", "error_kind": "id_map_failed",
                            "error": "目标 %s 不在基础方块表，且无法读取 prefab 映射: %s" % (
                                target_id, pm.get("error")), "hint": pm.get("hint"),
                            "ops": ops, "targets": len(targets), "unloaded_skipped": unloaded}
                entry = next((e for e in pm["entries"] if int(e["id"]) == target_id), None)
                if not entry:
                    return {"ok": False, "stage": "world_fill", "error_kind": "unknown_block_id",
                            "error": "未知方块 ID %s（不在基础方块表，也不是本世界已注册自定义 prefab）" % target_id,
                            "hint": "用 `modgen world id-map` 查对照；自定义方块请传 prefab UUID/名字",
                            "ops": ops, "targets": len(targets), "unloaded_skipped": unloaded,
                            "available_custom": [{"id": e["id"], "uuid": e["uuid"], "name": e["name"]}
                                                 for e in pm["entries"]]}
                try:
                    async def _do_custom_fill(bb, _op=op, _rows=rows):
                        return await _world_custom_apply_verified(md, bb, _op, token, _rows, kind="fill")
                    res, rec = await _with_bridge(_do_custom_fill)
                    recs.append(rec)
                    ops.append({"op": op, "cells": len(batch), "status": res.get("status"),
                                "via": "mwce_custom_lua", "journal": res.get("journal")})
                    if not resolved.get("uuid"):
                        resolved = {"ok": True, "id": target_id, "uuid": entry["uuid"],
                                    "prefab_name": entry["name"], "resolved_from": "id_map_auto"}
                except Exception as ce:
                    return {"ok": False, "stage": "world_fill", "error_kind": "custom_write_failed",
                            "error": "自定义方块写入失败（op=%s）: %s" % (op, str(ce)[:400]),
                            "hint": "前面的 ops 可能已写入；先复核，再重试剩余区域",
                            "ops": ops, "targets": len(targets), "unloaded_skipped": unloaded}
        verified = 0
        for i in range(0, len(targets), 512):
            chunk = targets[i:i + 512]
            back = await md.read([(b["x"], b["y"], b["z"]) for b in chunk])
            verified += sum(1 for b in back["blocks"] if b["id"] == target_id and b["data"] == args.data)
        out = {"ok": verified == len(targets), "targets": len(targets), "verified": verified,
               "unloaded_skipped": unloaded, "ops": ops}
        if resolved.get("uuid") or resolved.get("prefab_name"):
            out["resolved"] = resolved
        if recs:
            for rec in recs:
                rec["status"] = "storage_verified" if verified == len(targets) else "verification_failed"
                try:
                    _write_custom_journal(rec)
                except Exception:
                    pass
            for o in ops:
                if o.get("via") == "mwce_custom_lua":
                    o["status"] = "storage_verified" if verified == len(targets) else "verification_failed"
        return out

    if wc == "restore":
        token = await md.token()
        outs = []
        for op in args.op:
            rec = _load_custom_journal(op)
            try:
                if rec:
                    async def _do_restore(bb, _op=op):
                        return await _world_custom_restore(md, bb, _op)
                    rr = await _with_bridge(_do_restore)
                    outs.append({"op": op, "status": rr.get("status"),
                                 "written": rr.get("written_this_call"),
                                 "via": rr.get("via"), "journal": rr.get("journal"),
                                 **({k: rr[k] for k in ("error", "conflicts") if rr.get(k)} if rr.get("status") != "restored_id_data" else {})})
                else:
                    rr = await md.restore(op, token)
                    outs.append({"op": op, "status": rr.get("status"),
                                 "written": rr.get("written_this_call")})
            except Exception as exc:
                outs.append({"op": op, "status": "error", "error": str(exc)[:400]})
        return {"ok": all(o["status"] == "restored_id_data" for o in outs), "results": outs}

    return {"ok": False, "error": "未知 world 子命令: %r" % (wc,)}


# --------------------------------------------------------------------------- #
# io helpers / main
# --------------------------------------------------------------------------- #
def read_text(p):
    with open(p, "r", encoding="utf-8-sig") as f:
        return f.read()


def write_text(p, s):
    d = os.path.dirname(os.path.abspath(p))
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def add_out(p):
    p.add_argument("--out", default=None, help="把结果 JSON 另存到文件")


def add_run_args(p):
    p.add_argument("--script", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--display-name", default=None)
    p.add_argument("--expect", action="append", default=None,
                   help="期望出现在「该组件日志」里的子串（可重复）。不给则“有任意输出”即通过。"
                        "注：抓日志是读全量日志：触发器组件按 cmpid/cmp_name 过滤；"
                        "脚本组件 print 归在 system 组，按 display_name/name 做大小写不敏感匹配，或加 --log-tag")
    p.add_argument("--log-tag", action="append", default=None, metavar="TAG",
                   help="脚本组件 print 日志（system 组）的额外标记：消息含 TAG（大小写不敏感）才算本组件的日志；"
                        "如 testmod.lua 打 [MWTEST] → --log-tag MWTEST")
    p.add_argument("--owid", type=int, default=DEFAULT_OWID)
    p.add_argument("--timeout", type=float, default=20.0)
    p.add_argument("--keep-playing", action="store_true")
    p.add_argument("--keep-pos", action="store_true",
                   help="P2-①：点试玩前用 minidive 记下玩家坐标，进试玩后用 UGC Lua Actor:SetPosition 放回去（不再被重置到出生点）")
    p.add_argument("--new", action="store_true", help="强制新建组件，不复用同名的")
    # ---- 2026-12-27 新增（P1-8/9/10/11/12）----
    p.add_argument("--no-release-cursor", action="store_true",
                   help="进试玩后不自动 mwctl cursor release（默认会自动按 ` 释放光标，UI 按钮才点得到）")
    p.add_argument("--open-ui", default=None, metavar="UIID",
                   help="进试玩后直接 exec_lua(ugc) 调 Player:OpenUIView 打开这个 UI 工程（替代在模组里写调试命令）")
    p.add_argument("--send-chat", action="append", default=None, metavar="TEXT",
                   help='进试玩后往聊天框发一条命令（可重复），如 --send-chat "ice open"')
    p.add_argument("--recent-logs", type=int, default=15,
                   help="结果里附带「所有组件最近的 N 条日志」（默认 15，0=不要）")
    p.add_argument("--allow-static", action="store_true",
                   help="忽略 Python 静态检查的错误（如 Script:PushCustomEvent 误报时用）")
    p.add_argument("--ignore-other-errors", action="store_true",
                   help="其他脚本组件（如界面脚本）报错时不算本次 run 失败")
    p.add_argument("--fresh-ui", dest="fresh_ui", action="store_true",
                   help="进试玩后先对本世界所有 UI 工程调 HideUIView（清掉试玩自动恢复的上次 UI），再执行 --open-ui/--send-chat")


def _add_ui_script_parsers(p_parent):
    """给 `ui ui-script` 和顶层 `ui-script` 共用：get / save / create / bind 子命令。"""
    uiss = p_parent.add_subparsers(dest="ui_script_cmd")
    uisg = uiss.add_parser("get", help="读界面脚本源码：--uiid <UI工程uiid> [--file out.lua]")
    uisg.add_argument("--uiid", default=None, help="UI 工程 uiid（如 7720...-9800）；配合 --script-id 可省")
    uisg.add_argument("--script-id", dest="script_id", default=None, help="直接指定 ScriptDev 组件 id（c...）")
    uisg.add_argument("--file", default=None, help="把源码写到这个 .lua 文件（不给则直接打到 JSON 结果里）")
    add_out(uisg)
    uissv = uiss.add_parser("save", help="写界面脚本源码：--uiid <UI工程uiid> --file in.lua（自动 check:true + 静态检查）")
    uissv.add_argument("--uiid", default=None, help="UI 工程 uiid")
    uissv.add_argument("--script-id", dest="script_id", default=None, help="直接指定 ScriptDev 组件 id（c...）")
    uissv.add_argument("--file", required=True, help="新的脚本源码 .lua 文件")
    uissv.add_argument("--no-check", dest="no_check", action="store_true", help="不传 check:true（默认会传，让游戏做语法检查）")
    uissv.add_argument("--allow-static", dest="allow_static", action="store_true", help="忽略 Python 静态检查错误")
    add_out(uissv)
    uisc = uiss.add_parser("create", help="建一个 ScriptDev 并绑定到 UI 工程（官方数据路径，不点顶栏「脚本」按钮）")
    uisc.add_argument("--uiid", required=True, help="UI 工程 uiid")
    uisc.add_argument("--display-name", dest="display_name", default=None, help="组件显示名（默认 界面脚本）")
    uisc.add_argument("--file", default=None, help="可选：创建后立即写入这段界面脚本代码（.lua）")
    uisc.add_argument("--force", action="store_true", help="工程已有绑定脚本时仍强制新建一个")
    uisc.add_argument("--no-check", dest="no_check", action="store_true", help="写代码时不传 check:true")
    uisc.add_argument("--allow-static", dest="allow_static", action="store_true", help="忽略 Python 静态检查错误")
    add_out(uisc)
    uisb = uiss.add_parser("bind", help="把已有 ScriptDev 组件绑定到 UI 工程并保存")
    uisb.add_argument("--uiid", required=True, help="UI 工程 uiid")
    uisb.add_argument("--script-id", dest="script_id", required=True, help="已有 ScriptDev 组件 id（c...）")
    uisb.add_argument("--display-name", dest="display_name", default=None, help="（仅新建时用，bind 忽略）")
    uisb.add_argument("--file", default=None, help="可选：绑定后立即写入这段界面脚本代码（.lua）")
    uisb.add_argument("--no-check", dest="no_check", action="store_true", help="写代码时不传 check:true")
    uisb.add_argument("--allow-static", dest="allow_static", action="store_true", help="忽略 Python 静态检查错误")
    add_out(uisb)
    return p_parent


def build_parser():
    ap = argparse.ArgumentParser(prog="modgen")
    sub = ap.add_subparsers(dest="cmd")

    stp = sub.add_parser("state", help="状态/组件列表（P2-⑤：附带 OWID 与玩家坐标）")
    stp.add_argument("--owid", type=int, default=DEFAULT_OWID)
    stp.add_argument("--with-world", action="store_true",
                     help="强制尝试用 minidive 查玩家坐标（默认只在游戏与本命令同会话时才查）")
    add_out(stp)
    add_out(sub.add_parser("list"))

    lgp = sub.add_parser("logs", help="读真实脚本调试日志（read_debug_log）：按时间排序 + tail 取最后 N 条")
    lgp.add_argument("--grep", default=None, help="只留消息里含该子串的条目")
    lgp.add_argument("--component", default=None, help="只留某组件（displayName 或 cmpid，子串匹配）")
    lgp.add_argument("--level", default=None, choices=["print", "warn", "error"], help="最低级别（error 只留 error）")
    lgp.add_argument("--tail", "--limit", dest="tail", type=int, default=50,
                     help="时间排序后取最后 N 条（默认 50；0=全部；--limit 为同义别名）")
    lgp.add_argument("--clear", action="store_true", help="读完后清空游戏内调试日志缓存（ScriptLog:ClearRunData）")
    # v1.5.0：等待新日志（替代人工 Sleep + 反复拉取）
    lgp.add_argument("--wait-new", dest="wait_new", action="store_true",
                     help="先记下当前日志，等到出现新的匹配日志再返回（超时返回 ok:false）")
    lgp.add_argument("--follow", action="store_true",
                     help="实时跟踪：新匹配日志立刻以 NDJSON 逐行打印（{\"event\":\"log\",...}），--timeout 到后追加汇总 JSON")
    lgp.add_argument("--interval", type=float, default=0.5, help="--wait-new/--follow 轮询间隔秒（默认 0.5）")
    lgp.add_argument("--timeout", type=float, default=15.0, help="--wait-new/--follow 最长等待秒（默认 15）")
    add_out(lgp)

    chp = sub.add_parser("chat", help="1.4.0：往聊天框发一条 mw 指令给测试模组 mwtest，等 [MWTEST] RSP <seq> 并解码返回（一步到位）")
    chp.add_argument("words", nargs="+", metavar="cmd [args...]",
                     help="mwtest 命令，如 ping / time 23 / weather 1 / sky 5 150 / echo hello / moblock on（数字自动 alpha 编码，on/off 等词原样）")
    chp.add_argument("--seq", type=int, default=None, help="指令序号（默认自动取 时间戳%%1000000，保证唯一）")
    chp.add_argument("--timeout", type=float, default=8.0, help="等 RSP 的秒数（默认 8）")
    chp.add_argument("--dry-run", action="store_true", help="只输出编码后的聊天文本，不发送")
    add_out(chp)

    te = sub.add_parser("testenv", help="v1.8.0：测试环境一条龙（先确认 mwtest 已部署）——高空平台/时间/天气/刷怪锁 + 备份/--restore 还原")
    te.add_argument("--size", type=int, default=5, help="高空平台边长（默认 5）")
    te.add_argument("--alt", type=int, default=150, help="平台高度 y（默认 150）")
    te.add_argument("--block", default="auto", metavar="BLOCK",
                    help="平台方块：auto（默认，沿用脚下方块，空则 100）| grass(100) | brown(101) | 数字 id")
    te.add_argument("--time", default=None, metavar="H", help="设置小时（0-23）")
    te.add_argument("--weather", default=None, metavar="ID", help="设置当前群组天气（1..6；1=默认晴）")
    te.add_argument("--moblock", choices=["on", "off"], default=None, help="锁/解锁刷怪（on=所有群组刷怪权重清零，off=还原）")
    te.add_argument("--restore", action="store_true", help="从上次备份还原：刷怪锁(若曾锁)/玩家坐标/时间/天气")
    te.add_argument("--no-sky", action="store_true", help="不造高空平台（只改时间/天气/刷怪锁）")
    te.add_argument("--timeout", type=float, default=8.0, help="每条 mwtest 指令等 RSP 的秒数（默认 8）")
    te.add_argument("--dry-run", action="store_true", help="不碰游戏：只输出每条要发的聊天指令（restore 时读取备份生成计划）")
    add_out(te)

    wb = sub.add_parser("workbench", help="v1.9.0：声明式测试工位 env presets——list/show/up/run/down（AI 只声明预设+参数，工具造平台/方块/站位/开UI/点方块/断言/复位）")
    wb.add_argument("action", choices=["list", "show", "up", "run", "down"],
                    help="list 列预设；show 看参数；up 造工位；run=up+点方块/断言/截图+自动 down；down 还原")
    wb.add_argument("preset", nargs="?", default=None, metavar="PRESET",
                    help="预设名，如 click_block / empty_sky（列表见 workbench list）")
    wb.add_argument("--param", action="append", default=None, metavar="K=V",
                    help="预设参数（可多次），如 --param block=400003 --param size=7 --param ui=<uiid>")
    wb.add_argument("--test-param", dest="test_param", action="append", default=None, metavar="KEY=VALUE",
                    help="TEST_PARAMS 条件降级覆盖（可多次）；写进 relaxed_params 报告，down 时随 param clear 清除")
    wb.add_argument("--timeout", type=float, default=8.0, help="每条 mwtest 指令等 RSP 的秒数（默认 8）")
    wb.add_argument("--dry-run", action="store_true", help="不碰游戏：只输出预设展开的计划（list/show 之外也可离线看）")
    wb.add_argument("--keep", action="store_true", help="run 结束后不复位工位（便于继续排查；之后手动 workbench down）")
    wb.add_argument("--expect-log", dest="expect_log", action="append", default=None, metavar="SUBSTR",
                    help="run 点方块后要求出现在调试日志里的子串（可多次=AND）")
    wb.add_argument("--button", choices=["left", "right"], default=None,
                    help="run 点方块用的鼠标键；不写=自动（vdesk 默认 right，Console 默认 left）")
    wb.add_argument("--safe", action="store_true", help="run 禁止左键点击")
    wb.add_argument("--allow-vdesk-left", dest="allow_vdesk_left", action="store_true",
                    help="run 明确允许 vdesk 捕获态左键（有挖方块风险）")
    wb.add_argument("--shot", nargs="?", const="workbench_run", default=None, metavar="TAG",
                    help="run 结束时 mwctl snap 截图（省略 TAG 默认 workbench_run）")
    wb.add_argument("--rounds", type=int, default=8, help="run 瞄准最多轮数（默认 8）")
    wb.add_argument("--deg-per-px", dest="deg_per_px", type=float, default=0.165)
    wb.add_argument("--steps", type=int, default=8)
    wb.add_argument("--max-step", dest="max_step", type=int, default=160)
    wb.add_argument("--settle", type=float, default=0.35)
    wb.add_argument("--wait", type=float, default=0.8, help="run 点击后等日志的秒数（默认 0.8）")
    wb.add_argument("--no-ensure-play", dest="no_ensure_play", action="store_true",
                    help="run 点方块前不自动执行 mwctl ensure-play")
    add_out(wb)

    tp = sub.add_parser("testparams", help="v1.9.0：TEST_PARAMS 条件降级——给模组内嵌的 test_params.lua 发 mwp set/list/clear 并等 [TEST] RSP")
    tp.add_argument("action", choices=["set", "list", "clear"], help="set <key> <value> / list / clear [key]")
    tp.add_argument("key", nargs="?", default=None, help="参数名（set/clear 用）")
    tp.add_argument("value", nargs="?", default=None, help="参数值（set 用；数字自动 alpha 编码）")
    tp.add_argument("--timeout", type=float, default=8.0, help="等 [TEST] RSP 秒数（默认 8）")
    tp.add_argument("--dry-run", action="store_true", help="不发送，只输出 mwp 聊天文本")
    tp.add_argument("--seq", type=int, default=None, help="指定 mwp 回执序号（默认按时间生成；调试/复现时用）")
    add_out(tp)

    ck = sub.add_parser("check")
    ck.add_argument("--script", required=True)
    add_out(ck)

    for cmdname in ("run", "closed-loop"):
        p = sub.add_parser(cmdname)
        add_run_args(p)
        add_out(p)

    pl = sub.add_parser("play", help="v1.7.0：组合冒烟——(可选先部署脚本)→进试玩→隐藏残留UI→切准星→(换站位)→点方块→断言日志→截图")
    pl.add_argument("--script", default=None, metavar="LUA",
                    help="v1.7.0：先部署该 Lua 脚本（需同时给 --name），再继续冒烟；省掉 run + play 两轮进出试玩")
    pl.add_argument("--name", default=None, metavar="NAME",
                    help="--script 的组件名/显示名（需与 --script 同时给）")
    pl.add_argument("--deploy-timeout", type=float, default=2.0,
                    help="--script 部署后等启动日志的秒数（默认 2；只用于部署，不用于 --expect-log 断言）")
    pl.add_argument("--target", nargs=3, type=int, metavar=("X", "Y", "Z"), default=None,
                    help="要点击的方块坐标；不给则只做进试玩/清UI/切准星/(可选)断言/截图")
    pl.add_argument("--button", choices=["left", "right"], default=None,
                    help="不写=自动（vdesk 捕获态默认 right，Console 默认 left）；left 在 vdesk 捕获态会被拒绝")
    pl.add_argument("--safe", action="store_true", help="禁止左键点击（只允许右键交互；配合 --target 时生效）")
    pl.add_argument("--allow-vdesk-left", dest="allow_vdesk_left", action="store_true",
                    help="明确允许 vdesk 捕获态左键（有丢事件/挖方块风险）")
    pl.add_argument("--rounds", type=int, default=8, help="瞄准最多轮数（默认 8）")
    pl.add_argument("--deg-per-px", dest="deg_per_px", type=float, default=0.165)
    pl.add_argument("--steps", type=int, default=8)
    pl.add_argument("--max-step", dest="max_step", type=int, default=160)
    pl.add_argument("--settle", type=float, default=0.35)
    pl.add_argument("--wait", type=float, default=0.8, help="点完/等日志前等多久（秒，默认 0.8）")
    pl.add_argument("--expect-log", dest="expect_log", action="append", default=None, metavar="SUBSTR",
                    help="要求出现在调试日志里的子串（可多次=AND）；点方块时点前会清日志缓存，避免旧日志误判")
    pl.add_argument("--move-to", dest="move_to", nargs=3, type=int, metavar=("X", "Y", "Z"),
                    help="点击前先用 Actor:SetPosition 传送到该站位（无 --target 时也会单独执行）")
    pl.add_argument("--stand-offset", dest="stand_offset", nargs=3, type=int, metavar=("DX", "DY", "DZ"),
                    help="传送到 目标方块+偏移 的位置（需要 --target），如 1 1 0")
    pl.add_argument("--shot", nargs="?", const="play_smoke", default=None, metavar="TAG",
                    help="结束后 mwctl snap 截图（省略 TAG 默认 play_smoke）")
    pl.add_argument("--fresh-ui", dest="fresh_ui", action="store_true", default=True,
                    help="兼容 v1.7 文档：默认已清 UI，这个是 no-op（保留参数不报错）")
    pl.add_argument("--no-fresh-ui", dest="fresh_ui", action="store_false", default=True,
                    help="跳过进试玩后的 HideUIView（默认会清掉所有残留 UI）")
    pl.add_argument("--no-capture", dest="capture", action="store_false", default=True,
                    help="跳过 mwctl ensure-play（不切准星捕获态；做纯 UI 冒烟时用）")
    pl.add_argument("--ensure-timeout", type=float, default=15.0, help="ensure-play 超时秒（默认 15）")
    pl.add_argument("--retries", type=int, default=4, help="ensure-play 重试轮数（默认 4）")
    pl.add_argument("--enter-timeout", type=float, default=30.0, help="点试玩后等待进游戏的秒数（默认 30）")
    pl.add_argument("--back-to-editor", action="store_true",
                    help="冒烟结束后退出试玩回编辑器（默认留在试玩态方便继续检查）")
    add_out(pl)

    hl = sub.add_parser("heal")
    add_run_args(hl)
    hl.add_argument("--rounds", type=int, default=3)
    hl.add_argument("--fixer", default=None,
                    help='自动修复命令: <cmd> "<request.json>" "<out.lua>"（shell 执行）')
    hl.add_argument("--workdir", default=None)
    add_out(hl)

    dl = sub.add_parser("delete")
    dl.add_argument("--name", default=None)
    dl.add_argument("--uiid", default=None)
    add_out(dl)

    at = sub.add_parser("attach")
    at.add_argument("--name", default=None)
    at.add_argument("--uiid", default=None)
    add_out(at)

    cl = sub.add_parser("cleanup")
    cl.add_argument("--prefix", default="modgen_")
    add_out(cl)

    tg = sub.add_parser(
        "trigger",
        help="触发器：blocks 查积木目录 / validate 校验 spec（离线）；refresh 刷目录 / apply 写入并试玩（在线）",
    )
    tg.add_argument("trigger_cmd", nargs="?", default=None,
                    choices=("blocks", "validate", "refresh", "apply"),
                    help="blocks|validate 离线可用；refresh|apply 需游戏在线；省略时按 apply 兼容旧用法")
    tg.add_argument("--spec", default=None, help="触发器 spec JSON（validate/apply；旧用法可直接 --spec）")
    tg.add_argument("--uiid", default=None, help="指定触发器组件 uiid（默认取 uiid 最大的已挂世界 kind=trigger 组件）")
    tg.add_argument("--name", default=None, help="按 displayName 找已有触发器组件（找不到不自动创建）")
    tg.add_argument("--create-name", dest="create_name", default="modgen_trigger",
                    help="没有触发器组件时自动创建用的资源名（默认 modgen_trigger）")
    tg.add_argument("--no-create", action="store_true", help="没有触发器组件时直接报错，不自动创建")
    tg.add_argument("--type", dest="block_type", default=None,
                    help="blocks: 按类型过滤 event/condition/action/value（也支持事件/条件/动作/取值）")
    tg.add_argument("--search", default=None, help="blocks: 按 id/名称/模板关键词搜索")
    tg.add_argument("--id", dest="block_id", default=None, help="blocks: 查指定积木 id 的完整参数定义")
    tg.add_argument("--limit", type=int, default=50, help="blocks: 最多返回条数（0=全部，默认 50）")
    tg.add_argument("--catalog", default=None, help="指定本地积木目录路径（默认 modgen/trigger_blocks.json）")
    tg.add_argument("--expect", action="append", default=None, help="期望出现在日志里的子串（可重复；覆盖 spec.expect）")
    tg.add_argument("--wait", type=float, default=3.0, help="进试玩后等多久再回编辑器读日志")
    tg.add_argument("--skip-playtest", action="store_true")
    add_out(tg)

    bp = sub.add_parser("blueprint", help="官方蓝图目录：list / place（place_blueprint 放置建筑）")
    bs = bp.add_subparsers(dest="bp_cmd")
    bpl = bs.add_parser("list")
    bpl.add_argument("--filter", default=None, help="按名称/key 子串过滤")
    add_out(bpl)
    bpp = bs.add_parser("place")
    bpp.add_argument("--name", default=None)
    bpp.add_argument("--key", default=None)
    bpp.add_argument("--x", type=int, required=True)
    bpp.add_argument("--y", type=int, required=True)
    bpp.add_argument("--z", type=int, required=True)
    bpp.add_argument("--rotate", type=int, default=None, help="旋转角度（整数，试 90/180）")
    bpp.add_argument("--mirror", action="store_true")
    bpp.add_argument("--replace-all", action="store_true")
    bpp.add_argument("--type", default="official")
    add_out(bpp)

    pf = sub.add_parser("prefab", help="世界 prefab 库：--action list|tree|create|materials（create: --kind model|basic=方块, item=道具）")
    pf.add_argument("--action", default="list", choices=["list", "tree", "create", "materials"])
    pf.add_argument("--uuid", default=None)
    pf.add_argument("--owid", type=int, default=DEFAULT_OWID)
    pf.add_argument("--name", default=None, help="create: prefab 名（方块默认 modgen_block；道具默认 modgen_item）")
    pf.add_argument("--material", default=None,
                    help="create: 方块材质 8_s_xxx / 图片 uuid s_xxx / 图片名（如 图片4）；道具时当 --icon 用")
    pf.add_argument("--kind", default=None, choices=["model", "basic", "item"],
                    help="create: model|basic=自定义方块（默认）, item=道具 prefab（需 --item-kind）")
    pf.add_argument("--item-kind", dest="item_kind", default=None, choices=ITEM_KINDS,
                    help="道具类型: mess|tool|bow|projectile_item|food|equipment|gun")
    pf.add_argument("--icon", default=None, help="道具图标: 图片名 / s_xxx / 8_s_xxx")
    pf.add_argument("--desc", default=None, help="道具描述")
    pf.add_argument("--stack", type=int, default=None, help="道具最大堆叠 stackMax")
    pf.add_argument("--props", default=None, help='道具额外 ItemEdit 属性 JSON，如 \'{"usable":true}\'')
    pf.add_argument("--no-material", action="store_true", help="create: 不设材质（保留默认占位材质）")
    pf.add_argument("--no-save", action="store_true", help="create: 不调 prefab_session save")
    pf.add_argument("--filter", default=None, help="materials: 名称子串过滤")
    add_out(pf)

    shp = sub.add_parser("shot", help="截屏：--tag TAG 走 mwctl snap（结构化字段）；不带 tag 保留 fgui shot")
    shp.add_argument("--tag", "--name", dest="tag", default=None, metavar="TAG",
                     help="保存为 snaps/<TAG>_*.png 并返回 path/foreground/frame_age_ms（推荐，路径不截断）")
    add_out(shp)

    tx = sub.add_parser("texture", help="贴图导入：import --png <128/256 PNG>（建自定义方块 prefab + 材质 + 保存）")
    ts = tx.add_subparsers(dest="tex_cmd")
    ti = ts.add_parser("import", help="资源库→自定义方块→材质→自定义→新建→填PNG→应用→保存")
    ti.add_argument("--png", required=True, help="128x128 或 256x256 的 PNG 路径")
    ti.add_argument("--owid", type=int, default=DEFAULT_OWID)
    ti.add_argument("--no-save", action="store_true", help="不调 prefab_session save")
    ti.add_argument("--keep-open", action="store_true", help="结束后不关预制体编辑器/资源库")
    add_out(ti)

    # ---- modpack: 模组包（.mod）创建/管理 ----
    mp = sub.add_parser("modpack", help="模组包：list / create / show / delete（直调 modEditorToolInterface，不走 UI）")
    mps = mp.add_subparsers(dest="mp_cmd")

    mpl = mps.add_parser("list", help="列出模组库")
    mpl.add_argument("--lib", default="all", choices=["all", "map"])
    add_out(mpl)

    mpc = mps.add_parser("create", help="用给定 prefab 建模组包 → data/ugc/mods/<uuid>.mod")
    mpc.add_argument("--name", required=True)
    mpc.add_argument("--desc", default="")
    mpc.add_argument("--prefab", action="append", required=True, help="prefab uuid 或名字（可重复）")
    mpc.add_argument("--owid", type=int, default=DEFAULT_OWID)
    mpc.add_argument("--open-resource", action="store_true", help="完全开源（默认关）")
    mpc.add_argument("--no-open-edit", action="store_true", help="关闭「开放编辑」（默认开）")
    mpc.add_argument("--no-open-publish", action="store_true", help="关闭「跟随地图发布」（默认开）")
    add_out(mpc)

    mpsh = mps.add_parser("show")
    mpsh.add_argument("--uuid", required=True)
    add_out(mpsh)

    mpd = mps.add_parser("delete")
    mpd.add_argument("--uuid", required=True)
    add_out(mpd)

    # ---- world: minidive 世界真值数据通道 ----
    wd = sub.add_parser("world", help="minidive 世界数据通道：info/get/box/set/fill/restore")
    ws = wd.add_subparsers(dest="world_cmd")

    add_out(ws.add_parser("info", help="玩家坐标 + 世界 token + 世界信息"))

    wg = ws.add_parser("get", help="读若干方块: x y z [x y z ...]（--with-uuid 附带自定义 prefab UUID/名字）")
    wg.add_argument("coords", nargs="+", type=int, metavar="X|Y|Z")
    wg.add_argument("--with-uuid", dest="with_uuid", action="store_true",
                    help="附带数值 id ↔ prefab UUID ↔ prefab 名映射（需要 mwrc 在线）")
    wg.add_argument("--owid", type=int, default=None, help="覆盖默认 owid（id 映射用）")
    add_out(wg)

    wim = ws.add_parser("id-map", help="列出本世界 数值 id ↔ prefab UUID ↔ prefab 名 对照（自定义方块可传给 world set/fill）")
    wim.add_argument("--owid", type=int, default=None)
    add_out(wim)

    wb = ws.add_parser("box", help="扫长方体区域并统计方块直方图（验证放置/蓝图是否落盘；P2-④：超过 --max 自动分块）")
    wb.add_argument("coords", nargs=6, type=int, metavar=("X0", "Y0", "Z0", "X1", "Y1", "Z1"))
    wb.add_argument("--max", type=int, default=4096, help="每块读取格数（默认 4096；区域的格数超过它时自动分块读，不再直接报错）")
    wb.add_argument("--chunk-limit", dest="chunk_limit", type=int, default=65536,
                    help="自动分块的总格数上限（默认 65536；超过才拒绝并提示缩小范围）")
    wb.add_argument("--top", type=int, default=20)
    add_out(wb)

    wa = ws.add_parser("aim", help="v1.2.0：UGC 实况闭环对准方块 (x,y,z)：读真实 yaw/pitch + Player:GetAimPos，"
                                   "mwctl relmove 每轮按实测增益校正，直到准星命中（需在试玩态）")
    wa.add_argument("coords", nargs=3, type=int, metavar=("X", "Y", "Z"))
    wa.add_argument("--rounds", type=int, default=8, help="最多转几轮（默认 8）")
    wa.add_argument("--deg-per-px", dest="deg_per_px", type=float, default=0.165,
                    help="初始灵敏度 度/像素（默认 0.165；每轮用实测 Δ角/px 自动更新）")
    wa.add_argument("--steps", type=int, default=8, help="relmove 分几步走（默认 8；实测 steps=1 的大位移可能无效）")
    wa.add_argument("--max-step", dest="max_step", type=int, default=160, help="单轮 relmove 像素上限（默认 160）")
    wa.add_argument("--settle", type=float, default=0.35, help="每轮 relmove 后等多久再读状态（秒，默认 0.35）")
    wa.add_argument("--dry-run", action="store_true", help="只读实况状态 + 算目标角/第一轮像素，不动鼠标")
    wa.add_argument("--move-to", dest="move_to", nargs=3, type=int, metavar=("X", "Y", "Z"),
                    help="v1.5.0：瞄准前先用 Actor:SetPosition 把玩家传送到这个站位（绕开邻格遮挡）")
    wa.add_argument("--stand-offset", dest="stand_offset", nargs=3, type=int, metavar=("DX", "DY", "DZ"),
                    help="v1.5.0：传送到 目标方块+偏移 的位置，如 1 1 0")
    # 兼容 1.1 旧参数（接受但忽略：v1.2 起角度/眼位直接从 UGC 读，不用手传）
    wa.add_argument("--eye", type=float, default=None, help=argparse.SUPPRESS)
    wa.add_argument("--cur-yaw", dest="cur_yaw", type=float, default=None, help=argparse.SUPPRESS)
    wa.add_argument("--cur-pitch", dest="cur_pitch", type=float, default=None, help=argparse.SUPPRESS)
    add_out(wa)

    wcb = ws.add_parser("click-block", help="v1.2.0：先 world aim 对准方块 (x,y,z)，再对屏幕中心真点一下（试玩准星捕获态）"
                                             "→ 触发 PlayerClickBlock；可 --expect-log 断言调试日志")
    wcb.add_argument("coords", nargs=3, type=int, metavar=("X", "Y", "Z"))
    wcb.add_argument("--button", choices=["left", "right"], default=None,
                     help="交互按钮；不写=自动（vdesk 捕获态默认 right，Console 默认 left）。"
                          "vdesk 捕获态左键可能丢事件/挖方块，默认拒绝并建议 --button right")
    wcb.add_argument("--safe", action="store_true", help="禁止左键点击（只允许右键交互，防误挖方块）")
    wcb.add_argument("--allow-vdesk-left", dest="allow_vdesk_left", action="store_true",
                     help="明确允许 vdesk 捕获态左键（会点击后检查方块是否被挖，有风险）")
    wcb.add_argument("--shot", nargs="?", const="click_block", default=None, metavar="TAG",
                     help="点完/断言后自动 mwctl snap 截图（省略 TAG 默认 click_block）")
    wcb.add_argument("--rounds", type=int, default=8)
    wcb.add_argument("--deg-per-px", dest="deg_per_px", type=float, default=0.165)
    wcb.add_argument("--steps", type=int, default=8)
    wcb.add_argument("--max-step", dest="max_step", type=int, default=160)
    wcb.add_argument("--settle", type=float, default=0.35)
    wcb.add_argument("--wait", type=float, default=0.8, help="点完等多久再读状态/日志（秒，默认 0.8）")
    wcb.add_argument("--expect-log", dest="expect_log", action="append", default=None, metavar="SUBSTR",
                     help="点完后要求出现在调试日志里的子串（可多次=都要出现）；点击前会先清空调试日志缓存，避免旧日志误判")
    wcb.add_argument("--no-aim", dest="no_aim", action="store_true", help="不瞄准，直接对屏幕中心点一下")
    wcb.add_argument("--dry-run", action="store_true", help="只瞄准不点击")
    wcb.add_argument("--move-to", dest="move_to", nargs=3, type=int, metavar=("X", "Y", "Z"),
                     help="v1.5.0：瞄准前先 Actor:SetPosition 传送玩家到该站位")
    wcb.add_argument("--stand-offset", dest="stand_offset", nargs=3, type=int, metavar=("DX", "DY", "DZ"),
                     help="v1.5.0：传送到 目标方块+偏移 的位置，如 1 1 0")
    add_out(wcb)

    wst = ws.add_parser("stand", help="v1.5.0：试玩中用 Actor:SetPosition 把玩家传送到指定站位，配合 aim/click-block 绕开遮挡")
    wst.add_argument("coords", nargs=3, type=int, metavar=("X", "Y", "Z"))
    add_out(wst)

    wse = ws.add_parser("set", help="设一格方块: x y z id [--data D]（id 可为数值 / prefab UUID / prefab 名；自动备份 journal）")
    wse.add_argument("coords", nargs=3, type=int, metavar=("X", "Y", "Z"))
    wse.add_argument("id", type=str, help="数值 id（如 400004）或 prefab UUID（r0_...）或 prefab 名（如 热量工作台）")
    wse.add_argument("--data", type=int, default=0)
    wse.add_argument("--op", default=None)
    wse.add_argument("--owid", type=int, default=None, help="解析 prefab 名/UUID 时覆盖默认 owid")
    add_out(wse)

    wf = ws.add_parser("fill", help="填长方体区域（默认只填空气；--replace 覆盖全部；id 支持数值/prefab UUID/prefab 名）")
    wf.add_argument("coords", nargs=6, type=int, metavar=("X0", "Y0", "Z0", "X1", "Y1", "Z1"))
    wf.add_argument("id", type=str)
    wf.add_argument("--data", type=int, default=0)
    wf.add_argument("--replace", action="store_true")
    wf.add_argument("--op", default=None)
    wf.add_argument("--owid", type=int, default=None)
    wf.add_argument("--dry-run", action="store_true")
    add_out(wf)

    wr = ws.add_parser("restore", help="按 operation_id 还原（可多次 --op）")
    wr.add_argument("--op", action="append", required=True)
    add_out(wr)

    # ---- ui: 自定义 UI 工程（CustomUI / UGC 3.0）----
    ui = sub.add_parser("ui", help="自定义 UI：list/create/tree/add/set/setcomp/move/get/del-node/dup/anchor/style/raw-lua/inspect/opt/save/open/close/delete/templates/types/images")
    us = ui.add_subparsers(dest="ui_cmd")

    ul = us.add_parser("list", help="列出世界里的 UI 工程（uiid/name/nodecount）")
    ul.add_argument("--include-templates", action="store_true", help="含官方模板/库条目")
    add_out(ul)

    uc = us.add_parser("create", help="新建 UI 工程（可套内置模板，如 dialog_panel/hud_status_panel）")
    uc.add_argument("--name", required=True, help="工程显示名")
    uc.add_argument("--template", default=None, choices=UI_TEMPLATES,
                    help="内置模板：dialog_panel/hud_status_panel/shop_panel/evaluation_panel/...")
    uc.add_argument("--open-editor", action="store_true", help="创建后打开 UI 编辑器窗口（改节点前需要）")
    uc.add_argument("--keep-open", action="store_true", help="保持工程开着（必须配 --open-editor）")
    uc.add_argument("--no-bind", action="store_true", help="不绑定到场景（默认随 Tool3 绑定）")
    add_out(uc)

    ut = us.add_parser("tree", help="打印 UI 工程的节点树（缩进文本；--json 带完整 root）")
    ut.add_argument("--uiid", required=True)
    ut.add_argument("--json", dest="json_tree", action="store_true")
    add_out(ut)

    ua = us.add_parser("add", help="加 UI 节点（--children 可一次加整棵子树）")
    ua.add_argument("--uiid", required=True)
    ua.add_argument("--type", required=True, help="元素类型：label/texture/button/progressbar/grid/... 或 uiType 数字")
    ua.add_argument("--parent", default=None, help="父节点 id（省略则挂根）")
    ua.add_argument("--name", default=None)
    ua.add_argument("--attrs", default=None, help='属性 JSON，如 \'{"x":20,"y":20,"width":200,"height":32,"text":"标题"}\'')
    ua.add_argument("--children", default=None, help='子节点数组 JSON 或 @文件；每项 {ui_type/name/attrs/children}')
    ua.add_argument("--no-default-label-style", dest="no_default_label_style", action="store_true",
                    help="新 label 不自动沿用模板同类 label 的 autoSizeType（默认会沿用，模板没有则用 3）")
    add_out(ua)

    use = us.add_parser("set", help="改节点通用属性（x/y/width/height/alpha/visible/...）")
    use.add_argument("--uiid", required=True)
    use.add_argument("--node", required=True)
    use.add_argument("--props", required=True, help='JSON，如 \'{"x":30,"y":40,"width":260,"height":36,"alpha":90}\'')
    add_out(use)

    usc = us.add_parser("setcomp", help="改节点元件属性（text/resId/fontSize/color/value/...）")
    usc.add_argument("--uiid", required=True)
    usc.add_argument("--node", required=True)
    usc.add_argument("--property", required=True)
    usc.add_argument("--value", default=None, help='值（能当 JSON 解析就解析，否则按字符串）')
    add_out(usc)

    um = us.add_parser("move", help="把节点挪到新父节点下")
    um.add_argument("--uiid", required=True)
    um.add_argument("--node", required=True)
    um.add_argument("--to", required=True, help="新父节点 id")
    um.add_argument("--index", type=int, default=None)
    add_out(um)

    for nm, hp in (("save", "保存 UI 工程到磁盘"), ("open", "打开 UI 编辑器（模型掉了就靠它重新附上）"),
                   ("close", "关闭 UI 工程（异步等待模型释放）")):
        p_ = us.add_parser(nm, help=hp)
        p_.add_argument("--uiid", required=True)
        add_out(p_)

    ud = us.add_parser("delete", help="删除 UI 工程（不可恢复，需 --confirm）")
    ud.add_argument("--uiid", required=True)
    ud.add_argument("--confirm", action="store_true")
    add_out(ud)

    ug = us.add_parser("get", help="读单节点全量属性（ui_node get，含 relation/sizeRelation/pivot/IsPer）；--brief 只看对齐/位置/警告")
    ug.add_argument("--uiid", required=True)
    ug.add_argument("--node", required=True)
    ug.add_argument("--brief", action="store_true",
                    help="v1.7.0：只返回 id/text/x/y/width/height/autoSizeType/horizontalAlign/verticalAlign/warnings")
    add_out(ug)

    udn = us.add_parser("del-node", help="删除一个 UI 节点（delete_asset kind=ui_node，需 --confirm）")
    udn.add_argument("--uiid", required=True)
    udn.add_argument("--node", required=True)
    udn.add_argument("--confirm", action="store_true")
    add_out(udn)

    udp = us.add_parser("dup", help="复制节点子树（模型层 CopyNodeInfoToPasteboard+PasteNode；自动 save+重开刷新视图）")
    udp.add_argument("--uiid", required=True)
    udp.add_argument("--node", required=True, help="源节点 id（整棵子树一起复制）")
    udp.add_argument("--to", default=None, help="新父节点 id（省略 = 跟原节点同父）")
    udp.add_argument("--name", default=None, help="复制出来的新节点改名")
    add_out(udp)

    uan = us.add_parser("anchor", help="锚点/对齐/自适应：relation/sizeRelation/pivot/IsPer（global-Lua 直调 UIEditorNodeData setter）")
    uan.add_argument("--uiid", required=True)
    uan.add_argument("--node", required=True)
    uan.add_argument("--relation-h", dest="relation_h", type=int, choices=[1, 2, 3], default=None,
                     help="水平锚点：1=居中 2=左对齐 3=右对齐")
    uan.add_argument("--relation-v", dest="relation_v", type=int, choices=[1, 2, 3], default=None,
                     help="垂直锚点：1=居中 2=顶对齐 3=底对齐")
    uan.add_argument("--size-relation", dest="size_relation", type=int, choices=[1, 2, 3], default=None,
                     help="尺寸随谁变：1=双向 2=宽 3=高")
    uan.add_argument("--pivot-x", dest="pivot_x", type=float, default=None)
    uan.add_argument("--pivot-y", dest="pivot_y", type=float, default=None)
    uan.add_argument("--pos-x-per", dest="pos_x_per", default=None, help="on/off：X 用百分比定位")
    uan.add_argument("--pos-y-per", dest="pos_y_per", default=None, help="on/off：Y 用百分比定位")
    uan.add_argument("--w-per", dest="w_per", default=None, help="on/off：宽度用百分比")
    uan.add_argument("--h-per", dest="h_per", default=None, help="on/off：高度用百分比")
    add_out(uan)

    # ---- v1.5.0：inspect / style / raw-lua ----
    uin = us.add_parser("inspect", help="批量检查所有 label 的 autoSizeType/对齐/outlineSize，提前发现「设置成功但不渲染」")
    uin.add_argument("--uiid", required=True)
    add_out(uin)

    ust = us.add_parser("style", help="常用 FGUI 样式一次改：autoSizeType / 文本对齐 / fontSize / outlineSize（可 --save）")
    ust.add_argument("--uiid", required=True)
    ust.add_argument("--node", required=True)
    ust.add_argument("--auto-size", dest="auto_size", type=int, default=None, help="autoSizeType：默认 label 对齐生效值常见为 3")
    ust.add_argument("--align-h", dest="align_h", type=int, choices=[0, 1, 2], default=None, help="0=左 1=中 2=右")
    ust.add_argument("--align-v", dest="align_v", type=int, choices=[0, 1, 2], default=None, help="0=上 1=中 2=下")
    ust.add_argument("--font-size", dest="font_size", type=int, default=None)
    ust.add_argument("--outline-size", dest="outline_size", type=int, default=None)
    ust.add_argument("--save", action="store_true", help="改完自动 ui_project save")
    add_out(ust)

    url = us.add_parser("raw-lua", help="逃生口：对单个节点执行一段 Lua（可直接用 model / node / R；可 --save）")
    url.add_argument("--uiid", required=True)
    url.add_argument("--node", required=True)
    url.add_argument("--code", default=None, help="Lua 代码片段（在 node 上执行，如 'node:SetTextAlign(1,1)'）")
    url.add_argument("--file", default=None, help="从 .lua 文件读代码片段")
    url.add_argument("--save", action="store_true", help="执行成功（返回 OK）后自动 ui_project save")
    add_out(url)

    uo = us.add_parser("opt", help="工程级开关：openShowMouse/openOtherCloseMe/mask/maskTouch/level（UIEditorModel setter，改完自动 save）")
    uo.add_argument("--uiid", required=True)
    uo.add_argument("--open-show-mouse", dest="open_show_mouse", default=None, help="on/off：打开 UI 时显示鼠标（玩家能点按钮的前提）")
    uo.add_argument("--open-other-close-me", dest="open_other_close_me", default=None, help="on/off")
    uo.add_argument("--mask", default=None, help="on/off：遮罩")
    uo.add_argument("--mask-touch", dest="mask_touch", default=None, help="on/off：遮罩是否吃点击")
    uo.add_argument("--level", type=int, default=None, help="UI 层级（默认 1，越大越靠上）")
    uo.add_argument("--system-level", dest="system_level", type=int, default=None, help="系统层级 0~4：0=无 1=小地图下 2=小地图上 3=背包下 4=背包上（UIProjectSet.systemLevel）")
    add_out(uo)

    # ---- ui getopt：读工程级开关当前值（P2-15）----
    ugo = us.add_parser("getopt", help="读工程级开关当前值（openShowMouse/mask/level/...）")
    ugo.add_argument("--uiid", required=True)
    add_out(ugo)

    # ---- ui-script：UI 工程的「界面脚本」（ScriptDev 组件）读写 CLI（P1-6）----
    uis = us.add_parser("ui-script", help="UI 界面脚本（ScriptDev 组件）：get / save / create / bind")
    _add_ui_script_parsers(uis)

    # ---- ui test-open：试玩中直接给玩家开 UI（P1-11 钩子）----
    uto = us.add_parser("test-open", help="试玩中直接 exec_lua(ugc) 调 Player:OpenUIView 打开 UI 工程 + 截图（不用在模组里写调试命令）")
    uto.add_argument("--uiid", required=True, help="UI 工程 uiid")
    uto.add_argument("--close", action="store_true", help="改成 HideUIView（关掉）")
    uto.add_argument("--no-shot", dest="no_shot", action="store_true", help="不截图")
    uto.add_argument("--uin", default=None, help="指定玩家 uin（默认 Player:GetHostUin()）")
    add_out(uto)

    add_out(us.add_parser("templates", help="列出内置模板名"))
    add_out(us.add_parser("types", help="列出 UI 元素类型名"))

    uii = us.add_parser("img-import", help="本地图片 → 地图图片资源（自定义 UI 贴图；UI 编辑器「上传图片→本地选图」同一条本地导入通道，全程无弹窗）")
    uii.add_argument("--png", required=True, help="本地 PNG/GIF 绝对路径")
    uii.add_argument("--name", default=None, help="图片资源名（默认 ui_<文件名>）")
    uii.add_argument("--uiid", default=None, help="可选：导入后直接挂到该 UI 工程的节点")
    uii.add_argument("--node", default=None, help="配合 --uiid：挂到的节点 id")
    uii.add_argument("--no-save", action="store_true", help="配合 --uiid/--node：改完不保存 UI 工程")
    add_out(uii)

    add_out(us.add_parser("img-list", help="列出地图图片库（isLocal 本地图片 + 官方图片）：id/name/宽高/大小 → resId=8_<id>"))

    ui_img = us.add_parser("images", help="官方 UI 图库（list_editor_catalog ui_image，1279 张）")
    ui_img.add_argument("--category", default=None)
    ui_img.add_argument("--name-contains", dest="name_contains", default=None)
    ui_img.add_argument("--limit", type=int, default=40)
    ui_img.add_argument("--offset", type=int, default=None)
    add_out(ui_img)

    # 顶层别名：`modgen ui-script get/save ...`（= `modgen ui ui-script get/save ...`）
    _add_ui_script_parsers(sub.add_parser("ui-script", help="UI 界面脚本（ScriptDev 组件）：get / save / create / bind（顶层别名，同 ui ui-script）"))

    # ---- base：v0 底座（离线 manifest/selftest + 会话信息 + 内置动作执行）----
    bap = sub.add_parser("base", help="底座 v0：能力清单 / 会话信息 / 离线自检 / 内置动作执行")
    bsp = bap.add_subparsers(dest="base_cmd")
    add_out(bsp.add_parser("manifest", help="导出底座能力清单（离线）"))
    bss = bsp.add_parser("session", help="查看会话信息与通道来源；--observe 附带一次 mwctl state")
    bss.add_argument("--observe", action="store_true", help="顺带跑一次 mwctl state 观测")
    add_out(bss)
    add_out(bsp.add_parser("selftest", help="离线自检底座契约/通道/动作/Testbed（不碰游戏）"))
    bex = bsp.add_parser("exec", help="经 ActionExecutor 执行一个内置动作")
    bex.add_argument("action_name", metavar="ACTION", help="动作名（见 base manifest 的 base_actions）")
    bex.add_argument("--params", default=None, metavar="JSON", help="动作参数 JSON 对象，如 '{\"x\":1,\"y\":2}'")
    bex.add_argument("--dry-run", action="store_true", help="只做前置检查/演练，不产生副作用（动作需声明支持）")
    bex.add_argument("--idempotency-key", dest="idempotency_key", default=None, help="幂等键（仅幂等动作可复用）")
    bex.add_argument("--label", default="", help="本次 Testbed run 标签")
    add_out(bex)

    # ---- env：积木式测试环境（离线核心 + 运行时 new/end/delete/use）----
    eap = sub.add_parser("env", help="积木式测试环境：validate / plan / new / act / end / delete / use / preset / instance")
    esp = eap.add_subparsers(dest="env_cmd")
    evp = esp.add_parser("validate", help="解析并校验一份环境声明 JSON（不碰游戏；也支持 --preset）")
    evp.add_argument("spec_file", nargs="?", default=None, help="环境声明 JSON 文件路径；- 表示从 stdin 读取；可省略用 --preset")
    evp.add_argument("--preset", default=None, help="直接按已存预设/内置预设校验；可配 --overrides JSON")
    evp.add_argument("--overrides", default=None, metavar="JSON", help="覆盖预设字段的 JSON 对象（仅与 --preset 同用）")
    evp.add_argument("--bedrock-id", dest="bedrock_id", type=int, default=None, help="基岩方块数值 id（可选，用于防护/生物蛋校验）")
    add_out(evp)
    epp = esp.add_parser("plan", help="离线生成建造/清场计划（不碰游戏；也支持 --preset）")
    epp.add_argument("spec_file", nargs="?", default=None, help="环境声明 JSON 文件路径；- 表示从 stdin 读取；可省略用 --preset")
    epp.add_argument("--preset", default=None, help="直接按已存预设/内置预设规划；可配 --overrides JSON")
    epp.add_argument("--overrides", default=None, metavar="JSON", help="覆盖预设字段的 JSON 对象（仅与 --preset 同用）")
    epp.add_argument("--origin", nargs=3, type=int, required=True, metavar=("X", "Y", "Z"), help="外包盒最小角世界坐标（origin）")
    epp.add_argument("--bedrock-id", dest="bedrock_id", type=int, default=None, help="基岩方块数值 id（可选）")
    epp.add_argument("--no-ops", dest="no_ops", action="store_true", help="不输出 build_ops/clear_ops 明细，只看摘要/站位")
    add_out(epp)
    enp = esp.add_parser("new", help="建测试环境：建壳/落对象/生成生物/传送玩家/应用状态，成功后保持 active（支持 --preset 短命令）")
    enp.add_argument("spec_file", nargs="?", default=None, help="环境声明 JSON 文件路径；- 表示 stdin；可省略用 --preset")
    enp.add_argument("--preset", default=None, metavar="NAME", help="短命令：直接用已存预设/内置预设生成（可配 --overrides）")
    enp.add_argument("--overrides", default=None, metavar="JSON", help="覆盖预设字段的 JSON 对象（仅与 --preset 同用）")
    enp.add_argument("--origin", nargs=3, type=int, default=None, metavar=("X", "Y", "Z"), help="手工指定 origin；不填则自动分配不重叠空间")
    enp.add_argument("--alt", type=int, default=150, help="自动分配时的高度 y（默认 150）")
    enp.add_argument("--name", default=None, help="覆盖 spec.name 作为实例名")
    enp.add_argument("--owid", type=int, default=None, help="当前世界 OWID（用于快照世界身份校验，可选）")
    enp.add_argument("--world-id", dest="world_id", default=None, help="当前世界 ID（可选）")
    enp.add_argument("--keep", action="store_true", help="把 cleanup 策略设为 keep（end 时默认保留快照）")
    enp.add_argument("--dry-run", action="store_true", help="只做规划和空间分配，不碰游戏、不写存储")
    enp.add_argument("--bedrock-id", dest="bedrock_id", type=int, default=None, help="基岩方块数值 id（可选）")
    add_out(enp)
    eac = esp.add_parser("act", help="在当前 active 环境上重跑声明动作流水线（actions[] / 旧 action；不重建方块/不改变生命周期）")
    eac.add_argument("ref", nargs="?", default=None, help="环境名或 ID（省略=当前 active）")
    eac.add_argument("--owid", type=int, default=None)
    eac.add_argument("--world-id", dest="world_id", default=None)
    eac.add_argument("--bedrock-id", dest="bedrock_id", type=int, default=None)
    add_out(eac)
    eed = esp.add_parser("end", help="结束测试：送回玩家/还原全局状态，按策略清场或 --keep 保留为不可变快照")
    eed.add_argument("ref", nargs="?", default=None, help="环境名或 ID（省略=当前 active）")
    eed.add_argument("--keep", action="store_true", help="本次保留环境并冻结为 kept 快照")
    eed.add_argument("--owid", type=int, default=None)
    eed.add_argument("--world-id", dest="world_id", default=None)
    eed.add_argument("--bedrock-id", dest="bedrock_id", type=int, default=None)
    add_out(eed)
    edl = esp.add_parser("delete", help="强制删除 active 或 kept 环境并清空外包盒（删 kept 不动玩家/全局状态）")
    edl.add_argument("ref", help="环境名或 ID（同名多版本必须写完整 id）")
    edl.add_argument("--owid", type=int, default=None)
    edl.add_argument("--world-id", dest="world_id", default=None)
    edl.add_argument("--bedrock-id", dest="bedrock_id", type=int, default=None)
    add_out(edl)
    eus = esp.add_parser("use", help="切回 kept 快照：校验世界/修复缺失方块/传送到保存站位/重新应用声明状态")
    eus.add_argument("ref", help="快照名或 ID")
    eus.add_argument("--owid", type=int, default=None)
    eus.add_argument("--world-id", dest="world_id", default=None)
    eus.add_argument("--bedrock-id", dest="bedrock_id", type=int, default=None)
    add_out(eus)
    espv = esp.add_parser("save-preset", help="从已登记环境/快照的声明反存稀疏预设")
    espv.add_argument("ref", help="环境名或 ID")
    espv.add_argument("preset_name", metavar="preset", help="预设名")
    espv.add_argument("--include", default=None, help="只保存这些顶层字段（逗号分隔）")
    espv.add_argument("--exclude", default=None, help="排除这些顶层字段（逗号分隔）")
    add_out(espv)
    els = esp.add_parser("list", help="列出实例/快照（env list 别名）")
    els.add_argument("--state", choices=["active", "kept"], default=None)
    add_out(els)
    esh = esp.add_parser("show", help="查看单条实例/快照（env show 别名）")
    esh.add_argument("ref", help="完整 id（name@v1）或唯一简称（name）")
    add_out(esh)
    epr = esp.add_parser("preset", help="稀疏预设管理：list / save / show / delete / instantiate（含内置预设）")
    ep_rsp = epr.add_subparsers(dest="env_preset_cmd")
    add_out(ep_rsp.add_parser("list", help="列出用户预设与内置预设（同名用户预设优先）"))
    ep_rs = ep_rsp.add_parser("save", help="从完整环境声明 JSON 保存预设（include/exclude 二选一）")
    ep_rs.add_argument("name", help="预设名")
    ep_rs.add_argument("spec_file", help="完整环境声明 JSON 文件路径；- 表示 stdin")
    ep_rs.add_argument("--include", default=None, help="只保存这些顶层字段（逗号分隔），其余 unspecified")
    ep_rs.add_argument("--exclude", default=None, help="排除这些顶层字段（逗号分隔），其余全部保存")
    add_out(ep_rs)
    ep_rg = ep_rsp.add_parser("show", help="查看预设内容与已保存字段")
    ep_rg.add_argument("name")
    add_out(ep_rg)
    ep_rd = ep_rsp.add_parser("delete", help="删除用户预设")
    ep_rd.add_argument("name")
    add_out(ep_rd)
    ep_ri = ep_rsp.add_parser("instantiate", help="按预设+覆盖参数实例化（覆盖>预设>默认）")
    ep_ri.add_argument("name")
    ep_ri.add_argument("--overrides", default=None, metavar="JSON", help="覆盖参数 JSON 对象，如 '{\"inner\":[3,3,3]}'")
    ep_ri.add_argument("--origin", nargs=3, type=int, default=None, metavar=("X", "Y", "Z"), help="可选：同时输出该原点的计划摘要")
    ep_ri.add_argument("--bedrock-id", dest="bedrock_id", type=int, default=None)
    add_out(ep_ri)
    epi = esp.add_parser("instance", help="查看已登记实例/快照：list / show（运行时 new/end/use 尚未接入）")
    ep_isp = epi.add_subparsers(dest="env_instance_cmd")
    ep_il = ep_isp.add_parser("list", help="列出实例/快照")
    ep_il.add_argument("--state", choices=["active", "kept"], default=None)
    add_out(ep_il)
    ep_is = ep_isp.add_parser("show", help="查看单条实例/快照完整记录")
    ep_is.add_argument("ref", help="完整 id（name@v1）或唯一简称（name）")
    add_out(ep_is)

    return ap


def _modgen_cmd(args):
    c = getattr(args, "cmd", "") or ""
    sub = (getattr(args, "mp_cmd", None) or getattr(args, "tex_cmd", None)
           or getattr(args, "bp_cmd", None) or getattr(args, "world_cmd", None)
           or getattr(args, "ui_cmd", None))
    if sub:
        return "%s %s" % (c, sub)
    if c == "ui-script":
        return "ui-script %s" % (getattr(args, "ui_script_cmd", None) or "get")
    if c == "prefab":
        return "prefab %s" % (getattr(args, "action", "") or "list")
    return c


def _modgen_summary(args, out):
    """把一次 modgen 命令的结果压成一句人话（给终端 / 悬浮窗 / 时间线看）。"""
    if not isinstance(out, dict):
        return str(out)[:200]
    c = getattr(args, "cmd", "") or ""
    sub = (getattr(args, "mp_cmd", None) or getattr(args, "tex_cmd", None)
           or getattr(args, "bp_cmd", None) or getattr(args, "world_cmd", None)
           or getattr(args, "ui_cmd", None) or "")
    if (c in ("run", "closed-loop") and out.get("deployed") and not out.get("ok")
            and (out.get("diagnosis") or {}).get("phase") == "expect_missing"):
        return ("脚本 %s → 已部署并进入试玩，但 --expect 断言失败（聊天栏消息不会进调试日志）"
                % os.path.basename(str(getattr(args, "script", "") or "")))
    if out.get("ok") is False or out.get("error"):
        err = out.get("error") or out.get("message") or out.get("raw") or ""
        stage = (" @%s" % out["stage"]) if out.get("stage") else ""
        if out.get("deployed"):
            return "已部署但失败%s: %s" % (stage, str(err)[:220])
        return "失败%s: %s" % (stage, str(err)[:220])

    if c == "chat":
        if out.get("dry_run"):
            return "聊天指令编码 → %s" % out.get("chat")
        return "mwtest %s → RSP %s %s" % (out.get("cmd"), out.get("status"),
                                          json.dumps(out.get("data"), ensure_ascii=False)[:160])

    if c == "ui-script":
        uss = getattr(args, "ui_script_cmd", None) or "get"
        if uss == "get":
            return "读界面脚本 %s「%s」→ %s 行 %sB" % (out.get("component_id"), out.get("display_name"),
                                                    out.get("lines"), out.get("bytes"))
        if uss in ("create", "bind"):
            if not out.get("ok"):
                return "UI 脚本%s失败：%s" % ("新建" if uss == "create" else "绑定", str(out.get("error") or "")[:120])
            return "%s界面脚本 %s「%s」→ 已绑定%s%s" % (
                "新建并绑定" if out.get("created") else ("绑定" if uss == "bind" else "复用"),
                out.get("component_id"), out.get("display_name"),
                "，代码已写入" if out.get("saved") else "",
                ("（%sB）" % out.get("bytes")) if out.get("bytes") else "")
        return "写界面脚本 %s「%s」→ saved=%s %sB" % (out.get("component_id"), out.get("display_name"),
                                                   out.get("saved"), out.get("bytes"))

    if c == "ui":
        if sub in ("list", None):
            return "UI 工程 %s 个（editor_open=%s）" % (out.get("total"), out.get("editor_open"))
        if sub == "create":
            return "建 UI 工程「%s」→ %s%s" % (getattr(args, "name", ""), out.get("uiid"),
                                              ("（%s 节点）" % out.get("node_count")) if out.get("node_count") else "")
        if sub == "tree":
            return "UI 树 %s：%s 节点" % (getattr(args, "uiid", ""), out.get("nodecount"))
        if sub in ("add", "set", "setcomp", "move"):
            r = out.get("result") or {}
            return "UI %s → nodecount=%s" % (sub, r.get("nodecount"))
        if sub == "get":
            return "UI 节点属性 %s" % getattr(args, "node", "")
        if sub == "del-node":
            return "UI 删节点 %s → removed=%s" % (getattr(args, "node", ""), (out.get("result") or {}).get("removed"))
        if sub == "dup":
            return "UI 复制 %s → 新节点 %s%s" % (getattr(args, "node", ""), out.get("new_node_id"),
                                              ("（改名 %s）" % out.get("renamed")) if out.get("renamed") else "")
        if sub == "anchor":
            return "UI 锚点 %s → %s" % (getattr(args, "node", ""), str(out.get("applied"))[:140])
        if sub == "style":
            return "UI 样式 %s → %s%s" % (getattr(args, "node", ""), str(out.get("applied"))[:120],
                                           (" saved=%s" % out.get("saved")) if out.get("saved") is not None else "")
        if sub == "raw-lua":
            return "UI raw-lua %s → %s" % (getattr(args, "node", ""), str(out.get("applied"))[:140])
        if sub == "inspect":
            return "UI 预检 %s：%s 个 label，%s 个问题" % (
                getattr(args, "uiid", ""), out.get("label_count"), len(out.get("issues") or []))
        if sub == "opt":
            return "UI 工程开关 → %s" % str(out.get("changed") or out.get("applied"))[:140]
        if sub == "getopt":
            return "UI 工程开关: %s" % json.dumps(out.get("options"), ensure_ascii=False)[:160]
        if sub == "ui-script":
            uss = getattr(args, "ui_script_cmd", None) or "get"
            if uss == "get":
                return "读界面脚本 %s「%s」→ %s 行 %sB" % (out.get("component_id"), out.get("display_name"),
                                                        out.get("lines"), out.get("bytes"))
            if uss in ("create", "bind"):
                if not out.get("ok"):
                    return "UI 脚本%s失败：%s" % ("新建" if uss == "create" else "绑定", str(out.get("error") or "")[:120])
                return "%s界面脚本 %s「%s」→ 已绑定%s%s" % (
                    "新建并绑定" if out.get("created") else ("绑定" if uss == "bind" else "复用"),
                    out.get("component_id"), out.get("display_name"),
                    "，代码已写入" if out.get("saved") else "",
                    ("（%sB）" % out.get("bytes")) if out.get("bytes") else "")
            return "写界面脚本 %s「%s」→ saved=%s %sB" % (out.get("component_id"), out.get("display_name"),
                                                       out.get("saved"), out.get("bytes"))
        if sub == "test-open":
            return "试玩开 UI %s → ok=%s%s" % (getattr(args, "uiid", ""), out.get("ok"),
                                              (" 截图 " + str(out.get("shot"))) if out.get("shot") else "")
        if sub == "save":
            return "UI 保存 %s saved=%s" % (getattr(args, "uiid", ""), out.get("saved"))
        if sub == "delete":
            return "删 UI 工程 %s" % getattr(args, "uiid", "")
        if sub == "img-import":
            return "UI 贴图导入 %s → id=%s resId=%s%s" % (
                os.path.basename(str(getattr(args, "png", "") or "")), out.get("id"), out.get("resId"),
                ("（挂到节点 %s，saved=%s）" % (out.get("node"), out.get("saved"))) if out.get("node") else "")
        if sub == "img-list":
            return "地图图片 %s 张" % (out.get("count") or 0)
        if sub in ("templates", "types"):
            return "UI %s %d 项" % (sub, len(out.get(sub) or []))
        return "UI %s %s" % (sub, json.dumps(out, ensure_ascii=False)[:120])

    if c == "state":
        return "编辑器=%s · 组件 %s 个（世界 %s / 界面脚本 %s）" % (
            "是" if out.get("editor") else "否", out.get("count"),
            out.get("world_component_count"), out.get("ui_script_count"))
    if c == "list":
        return "组件 %s 个" % out.get("count")
    if c == "logs":
        if out.get("watch"):
            return "调试日志 %s：新增 %s 条%s（等 %.2fs%s）" % (
                out.get("watch"), out.get("new_count"),
                ("（实时流式 %s 条）" % out.get("streamed")) if out.get("streamed") else "",
                out.get("waited") or 0, "，超时" if out.get("timed_out") else "")
        return "调试日志 共%s条 匹配%s 返回%s%s" % (
            out.get("total_messages"), out.get("matched"), out.get("returned"),
            "，已清空缓存" if out.get("cleared") else "")
    if c == "check":
        return "脚本语法检查通过"
    if c in ("run", "closed-loop"):
        return "脚本 %s → %s" % (os.path.basename(str(getattr(args, "script", "") or "")),
                                 "通过" if out.get("ok") else ("需要修复" if out.get("need_fix") else "未通过"))
    if c == "play":
        tgt = getattr(args, "target", None)
        return "试玩冒烟%s → %s%s" % (
            (" 点方块%s" % (list(tgt),)) if tgt else "",
            "通过" if out.get("ok") else "未通过",
            (" @%s" % out.get("stage")) if out.get("stage") else "")
    if c == "heal":
        return "自修 %s → %s%s" % (os.path.basename(str(getattr(args, "script", "") or "")),
                                   "通过" if out.get("ok") else "未通过",
                                   ("（%s 轮）" % out.get("rounds")) if out.get("rounds") else "")
    if c == "delete":
        return "删组件 %s" % (out.get("uiid") or getattr(args, "name", "") or "")
    if c == "attach":
        return "挂组件 %s 到世界节点" % (out.get("uiid") or "")
    if c == "cleanup":
        return "清理 %s 组件 %d 个，剩 %d" % (getattr(args, "prefix", ""), len(out.get("removed") or []), len(out.get("remaining") or []))
    if c == "trigger":
        return "触发器 spec=%s → %s" % (os.path.basename(str(getattr(args, "spec", "") or "")),
                                        "通过" if out.get("ok") else "未通过")
    if c == "blueprint":
        if sub == "list":
            return "蓝图库 %s 个" % (out.get("count") or len(out.get("blueprints") or []))
        return "放蓝图 %s @ (%s,%s,%s) placed=%s" % (getattr(args, "name", None) or getattr(args, "key", ""),
                                                    getattr(args, "x", "?"), getattr(args, "y", "?"), getattr(args, "z", "?"),
                                                    out.get("placed"))
    if c == "prefab":
        a = getattr(args, "action", "") or ""
        if a == "create":
            return "建 prefab「%s」→ %s（%sB）" % (out.get("name") or getattr(args, "name", ""), out.get("uuid"),
                                                 out.get("saved_bytes") or out.get("bytes") or "?")
        if a == "materials":
            return "可用图片材质 %d 个" % (out.get("total") or 0)
        if a == "tree":
            return "prefab 树 %s" % (getattr(args, "uuid", "") or "")
        return "prefab %s 个" % (out.get("total") or len(out.get("prefabs") or []))
    if c == "shot":
        return "截图 → %s" % (out.get("path") or "")
    if c == "texture":
        return "贴图 %s → prefab %s%s" % (os.path.basename(str(getattr(args, "png", "") or "")),
                                          out.get("prefab_uuid") or "?",
                                          (", 材质 " + ",".join(out.get("materials") or [])) if out.get("materials") else "")
    if c == "modpack":
        if sub == "list":
            return "模组库(%s) %s 个" % (out.get("lib"), out.get("count"))
        if sub == "create":
            return "建模组包「%s」→ %s（%sB，含 %d 项资源）" % (out.get("name"), out.get("uuid"), out.get("mod_size"), len(out.get("res_list") or []))
        if sub == "show":
            return "包 %s 资源: %s" % (out.get("uuid"), ", ".join(out.get("res_list") or []) or "(空)")
        if sub == "delete":
            return "删模组包 %s：列表=%s 磁盘=%s" % (out.get("uuid"), out.get("list_deleted"), out.get("disk_removed"))
    if c == "world":
        if sub == "info":
            return "玩家 %s" % (out.get("player"),)
        if sub == "get":
            return "读 %d 格" % len(out.get("blocks") or [])
        if sub == "box":
            return "扫区域: %s" % json.dumps(out, ensure_ascii=False)[:160]
        if sub == "set":
            return "set %s ok=%s" % (" ".join(str(x) for x in (getattr(args, "coords", []) or [])[:4]), out.get("ok"))
        if sub == "fill":
            return "fill %s 格 → verified=%s" % (out.get("targets"), out.get("verified"))
        if sub == "restore":
            return "restore %d 个操作" % len(out.get("results") or [])
        if sub == "aim":
            return "对准 %s → yaw %s pitch %s → relmove %s%s" % (
                out.get("target"), out.get("target_yaw"), out.get("target_pitch"), out.get("relmove"),
                "（未执行）" if out.get("dry_run") else "")
    for k in ("uuid", "name", "path", "count", "total"):
        if out.get(k) not in (None, ""):
            return "%s=%s" % (k, str(out[k])[:120])
    return json.dumps(out, ensure_ascii=False)[:160]


# --------------------------------------------------------------------------- #
# 会话 / vdesk 降级保护（P0-4 / P2-18）
#   任何命令的输出都带 "session" 与 "vdesk" 字段；发现「游戏在 Console 会话里跑、我们也在里面直接操作」
#   → stderr 醒目警告；设了 MWCE_REQUIRE_VDESK=1 则直接拒绝执行（返回 ok=false）。
# --------------------------------------------------------------------------- #
def _proc_session_id(pid=None):
    """当前进程（或给定 pid）所在 Windows 会话号；失败返回 None。"""
    try:
        import ctypes
        s = ctypes.c_ulong(0)
        if pid is None:
            pid = int(ctypes.windll.kernel32.GetCurrentProcessId())
        if ctypes.windll.kernel32.ProcessIdToSessionId(int(pid), ctypes.byref(s)):
            return int(s.value)
    except Exception:
        pass
    return None


def _game_process_sessions(names=("MicroMiniNew.exe", "minigameapp.exe")):
    """迷你世界进程所在会话号集合（tasklist + ProcessIdToSessionId，不依赖 psutil）。"""
    sids = set()
    for nm in names:
        try:
            r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq %s" % nm, "/FO", "CSV", "/NH"],
                               capture_output=True, timeout=8)
            txt = r.stdout.decode("mbcs", errors="replace") if r.stdout else ""
            for line in txt.splitlines():
                parts = [p.strip().strip('"') for p in line.split('","')]
                if len(parts) >= 2 and nm.lower() in parts[0].lower():
                    try:
                        sid = _proc_session_id(int(parts[1]))
                        if sid is not None:
                            sids.add(sid)
                    except Exception:
                        pass
        except Exception:
            pass
    return sorted(sids)


def _vdesk_state_session():
    base = os.path.join(os.environ.get("TEMP") or os.environ.get("TMP") or "", "mwce_vdesk")
    stf = os.path.join(base, "state.json")
    if not os.path.exists(stf):
        return 0
    try:
        with open(stf, "r", encoding="utf-8") as f:
            return int(json.load(f).get("session_id") or 0)
    except Exception:
        return 0


def _port_owner_session(port=11460):
    """监听指定端口的进程所在会话号（netstat -ano 找 PID → ProcessIdToSessionId）；查不到返回 None。
    用于区分「本命令进程所在会话」和「真正执行 Lua 的 mwrc 服务进程所在会话」。
    """
    try:
        r = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, timeout=8)
        txt = r.stdout.decode("mbcs", errors="replace") if r.stdout else ""
        for line in txt.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[1].endswith(":%d" % port) and parts[3].upper() == "LISTENING":
                try:
                    return _proc_session_id(int(parts[4]))
                except Exception:
                    pass
    except Exception:
        pass
    return None


def session_info():
    """{session, caller_session, vdesk, vdesk_session, game_sessions, downgraded}

    vdesk（P0-1 修正）：原来只比「本命令进程 cur == vdesk 会话 vsid」→ `modgen state/list/check`
    在 session 1 连 11460（mwrc 服务）干活、游戏其实在 vdesk 子会话里，却误报 vdesk=false /
    session=1 → 触发 session_warning 甚至被 MWCE_REQUIRE_VDESK 拒绝。
    现在：只要「游戏进程在 vdesk 子会话里」(vsid ∈ game_sessions)，或本进程就在子会话里，
    都算走了 vdesk；`session` 报真正执行侧的会话（world 转发后=子会话；走 11460 时=服务进程
    所在会话，查不到就回落 vsid），`caller_session` 才是本命令进程所在会话。
    """
    cur = _proc_session_id()
    vsid = _vdesk_state_session()
    gs = _game_process_sessions()
    in_vdesk_session = bool(vsid and cur == vsid)
    game_in_vdesk = bool(vsid and vsid in gs)
    is_vdesk = in_vdesk_session or game_in_vdesk
    downgraded = (not is_vdesk) and bool(gs)
    runner = cur
    if not in_vdesk_session and is_vdesk:
        runner = _port_owner_session(11460) or vsid
    game_session = vsid if game_in_vdesk else (gs[0] if gs else runner)
    return {"session": runner, "caller_session": cur, "vdesk": is_vdesk,
            "vdesk_session": vsid, "game_sessions": gs,
            "game_session": game_session, "downgraded": downgraded}


def session_warning_text(si):
    return (
        "⚠ [会话降级] 迷你世界正在 Console 会话(session %s) 里跑，当前命令也在 session %s 直接操作它 —— "
        "没走 vdesk 虚拟桌面，会抢你的鼠标/键盘/焦点。\n"
        "  vdesk 状态：state.json=%s。修法：vdesk.py status 看诊断 → vdesk.py start（没配密码就先 vdesk.py set-password）；"
        "要强制必须走 vdesk：设环境变量 MWCE_REQUIRE_VDESK=1，或在 config.local.json 设 \"vdesk\": true（安装向导勾了就会设）。"
        % (",".join(str(x) for x in (si.get("game_sessions") or [])) or "?",
           si.get("session"), ("session %s" % si["vdesk_session"]) if si.get("vdesk_session") else "无(未启动)")
    )


def _require_vdesk():
    """是否强制必须走 vdesk：环境变量 MWCE_REQUIRE_VDESK（1/0）> config.local.json 的 "vdesk" > False。"""
    try:
        from mwce_config import require_vdesk
        return bool(require_vdesk())
    except Exception:
        return os.environ.get("MWCE_REQUIRE_VDESK") == "1"


def _ensure_actlog_viewer():
    """config.local.json "show_actlog": true → 自动拉起置顶日志悬浮窗（已有实例就不重复开，不抢焦点）。

    P1-1：在 vdesk 子会话里（MWCE_VDESK_INNER=1 或进程就在 vdesk 会话）**不拉**——否则悬浮窗会
    弹在虚拟桌面上盖住游戏。`world` 转发前外层（主桌面 session）已先拉过一次；已经拉起的实例
    在 session 1，互斥体 Local\\ 是会话内作用域，所以子会话里也能安全跳过。
    """
    if os.environ.get("MWCE_NO_VIEWER") == "1":
        return
    if os.environ.get("MWCE_VDESK_INNER") == "1":
        return
    try:
        vsid = _vdesk_state_session()
        if vsid and _proc_session_id() == vsid:
            return
    except Exception:
        pass
    try:
        from mwce_config import show_actlog
        if not show_actlog():
            return
    except Exception:
        return
    try:
        import ctypes
        h = ctypes.windll.kernel32.OpenMutexW(0x00100000, False, "Local\\Doubao_ActLogViewer")
        if h:
            ctypes.windll.kernel32.CloseHandle(h)
            return
    except Exception:
        pass
    ps1 = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "actlog_viewer.ps1"))
    if not os.path.exists(ps1):
        return
    try:
        flags = 0x08000000 | 0x00000008  # CREATE_NO_WINDOW | DETACHED_PROCESS
        subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", ps1],
                         cwd=os.path.dirname(ps1), creationflags=flags,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def _vdesk_forward_world(argv):
    """vdesk 虚拟桌面转发：`modgen.py world ...` 在 session 1 跑会连不上游戏。

    原因：minidive 原生桥接的共享内存/互斥体是 `Local\\`（按会话隔离），找主窗口线程用
    EnumWindows（只枚举本会话窗口）→ keeper 在 session 1 永远 attach 不上子会话里的游戏。
    所以 world 命令必须和游戏在同一个子会话里跑：若 vdesk 在运行且当前进程不在子会话 →
    用 `vdesk.py run` 把整条 modgen 命令投进子会话执行，输出/退出码原样带回来。
    返回退出码；不适用（不在 vdesk 场景 / 已在子会话内 / 关了转发）返回 None。
    """
    if os.environ.get("MWCE_VDESK_INNER") == "1" or os.environ.get("MWCE_NO_VDESK") == "1":
        return None
    if not argv or argv[0] != "world":
        return None
    base = os.path.join(os.environ.get("TEMP") or os.environ.get("TMP") or "", "mwce_vdesk")
    stf = os.path.join(base, "state.json")
    if not os.path.exists(stf):
        return None
    try:
        with open(stf, "r", encoding="utf-8") as f:
            sid = int(json.load(f).get("session_id") or 0)
    except Exception:
        return None
    if not sid:
        return None
    try:
        import ctypes
        now = ctypes.c_ulong(0)
        ctypes.windll.kernel32.ProcessIdToSessionId(ctypes.windll.kernel32.GetCurrentProcessId(), ctypes.byref(now))
        if int(now.value) == sid:
            return None
    except Exception:
        return None
    vdesk = os.environ.get("MWCE_VDESK_PY") or os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "vdesk", "vdesk.py"))
    if not os.path.exists(vdesk):
        return None
    me = os.path.abspath(__file__)
    cmd = [sys.executable, "-X", "utf8", vdesk, "run", "--timeout", "300", "--",
           sys.executable, "-X", "utf8", me] + list(argv)
    r = subprocess.run(cmd)
    return r.returncode


def _exc_leaves(exc):
    """展开 ExceptionGroup / __cause__ / __context__，返回最底层异常列表（带环保护）。"""
    seen, stack, leaves = set(), [exc], []
    while stack:
        cur = stack.pop()
        if cur is None or id(cur) in seen:
            continue
        seen.add(id(cur))
        subs = getattr(cur, "exceptions", None)
        if subs:
            try:
                stack.extend(list(subs))
            except Exception:
                pass
        for nxt in (getattr(cur, "__cause__", None), getattr(cur, "__context__", None)):
            if nxt is not None and id(nxt) not in seen:
                stack.append(nxt)
        if not subs:
            leaves.append(cur)
    return leaves or [exc]


def _is_connect_failure(exc):
    """连接 mwrc MCP 失败（httpx/httpcore ConnectError/ConnectTimeout，含 ExceptionGroup 包装）。"""
    for e in _exc_leaves(exc):
        name = type(e).__name__
        mod = (type(e).__module__ or "").lower()
        msg = str(e)
        if "ConnectError" in name or "ConnectTimeout" in name:
            return True
        if "All connection attempts failed" in msg:
            return True
        low = msg.lower()
        # v1.7.0：mwrc 在监听、HTTP 层通了，但游戏侧断连/未注入 —— 工具调用返回 ToolError
        # 「exec_lua [TOOL_ERROR] No game client connected」；这也是“未注入/游戏已退出”的统一口径。
        if "no game client connected" in low or "game client not connected" in low:
            return True
        if ("httpx" in mod or "httpcore" in mod) and any(
                k in low for k in ("connect", "refused", "unreachable", "timed out", "timeout")):
            return True
    return False


def _not_connected_result(exc):
    """v1.7.0：mwrc 在监听但游戏未注入时，mwrc MCP 的 streamablehttp 连接会抛 ExceptionGroup(ConnectError)。
    不再把整屏堆栈甩给用户，改成结构化 JSON + 明确下一步。"""
    details = []
    for e in _exc_leaves(exc):
        s = "%s: %s" % (type(e).__name__, str(e))
        if s not in details:
            details.append(s)
    return {
        "ok": False,
        "error_kind": "not_connected",
        "error": "连接 mwrc MCP 失败：mwrc 正在监听，但游戏未注入，请重新运行 mwrc\\start.ps1",
        "hint": ("mwrc 正在监听，但游戏未注入，请重新运行 mwrc\\start.ps1（先启动迷你世界并进入世界，"
                 "再运行 mwrc\\start.ps1 完成注入；若 mwrc 本身没启动，也是先跑这个脚本）。"),
        "url": URL,
        "detail": " | ".join(details)[:600],
    }


async def _env_area_creature_ids(b, outer_world):
    """读取外包盒范围内的生物 objid 列表（供 spawn_egg 验证与后续清理登记）。"""
    box = outer_world or {}
    mn = box.get("min")
    mx = box.get("max")
    if not (isinstance(mn, (list, tuple)) and len(mn) == 3 and isinstance(mx, (list, tuple)) and len(mx) == 3):
        return None
    code = (
        "local ids = Area:GetAllCreaturesInAreaRange("
        "{x=%d,y=%d,z=%d},{x=%d,y=%d,z=%d})\n"
        "local out = {}\n"
        "for i, id in ipairs(ids or {}) do table.insert(out, tostring(id)) end\n"
        "return table.concat(out, \",\")"
    ) % (int(mn[0]), int(mn[1]), int(mn[2]), int(mx[0]), int(mx[1]), int(mx[2]))
    try:
        r = await b.ugc(code, name="env_action_area_creatures")
        returns = (r or {}).get("returns") or []
        text = str(returns[0]) if returns else ""
        out = []
        for part in text.split(","):
            part = part.strip()
            if part.lstrip("-").isdigit():
                out.append(int(part))
        return out
    except Exception:
        return None


async def _env_item_count(b, item):
    """读取玩家背包中指定道具的总数量（供 use_item 消耗校验）。"""
    code = (
        "local P = Player\n"
        "if not P then return 'CNT ok=false err=no_player' end\n"
        "local u = P:GetHostUin()\n"
        "if u == nil then return 'CNT ok=false err=no_host_uin' end\n"
        "local ok, num = pcall(function() return Backpack:GetItemNum(u, %s, false) end)\n"
        "if not ok then return 'CNT ok=false err=' .. tostring(num) end\n"
        "return 'CNT ok=true num=' .. tostring(num)\n"
    ) % lua_lit(item)
    try:
        r = await b.ugc(code, name="env_use_item_count")
    except Exception as exc:
        return None, "%s: %s" % (type(exc).__name__, str(exc)[:200])
    returns = (r or {}).get("returns") or []
    detail = str(returns[0]) if returns else ""
    if detail.startswith("CNT ok=true"):
        m = re.search(r"num=(\d+)", detail)
        if m:
            return int(m.group(1)), None
        return None, "无法解析物品数量返回: %s" % detail[:200]
    return None, detail[:200] or "物品数量查询返回为空"


async def _env_shortcut_place_item(b, item, count):
    """AddItem 未实际入包时的兜底：找快捷栏空格直接 SetGridItem 放入测试物品。"""
    code = (
        "local P = Player\n"
        "if not P then return 'PLACE ok=false err=no_player' end\n"
        "local u = P:GetHostUin()\n"
        "if u == nil then return 'PLACE ok=false err=no_host_uin' end\n"
        "local base = (BackpackBeginIndex and BackpackBeginIndex.Shortcut) or 1000\n"
        "for i = 0, 7 do\n"
        "  local slot = base + i\n"
        "  local ok, id = pcall(function() return Backpack:GetGridItemID(u, slot) end)\n"
        "  if ok and (id == 0 or id == nil) then\n"
        "    local ok2, ret = pcall(function() return Backpack:SetGridItem(u, slot, %s, %s) end)\n"
        "    return 'PLACE ok=' .. tostring(ok2) .. ' ret=' .. tostring(ret) .. ' slot=' .. tostring(slot)\n"
        "  end\n"
        "end\n"
        "return 'PLACE ok=false err=no_empty_shortcut_slot'\n"
    ) % (lua_lit(item), lua_lit(count))
    try:
        r = await b.ugc(code, name="env_use_item_place")
    except Exception as exc:
        return None, "%s: %s" % (type(exc).__name__, str(exc)[:200])
    returns = (r or {}).get("returns") or []
    detail = str(returns[0]) if returns else ""
    if detail.startswith("PLACE") and " ok=true" in detail and " ret=true" in detail:
        m = re.search(r"slot=(\d+)", detail)
        return (int(m.group(1)) if m else None), None
    return None, detail[:240] or "SetGridItem 兜底返回为空"


async def _env_debug_log_snapshot(b, limit=500):
    try:
        lg = await b.call("read_debug_log", {"limit": limit})
        flat = flatten_log(lg)
        buf = _log_buffer_state(lg, flat)
        texts = [entry_text(e) for e in flat]
        return texts, buf, None
    except Exception as exc:
        return [], {}, "读调试日志失败: %s" % str(exc)[:200]


def _env_match_log_patterns(texts, expects):
    matched, missing = [], []
    for need in expects:
        hits = [t for t in texts if need in t]
        if hits:
            matched.append({"expect": need, "hit": True, "count": len(hits), "sample": hits[-1][:220]})
        else:
            missing.append(need)
    return matched, missing


async def _env_poll_logs(b, expects, timeout_s=8.0):
    deadline = time.time() + max(0.0, float(timeout_s or 0.0))
    attempts = 0
    last = {"matched": [], "missing": list(expects), "texts": [], "buf": {}, "error": None}
    while True:
        attempts += 1
        texts, buf, err = await _env_debug_log_snapshot(b)
        if err:
            last = {"matched": [], "missing": list(expects), "texts": [], "buf": buf, "error": err}
            break
        matched, missing = _env_match_log_patterns(texts, expects)
        last = {"matched": matched, "missing": missing, "texts": texts, "buf": buf, "error": None}
        if not missing or time.time() >= deadline:
            break
        await asyncio.sleep(0.25)
    out = dict(last["buf"] or {})
    out["matched_logs"] = last["matched"]
    out["missing_logs"] = last["missing"]
    out["logs_tail"] = [t[:200] for t in last["texts"][-12:]]
    out["attempts"] = attempts
    if last["error"]:
        out["error"] = last["error"]
    return out


async def _env_clear_debug_logs(b):
    try:
        await b.call("read_debug_log", {"limit": 1, "clear": True})
        return True, None
    except Exception as exc:
        return False, str(exc)[:160]


def _env_capture_shot(tag):
    ok_s, sdata, serr = _mwctl_snap_json(tag)
    payload = _play_shot_payload(tag, ok_s, sdata, serr)
    return bool(ok_s), payload


async def _env_ui_find_matches(b, selector):
    sel = str(selector or "").strip()
    if not sel:
        return [], "UI 选择器为空"
    is_path = sel.startswith("path:") or ("/" in sel and not sel.startswith(("name:", "text:", "cls:", "id:")))
    if is_path:
        path = sel[5:].strip() if sel.startswith("path:") else sel
        d = await b.fgui(action="snapshot", root="all", max_depth=16, max_nodes=20000)
        nodes = (d or {}).get("nodes") or []
        matches = []
        for n in nodes:
            p = str(n.get("path") or "")
            np = str(n.get("name_path") or "")
            if p == path or p.endswith("/" + path.lstrip("/")) or np == path or np.endswith("/" + path):
                matches.append(n)
        return matches, None
    kwargs = {"action": "find", "limit": 50}
    if sel.startswith("name:"):
        kwargs["name"] = sel[5:]
    elif sel.startswith("text:"):
        kwargs["text"] = sel[6:]
    elif sel.startswith("cls:"):
        kwargs["cls"] = sel[4:]
    elif sel.startswith("id:"):
        kwargs["id"] = sel[3:]
    else:
        kwargs["name"] = sel
    d = await b.fgui(**kwargs)
    return list((d or {}).get("matches") or []), None


def _env_ui_pick_target(m):
    ct = m.get("click_target") if isinstance(m, dict) else None
    if isinstance(ct, dict) and (ct.get("ref") or ct.get("path")):
        return {"ref": ct.get("ref"), "path": ct.get("path")}
    if isinstance(m, dict) and m.get("click_ref"):
        path = m.get("click_path") or m.get("path")
        if path:
            return {"ref": m.get("click_ref"), "path": path}
    return {"ref": (m or {}).get("ref"), "path": (m or {}).get("path")}


def _env_ui_match_score(m):
    """ui_click 候选排序：优先真实按钮/可点击目标，避免选中带聚合文本的父容器。"""
    if not isinstance(m, dict):
        return -1000
    s = _match_score(m) * 2
    ct = m.get("click_target") if isinstance(m.get("click_target"), dict) else {}
    tcls = str(ct.get("cls") or m.get("click_cls") or "")
    mcls = str(m.get("cls") or "")
    if "Button" in tcls or "Button" in mcls:
        s += 40
    if ct.get("ref") and ct.get("ref") == m.get("ref"):
        s += 10
    if m.get("ref") and m.get("ref") == m.get("click_ref"):
        s += 4
    children = m.get("children")
    if children == 0:
        s += 2
    elif isinstance(children, int):
        s -= min(6, children)
    if not m.get("visible"):
        s -= 30
    if not m.get("touchable"):
        s -= 15
    return s


async def _env_after_input(b, action, out):
    """ui_click/use_item 输入后的公共收尾：等待、日志断言轮询、截图。"""
    wait_s = action.get("wait")
    wait_s = 0.8 if wait_s is None else max(0.0, float(wait_s))
    if wait_s:
        await asyncio.sleep(wait_s)
    expects = list(action.get("expect_log") or [])
    if expects:
        poll = await _env_poll_logs(b, expects, action.get("timeout") or 8.0)
        out["log_attempts"] = poll.pop("attempts", None)
        p_err = poll.pop("error", None)
        out.update(poll)
        if p_err:
            out["ok"] = False
            out["stage"] = "log"
            out["error_kind"] = "action_log_read_failed"
            out["error"] = p_err
            out["hint"] = "确认游戏里调试日志「全量监控」开着"
        elif poll.get("missing_logs"):
            out["ok"] = False
            out["stage"] = "expect-log"
            out["error_kind"] = "action_expect_log"
            out["error"] = "操作后没在调试日志里找到: %s" % " | ".join(poll["missing_logs"])
            hint = "确认日志「全量监控」开着，并检查动作是否触发对应脚本分支"
            if poll.get("buffer_full"):
                hint += "；" + _LOG_BUFFER_FULL_HINT
            out["hint"] = hint
    shot_tag = action.get("shot")
    if shot_tag:
        ok_s, payload = _env_capture_shot(shot_tag)
        out["shot"] = payload
    return out


async def _env_ui_click(b, action):
    selector = action.get("target")
    out = {"ok": False, "type": "ui_click", "selector": selector}
    try:
        matches, ferr = await _env_ui_find_matches(b, selector)
    except Exception as exc:
        out.update({
            "stage": "ui_find", "error_kind": "action_ui_click_failed",
            "error": "查找 UI 节点失败: %s: %s" % (type(exc).__name__, str(exc)[:240]),
            "hint": "确认 UI 已显示且 fgui 通道可用；selector 可用 name:/text:/cls:/id:/path:",
        })
        return out
    if ferr or not matches:
        out.update({
            "stage": "ui_find", "error_kind": "action_ui_not_found",
            "error": ferr or ("未找到匹配的 UI 节点: %r" % (selector,)),
            "hint": "先用 modgen ui tree 或 fgui find 看节点名/文本；selector 支持 name:/text:/cls:/id:/path:",
        })
        return out
    m = sorted(matches, key=_env_ui_match_score, reverse=True)[0]
    out["matched"] = {k: m.get(k) for k in (
        "ref", "path", "name", "cls", "text", "rect", "click_ref", "click_path", "click_target") if m.get(k) is not None}
    out["matched_count"] = len(matches)
    tgt = _env_ui_pick_target(m)
    out["click_target"] = tgt
    if not (tgt.get("ref") or tgt.get("path")):
        out.update({
            "stage": "ui_find", "error_kind": "action_ui_not_found",
            "error": "UI 节点缺少可点击的 ref/path: %r" % (selector,),
            "hint": "刷新 fgui snapshot/find 后重试",
        })
        return out
    if action.get("expect_log"):
        cleared, cerr = await _env_clear_debug_logs(b)
        out["logs_cleared"] = cleared
        if not cleared:
            out["logs_clear_error"] = cerr
    try:
        kw = {"action": "act", "op": "click", "target": tgt}
        if action.get("confirm"):
            kw["confirm"] = True
        ar = await b.fgui(**kw)
    except ToolError as exc:
        if "CONFIRM_REQUIRED" in str(exc):
            out.update({
                "stage": "ui_click", "error_kind": "action_ui_confirm_required",
                "error": "该 UI 节点受保护，需要显式 confirm:true",
                "hint": "确认可以操作该按钮后，在步骤里加 \"confirm\": true",
                "ui_result": {"raw": str(exc)[:300], "code": getattr(exc, "code", None)},
            })
            return out
        out.update({
            "stage": "ui_click", "error_kind": "action_ui_click_failed",
            "error": "fgui 点击失败: %s: %s" % (type(exc).__name__, str(exc)[:240]),
            "hint": "确认节点仍可见且未被新弹窗遮挡；必要时加 confirm:true 或重新 find",
        })
        return out
    except Exception as exc:
        out.update({
            "stage": "ui_click", "error_kind": "action_ui_click_failed",
            "error": "fgui 点击失败: %s: %s" % (type(exc).__name__, str(exc)[:240]),
            "hint": "确认节点仍可见且未被新弹窗遮挡；必要时加 confirm:true 或重新 find",
        })
        return out
    out["ui_result"] = ar if isinstance(ar, dict) else {"raw": str(ar)[:300]}
    if isinstance(ar, dict):
        ar_err = ar.get("error")
        ar_err_code = ar_err.get("code") if isinstance(ar_err, dict) else None
        if ar.get("confirm_required") or ar_err_code == "CONFIRM_REQUIRED" or "CONFIRM_REQUIRED" in str(ar_err or ""):
            out.update({
                "stage": "ui_click", "error_kind": "action_ui_confirm_required",
                "error": "该 UI 节点受保护，需要显式 confirm:true",
                "hint": "确认可以操作该按钮后，在步骤里加 \"confirm\": true",
            })
            return out
        if ar.get("success") is False or ar.get("error"):
            err = ar.get("error")
            if isinstance(err, dict):
                err = err.get("message") or err.get("code") or str(err)
            out.update({
                "stage": "ui_click", "error_kind": "action_ui_click_failed",
                "error": str(err or ar.get("result") or "fgui act 返回失败")[:300],
                "hint": "节点 ref 可能已过期，重跑动作让 find 重新取 ref；确认 UI 仍在前台",
            })
            return out
    out["ok"] = True
    return out


async def _env_use_item(b, action, outer_world=None):
    item = action.get("item")
    count = int(action.get("count") or 1)
    verify = bool(action.get("verify", True))
    out = {"ok": False, "type": "use_item", "item": item, "count": count, "verify": verify}
    baseline_count = None
    before_count = None
    if item is not None:
        baseline_count, _base_err = await _env_item_count(b, item)
        out["item_count_baseline"] = baseline_count
        code = (
            'local P = Player\n'
            'if not P then return "ERR: Player nil" end\n'
            'local u = P:GetHostUin()\n'
            'if u == nil then return "ERR: no host uin" end\n'
            'local ok, ret = pcall(function() return Backpack:AddItem(u, %s, %s) end)\n'
            'return "ADD ok=" .. tostring(ok) .. " ret=" .. tostring(ret)\n'
        ) % (lua_lit(item), lua_lit(count))
        try:
            rr = await b.ugc(code, name="env_use_item_give")
        except Exception as exc:
            out.update({
                "stage": "give", "error_kind": "action_use_item_give_failed",
                "error": "给快捷栏添加物品失败: %s: %s" % (type(exc).__name__, str(exc)[:240]),
                "hint": "确认玩家在试玩且 UGC 通道可用；item 用 itemdef 数字 id（如 13400）或可解析物品名",
            })
            return out
        returns = (rr or {}).get("returns") or []
        detail = str(returns[0]) if returns else ""
        out["give_detail"] = detail[:300]
        ret_m = re.search(r"ret=(-?\d+)", detail)
        ret_val = int(ret_m.group(1)) if ret_m else None
        if "ERR" in detail or "ok=false" in detail.lower() or (ret_val is not None and ret_val <= 0):
            out.update({
                "stage": "give", "error_kind": "action_use_item_give_failed",
                "error": "Backpack:AddItem 失败: %s" % detail[:240],
                "hint": "检查 item id/名称是否正确、背包是否还有空位",
            })
            return out
        out["gave_item"] = {"item": item, "count": count}
        if ret_val is not None:
            out["gave_item"]["added"] = ret_val
        await asyncio.sleep(0.4)
        before_count, count_err = await _env_item_count(b, item)
        out["item_count_before"] = before_count
        if count_err:
            out["item_count_error"] = count_err
        if (baseline_count is not None and before_count is not None
                and before_count <= baseline_count):
            # 当前游戏版本 AddItem 偶发返回成功但未真正入包；尝试写入快捷栏空格兜底
            slot, place_err = await _env_shortcut_place_item(b, item, count)
            if slot is not None:
                out["give_fallback"] = {"mode": "set_grid_item", "slot": slot}
                await asyncio.sleep(0.4)
                before_count2, count_err3 = await _env_item_count(b, item)
                out["item_count_before"] = before_count2
                if count_err3 and not out.get("item_count_error"):
                    out["item_count_error"] = count_err3
                before_count = before_count2
            else:
                out["give_fallback_error"] = place_err
        if (baseline_count is not None and before_count is not None
                and before_count <= baseline_count):
            out.update({
                "stage": "give", "error_kind": "action_use_item_give_failed",
                "error": "背包物品数量没有增加（当前 %d → %d）" % (
                    baseline_count, before_count),
                "hint": "快捷栏可能已满或该物品无法加入；先腾出快捷栏空格，或检查 item id",
            })
            return out
    else:
        out["item_count_before"] = None
        out["item_count_error"] = "未声明 item，跳过物品数量对比"
    before_ids = await _env_area_creature_ids(b, outer_world)
    out["area_creatures_before"] = None if before_ids is None else len(before_ids)
    expects = list(action.get("expect_log") or [])
    if expects:
        cleared, cerr = await _env_clear_debug_logs(b)
        out["logs_cleared"] = cleared
        if not cleared:
            out["logs_clear_error"] = cerr
    btn = action.get("button") or "right"
    cx, cy = CENTER_DESIGN
    cargv = ["click", str(int(cx)), str(int(cy)), "--allow-captured"]
    if btn == "right":
        cargv.append("--right")
    okc, oc = _mwctl(*cargv, quiet=True)
    out["clicked"] = bool(okc)
    out["click_detail"] = (oc or "")[:200]
    out["button"] = btn
    if not okc:
        out.update({
            "stage": "click", "error_kind": "action_use_item_click_failed",
            "error": "mwctl 使用道具点击失败: %s" % (oc or "")[:200],
            "hint": "确认游戏在试玩·准星捕获态（mwctl info）；vdesk 在运行",
        })
        return out
    await _env_after_input(b, action, out)
    pre_failed = bool(out.get("error_kind"))
    # 使用后快照：对比消耗与新生成生物；spawned_objids 同时交给运行时登记清理
    if item is not None:
        after_count, count_err2 = await _env_item_count(b, item)
        out["item_count_after"] = after_count
        if count_err2 and not out.get("item_count_error"):
            out["item_count_error"] = count_err2
        if before_count is not None and after_count is not None:
            out["consumed"] = max(0, before_count - after_count)
        else:
            out["consumed"] = None
    else:
        out["item_count_after"] = None
        out["consumed"] = None
    after_ids = await _env_area_creature_ids(b, outer_world)
    out["area_creatures_after"] = None if after_ids is None else len(after_ids)
    if before_ids is not None and after_ids is not None:
        before_set = set(before_ids)
        new_ids = [oid for oid in after_ids if oid not in before_set]
        out["spawned"] = len(new_ids)
        out["spawned_objids"] = new_ids
    else:
        if before_ids is None or after_ids is None:
            out["spawned"] = None
        out["spawned_objids"] = []
    consumed = out.get("consumed")
    spawned = out.get("spawned")
    if (consumed is not None and consumed > 0) or (spawned is not None and spawned > 0):
        out["verified"] = True
    elif consumed is not None or spawned is not None:
        out["verified"] = False
    else:
        out["verified"] = None
    if pre_failed:
        out["ok"] = False
        return out
    if verify and out.get("verified") is not True:
        if out.get("verified") is False:
            out.update({
                "stage": "verify",
                "error_kind": "action_use_item_no_effect",
                "error": "右键使用已完成，但既没有消耗物品也没有检测到新生成的生物",
                "hint": ("确认准星对准可放置/可使用目标、item/count 正确且 wait 足够；"
                         "若只想验证日志或自定义效果，给该步骤加 \"verify\": false"),
            })
        else:
            out.update({
                "stage": "verify",
                "error_kind": "action_use_item_unverifiable",
                "error": "右键使用已完成，但无法读取物品数量或环境内生物快照，不能确认是否产生效果",
                "hint": "确认 item 可查询、环境外包盒有效且 UGC 可用；或给该步骤加 \"verify\": false 跳过校验",
            })
        return out
    out["ok"] = True
    return out


async def _env_expect_log(b, action):
    expects = list(action.get("expect_log") or [])
    timeout_s = float(action.get("timeout") or 8.0)
    out = {"ok": False, "type": "expect_log", "expect_log": expects, "timeout": timeout_s}
    if not expects:
        out.update({
            "stage": "resolve", "error_kind": "action_args",
            "error": "expect_log 动作没有声明 expect_log 模式",
            "hint": "给 expect_log 步骤加 expect_log: \"关键字\" 或数组",
        })
        return out
    poll = await _env_poll_logs(b, expects, timeout_s)
    out["attempts"] = poll.pop("attempts", None)
    p_err = poll.pop("error", None)
    out.update(poll)
    if p_err:
        out.update({
            "stage": "log", "error_kind": "action_log_read_failed",
            "error": p_err, "hint": "确认游戏里调试日志「全量监控」开着",
        })
        return out
    if poll.get("missing_logs"):
        hint = "确认日志「全量监控」开着；若日志已被覆盖/超过缓冲，可缩短流水线或拆开断言"
        if poll.get("buffer_full"):
            hint += "；" + _LOG_BUFFER_FULL_HINT
        out.update({
            "stage": "expect-log", "error_kind": "action_expect_log",
            "error": "没在调试日志里找到: %s" % " | ".join(poll["missing_logs"]),
            "hint": hint,
        })
        return out
    out["ok"] = True
    return out


async def _env_action_executor(ctx):
    """测试环境动作层执行器（v1.12.0 多步流水线的单步执行）。

    支持：
    - click / spawn_egg：复用 world click-block（click 可带 wait/expect_log/shot）
    - ui_click：fgui find + act simulateClick（可带 wait/expect_log/shot）
    - use_item：可选 Backpack:AddItem 后右键使用当前手持物品（可带 wait/expect_log/shot）；
      v1.14.1 默认校验物品消耗数量与环境外包盒新生成生物差集，可设 verify:false 关闭
    - wait / expect_log / shot：独立步骤
    """
    action = ctx.get("action") or {}
    typ = action.get("type")

    if typ == "wait":
        wait_s = max(0.0, float(action.get("wait") if action.get("wait") is not None else 0.5))
        if wait_s:
            await asyncio.sleep(wait_s)
        return {
            "ok": True, "executed": True, "type": "wait", "action_type": "wait",
            "waited": wait_s,
        }

    if typ == "shot":
        tag = action.get("shot")
        if not tag:
            return {
                "ok": False, "executed": True, "type": "shot", "stage": "resolve",
                "error_kind": "action_args", "error": "shot 动作没有声明 shot 标签",
                "hint": "给 shot 步骤加 \"shot\": \"标签名\"",
            }
        ok_s, payload = _env_capture_shot(tag)
        if not ok_s:
            return {
                "ok": False, "executed": True, "type": "shot", "action_type": "shot",
                "stage": "shot", "error_kind": "action_shot_failed",
                "error": "截图失败: %s" % (payload.get("error") or tag),
                "hint": "确认 mwctl snap 可用且游戏在试玩/前台",
                "shot": payload,
            }
        return {
            "ok": True, "executed": True, "type": "shot", "action_type": "shot",
            "shot_tag": tag, "shot": payload,
        }

    if typ not in ("click", "spawn_egg", "ui_click", "use_item", "expect_log"):
        return {
            "ok": False, "type": str(typ), "stage": "resolve", "error_kind": "action_unsupported",
            "error": "不支持的 env 动作类型: %r" % (typ,),
            "hint": "支持 click / ui_click / spawn_egg / use_item / wait / expect_log / shot",
        }

    target = None
    btn = None
    if typ == "click":
        target = action.get("click_world")
        if not target:
            return {
                "ok": False, "type": typ, "stage": "resolve", "error_kind": "action_target_unresolved",
                "error": "click 动作没有解析出世界坐标（click_world 为空，status=%s）" % action.get("status"),
                "hint": "目标方块可能被清空/覆盖或声明为 pending_manual；用 modgen env show <ref> 查看 objects，或调整对象位置/方块",
            }
        btn = action.get("button")
    elif typ == "spawn_egg":
        target = action.get("spawn_egg_target_world")
        if not target:
            p = ctx.get("player") or {}
            st = p.get("station_world")
            if isinstance(st, (list, tuple)) and len(st) == 3:
                target = [int(st[0]), int(st[1]) - 1, int(st[2])]
        if not target:
            return {
                "ok": False, "type": typ, "stage": "resolve", "error_kind": "action_target_unresolved",
                "error": "spawn_egg 动作没有解析出可点击的地板格坐标",
                "hint": "检查 player.station_world 或 spawn_egg_pad；也可显式声明 spawn_egg_pad",
            }
        btn = action.get("button") or "right"
    elif typ == "ui_click":
        if not action.get("target"):
            return {
                "ok": False, "type": typ, "stage": "resolve", "error_kind": "action_args",
                "error": "ui_click 动作缺少 target（UI 选择器）",
                "hint": "target 写节点名，或 name:/text:/cls:/id:/path: 前缀选择器",
            }
    elif typ == "expect_log":
        if not action.get("expect_log"):
            return {
                "ok": False, "type": typ, "stage": "resolve", "error_kind": "action_args",
                "error": "expect_log 动作缺少 expect_log 模式",
                "hint": "给 expect_log 步骤加 expect_log: \"关键字\" 或数组",
            }

    if target is not None:
        target = [int(target[0]), int(target[1]), int(target[2])]
    try:
        async with streamablehttp_client(URL) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                b = Bridge(session)
                if typ == "ui_click":
                    out = await _env_ui_click(b, action)
                    if out.get("ok"):
                        await _env_after_input(b, action, out)
                elif typ == "use_item":
                    out = await _env_use_item(b, action, outer_world=ctx.get("outer_world"))
                elif typ == "expect_log":
                    out = await _env_expect_log(b, action)
                else:
                    wait_s = action.get("wait")
                    if wait_s is None:
                        wait_s = 1.0 if typ == "spawn_egg" else 0.8
                    ns = argparse.Namespace(
                        cmd="world", coords=target, coordinates=target, target=target,
                        no_aim=False, dry_run=False,
                        rounds=8, deg_per_px=0.165, steps=8, max_step=160, settle=0.35,
                        move_to=None, stand_offset=None,
                        button=btn, safe=False, allow_vdesk_left=False,
                        wait=float(wait_s), expect_log=list(action.get("expect_log") or []),
                        shot=action.get("shot"),
                    )
                    before_ids = None
                    if typ == "spawn_egg":
                        before_ids = await _env_area_creature_ids(b, ctx.get("outer_world"))
                    res = await cmd_world_click_block(b, ns)
                    out = dict(res)
                    if typ == "spawn_egg" and out.get("ok"):
                        after_ids = await _env_area_creature_ids(b, ctx.get("outer_world"))
                        if before_ids is not None and after_ids is not None:
                            before_set = set(before_ids)
                            new_ids = [oid for oid in after_ids if oid not in before_set]
                            out["spawned_objids"] = new_ids
                            out["area_creatures_before"] = len(before_ids)
                            out["area_creatures_after"] = len(after_ids)
                            if not new_ids:
                                out["ok"] = False
                                out["stage"] = "verify"
                                out["error_kind"] = "action_spawn_egg_no_creature"
                                out["error"] = "右键点击已完成，但环境外包盒内没有检测到新生成的生物"
                                out["hint"] = ("确认快捷栏当前手持生物蛋（不是空手）、落点是可放置方块且 action.wait 足够；"
                                               "环境保持 active，换好物品后可用 modgen env act 重跑")
                            else:
                                out.pop("error", None)
                                out.pop("hint", None)
                                out.pop("stage", None)
                        else:
                            out.setdefault("warnings", []).append(
                                "未能读取环境内生物快照，spawn_egg 仅确认点击完成，未验证是否生成生物")
    except Exception as exc:
        return {
            "ok": False, "type": typ, "stage": "connect", "error_kind": "action_channel_failed",
            "error": "动作执行通道失败: %s: %s" % (type(exc).__name__, str(exc)[:240]),
            "hint": "确认游戏已开试玩/准星捕获、vdesk 与 mwrc MCP 在运行；环境仍保持 active，可用 modgen env act 重跑",
        }
    out["action_type"] = typ
    if target is not None:
        out["target_world"] = target
    out["executed"] = True
    if not out.get("ok") and not out.get("error_kind"):
        out["error_kind"] = "action_%s" % str(out.get("stage") or "failed").replace("-", "_")
    return out


async def main(argv):
    if argv and argv[0] == "world" and "-h" not in argv and "--help" not in argv:
        _ensure_actlog_viewer()   # P1-1：悬浮窗在主桌面（本进程所在会话）拉起，别在 vdesk 子会话里弹
        rc = _vdesk_forward_world(argv)
        if rc is not None:
            return rc
    ap = build_parser()
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help()
        return 0

    # base 是底座入口：manifest/selftest 完全离线，session 只读会话信息；不要求 mwrc/owid/vdesk
    if args.cmd == "base":
        from mwce_base.cli import cmd_base
        out = await cmd_base(args, session_info_fn=session_info)
        if getattr(args, "out", None):
            write_text(args.out, json.dumps(out, ensure_ascii=False, indent=2))
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if isinstance(out, dict) and out.get("ok") else 1

    # env 是测试环境入口：离线命令不碰游戏；运行时命令经 GameSession 通道执行
    if args.cmd == "env":
        from mwce_testenv.cli import cmd_env_async
        out = await cmd_env_async(args, action_executor=_env_action_executor)
        if getattr(args, "out", None):
            write_text(args.out, json.dumps(out, ensure_ascii=False, indent=2))
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if isinstance(out, dict) and out.get("ok") else 1

    # trigger 的离线子命令（blocks/validate）不需要连 mwrc
    if args.cmd == "trigger" and (
        getattr(args, "trigger_cmd", None) in ("blocks", "validate")
        or (getattr(args, "trigger_cmd", None) is None and not getattr(args, "spec", None))
    ):
        if getattr(args, "trigger_cmd", None) is None and not getattr(args, "spec", None):
            out = {"ok": False, "error_kind": "spec_required",
                   "error": "缺少 --spec spec.json（用法：modgen trigger apply --spec spec.json）"}
        else:
            out = cmd_trigger_offline(args)
        if getattr(args, "out", None):
            write_text(args.out, json.dumps(out, ensure_ascii=False, indent=2))
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if isinstance(out, dict) and out.get("ok") else 1

    # owid 必填校验（这些子命令都要带 --owid；没配置就给出明确指引，别把 0 传给游戏）
    need_owid = (args.cmd in ("run", "closed-loop", "heal", "texture")
                 or (args.cmd == "prefab" and getattr(args, "action", None) in ("list", "tree", "create", "materials"))
                 or (args.cmd == "modpack" and getattr(args, "mp_cmd", None) == "create"))
    if need_owid and not getattr(args, "owid", 0):
        log(OWID_HINT)
        return 1

    # 会话 / vdesk 降级保护（P0-4 / P2-18）：不许静默地在 Console 会话里抢鼠标
    si = None
    try:
        si = session_info()
    except Exception:
        si = None
    if si and si.get("downgraded"):
        sys.stderr.write(session_warning_text(si) + "\n")
        sys.stderr.flush()
        if _require_vdesk():
            out = {"ok": False,
                   "error": "已启用「必须走 vdesk」（MWCE_REQUIRE_VDESK=1 或 config.local.json \"vdesk\": true）：拒绝在 Console 会话直接操作游戏 —— 请先修好 vdesk（vdesk.py status → start）",
                   "session": si.get("session"), "vdesk": False, "game_sessions": si.get("game_sessions")}
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 1

    _ensure_actlog_viewer()
    t0 = time.time()
    try:
        from actlog import log as _actlog
    except Exception:
        _actlog = None
    try:
        from actlog_zh import zh_for_modgen as _zh_modgen, zh_for_exception as _zh_exc
    except Exception:
        _zh_modgen = None
        _zh_exc = None

    try:
        offline_wb = (args.cmd == "workbench" and
                      (getattr(args, "action", None) in ("list", "show") or getattr(args, "dry_run", False)))
        offline_tp = (args.cmd == "testparams" and getattr(args, "dry_run", False))
        if offline_wb:
            out = await cmd_workbench(None, args)
        elif offline_tp:
            out = await cmd_testparams(None, args)
        elif args.cmd == "world":
            if not getattr(args, "world_cmd", None):
                ap.print_help()
                return 0
            if args.world_cmd in ("aim", "click-block", "stand"):
                # v1.2.0：aim / click-block 走 11460 的 MCP（exec_lua ugc 读实况 + read_debug_log），不用 minidive
                async with streamablehttp_client(URL) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        b = Bridge(session)
                        if args.world_cmd == "aim":
                            out = await cmd_world_aim(b, args)
                        elif args.world_cmd == "stand":
                            out = await cmd_world_stand(b, args)
                        else:
                            out = await cmd_world_click_block(b, args)
            elif args.world_cmd == "id-map":
                # v1.8.0：id-map 只需 mwrc（list_prefabs + ModPackEditorMgr:GetAllocatedId）
                out = await _with_bridge(lambda bb: cmd_world_id_map(bb, args))
            else:
                # minidive 通道：不连 11460，直接开 minidive 的 stdio MCP 会话
                from minidive_link import open_minidive
                async with open_minidive() as md:
                    out = await cmd_world(md, args)
        else:
            async with streamablehttp_client(URL) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    b = Bridge(session)

                    if args.cmd == "state":
                        out = await cmd_state(b, args)
                    elif args.cmd == "logs":
                        out = await cmd_logs(b, args)
                    elif args.cmd == "chat":
                        out = await cmd_chat(b, args)
                    elif args.cmd == "testenv":
                        out = await cmd_testenv(b, args)
                    elif args.cmd == "workbench":
                        out = await cmd_workbench(b, args)
                    elif args.cmd == "testparams":
                        out = await cmd_testparams(b, args)
                    elif args.cmd == "list":
                        out = await cmd_list(b, args)
                    elif args.cmd == "check":
                        out = await cmd_check(b, args)
                    elif args.cmd in ("run", "closed-loop"):
                        out = await cmd_run(b, args)
                    elif args.cmd == "play":
                        out = await cmd_play(b, args)
                    elif args.cmd == "heal":
                        out = await cmd_heal(b, args)
                    elif args.cmd == "delete":
                        out = await cmd_delete(b, args)
                    elif args.cmd == "attach":
                        out = await cmd_attach(b, args)
                    elif args.cmd == "cleanup":
                        out = await cmd_cleanup(b, args)
                    elif args.cmd == "trigger":
                        out = await cmd_trigger(b, args)
                    elif args.cmd == "blueprint":
                        out = await cmd_blueprint(b, args)
                    elif args.cmd == "prefab":
                        out = await cmd_prefab(b, args)
                    elif args.cmd == "shot":
                        out = await cmd_shot(b, args)
                    elif args.cmd == "texture":
                        out = await cmd_texture(b, args)
                    elif args.cmd == "modpack":
                        out = await cmd_modpack(b, args)
                    elif args.cmd == "ui":
                        out = await cmd_ui(b, args)
                    elif args.cmd == "ui-script":
                        args.ui_cmd = "ui-script"
                        out = await cmd_ui(b, args)
                    else:
                        ap.print_help()
                        return 0
    except Exception as e:
        if _is_connect_failure(e):
            out = _not_connected_result(e)
            if _actlog:
                try:
                    _actlog("modgen", argv, summary="mwrc 连接失败（游戏未注入）",
                            ok=False, ms=int((time.time() - t0) * 1000), cmd=_modgen_cmd(args),
                            detail=out, zh={"title": "mwrc 连接失败（游戏未注入）"})
                except Exception:
                    pass
        else:
            if _actlog:
                zhv = None
                if _zh_exc:
                    try:
                        zhv = _zh_exc(args, e)
                    except Exception:
                        zhv = None
                _actlog("modgen", argv, summary=((zhv or {}).get("title") or ("异常: %s: %s" % (type(e).__name__, str(e)[:200]))),
                        ok=False, ms=int((time.time() - t0) * 1000), cmd=_modgen_cmd(args),
                        detail={"error": repr(e)}, zh=zhv)
            # v1.8.0（P0-1）：非连接异常也统一返回结构化 JSON，不再把整屏 Python traceback 抛给调用方
            stage = (_modgen_cmd(args) or "modgen").replace(" ", "_")
            out = {"ok": False, "error_kind": "internal_error", "stage": stage,
                   "error": "%s: %s" % (type(e).__name__, str(e)[:500]),
                   "hint": ("这是命令内部异常（非连接失败）；已保留结构化输出，"
                            "可加 `--out` 存盘并把 error/stage 发给开发排查；"
                            "设置 MWCE_DEBUG=1 可在 stderr 看 traceback")}
            if os.environ.get("MWCE_DEBUG") == "1":
                import traceback
                traceback.print_exc()

    if isinstance(out, dict) and si:
        out.setdefault("session", si.get("session"))
        out.setdefault("caller_session", si.get("caller_session"))
        out.setdefault("vdesk", bool(si.get("vdesk")))
        out.setdefault("game_session", si.get("game_session"))
        if si.get("downgraded"):
            out.setdefault("session_warning",
                           "正在 Console 会话(session %s)直接操作游戏，未走 vdesk（会抢鼠标/焦点）" % si.get("session"))

    if _actlog:
        try:
            okv = out.get("ok") if isinstance(out, dict) and "ok" in out else (True if isinstance(out, dict) else None)
            zhv = None
            if _zh_modgen:
                try:
                    zhv = _zh_modgen(args, out)
                except Exception:
                    zhv = None
            _actlog("modgen", argv, summary=_modgen_summary(args, out), ok=okv,
                    ms=int((time.time() - t0) * 1000), cmd=_modgen_cmd(args), detail=out, zh=zhv)
        except Exception:
            pass

    if getattr(args, "out", None):
        write_text(args.out, json.dumps(out, ensure_ascii=False, indent=2))
    print(json.dumps(out, ensure_ascii=False, indent=2))

    # exit code
    if isinstance(out, dict) and out.get("error_kind") in ("not_connected", "internal_error"):
        return 1
    if args.cmd in ("run", "closed-loop", "play", "heal", "trigger", "blueprint", "prefab", "shot", "world", "texture", "modpack", "ui", "ui-script", "chat", "testenv", "workbench", "testparams"):
        if isinstance(out, dict) and out.get("ok"):
            return 0
        if isinstance(out, dict) and out.get("need_fix"):
            return 2
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))