# start.ps1 - 一键启动 mwrc 服务端并（如需要）把 MWRCClient 注入正在运行的迷你世界
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File .\mwrc\start.ps1
#   powershell -ExecutionPolicy Bypass -File .\mwrc\start.ps1 -InjectDir "$env:USERPROFILE\mwrc_inject"
#
# 说明：注入使用 "手动映射 MwrcLoader + QueueUserAPC"（绕 ACE 的 LoadLibrary 拦截），
#       依赖 InjectDir 里有 InjectorAPC.exe / MwrcLoader_mm.dll / mwrc_connect.json / inject.lua。
#       默认 InjectDir = %USERPROFILE%\mwrc_inject（包里的 inject\ 目录就是这 4 个文件的副本，拷过去即可）。
param(
    [string]$InjectDir = (Join-Path $env:USERPROFILE 'mwrc_inject'),
    [switch]$NoInject,
    [switch]$Force,
    [switch]$KeepForeign,
    [switch]$WaitForGame,
    [int]$WaitForGameSec = 120
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$root = Split-Path -Parent $PSScriptRoot
$mwrcMain = Join-Path $root 'third_party\mwrc-main'
$venv = Join-Path $mwrcMain '.venv\Scripts'
$mwrcExe = Join-Path $venv 'mwrc.exe'
$mwPy = Join-Path $PSScriptRoot 'mw.ps1'

# v1.3.0：mwrc 启动埋点 → tools\runlog.py emit（当前有进行中的轮次才写入；找不到 python/runlog 静默跳过）
$script:RlPy = Join-Path $root 'tools\runlog.py'
$script:RlPyExe = Join-Path $root 'modgen\.venv\Scripts\python.exe'
function Write-Rl([string]$cat, [string]$msg, [string]$level = 'info') {
    try {
        if (-not (Test-Path -LiteralPath $script:RlPy)) { return }
        $py = $null
        if (Test-Path -LiteralPath $script:RlPyExe) { $py = $script:RlPyExe }
        elseif (Get-Command python -ErrorAction SilentlyContinue) { $py = 'python' }
        if (-not $py) { return }
        & $py $script:RlPy emit --src mwrc --cat $cat --level $level --msg $msg 2>$null | Out-Null
    } catch { }
}

# 本安装目录自带的 mwrc 版本（读 pyproject/__init__.py；只用于提示/比对）
$mwrcVersion = '?'
$verFile = Join-Path $mwrcMain 'mwrc\__init__.py'
if (Test-Path -LiteralPath $verFile) {
    $vm = Select-String -LiteralPath $verFile -Pattern '__version__\s*=\s*["'']([^"'']+)["'']' | Select-Object -First 1
    if ($vm) { $mwrcVersion = $vm.Matches[0].Groups[1].Value }
}

function Test-Port([int]$port) {
    $c = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue
    return [bool]$c
}

function Get-PortOwner([int]$port) {
    # 谁在监听这个端口：PID → 进程名/可执行文件路径/命令行（P0-2：提示「旧版/别处的 mwrc 占着端口」）
    $out = @()
    $conns = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
    foreach ($c in $conns) {
        $pidNum = [int]$c.OwningProcess
        $p = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $pidNum) -ErrorAction SilentlyContinue
        $out += [pscustomobject]@{
            Pid  = $pidNum
            Name = if ($p) { [string]$p.Name } else { '?' }
            Path = if ($p -and $p.ExecutablePath) { [string]$p.ExecutablePath } else { '' }
            Cmd  = if ($p -and $p.CommandLine) { [string]$p.CommandLine } else { '' }
        }
    }
    return ,$out
}

function Test-IsOurMwrc($owner) {
    # 属于本安装目录：可执行文件在 $mwrcMain 下面（venv 在里面），或命令行里带了这个路径
    $needle = $mwrcMain.ToLower().TrimEnd('\')
    $path = ([string]$owner.Path).ToLower()
    if ($path -and $path.StartsWith($needle)) { return $true }
    $cmd = ([string]$owner.Cmd).ToLower()
    if ($cmd -and $cmd.Contains($needle)) { return $true }
    return $false
}

function Test-Bridge {
    try {
        $out = & $mwPy ping 2>&1 | Out-String
        return ($out -match 'pong')
    } catch { return $false }
}

Write-Rl 'svc' ("start.ps1 开始（Force=$Force NoInject=$NoInject KeepForeign=$KeepForeign mwrc=$mwrcVersion）")
Write-Output "[1/3] mwrc 服务端 (11455 WS / 11460 MCP)（本安装目录 mwrc $mwrcVersion）..."
if (Test-Port 11460) {
    $owners = @(Get-PortOwner 11460)
    $foreign = @($owners | Where-Object { -not (Test-IsOurMwrc $_) })
    $desc = ($owners | ForEach-Object { "pid=$($_.Pid) $($_.Name) $($_.Path)" }) -join '; '
    if ($foreign.Count -gt 0) {
        # P0-2：旧版/别的目录的 mwrc 占着 11460（它的插件/工具注册可能和游戏版本不匹配 → 注入后游戏闪退。
        # 必须把「占用者」亮出来；默认结束它并用本安装目录的 mwrc 重启。不想动它就加 -KeepForeign。
        Write-Output "      ! 11460 被【不是本安装目录】的进程占着：$desc"
        Write-Rl 'svc' ("11460 被外来进程占用：$desc") 'warn'
        Write-Output "        本安装目录应为：$mwrcMain (mwrc $mwrcVersion)"
        if ($KeepForeign) {
            Write-Output "        已指定 -KeepForeign：不结束它，继续复用这个实例（版本/插件可能不匹配，风险自负）"
        } else {
            Write-Output "        -> 自动结束它并用本安装目录的 mwrc 重启（加 -KeepForeign 可禁用）"
            foreach ($o in $foreign) {
                try {
                    Stop-Process -Id $o.Pid -Force -ErrorAction Stop
                    Write-Output ("           killed pid " + $o.Pid)
                } catch {
                    Write-Output ("           结束 pid " + $o.Pid + " 失败: " + $_.Exception.Message)
                }
            }
            for ($i = 0; $i -lt 20; $i++) {
                Start-Sleep -Milliseconds 250
                if (-not (Test-Port 11460)) { break }
            }
            if (Test-Port 11460) {
                Write-Output "      FAILED: 11460 还是被占着（可能不是管理员权限，结束不掉）：$desc"
                Write-Rl 'svc' ("11460 仍被占用（结束不掉）：$desc") 'error'
                exit 1
            }
        }
    } else {
        Write-Output "      already listening on 11460 ($desc; 属于本安装目录)"
    }
}
if (-not (Test-Port 11460)) {
    $log = Join-Path $env:TEMP 'mwrc_server_run.log'
    $err = Join-Path $env:TEMP 'mwrc_server_err.log'
    # 关键：stdin 也要重定向（指向空文件）。否则 Console.run() 里 sys.stdin.isatty() 为真，
    # 会去建 prompt_toolkit PromptSession → NoConsoleScreenBufferError（stdout 被重定向时必炸）。
    $stdinFile = Join-Path $env:TEMP 'mwrc_stdin_empty.txt'
    if (-not (Test-Path $stdinFile)) { [IO.File]::WriteAllText($stdinFile, '') }
    Start-Process -FilePath $mwrcExe -ArgumentList '--no-hotreload' -WorkingDirectory $mwrcMain -WindowStyle Hidden `
        -RedirectStandardInput $stdinFile -RedirectStandardOutput $log -RedirectStandardError $err | Out-Null
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Milliseconds 250
        if (Test-Port 11460) { break }
    }
    if (Test-Port 11460) { Write-Output "      started (pid " + ((Get-NetTCPConnection -State Listen -LocalPort 11460 | Select-Object -First 1).OwningProcess) + ", mwrc $mwrcVersion)"; Write-Rl 'svc' ("mwrc 服务已启动（mwrc $mwrcVersion）") }
    else { Write-Output "      FAILED to listen on 11460, see $log / $err"; Write-Rl 'svc' "mwrc 服务启动失败：11460 没监听（看 %TEMP%\mwrc_server_run.log / err.log）" 'error'; exit 1 }
}

Write-Output "[2/3] 检查游戏连接 (ping) ..."
if (-not $Force -and (Test-Bridge)) {
    Write-Output "      bridge already alive"
    Write-Rl 'svc' "bridge 已在线（无需重新注入）"
    Write-Output "[3/3] ready"
    exit 0
}
if ($NoInject) { Write-Output "      not connected and -NoInject given"; Write-Rl 'svc' "bridge 不在线（-NoInject 不注入）" 'warn'; exit 2 }

Write-Output "[2/3] 注入 MWRCClient (APC 手动映射) ..."
$proc = Get-Process MiniGameApp -ErrorAction SilentlyContinue | Sort-Object StartTime -Descending | Select-Object -First 1
if (-not $proc -and $WaitForGame) {
    $waitSec = [Math]::Max(1, $WaitForGameSec)
    Write-Output ("      MiniGameApp.exe not running; -WaitForGame 最多等待 {0}s（请现在启动迷你世界并进入世界）..." -f $waitSec)
    $deadline = (Get-Date).AddSeconds($waitSec)
    $lastNotice = Get-Date
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 1000
        $proc = Get-Process MiniGameApp -ErrorAction SilentlyContinue | Sort-Object StartTime -Descending | Select-Object -First 1
        if ($proc) { break }
        if (((Get-Date) - $lastNotice).TotalSeconds -ge 10) {
            $left = [int]([Math]::Max(0, ($deadline - (Get-Date)).TotalSeconds))
            Write-Output ("      ... 仍在等待 MiniGameApp.exe（剩余约 {0}s）" -f $left)
            $lastNotice = Get-Date
        }
    }
}
if (-not $proc) {
    Write-Output "      MiniGameApp.exe not running"
    Write-Output "      mwrc 服务已经启动（11460 正在监听）；请启动游戏并进入世界后再运行一次本脚本完成注入。"
    Write-Output "      也可以加 -WaitForGame 让本脚本自动等待游戏启动（-WaitForGameSec 120 可调最长等待秒数）。"
    Write-Rl 'svc' "没有找到 MiniGameApp.exe 进程（游戏没开；mwrc 服务已启动，等待再次运行注入）" 'error'
    exit 3
}
Write-Output ("      target pid " + $proc.Id)
$inj = Join-Path $InjectDir 'InjectorAPC.exe'
$dll = Join-Path $InjectDir 'MwrcLoader_mm.dll'
$loaderLog = Join-Path $InjectDir 'mwrc_loader.log'
if (Test-Path $loaderLog) { Remove-Item $loaderLog -ErrorAction SilentlyContinue }
$p = Start-Process -FilePath $inj -ArgumentList @("$($proc.Id)", $dll, '--alert') -WindowStyle Hidden -PassThru -Wait
Write-Output ("      InjectorAPC exit " + $p.ExitCode)
Write-Rl 'inject' ("InjectorAPC 退出码 $($p.ExitCode)（pid=$($proc.Id)）") $(if ($p.ExitCode -eq 0) { 'info' } else { 'error' })
if (Test-Path $loaderLog) {
    $llines = @(Get-Content $loaderLog -Encoding UTF8)
    $llines | ForEach-Object { "      | $_" }
    $ltail = (($llines | Select-Object -Last 3) -join ' / ')
    if ($ltail) { Write-Rl 'inject' ("loader log: " + $ltail.Substring(0, [Math]::Min(200, $ltail.Length))) $(if ($llines -match 'fail|error|失败') { 'warn' } else { 'info' }) }
}

Write-Output "[3/3] 等待游戏 Lua 环境消费 payload 并连接 mwrc ... (最多 25s)"
$ok = $false
for ($i = 0; $i -lt 50; $i++) {
    Start-Sleep -Milliseconds 500
    if (Test-Bridge) { $ok = $true; break }
}
if ($ok) { Write-Output "      bridge alive"; Write-Rl 'svc' "bridge alive（注入成功）"; exit 0 }
Write-Output "      not connected yet - check mwrc logs (third_party\mwrc-main\logs) and mwrc_loader.log"
Write-Rl 'svc' "等待 25s 后 bridge 仍未连通（看 mwrc logs 和 mwrc_loader.log）" 'error'
exit 4