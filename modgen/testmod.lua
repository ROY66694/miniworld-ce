-- modgen/testmod.lua — MWCE 1.14.0 「mwtest」测试模组（调试控制台）
-- 作用：在试玩态给 AI/工具一条「聊天框 → 测试模组 → 调试日志」的双向通道，
--       并提供常用测试环境命令（时间/天气/刷怪锁/空降平台/放方块/填方块/查询/参数覆盖/状态回读）。
--
-- 聊天契约（wire format，数字全部用字母代替，绕开游戏对数字的敏感拦截）：
--   请求（玩家聊天框）：  mw <seq> <cmd> [args...]
--       seq 与数字参数用 alpha 编码：0=a 1=b 2=c 3=d 4=e 5=f 6=g 7=h 8=i 9=j  -=k .=l
--   应答（脚本 print → 调试日志，工具用 read_debug_log 抓取）：
--       [MWTEST] RSP <seq> OK <k>=~<v> ...      （~ 前缀 = alpha 编码的数值）
--       [MWTEST] RSP <seq> ERR <msg>
--   事件（点击方块 / 用道具 / 放方块 / UI 按钮 …）：
--       [MWTEST] EV <EventName> <k>=~<number>|<k>=<string> ...
--   注（2027-01-01 实测）：UIButtonClick/UIBtnClick 只有「官方界面脚本」（UI 编辑器「脚本」按钮建的
--       ScriptDev）里 AddTriggerEvent 才会收到；世界脚本里注册不触发（见 NOTES ㉗ ⑥ 补测）。
--
-- 命令：
--   ping                     回读 位置/小时/昼夜/天气/准星方块
--   time <h>                 设小时（0-23）
--   weather <id>             设玩家所在生物群系组的天气（实测合法 id 1..6；1=默认晴）
--   moblock on|off           锁刷怪：把所有群组刷怪权重清零 / 还原
--   tp <x> <y> <z>           传送玩家
--   sky [size] [alt] [block] 在玩家当前 x/z 上空 alt 处造 size×size 平台并传送上去（默认 5 / 150；已有同种平台则复用并返回 reused）
--                            block: auto（默认，沿用脚下方块，空则草方块 100）| grass(100) | brown(101) | 数字 id
--   echo <token>             原样回显（验通道）
--   block <x> <y> <z>        查询方块 id
--   place <block> <x> <y> <z> 放一个方块并回读（was=原 id, now=放后 id）
--   fill <block> <x1> <y1> <z1> <x2> <y2> <z2>  批量填方块（闭区间，体积上限 512）
--   param set <k> <v> | get <k> | list | clear   测试参数注册表（TEST_PARAMS 覆盖记录）

local Script = {}

local DEC = { a = "0", b = "1", c = "2", d = "3", e = "4", f = "5", g = "6", h = "7", i = "8", j = "9", k = "-", l = "." }
local DIG = { ["0"] = "a", ["1"] = "b", ["2"] = "c", ["3"] = "d", ["4"] = "e", ["5"] = "f", ["6"] = "g", ["7"] = "h", ["8"] = "i", ["9"] = "j" }

local mobBackup = nil
local testParams = {}

local function enc(v)
  local s = tostring(v)
  s = s:gsub("%d", function(d) return DIG[d] end)
  s = s:gsub("%.", "l")
  s = s:gsub("%-", "k")
  return s
end

local function dec(tok)
  return (tostring(tok):gsub("[a-l]", DEC))
end

local function deepcopy(v)
  if type(v) ~= "table" then return v end
  local r = {}
  for k, vv in pairs(v) do r[k] = deepcopy(vv) end
  return r
end

local function split_args(rest)
  local t = {}
  for tok in tostring(rest or ""):gmatch("%S+") do t[#t + 1] = tok end
  return t
end

local function logline(s)
  print(s)
end

-- ---------------------------------------------------------------------------
-- 事件：把标量字段打成一行 k=v（number 用 ~ 编码）
-- ---------------------------------------------------------------------------
local function on_generic(name)
  return function(self, event)
    local parts = {}
    if type(event) == "table" then
      for k, v in pairs(event) do
        local tv = type(v)
        if tv == "number" then
          parts[#parts + 1] = tostring(k) .. "=~" .. enc(v)
        elseif tv == "string" then
          parts[#parts + 1] = tostring(k) .. "=" .. v
        elseif tv == "boolean" then
          parts[#parts + 1] = tostring(k) .. "=" .. tostring(v)
        end
      end
    end
    table.sort(parts)
    logline("[MWTEST] EV " .. name .. " " .. table.concat(parts, " "))
  end
end

-- ---------------------------------------------------------------------------
-- 命令实现
-- ---------------------------------------------------------------------------
local function resolve_sky_block(token, cx, y, cz)
  local t = tostring(token or "auto")
  local named = { auto = true, grass = 100, brown = 101 }
  if t == "grass" or t == "brown" then return named[t], t end
  if t ~= "auto" and t ~= "" then
    local n = tonumber(t)
    if not n then n = tonumber(dec(t)) end
    if n and n > 0 then return math.floor(n), "id" end
  end
  local cur = Block:GetBlockID(cx, math.floor(y) - 1, cz)
  if type(cur) == "number" and cur ~= 0 then return cur, "ground" end
  return 100, "fallback"
end

local function build_sky(size, alt, blocktok)
  local u = Player:GetHostUin()
  local x, y, z = Actor:GetPosition(u)
  local cx, cz = math.floor(x), math.floor(z)
  size = tonumber(size) or 5
  if size < 3 then size = 3 end
  if size > 15 then size = 15 end
  if size % 2 == 0 then size = size + 1 end
  alt = tonumber(alt) or 150
  local top = math.floor(alt)
  local py = top - 1
  local r = (size - 1) / 2
  local groundId, block_src = resolve_sky_block(blocktok, cx, y, cz)
  local placed, skipped, reused = 0, 0, 0
  for dx = -r, r do
    for dz = -r, r do
      local bx, bz = cx + dx, cz + dz
      if Block:IsAirBlock(bx, py, bz) then
        Block:PlaceBlock(groundId, bx, py, bz)
        if Block:GetBlockID(bx, py, bz) == groundId then
          placed = placed + 1
        else
          skipped = skipped + 1
        end
      else
        if Block:GetBlockID(bx, py, bz) == groundId then reused = reused + 1 end
        skipped = skipped + 1
      end
    end
  end
  local ok = Actor:SetPosition(u, cx, top, cz)
  return "tp=" .. tostring(ok) .. " pos=~" .. enc(cx) .. "," .. enc(top) .. "," .. enc(cz)
    .. " placed=~" .. enc(placed) .. " skipped=~" .. enc(skipped) .. " reused=~" .. enc(reused) .. " size=~" .. enc(size)
    .. " block=~" .. enc(groundId) .. " block_src=" .. tostring(block_src)
end

local function lock_mobs(on)
  if on then
    local cur = World:GetWorldCreateMobRule()
    if mobBackup == nil then mobBackup = deepcopy(cur) end
    local mod = deepcopy(cur)
    local n, g = 0, 0
    for _, glist in pairs(mod) do
      g = g + 1
      if type(glist) == "table" then
        for _, it in pairs(glist) do
          if type(it) == "table" and it.weight ~= nil then
            it.weight = 0
            n = n + 1
          end
        end
      end
    end
    local ok = World:SetWorldCreateMobRule(mod)
    return "ok=" .. tostring(ok) .. " locked=true groups=~" .. enc(g) .. " zeroed=~" .. enc(n)
  else
    if mobBackup == nil then
      return "ok=false locked=false msg=no_backup"
    end
    local ok = World:SetWorldCreateMobRule(mobBackup)
    mobBackup = nil
    return "ok=" .. tostring(ok) .. " locked=false restored=true"
  end
end

local function run_cmd(cmd, args, rest)
  local u = Player:GetHostUin()
  if cmd == "ping" then
    local x, y, z = Actor:GetPosition(u)
    local ax, ay, az = Player:GetAimPos(u)
    local g = World:GetBiomeGroup(math.floor(x), math.floor(z))
    local payload = "pos=~" .. enc(string.format("%.1f", x)) .. "," .. enc(y) .. "," .. enc(string.format("%.1f", z))
      .. " hours=~" .. enc(World:GetHours())
      .. " daytime=" .. tostring(World:IsDaytime())
      .. " biomegroup=~" .. enc(g)
      .. " weather=~" .. enc(World:GetGroupWeather(g))
      .. " aim=" .. (ax and ("~" .. enc(ax) .. "," .. enc(ay) .. "," .. enc(az)) or "none")
    return payload
  elseif cmd == "time" then
    local h = tonumber(dec(args[1] or ""))
    if not h then return nil, "bad_arg" end
    local ok = World:SetHours(h)
    return "ok=" .. tostring(ok) .. " hours=~" .. enc(World:GetHours()) .. " daytime=" .. tostring(World:IsDaytime())
  elseif cmd == "weather" then
    local id = tonumber(dec(args[1] or ""))
    if not id then return nil, "bad_arg" end
    local x, _, z = Actor:GetPosition(u)
    local g = World:GetBiomeGroup(math.floor(x), math.floor(z))
    local old = World:GetGroupWeather(g)
    local ok = World:SetGroupWeather(g, id)
    return "ok=" .. tostring(ok) .. " group=~" .. enc(g) .. " old=~" .. enc(old) .. " now=~" .. enc(World:GetGroupWeather(g))
  elseif cmd == "moblock" then
    local on = (args[1] == "on")
    if args[1] ~= "on" and args[1] ~= "off" then return nil, "bad_arg" end
    return lock_mobs(on)
  elseif cmd == "tp" then
    local x = tonumber(dec(args[1] or ""))
    local y = tonumber(dec(args[2] or ""))
    local z = tonumber(dec(args[3] or ""))
    if not (x and y and z) then return nil, "bad_arg" end
    local ok = Actor:SetPosition(u, x, y, z)
    local nx, ny, nz = Actor:GetPosition(u)
    return "ok=" .. tostring(ok) .. " pos=~" .. enc(nx) .. "," .. enc(ny) .. "," .. enc(nz)
  elseif cmd == "sky" then
    local size = args[1] and tonumber(dec(args[1])) or 5
    local alt = args[2] and tonumber(dec(args[2])) or 150
    return build_sky(size, alt, args[3])
  elseif cmd == "echo" then
    return "text=" .. tostring(rest or "")
  elseif cmd == "block" then
    local x = tonumber(dec(args[1] or ""))
    local y = tonumber(dec(args[2] or ""))
    local z = tonumber(dec(args[3] or ""))
    if not (x and y and z) then return nil, "bad_arg" end
    local id = Block:GetBlockID(x, y, z)
    return "id=~" .. enc(id) .. " pos=~" .. enc(x) .. "," .. enc(y) .. "," .. enc(z)
  elseif cmd == "place" then
    local bid = tonumber(dec(args[1] or ""))
    local x = tonumber(dec(args[2] or ""))
    local y = tonumber(dec(args[3] or ""))
    local z = tonumber(dec(args[4] or ""))
    if not (bid and x and y and z) then return nil, "bad_arg" end
    local was = Block:GetBlockID(x, y, z)
    local okc, err = pcall(function() Block:PlaceBlock(bid, x, y, z) end)
    local now = Block:GetBlockID(x, y, z)
    local ok = (okc and now == bid) or false
    return "ok=" .. tostring(ok) .. " was=~" .. enc(was) .. " now=~" .. enc(now)
      .. " pos=~" .. enc(x) .. "," .. enc(y) .. "," .. enc(z)
      .. (ok and "" or (" err=" .. tostring(err or "readback_mismatch")))
  elseif cmd == "fill" then
    local bid = tonumber(dec(args[1] or ""))
    local x1 = tonumber(dec(args[2] or "")); local y1 = tonumber(dec(args[3] or "")); local z1 = tonumber(dec(args[4] or ""))
    local x2 = tonumber(dec(args[5] or "")); local y2 = tonumber(dec(args[6] or "")); local z2 = tonumber(dec(args[7] or ""))
    if not (bid and x1 and y1 and z1 and x2 and y2 and z2) then return nil, "bad_arg" end
    local xa, xb = math.min(x1, x2), math.max(x1, x2)
    local ya, yb = math.min(y1, y2), math.max(y1, y2)
    local za, zb = math.min(z1, z2), math.max(z1, z2)
    local total = (xb - xa + 1) * (yb - ya + 1) * (zb - za + 1)
    if total > 512 then return nil, "too_large_" .. tostring(total) .. "_max_512" end
    local placed, failed = 0, 0
    for bx = xa, xb do
      for by = ya, yb do
        for bz = za, zb do
          local okc = pcall(function() Block:PlaceBlock(bid, bx, by, bz) end)
          if okc and Block:GetBlockID(bx, by, bz) == bid then placed = placed + 1 else failed = failed + 1 end
        end
      end
    end
    return "placed=~" .. enc(placed) .. " failed=~" .. enc(failed) .. " total=~" .. enc(total)
  elseif cmd == "param" then
    local sub = args[1] or ""
    if sub == "set" then
      local k, vt = args[2], args[3]
      if not (k and vt) then return nil, "bad_arg" end
      local v = tonumber(dec(vt)) or vt
      local old = testParams[k]
      testParams[k] = v
      local vtxt = type(v) == "number" and ("~" .. enc(v)) or tostring(v)
      return "key=" .. tostring(k) .. " old=" .. (old == nil and "none" or (type(old) == "number" and ("~" .. enc(old)) or tostring(old)))
        .. " value=" .. vtxt
    elseif sub == "get" then
      local k = args[2]
      if not k then return nil, "bad_arg" end
      if testParams[k] == nil then return "key=" .. tostring(k) .. " value=none" end
      local v = testParams[k]
      return "key=" .. tostring(k) .. " value=" .. (type(v) == "number" and ("~" .. enc(v)) or tostring(v))
    elseif sub == "list" then
      local keys, n = {}, 0
      for k in pairs(testParams) do keys[#keys + 1] = tostring(k); n = n + 1 end
      table.sort(keys)
      return "count=~" .. enc(n) .. " keys=" .. (#keys > 0 and table.concat(keys, ",") or "-")
    elseif sub == "clear" then
      local n = 0
      for _ in pairs(testParams) do n = n + 1 end
      testParams = {}
      return "cleared=~" .. enc(n)
    end
    return nil, "bad_arg"
  end
  return nil, "unknown_cmd"
end

local function on_chat(self, event)
  local raw = nil
  if type(event) == "table" then
    raw = event.content
    if raw == nil and type(event.CurEventParam) == "table" then raw = event.CurEventParam.EventString end
    if raw == nil then raw = event.EventString end
  end
  if type(raw) ~= "string" then return end
  local s = raw:match("^%s*(.-)%s*$")
  if not s:match("^mw%s+") then return end
  logline("[MWTEST] CHAT " .. s)
  local seq, cmd, rest = s:match("^mw%s+(%S+)%s+(%S+)%s*(.*)$")
  if not seq then
    logline("[MWTEST] RSP ? ERR bad_format")
    return
  end
  local args = split_args(rest)
  local ok, payload, err = pcall(run_cmd, cmd, args, rest)
  if not ok then
    logline("[MWTEST] RSP " .. seq .. " ERR " .. tostring(payload))
  elseif payload == nil then
    logline("[MWTEST] RSP " .. seq .. " ERR " .. tostring(err or "fail"))
  else
    logline("[MWTEST] RSP " .. seq .. " OK " .. tostring(payload))
  end
end

local function on_new_input(self, event)
  -- 同一条聊天会同时发 PlayerNewInputContent + PlayerInputContent；只在 PlayerInputContent 里执行，这里只留痕
  local raw = type(event) == "table" and event.content or nil
  if type(raw) == "string" and raw:match("^mw%s+") then
    logline("[MWTEST] NEWINPUT(dup) " .. raw)
  end
end

-- ---------------------------------------------------------------------------
function Script:OnStart()
  local u = Player:GetHostUin()
  local x, y, z = Actor:GetPosition(u)
  local g = World:GetBiomeGroup(math.floor(x), math.floor(z))
  logline("[MWTEST] BOOT uin=" .. tostring(u) .. " pos=" .. tostring(x) .. "," .. tostring(y) .. "," .. tostring(z)
    .. " hours=" .. tostring(World:GetHours()) .. " daytime=" .. tostring(World:IsDaytime())
    .. " biomegroup=" .. tostring(g) .. " version=1.14.0")
  local evs = {
    "PlayerClickBlock", "PlayerUseItem", "BlockPlaceBy",
    "UIButtonClick", "UIButtonTouchBegin", "UIButtonTouchEnd", "UIBtnClick", "UIButtonLongPress", "UIGridClick",
    "WeatherChanged",
  }
  for _, nm in ipairs(evs) do
    local ev = TriggerEvent[nm]
    local ok, err = pcall(function() self:AddTriggerEvent(ev, on_generic(nm)) end)
    if not ok then logline("[MWTEST] REGFAIL " .. nm .. " " .. tostring(err)) end
  end
  local ok1, e1 = pcall(function() self:AddTriggerEvent(TriggerEvent.PlayerInputContent, on_chat) end)
  local ok2, e2 = pcall(function() self:AddTriggerEvent(TriggerEvent.PlayerNewInputContent, on_new_input) end)
  logline("[MWTEST] REGCHAT input=" .. tostring(ok1) .. ":" .. tostring(e1) .. " newinput=" .. tostring(ok2) .. ":" .. tostring(e2))
  logline("[MWTEST] READY")
end

return Script
