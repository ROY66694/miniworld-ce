# uninstall_cleanup.ps1 — MWCE 卸载时的「要删哪些数据」勾选窗 + 清理（由卸载器的 InitializeUninstall 调用）
#
# 退出码：0 = 用户全勾了（数据全删；卸载器随后会把安装目录整棵删掉）
#         3 = 有保留项（只删程序本体，保留的数据不动）
#         2 = 用户点了取消（卸载器中止卸载）
# 参数：-Silent  静默卸载（卸载器 UninstallSilent() 时传）：不弹勾选窗，按“4 项全勾（全删）”处理
#       -Keep    仅调试/测试用：逗号分隔要强制保留的类别（config,inject,skills,shortcuts）
param(
    [Parameter(Mandatory=$true)][string]$AppDir,
    [switch]$Silent,
    [string]$Keep = ''
)
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

# 隐藏调用它的 powershell 控制台窗口（只留 WinForms 对话框）
if (-not ('Win32.MwceUninstHost' -as [type])) {
    try {
        Add-Type -Namespace Win32 -Name MwceUninstHost -MemberDefinition @'
[DllImport("kernel32.dll")] public static extern IntPtr GetConsoleWindow();
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
'@
    } catch { }
}
try {
    $hwnd = [Win32.MwceUninstHost]::GetConsoleWindow()
    if ($hwnd -ne [IntPtr]::Zero) { [void][Win32.MwceUninstHost]::ShowWindow($hwnd, 0) }
} catch { }

$delConfig = $true
$delInject = $true
$delSkills = $true
$delShort  = $true

if (-not $Silent) {
    $form = New-Object System.Windows.Forms.Form
$form.Text = '卸载 MWCE — 选择要删除的数据'
$form.ClientSize = New-Object System.Drawing.Size(580, 420)
$form.StartPosition = [System.Windows.Forms.FormStartPosition]::CenterScreen
$form.FormBorderStyle = [System.Windows.Forms.FormBorderStyle]::FixedDialog
$form.MaximizeBox = $false
$form.MinimizeBox = $false
$form.TopMost = $true
try { $form.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 9) } catch { }

$intro = New-Object System.Windows.Forms.Label
$intro.Location = New-Object System.Drawing.Point(18, 14)
$intro.Size = New-Object System.Drawing.Size(544, 62)
$intro.Text = ("卸载程序会删除 MWCE 程序本体（安装目录 + venv + 开始菜单里的 MWCE 组）。`r`n" +
               "下面【勾选】的项目会被一并删除；【取消勾选】的项目会保留在你本机。`r`n" +
               "（安装目录：" + $AppDir + "）")
$form.Controls.Add($intro)

function New-Chk([int]$y, [string]$text) {
    $c = New-Object System.Windows.Forms.CheckBox
    $c.Location = New-Object System.Drawing.Point(22, $y)
    $c.Size = New-Object System.Drawing.Size(540, 54)
    $c.Text = $text
    $c.Checked = $true
    $form.Controls.Add($c)
    return $c
}

$chkConfig    = New-Chk 84  ("① 配置与日志：config.local.json、install_result.txt、install.log、modgen\logs\（AI 操作日志 / 时间线 / 悬浮窗设置）")
$chkInject    = New-Chk 150 ("② 注入文件 / 临时文件 / 计划任务：%USERPROFILE%\mwrc_inject 里由 MWCE 写入的 4 个文件（InjectorAPC.exe / MwrcLoader_mm.dll / inject.lua / mwrc_connect.json，目录空了一并删；里面其它文件不动）、%TEMP%\mwce_vdesk、%TEMP%\g25_host.log 等、计划任务 mwce_vdesk_launch")
$chkSkills    = New-Chk 216 ("③ 豆包 Skill 目录：.user_skills\miniworld-ce 与 .user_skills\mini-world-console")
$chkShortcuts = New-Chk 282 ("④ 快捷方式与开机自启：桌面 / 启动文件夹 / 开始菜单里残留的 MWCE*.lnk")

$tip = New-Object System.Windows.Forms.Label
$tip.Location = New-Object System.Drawing.Point(22, 340)
$tip.Size = New-Object System.Drawing.Size(540, 24)
$tip.ForeColor = [System.Drawing.Color]::DimGray
$tip.Text = '提示：若安装时选过「允许空密码本地回环登录」，卸载不会自动改回系统策略。'
$form.Controls.Add($tip)

$btnOk = New-Object System.Windows.Forms.Button
$btnOk.Text = '确定卸载'
$btnOk.Location = New-Object System.Drawing.Point(380, 374)
$btnOk.Size = New-Object System.Drawing.Size(88, 30)
$btnOk.DialogResult = [System.Windows.Forms.DialogResult]::OK
$form.Controls.Add($btnOk)
$form.AcceptButton = $btnOk

$btnCancel = New-Object System.Windows.Forms.Button
$btnCancel.Text = '取消卸载'
$btnCancel.Location = New-Object System.Drawing.Point(474, 374)
$btnCancel.Size = New-Object System.Drawing.Size(88, 30)
$btnCancel.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
$form.Controls.Add($btnCancel)
$form.CancelButton = $btnCancel

$res = $form.ShowDialog()
    if ($res -ne [System.Windows.Forms.DialogResult]::OK) { exit 2 }

    $delConfig = [bool]$chkConfig.Checked
    $delInject = [bool]$chkInject.Checked
    $delSkills = [bool]$chkSkills.Checked
    $delShort  = [bool]$chkShortcuts.Checked
    $form.Dispose()
}
if ($Keep) {
    foreach ($k in ($Keep -split ',')) {
        switch ($k.Trim().ToLowerInvariant()) {
            'config'    { $delConfig = $false }
            'inject'    { $delInject = $false }
            'skills'    { $delSkills = $false }
            'shortcuts' { $delShort  = $false }
        }
    }
}

function Remove-DirForce([string]$path) {
    if (-not $path) { return }
    if (-not (Test-Path -LiteralPath $path)) { return }
    try { Remove-Item -LiteralPath $path -Recurse -Force -ErrorAction Stop; return } catch { }
    # 长路径兜底：robocopy 空目录镜像过去再 rd
    $empty = Join-Path $env:TEMP ('mwce_empty_' + [guid]::NewGuid().ToString('N'))
    try {
        New-Item -ItemType Directory -Force -Path $empty | Out-Null
        & robocopy.exe $empty $path /MIR /NFL /NDL /NJH /NJS /NP /R:0 /W:0 | Out-Null
        & cmd.exe /c ('rd /s /q "' + $path + '"') | Out-Null
    } finally {
        Remove-Item -LiteralPath $empty -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# ---- 总是删（程序本体的一部分，不算“用户数据”）----
Remove-DirForce (Join-Path $AppDir 'third_party\mwrc-main\.venv')
try {
    $progDirs = Get-ChildItem -LiteralPath $AppDir -Recurse -Directory -Force -Filter '__pycache__' -ErrorAction SilentlyContinue
    foreach ($d in $progDirs) { Remove-DirForce $d.FullName }
} catch { }

# ---- ① 配置与日志 ----
if ($delConfig) {
    foreach ($f in @('config.local.json','install_result.txt','install.log')) {
        Remove-Item -LiteralPath (Join-Path $AppDir $f) -Force -ErrorAction SilentlyContinue
    }
    $logDir = Join-Path $AppDir 'modgen\logs'
    if (Test-Path -LiteralPath $logDir) {
        try {
            Get-ChildItem -LiteralPath $logDir -Force -ErrorAction SilentlyContinue | ForEach-Object {
                if ($_.PSIsContainer) { Remove-DirForce $_.FullName } else { Remove-Item -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue }
            }
        } catch { }
    }
}

# ---- ② 注入目录 / 临时文件 / 计划任务 ----
if ($delInject) {
    # 只删 MWCE 安装/运行时写进去的 4 个文件；%USERPROFILE%\mwrc_inject 里如果还有用户自己放的东西就保留目录
    $inj = Join-Path $env:USERPROFILE 'mwrc_inject'
    foreach ($f in @('InjectorAPC.exe', 'MwrcLoader_mm.dll', 'inject.lua', 'mwrc_connect.json')) {
        Remove-Item -LiteralPath (Join-Path $inj $f) -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $inj) {
        $left = @(Get-ChildItem -LiteralPath $inj -Force -ErrorAction SilentlyContinue)
        if ($left.Count -eq 0) { Remove-Item -LiteralPath $inj -Force -ErrorAction SilentlyContinue }
    }
    Remove-DirForce (Join-Path $env:TEMP 'mwce_vdesk')
    foreach ($f in @('g25_host.log','mwrc_server_run.log','mwrc_server_err.log','mwrc_stdin_empty.txt')) {
        Remove-Item -LiteralPath (Join-Path $env:TEMP $f) -Force -ErrorAction SilentlyContinue
    }
    & schtasks.exe /Delete /TN 'mwce_vdesk_launch' /F | Out-Null
}

# ---- ③ 豆包 Skill 目录 ----
if ($delSkills) {
    $roots = @(
        (Join-Path $env:LOCALAPPDATA 'Doubao\User Data\Default\.doubao\agent_mode\workspace\.user_skills'),
        (Join-Path $env:LOCALAPPDATA 'Doubao\User Data\Default\.doubao\agent_mode\workspace\.skills')
    )
    foreach ($r in $roots) {
        foreach ($nm in @('miniworld-ce','mini-world-console')) {
            Remove-DirForce (Join-Path $r $nm)
        }
    }
}

# ---- ④ 快捷方式 / 开机自启 ----
if ($delShort) {
    $dirs = @(
        (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup'),
        [Environment]::GetFolderPath('Desktop'),
        (Join-Path $env:PUBLIC 'Desktop'),
        (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs')
    )
    foreach ($d in $dirs) {
        if (-not $d) { continue }
        if (-not (Test-Path -LiteralPath $d)) { continue }
        try {
            Get-ChildItem -LiteralPath $d -Force -ErrorAction SilentlyContinue | Where-Object {
                $_.Name -like 'MWCE*' -or $_.Name -like 'AI 操作日志*.lnk'
            } | ForEach-Object {
                if ($_.PSIsContainer) { Remove-DirForce $_.FullName } else { Remove-Item -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue }
            }
        } catch { }
    }
}

if ($delConfig -and $delInject -and $delSkills -and $delShort) { exit 0 } else { exit 3 }