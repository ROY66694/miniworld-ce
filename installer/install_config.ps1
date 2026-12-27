# install_config.ps1 — MWCE 安装后的环境配置（由安装向导在 [Code] 里调用；密码只走环境变量 MWCE_SETUP_PASSWORD）
#
# 做的事：
#   1) 写/合并 <AppDir>\config.local.json：game_dir / owid / vdesk / show_actlog / vdesk_user / vdesk_password_dpapi
#   2) Windows 密码校验（LogonUserW）+ Windows DPAPI（当前用户）加密保存 —— 只在本机，不联网、不上传
#   3) mwrc token 初始化（占位符 CHANGE_ME_MWRC_TOKEN → 随机 32 位 hex），并同步到
#      <AppDir>\third_party\mwrc-main\config.json、<AppDir>\inject\mwrc_connect.json、%USERPROFILE%\mwrc_inject\mwrc_connect.json
#   4) 把 inject 的 4 个文件拷到 %USERPROFILE%\mwrc_inject（mwrc/start.ps1 的默认注入目录）
#   5) Python：用本机已有的 3.11~3.13，或自动安装 Python 3.13，建 venv 并 pip install（mwrc-main / miniworld-mcp-main / pillow）
#   6) 无密码账户 + -AllowBlank 1：把 LimitBlankPasswordUse 设为 0（允许空密码回环登录，实验性）
#
# 结果写到 -ResultFile（UTF-8 BOM）；退出码 0=完成（可能带 [WARN]），1=出现致命错误。
param(
    [Parameter(Mandatory=$true)][string]$AppDir,
    [string]$GameDir = '',
    [string]$Owid = '',
    [string]$Vdesk = '1',
    [string]$ShowLog = '1',
    [string]$PythonMode = 'auto',      # auto=现有 Python，没有就自动装 | install=直接自动装 | skip=跳过
    [string]$PasswordMode = 'blank',   # user=用 MWCE_SETUP_PASSWORD / -PasswordFile | blank=空密码模式 | skip=不管
    [string]$AllowBlank = '0',
    [string]$PasswordFile = '',        # 安装向导写的临时密码文件（UTF-8；读后即删）
    [string]$ResultFile = ''
)
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$script:AppDir = $AppDir
if (-not $ResultFile) { $ResultFile = Join-Path $AppDir 'install_result.txt' }
$script:Results = New-Object System.Collections.Generic.List[string]
$script:HasFatal = $false

function Add-Result([string]$level, [string]$msg) {
    $line = "[$level] $msg"
    $script:Results.Add($line)
    Write-Output $line
    if ($level -eq 'FATAL') { $script:HasFatal = $true }
}
function Finish {
    $enc = New-Object System.Text.UTF8Encoding($true)
    try { [IO.File]::WriteAllLines($ResultFile, $script:Results, $enc) } catch { }
    if ($script:HasFatal) { exit 1 } else { exit 0 }
}

try {
    if (-not (Test-Path -LiteralPath $AppDir)) {
        Add-Result 'FATAL' "安装目录不存在：$AppDir"
        Finish
    }
    Add-Result 'INFO' ("配置开始：AppDir=" + $AppDir + " Vdesk=" + $Vdesk + " ShowLog=" + $ShowLog + " PythonMode=" + $PythonMode + " PasswordMode=" + $PasswordMode)

    # ---------------------------------------------------------------- 1) config.local.json
    $cfgPath = Join-Path $AppDir 'config.local.json'
    $cfg = @{}
    if (Test-Path -LiteralPath $cfgPath) {
        try {
            $old = Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
            foreach ($p in $old.PSObject.Properties) { $cfg[$p.Name] = $p.Value }
        } catch {
            Add-Result 'WARN' ("旧的 config.local.json 解析失败（将重建）：" + $_.Exception.Message)
        }
    }

    function Find-GameDir {
        # 1) 运行中的迷你世界进程 → exe 所在目录
        try {
            $procs = Get-Process -Name 'MiniGameApp','MicroMiniNew','miniworldLauncher' -ErrorAction SilentlyContinue
            foreach ($pr in $procs) {
                $exe = ''
                try { $exe = [string]$pr.Path } catch { }
                if ($exe) {
                    $d = Split-Path -Parent $exe
                    if (Test-Path -LiteralPath (Join-Path $d 'MicroMiniNew.exe')) { return $d }
                    if (Test-Path -LiteralPath (Join-Path $d 'miniworldLauncher.exe')) { return $d }
                }
            }
        } catch { }
        # 2) 卸载注册表
        $keys = @(
            'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
        )
        foreach ($k in $keys) {
            try {
                $items = Get-ItemProperty $k -ErrorAction SilentlyContinue
                foreach ($it in $items) {
                    if ($it.DisplayName -match '迷你世界|MiniWorld' -and $it.InstallLocation) {
                        $d = ([string]$it.InstallLocation).Trim().Trim('"')
                        if ($d -and (Test-Path -LiteralPath (Join-Path $d 'MicroMiniNew.exe'))) { return $d }
                    }
                }
            } catch { }
        }
        return ''
    }

    $gd = ([string]$GameDir).Trim().Trim('"')
    if (-not $gd -and $cfg['game_dir']) { $gd = [string]$cfg['game_dir'] }
    if (-not $gd) {
        $found = Find-GameDir
        if ($found) {
            $gd = $found
            Add-Result 'INFO' "自动探测到迷你世界目录：$gd"
        } else {
            Add-Result 'WARN' "没填迷你世界目录，也没探测到（可之后在 config.local.json 的 game_dir 里填，含 MicroMiniNew.exe 的目录）"
        }
    }
    if ($gd) {
        if (Test-Path -LiteralPath (Join-Path $gd 'MicroMiniNew.exe')) {
            $cfg['game_dir'] = $gd
            Add-Result 'OK' "game_dir = $gd"
        } else {
            $cfg['game_dir'] = $gd
            Add-Result 'WARN' ("game_dir 里没看到 MicroMiniNew.exe，仍按你填的写入：" + $gd)
        }
    }

    if ($Owid -match '^\d+$' -and [double]$Owid -gt 0) {
        $cfg['owid'] = [int64]$Owid
        Add-Result 'OK' "owid = $Owid"
    } elseif ($cfg['owid']) {
        Add-Result 'INFO' ("owid 沿用旧值：" + $cfg['owid'])
    } else {
        Add-Result 'WARN' 'owid 留空：modgen run/closed-loop/heal 等子命令需要它（之后在 config.local.json 填 "owid"）'
    }

    $cfg['vdesk'] = ($Vdesk -eq '1')
    $cfg['show_actlog'] = ($ShowLog -eq '1')
    Add-Result 'OK' ("vdesk（必须走虚拟桌面）= " + $cfg['vdesk'] + "，show_actlog（自动拉起置顶日志窗）= " + $cfg['show_actlog'])

    # ---------------------------------------------------------------- 2) Windows 密码（DPAPI 本地加密）
    $script:LogonTypeDefined = $false
    if (-not ('Win32.MwceLogonProbe' -as [type])) {
        try {
            Add-Type -Namespace Win32 -Name MwceLogonProbe -MemberDefinition @'
[DllImport("advapi32.dll", SetLastError=true, CharSet=CharSet.Unicode)]
public static extern bool LogonUserW(string user, string domain, string password, int logonType, int provider, out IntPtr token);
[DllImport("kernel32.dll", SetLastError=true)]
public static extern bool CloseHandle(IntPtr h);
'@
            $script:LogonTypeDefined = $true
        } catch {
            Add-Result 'WARN' ("编译 LogonUser 探针失败：" + $_.Exception.Message)
        }
    } else { $script:LogonTypeDefined = $true }

    function Test-Logon([string]$user, [string]$pass) {
        if (-not $script:LogonTypeDefined) { return @($false, -1) }
        $dom = $null
        $usr = $user
        if ($user -match '^([^\\]+)\\(.+)$') { $dom = $Matches[1]; $usr = $Matches[2] }
        $tok = [IntPtr]::Zero
        $ok = [Win32.MwceLogonProbe]::LogonUserW($usr, $dom, $pass, 2, 0, [ref]$tok)
        $err = [Runtime.InteropServices.Marshal]::GetLastWin32Error()
        if ($tok -ne [IntPtr]::Zero) { [void][Win32.MwceLogonProbe]::CloseHandle($tok) }
        return @([bool]$ok, [int]$err)
    }

    $winUser = ($env:USERDOMAIN + '\' + $env:USERNAME)
    $pw = $null
    if ($PasswordFile -and (Test-Path -LiteralPath $PasswordFile)) {
        try { $pw = [IO.File]::ReadAllText($PasswordFile, (New-Object System.Text.UTF8Encoding($false))) } catch { $pw = $null }
        Remove-Item -LiteralPath $PasswordFile -Force -ErrorAction SilentlyContinue
    }
    if ($null -eq $pw) {
        $pw = $env:MWCE_SETUP_PASSWORD
        if ($null -eq $pw) { $pw = '' }
        $env:MWCE_SETUP_PASSWORD = ''
    }
    $pw = $pw.TrimEnd("`r", "`n")

    if ($PasswordMode -eq 'skip') {
        Add-Result 'INFO' '按要求跳过 Windows 密码配置（之后可运行 vdesk.py set-password）'
    } elseif ($PasswordMode -eq 'user') {
        $r = Test-Logon $winUser $pw
        if ($r[0]) {
            Add-Type -AssemblyName System.Security
            $bytes = [Text.Encoding]::UTF8.GetBytes($pw)
            $enc = [Security.Cryptography.ProtectedData]::Protect($bytes, $null, [Security.Cryptography.DataProtectionScope]::CurrentUser)
            $cfg['vdesk_user'] = $winUser
            $cfg['vdesk_password_dpapi'] = [Convert]::ToBase64String($enc)
            if ($cfg.ContainsKey('vdesk_blank_password')) { $cfg.Remove('vdesk_blank_password') }
            Add-Result 'OK' "Windows 密码校验通过（$winUser）→ 已用 DPAPI（当前用户）加密写入 config.local.json：只在本机、只有当前 Windows 用户能解密，不上传网络"
        } else {
            Add-Result 'WARN' ("Windows 密码校验失败（LogonUser 错误 " + $r[1] + "，1326=用户名或密码错误）→ 没有保存密码；稍后可运行：vdesk.py set-password")
        }
    } elseif ($PasswordMode -eq 'blank') {
        $r0 = Test-Logon $winUser ''
        if (-not $r0[0]) {
            Add-Result 'WARN' ("本机账户看起来设有密码（空密码 LogonUser 失败，错误 " + $r0[1] + "）→ 没有保存空密码；请稍后运行 vdesk.py set-password，否则 console 用 PIN 登录时 vdesk 会失败")
        } else {
            if ($AllowBlank -eq '1') {
                try {
                    Set-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\Lsa' -Name 'LimitBlankPasswordUse' -Value 0 -Type DWord -ErrorAction Stop
                    Add-Result 'WARN' '已设置 LimitBlankPasswordUse=0（允许空密码本地回环登录；实验性、有安全风险，卸载不会自动改回）'
                } catch {
                    Add-Result 'WARN' ("改 LimitBlankPasswordUse 失败（需要管理员）：" + $_.Exception.Message)
                }
            } else {
                Add-Result 'WARN' '账户没有密码，但没勾选「允许空密码本地回环登录」→ 免密码 vdesk 可能 4625；建议设个 Windows 密码后运行 vdesk.py set-password'
            }
            $cfg['vdesk_user'] = $winUser
            $cfg['vdesk_blank_password'] = $true
            if ($cfg.ContainsKey('vdesk_password_dpapi')) { $cfg.Remove('vdesk_password_dpapi') }
            Add-Result 'OK' '已记录空密码模式（vdesk_blank_password=true）'
        }
    }

    $jsonText = ($cfg | ConvertTo-Json -Depth 6)
    [IO.File]::WriteAllText($cfgPath, $jsonText + "`r`n", (New-Object System.Text.UTF8Encoding($false)))
    Add-Result 'OK' "已写 config.local.json：$cfgPath"

    # ---------------------------------------------------------------- 3) mwrc token + inject 目录
    $mwrcCfgPath = Join-Path $AppDir 'third_party\mwrc-main\config.json'
    $injectSrc = Join-Path $AppDir 'inject'
    $connectSrc = Join-Path $injectSrc 'mwrc_connect.json'
    $token = ''
    $mj = $null
    try {
        $mj = Get-Content -LiteralPath $mwrcCfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
        $token = [string]$mj.token
    } catch {
        Add-Result 'WARN' ("读 mwrc config.json 失败：" + $_.Exception.Message)
    }
    if ((-not $token) -or ($token -eq 'CHANGE_ME_MWRC_TOKEN')) {
        $rb = New-Object byte[] 16
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        $rng.GetBytes($rb)
        $rng.Dispose()
        $token = -join ($rb | ForEach-Object { $_.ToString('x2') })
        if ($mj) {
            $mj.token = $token
            [IO.File]::WriteAllText($mwrcCfgPath, ($mj | ConvertTo-Json -Depth 10), (New-Object System.Text.UTF8Encoding($false)))
            Add-Result 'OK' '已生成随机 mwrc token 并写入 third_party\mwrc-main\config.json'
        } else {
            Add-Result 'WARN' 'mwrc config.json 读不了，token 没能写入'
        }
    } else {
        Add-Result 'INFO' 'mwrc token 已存在（沿用，不重置）'
    }

    $injectDst = Join-Path $env:USERPROFILE 'mwrc_inject'
    if (Test-Path -LiteralPath $injectSrc) {
        try {
            New-Item -ItemType Directory -Force -Path $injectDst | Out-Null
            foreach ($fn in @('InjectorAPC.exe','MwrcLoader_mm.dll','inject.lua')) {
                $sp = Join-Path $injectSrc $fn
                if (Test-Path -LiteralPath $sp) { Copy-Item -LiteralPath $sp -Destination (Join-Path $injectDst $fn) -Force }
            }
            if (Test-Path -LiteralPath $connectSrc) {
                $conn = Get-Content -LiteralPath $connectSrc -Raw -Encoding UTF8 | ConvertFrom-Json
                if ($token) { $conn.token = $token }
                $conn.script = ((Join-Path $injectDst 'inject.lua') -replace '\\', '/')
                $cj = ($conn | ConvertTo-Json -Depth 5)
                [IO.File]::WriteAllText($connectSrc, $cj, (New-Object System.Text.UTF8Encoding($false)))
                [IO.File]::WriteAllText((Join-Path $injectDst 'mwrc_connect.json'), $cj, (New-Object System.Text.UTF8Encoding($false)))
            }
            Add-Result 'OK' ("注入目录已就绪：" + $injectDst + "（InjectorAPC.exe / MwrcLoader_mm.dll / inject.lua / mwrc_connect.json）")
        } catch {
            Add-Result 'WARN' ("初始化注入目录失败：" + $_.Exception.Message)
        }
    } else {
        Add-Result 'WARN' "没找到 inject 目录（$injectSrc），跳过注入目录初始化"
    }

    # ---------------------------------------------------------------- 4) Python + venv
    function Test-PythonOk([string]$exe) {
        if (-not $exe) { return $false }
        if (-not (Test-Path -LiteralPath $exe)) { return $false }
        try {
            $out = & $exe -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and ([string]$out).Trim() -match '^3\.1[123]$') { return $true }
        } catch { }
        return $false
    }

    function Get-PythonCandidates {
        $list = New-Object System.Collections.Generic.List[string]
        if ($env:MWCE_SETUP_PYTHON) { $list.Add($env:MWCE_SETUP_PYTHON) }
        # 注册表
        foreach ($root in @('HKLM:\SOFTWARE\Python\PythonCore','HKLM:\SOFTWARE\WOW6432Node\Python\PythonCore','HKCU:\SOFTWARE\Python\PythonCore')) {
            try {
                if (Test-Path $root) {
                    foreach ($v in (Get-ChildItem $root -ErrorAction SilentlyContinue)) {
                        if ($v.PSChildName -match '^3\.1[123]') {
                            $ipPath = Join-Path $v.PSPath 'InstallPath'
                            $ip = Get-ItemProperty -LiteralPath $ipPath -ErrorAction SilentlyContinue
                            if ($ip) {
                                $exe = [string]$ip.ExecutablePath
                                if (-not $exe) {
                                    $def = [string]$ip.'(default)'
                                    if ($def) { $exe = Join-Path $def 'python.exe' }
                                }
                                if ($exe) { $list.Add($exe) }
                            }
                        }
                    }
                }
            } catch { }
        }
        # py launcher
        try {
            $pyc = Get-Command py.exe -ErrorAction SilentlyContinue
            if ($pyc) {
                $lines = & $pyc.Source -0p 2>$null
                foreach ($ln in $lines) {
                    if ([string]$ln -match '(?i)([A-Za-z]:\\.*?python\.exe)\s*$') { $list.Add($Matches[1]) }
                }
            }
        } catch { }
        # PATH
        foreach ($nm in @('python','python3')) {
            try {
                $c = Get-Command $nm -ErrorAction SilentlyContinue
                if ($c -and $c.Source -and ($c.Source -notmatch 'WindowsApps')) { $list.Add([string]$c.Source) }
            } catch { }
        }
        $seen = @{}
        $out = New-Object System.Collections.Generic.List[string]
        foreach ($x in $list) {
            $k = $x.ToLowerInvariant()
            if (-not $seen.ContainsKey($k)) { $seen[$k] = $true; $out.Add($x) }
        }
        return $out
    }

    function Install-Python313 {
        Add-Result 'INFO' '尝试自动安装 Python 3.13（先 winget，再官方安装包）...'
        try {
            $wg = Get-Command winget.exe -ErrorAction SilentlyContinue
            if ($wg) {
                $wout = & $wg.Source install -e --id Python.Python.3.13 --silent --scope machine --accept-package-agreements --accept-source-agreements --disable-interactivity 2>&1 | Out-String
                Add-Result 'INFO' ("winget 输出（尾部）：" + (($wout -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -Last 3) -join ' | '))
            }
        } catch { Add-Result 'WARN' ("winget 安装 Python 失败：" + $_.Exception.Message) }
        $cands = Get-PythonCandidates
        foreach ($c in $cands) { if (Test-PythonOk $c) { return $true } }

        $ver = '3.13.1'
        $installer = Join-Path $env:TEMP ("python-" + $ver + "-amd64.exe")
        $urls = @(
            ("https://mirrors.huaweicloud.com/python/" + $ver + "/python-" + $ver + "-amd64.exe"),
            ("https://www.python.org/ftp/python/" + $ver + "/python-" + $ver + "-amd64.exe")
        )
        $got = $false
        foreach ($u in $urls) {
            try {
                Add-Result 'INFO' ("下载 " + $u)
                Invoke-WebRequest -Uri $u -OutFile $installer -UseBasicParsing -TimeoutSec 90
                if ((Test-Path -LiteralPath $installer) -and ((Get-Item -LiteralPath $installer).Length -gt 1000000)) { $got = $true; break }
            } catch { Add-Result 'WARN' ("下载失败：" + $_.Exception.Message) }
        }
        if (-not $got) { Add-Result 'WARN' 'Python 安装包下载失败'; return $false }
        try {
            Add-Result 'INFO' '静默安装 Python 3.13（InstallAllUsers=1 PrependPath=1）...'
            $p = Start-Process -FilePath $installer -ArgumentList '/quiet InstallAllUsers=1 PrependPath=1 Include_pip=1 Include_launcher=1' -Wait -PassThru
            Add-Result 'INFO' ("Python 安装包退出码：" + $p.ExitCode)
        } catch { Add-Result 'WARN' ("运行 Python 安装包失败：" + $_.Exception.Message) }
        $cands = Get-PythonCandidates
        foreach ($c in $cands) { if (Test-PythonOk $c) { return $true } }
        return $false
    }

    if ($PythonMode -eq 'skip') {
        Add-Result 'WARN' '按要求跳过 Python 环境配置（稍后可按 README「在新机器上安装（恢复 venv）」手动建 venv）'
    } else {
        $py = ''
        foreach ($c in (Get-PythonCandidates)) {
            if (Test-PythonOk $c) { $py = $c; break }
        }
        if ($py) {
            Add-Result 'OK' "使用本机 Python：$py"
        } else {
            Add-Result 'WARN' '本机没有可用的 Python 3.11~3.13 → 自动安装'
            [void](Install-Python313)
            foreach ($c in (Get-PythonCandidates)) {
                if (Test-PythonOk $c) { $py = $c; break }
            }
        }
        if (-not $py) {
            Add-Result 'WARN' 'Python 没配置成功（可能是网络/权限）→ 之后可按 README 手动建 venv'
        } else {
            $venvDir = Join-Path $AppDir 'third_party\mwrc-main\.venv'
            $venvPy = Join-Path $venvDir 'Scripts\python.exe'
            if (-not (Test-Path -LiteralPath $venvPy)) {
                Add-Result 'INFO' "创建 venv：$venvDir"
                $vout = & $py -m venv $venvDir 2>&1 | Out-String
                if ($LASTEXITCODE -ne 0) {
                    Add-Result 'WARN' ("venv 创建失败：" + (($vout -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -Last 3) -join ' | '))
                }
            } else {
                Add-Result 'INFO' 'venv 已存在，复用'
            }
            if (Test-Path -LiteralPath $venvPy) {
                Add-Result 'INFO' 'pip install -e mwrc-main / miniworld-mcp-main + pillow（首次要联网，1~3 分钟）...'
                $mwrcDir = Join-Path $AppDir 'third_party\mwrc-main'
                $mcpDir = Join-Path $AppDir 'third_party\miniworld-mcp-main'
                $pipOut = & $venvPy -m pip install --disable-pip-version-check -e $mwrcDir -e $mcpDir pillow 2>&1 | Out-String
                $pipRc = $LASTEXITCODE
                $tail = ($pipOut -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -Last 6)
                foreach ($t in $tail) { Add-Result 'INFO' ("pip: " + $t) }
                if ($pipRc -ne 0) {
                    Add-Result 'WARN' ("pip install 失败（退出码 " + $pipRc + "）→ 联网后可重跑安装包或按 README 手动 pip install")
                }
                # 注意：miniworld-mcp 是 mwrc 的 Lua 插件包（src\lua\*.lua），Python 里没有名为 miniworld_mcp 的模块
                # → 用 importlib.metadata 验证它的发行版已安装（editable），再验证 mwrc / mcp / PIL 可导入
                $chk = (& $venvPy -c "import mwrc, mcp, PIL, importlib.metadata as m; print('ok', m.version('miniworld-mcp'), m.version('mwrc-console'))" 2>&1 | Out-String)
                if ($LASTEXITCODE -eq 0 -and ($chk -match 'ok')) {
                    Add-Result 'OK' ("venv 依赖验证通过（" + $chk.Trim() + "）")
                } else {
                    Add-Result 'WARN' ("venv 依赖验证失败：" + ($chk -split "`r?`n" | Select-Object -Last 1))
                }
            }
        }
    }

    Add-Result 'OK' '配置脚本结束'
    Finish
} catch {
    Add-Result 'FATAL' ("未捕获异常：" + $_.Exception.Message)
    Finish
}