-- probe_env.lua —— 探测迷你世界 Lua 沙箱里有哪些库/函数
-- 目的：如果 io / os / debug / package 可用，就能做「游戏内常驻命令轮询 bot」（读命令文件→执行），
--       那就是真正意义上的游戏内调试控制台。
-- 用法：python mwctl.py do "跑脚本 C:\...\probe_env.lua PROBE-DONE"   然后在日志里看每个 LIB 行
local Script = {}

function Script:OnStart()
    print("PROBE-OK")
    local names = {
        "io", "os", "debug", "package", "require", "loadstring", "load",
        "dofile", "loadfile", "setfenv", "getfenv", "collectgarbage",
        "coroutine", "string", "table", "math", "utf8", "bit32",
    }
    for _, n in ipairs(names) do
        local ok, v = pcall(function() return type(_G[n]) end)
        print("LIB " .. n .. " = " .. tostring(ok and v or ("ERR " .. tostring(v))))
    end
    local function try(label, fn)
        local ok, v = pcall(fn)
        print("TRY " .. label .. " => ok=" .. tostring(ok) .. " v=" .. tostring(v))
    end
    try("os.clock", function() return os.clock() end)
    try("os.time", function() return os.time() end)
    try("os.date", function() return os.date("%H:%M:%S") end)
    try("io.open", function() return type(io.open) end)
    try("io.open_write", function()
        local f = io.open("mwctl_probe.txt", "w")
        if not f then return "open_nil" end
        f:write("x")
        f:close()
        return "wrote"
    end)
    try("require", function() return type(require) end)
    try("debug.traceback", function() return type(debug.traceback) end)
    print("PROBE-DONE")
end

return Script