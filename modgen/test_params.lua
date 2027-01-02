-- modgen/test_params.lua — MWCE 1.12.0「TEST_PARAMS 条件降级」标准助手（供模组脚本内嵌/复制使用）
--
-- v1.9.2 真机修复：TP:set 成功返回 old, nil（原 return old, value 会被 handle_chat 当成 err，永远回 ERR 1）
--
-- 设计约定（见 SKILL.md / references/NOTES.md ㉜）：
--   1. 模组把需要测试放宽的条件/数值集中写成 defaults 表（正式默认值，逻辑照常读 TP:get(key)）；
--   2. 正式运行时什么都不用做；测试模式由工具/玩家发聊天 `mwp ...` 覆盖；
--   3. 每次覆盖都会 print `[TEST] 放宽: <key> <old>-><new>`，工具把覆盖项写进测试报告；
--   4. 关键路径仍保留不降级的正式值冒烟测试，降级不能绕掉被测分支。
--
-- 在模组的 Lua 脚本里复制本文件内容（或把本文件拼进脚本），然后：
--   local TP = MWCE_TestParams({ fuelNeed = 100, freezeChance = 1, tickSeconds = 60 })
--   TP:attach(self)                       -- 注册聊天监听：mwp <seq> set <key> <value> / list / clear [key]
--   local need = TP:get("fuelNeed")       -- 业务逻辑只读这里
--
-- 聊天编码（与 chat_contract 同规则，数字全用字母，避免被游戏聊天拦截）：
--   seq 与数值 token：0-9 -> a-j，'-' -> k，'.' -> l；数值 token 以 n 开头（如 nbf = 15，nc = 2）
--   应答（print -> 调试日志）：
--     [TEST] RSP <seq> OK key=<k> old=<old> new=<new> overridden=<true|false>
--     [TEST] RSP <seq> OK count=<n> overrides=<k=v;k2=v2>          (list)
--     [TEST] RSP <seq> OK cleared=<n>                              (clear)
--     [TEST] RSP <seq> ERR <msg>

local TP_DEC = { a = "0", b = "1", c = "2", d = "3", e = "4", f = "5", g = "6", h = "7", i = "8", j = "9", k = "-", l = "." }

local function tp_dec(tok)
  return (tostring(tok or ""):gsub("[a-l]", TP_DEC))
end

local function tp_parse_value(tok)
  local s = tostring(tok or "")
  local body = nil
  if s:match("^n[a-l]+$") then body = tp_dec(s:sub(2)) end
  if body and (body:match("^-?%d+$") or body:match("^-?%d+%.%d+$")) then return tonumber(body) end
  if body then return body end
  if s:match("^-?%d+$") or s:match("^-?%d+%.%d+$") then return tonumber(s) end
  if s == "true" then return true end
  if s == "false" then return false end
  return s
end

local function tp_fmt(v)
  if type(v) == "table" then return "table" end
  return tostring(v)
end

function MWCE_TestParams(defaults)
  local TP = { defaults = {}, values = {}, overridden = {} }
  for k, v in pairs(defaults or {}) do
    TP.defaults[k] = v
    TP.values[k] = v
  end

  function TP:get(key) return self.values[key] end
  function TP:reset_all() return self:clear() end

  function TP:set(key, value)
    if self.defaults[key] == nil then return nil, "unknown_key" end
    local old = self.values[key]
    self.values[key] = value
    if value == self.defaults[key] then
      self.overridden[key] = nil
    else
      self.overridden[key] = value
    end
    return old, nil
  end

  function TP:clear(key)
    local n = 0
    if key ~= nil then
      if self.defaults[key] == nil then return 0, "unknown_key" end
      if self.values[key] ~= self.defaults[key] or self.overridden[key] ~= nil then n = 1 end
      self.values[key] = self.defaults[key]
      self.overridden[key] = nil
      if n > 0 then print("[TEST] 放宽清除: " .. tostring(key) .. " -> " .. tp_fmt(self.values[key])) end
      return n
    end
    for k, v in pairs(self.defaults) do
      if self.overridden[k] ~= nil then n = n + 1 end
      self.values[k] = v
      self.overridden[k] = nil
    end
    if n > 0 then print("[TEST] 放宽清除: all (" .. tostring(n) .. ")") end
    return n
  end

  function TP:overrides_text()
    local keys = {}
    for k in pairs(self.overridden) do keys[#keys + 1] = k end
    table.sort(keys)
    local parts = {}
    for _, k in ipairs(keys) do parts[#parts + 1] = tostring(k) .. "=" .. tp_fmt(self.overridden[k]) end
    return #keys, table.concat(parts, ";")
  end

  function TP:handle_chat(raw)
    if type(raw) ~= "string" then return false end
    local s = raw:match("^%s*(.-)%s*$")
    if not s:match("^mwp%s+") then return false end
    local seq, sub, rest = s:match("^mwp%s+(%S+)%s+(%S+)%s*(.*)$")
    if not seq then
      print("[TEST] RSP ? ERR bad_format")
      return true
    end
    if sub == "set" then
      local key, valtok = rest:match("^(%S+)%s+(%S+)")
      if not (key and valtok) then print("[TEST] RSP " .. seq .. " ERR bad_arg"); return true end
      local val = tp_parse_value(valtok)
      local old, err = self:set(key, val)
      if err then print("[TEST] RSP " .. seq .. " ERR " .. tostring(err)); return true end
      local over = (self.overridden[key] ~= nil)
      if over then
        print("[TEST] 放宽: " .. tostring(key) .. " " .. tp_fmt(old) .. "->" .. tp_fmt(val))
      else
        print("[TEST] 恢复默认: " .. tostring(key) .. " = " .. tp_fmt(val))
      end
      print("[TEST] RSP " .. seq .. " OK key=" .. tostring(key) .. " old=" .. tp_fmt(old)
        .. " new=" .. tp_fmt(val) .. " overridden=" .. tostring(over))
    elseif sub == "list" then
      local n, txt = self:overrides_text()
      print("[TEST] RSP " .. seq .. " OK count=" .. tostring(n) .. " overrides=" .. (txt ~= "" and txt or "-"))
    elseif sub == "clear" then
      local key = rest:match("^(%S+)")
      local n, err = self:clear(key)
      if err then print("[TEST] RSP " .. seq .. " ERR " .. tostring(err)); return true end
      print("[TEST] RSP " .. seq .. " OK cleared=" .. tostring(n))
    else
      print("[TEST] RSP " .. seq .. " ERR unknown_sub")
    end
    return true
  end

  function TP:attach(script, prefix)
    if not (script and script.AddTriggerEvent) then return false, "no_script" end
    local ok, err = pcall(function()
      script:AddTriggerEvent(TriggerEvent.PlayerInputContent, function(self2, event)
        local raw = nil
        if type(event) == "table" then raw = event.content end
        if raw == nil and type(event) == "table" and type(event.CurEventParam) == "table" then
          raw = event.CurEventParam.EventString
        end
        if raw == nil and type(event) == "table" then raw = event.EventString end
        if type(raw) == "string" and raw:match("^%s*mwp%s+") then self:handle_chat(raw) end
      end)
    end)
    if ok then print("[TEST] READY test_params attached") end
    return ok, err
  end

  return TP
end
