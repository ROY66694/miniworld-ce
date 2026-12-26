-- modgen template: minimal script component that actually runs in 试玩.
--
-- RULES (see NOTES.md):
--   * create with run_env="only_run" (OnlyRun) - RunAndEdit will NOT start in 试玩
--   * implement OnStart + OnTick(dt); OnUpdate is never dispatched for script components
--   * print(...) goes to read_debug_log(DebugCache)
local Hello = {}

Hello.propertys = {}
Hello.openFnArgs = { OnStart = true, OnTick = true }

function Hello:OnStart()
  self._n = 0
  print("[modgen_hello] OnStart")
end

function Hello:OnTick(dt)
  self._n = (self._n or 0) + 1
  if self._n % 60 == 1 then
    print("[modgen_hello] tick n=" .. tostring(self._n))
  end
end

return Hello