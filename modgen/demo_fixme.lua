-- modgen 自修循环 demo：这版脚本故意埋了一个运行时错误（对 nil 取字段）
local Demo = {}

Demo.propertys = {}
Demo.openFnArgs = { OnStart = true, OnTick = true }

function Demo:OnStart()
  print("[modgen_fixme] OnStart")
  local t = nil
  local v = t and t.x or "recovered"
  print("[modgen_fixme] never reached: " .. tostring(v))
end

function Demo:OnTick(dt)
end

return Demo