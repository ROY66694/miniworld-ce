-- modgen 全自动自修循环 demo：故意埋一个运行时错误给 demo_fixer.py 修
local Demo = {}

Demo.propertys = {}
Demo.openFnArgs = { OnStart = true, OnTick = true }

function Demo:OnStart()
  print("[modgen_fixme_auto] OnStart")
  local t = nil
  local v = t.x
  print("[modgen_fixme_auto] never reached: " .. tostring(v))
end

function Demo:OnTick(dt)
end

return Demo