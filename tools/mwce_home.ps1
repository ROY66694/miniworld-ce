param(
    [switch]$PrintPrompts,
    [string]$Ai = ''
)
# mwce_home.ps1 — MWCE 主界面（选 AI → 生成「接入提示词」→ 一键复制；外加常用入口）
#
# 用法（桌面 / 开始菜单快捷方式就是这么调的）：
#   powershell.exe -NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File "<app>\tools\mwce_home.ps1"
#
# 提示词只做「AI 开机引导」：告诉 AI 本机有 MWCE 这个工具、文档在哪、怎么起步；
# 用户具体要做什么，自己去 AI 里聊。
#
# 自测用：-PrintPrompts            把所有 AI 的提示词打到标准输出后退出
#         -PrintPrompts -Ai 豆包    只打某一个

$ErrorActionPreference = 'Stop'
$script:AppDir = Split-Path -Parent $PSScriptRoot
if (-not $script:AppDir) { $script:AppDir = (Get-Location).Path }

$script:AiList = @(
    [pscustomobject]@{ Name = '豆包';            Hint = '豆包：请先检查这台电脑的豆包用户技能目录里有没有装 miniworld-ce / mini-world-console 技能（看 %LOCALAPPDATA%\Doubao\User Data\Default\.doubao\agent_mode\workspace\.user_skills\miniworld-ce\SKILL.md，以及同样内容的 mini-world-console 目录；如实际目录不同以豆包的 user skills 目录为准）。没有装（或目录不全）的话，请把下面安装目录里的 SKILL.md、references\、scripts\ 复制过去，miniworld-ce 和 mini-world-console 两个目录各放一份（内容相同）；已经装好就不用动。装好后可直接调用；下面的文档也以安装目录里的为准。' }
    [pscustomobject]@{ Name = 'Claude Code';     Hint = 'Claude Code：请直接用 Read 工具打开上面的 SKILL.md。' }
    [pscustomobject]@{ Name = 'Codex（ChatGPT）'; Hint = 'Codex：先打开上面的 AGENTS.md，它会把你引到 SKILL.md。' }
    [pscustomobject]@{ Name = 'Cursor';          Hint = 'Cursor：请先打开上面的 SKILL.md 通读一遍。' }
    [pscustomobject]@{ Name = 'Trae';            Hint = 'Trae：请先打开上面的 SKILL.md 通读一遍。' }
    [pscustomobject]@{ Name = '通用模板';        Hint = '' }
)

function Get-Prompt([string]$aiName) {
    $hint = ''
    foreach ($a in $script:AiList) { if ($a.Name -eq $aiName) { $hint = $a.Hint; break } }
    $nl = "`r`n"
    $app = $script:AppDir
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append('【MWCE 接入提示词】' + $nl + $nl)
    [void]$sb.Append('这台电脑上装了一个工具链：迷你造物引擎 MWCE（miniworld-ce）——《迷你世界》PC 版（1.61 / 开发 3.0）的 AI 模组开发工具。' + $nl)
    [void]$sb.Append('安装目录：' + $app + $nl)
    if ($hint) { [void]$sb.Append($hint + $nl) }
    [void]$sb.Append($nl)
    [void]$sb.Append('请先阅读它的接入文档，弄清它能做什么、怎么用：' + $nl)
    [void]$sb.Append('  1. ' + $app + '\SKILL.md    —— 主入口（命令速查、工作流、红线）' + $nl)
    [void]$sb.Append('  2. ' + $app + '\AGENTS.md   —— 极简要点' + $nl)
    [void]$sb.Append('  3. 遇到怪事再搜 ' + $app + '\references\NOTES.md（全量实测档案）' + $nl)
    [void]$sb.Append($nl)
    [void]$sb.Append('几个要点：' + $nl)
    [void]$sb.Append('· Python 用 ' + $app + '\third_party\mwrc-main\.venv\Scripts\python.exe' + $nl)
    [void]$sb.Append('· 开工前先确认链路：mwrc\start.ps1 → mwrc\mw.ps1 ping → modgen\modgen.py state' + $nl)
    [void]$sb.Append('· 主力命令：modgen\modgen.py（run / heal / texture / prefab / modpack / blueprint / world / trigger / ui …）' + $nl)
    [void]$sb.Append('· 虚拟桌面 vdesk、配置、红线等规则一律以 SKILL.md 为准' + $nl)
    [void]$sb.Append($nl)
    [void]$sb.Append('读完文档、确认环境没问题后，先别动手，等我说需求。')
    return $sb.ToString()
}

if ($PrintPrompts) {
    foreach ($a in $script:AiList) {
        if ($Ai -and $a.Name -ne $Ai) { continue }
        Write-Output ('===== ' + $a.Name + ' =====')
        Write-Output (Get-Prompt $a.Name)
        Write-Output ''
    }
    exit 0
}

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

function New-UiFont([float]$size, [bool]$bold) {
    $style = if ($bold) { [System.Drawing.FontStyle]::Bold } else { [System.Drawing.FontStyle]::Regular }
    try { return New-Object System.Drawing.Font('Microsoft YaHei UI', $size, $style) }
    catch { return New-Object System.Drawing.Font('Microsoft YaHei', $size, $style) }
}
function HtmlColor([string]$hex) { return [System.Drawing.ColorTranslator]::FromHtml($hex) }

$script:ColBg      = HtmlColor '#F6F9F3'
$script:ColCard    = HtmlColor '#FFFFFF'
$script:ColAccent  = HtmlColor '#386A20'
$script:ColAccentH = HtmlColor '#2E5A19'
$script:ColText    = HtmlColor '#1A1C18'
$script:ColMuted   = HtmlColor '#5B6455'
$script:ColBorder  = HtmlColor '#C9D3C1'

$script:Form = New-Object System.Windows.Forms.Form
$script:Form.Text = 'MWCE — 迷你世界 AI 模组工具链'
$script:Form.ClientSize = New-Object System.Drawing.Size(800, 636)
$script:Form.StartPosition = [System.Windows.Forms.FormStartPosition]::CenterScreen
$script:Form.FormBorderStyle = [System.Windows.Forms.FormBorderStyle]::FixedSingle
$script:Form.MaximizeBox = $false
$script:Form.BackColor = $script:ColBg
$script:Form.Font = (New-UiFont 9 $false)

# ---- 头部
$lblTitle = New-Object System.Windows.Forms.Label
$lblTitle.Text = 'MWCE · 迷你世界 AI 模组工具链'
$lblTitle.Font = (New-UiFont 15 $true)
$lblTitle.ForeColor = $script:ColText
$lblTitle.AutoSize = $true
$lblTitle.Location = New-Object System.Drawing.Point(24, 16)
$script:Form.Controls.Add($lblTitle)

$lblSub = New-Object System.Windows.Forms.Label
$lblSub.Text = '选一个 AI → 复制「接入提示词」→ 粘贴到 AI 的对话框，它就知道这台电脑上有 MWCE 以及怎么用了。'
$lblSub.Font = (New-UiFont 9 $false)
$lblSub.ForeColor = $script:ColMuted
$lblSub.AutoSize = $true
$lblSub.Location = New-Object System.Drawing.Point(26, 52)
$script:Form.Controls.Add($lblSub)

# ---- 选择 AI
$lblAi = New-Object System.Windows.Forms.Label
$lblAi.Text = '选择 AI：'
$lblAi.Font = (New-UiFont 9.5 $true)
$lblAi.ForeColor = $script:ColText
$lblAi.AutoSize = $true
$lblAi.Location = New-Object System.Drawing.Point(24, 92)
$script:Form.Controls.Add($lblAi)

$script:CmbAi = New-Object System.Windows.Forms.ComboBox
$script:CmbAi.DropDownStyle = [System.Windows.Forms.ComboBoxStyle]::DropDownList
$script:CmbAi.Font = (New-UiFont 9.5 $false)
$script:CmbAi.Location = New-Object System.Drawing.Point(100, 88)
$script:CmbAi.Size = New-Object System.Drawing.Size(300, 26)
$script:CmbAi.FlatStyle = [System.Windows.Forms.FlatStyle]::Flat
foreach ($a in $script:AiList) { [void]$script:CmbAi.Items.Add($a.Name) }
$script:CmbAi.SelectedIndex = 0
$script:Form.Controls.Add($script:CmbAi)

# ---- 提示词文本框
$lblPrompt = New-Object System.Windows.Forms.Label
$lblPrompt.Text = '接入提示词（只读，整段复制即可）：'
$lblPrompt.Font = (New-UiFont 9.5 $true)
$lblPrompt.ForeColor = $script:ColText
$lblPrompt.AutoSize = $true
$lblPrompt.Location = New-Object System.Drawing.Point(24, 128)
$script:Form.Controls.Add($lblPrompt)

$script:TxtPrompt = New-Object System.Windows.Forms.TextBox
$script:TxtPrompt.Multiline = $true
$script:TxtPrompt.ReadOnly = $true
$script:TxtPrompt.ScrollBars = [System.Windows.Forms.ScrollBars]::Vertical
$script:TxtPrompt.BackColor = $script:ColCard
$script:TxtPrompt.ForeColor = $script:ColText
$script:TxtPrompt.BorderStyle = [System.Windows.Forms.BorderStyle]::FixedSingle
$script:TxtPrompt.Font = (New-UiFont 9.5 $false)
$script:TxtPrompt.Location = New-Object System.Drawing.Point(24, 154)
$script:TxtPrompt.Size = New-Object System.Drawing.Size(752, 322)
$script:TxtPrompt.TabStop = $false
$script:TxtPrompt.Text = (Get-Prompt ([string]$script:CmbAi.SelectedItem))
$script:Form.Controls.Add($script:TxtPrompt)

# ---- 复制按钮（主按钮）
$script:BtnCopy = New-Object System.Windows.Forms.Button
$script:BtnCopy.Text = '复制提示词'
$script:BtnCopy.Font = (New-UiFont 10.5 $true)
$script:BtnCopy.FlatStyle = [System.Windows.Forms.FlatStyle]::Flat
$script:BtnCopy.FlatAppearance.BorderSize = 0
$script:BtnCopy.BackColor = $script:ColAccent
$script:BtnCopy.ForeColor = [System.Drawing.Color]::White
$script:BtnCopy.Cursor = [System.Windows.Forms.Cursors]::Hand
$script:BtnCopy.Location = New-Object System.Drawing.Point(24, 492)
$script:BtnCopy.Size = New-Object System.Drawing.Size(200, 44)
$script:BtnCopy.UseVisualStyleBackColor = $false
$script:Form.Controls.Add($script:BtnCopy)

$script:LblCopyHint = New-Object System.Windows.Forms.Label
$script:LblCopyHint.Text = '复制后切到 AI 的聊天窗口，Ctrl+V 粘贴发送即可。'
$script:LblCopyHint.Font = (New-UiFont 9 $false)
$script:LblCopyHint.ForeColor = $script:ColMuted
$script:LblCopyHint.AutoSize = $true
$script:LblCopyHint.Location = New-Object System.Drawing.Point(240, 508)
$script:Form.Controls.Add($script:LblCopyHint)

# ---- 常用入口
function New-EntryButton([string]$text, [int]$x, [int]$w) {
    $b = New-Object System.Windows.Forms.Button
    $b.Text = $text
    $b.Font = (New-UiFont 9 $false)
    $b.FlatStyle = [System.Windows.Forms.FlatStyle]::Flat
    $b.FlatAppearance.BorderColor = $script:ColBorder
    $b.FlatAppearance.BorderSize = 1
    $b.BackColor = $script:ColCard
    $b.ForeColor = $script:ColText
    $b.Cursor = [System.Windows.Forms.Cursors]::Hand
    $b.Location = New-Object System.Drawing.Point($x, 554)
    $b.Size = New-Object System.Drawing.Size($w, 34)
    $b.UseVisualStyleBackColor = $false
    $script:Form.Controls.Add($b)
    return $b
}
$script:BtnLog    = New-EntryButton 'AI 操作日志悬浮窗' 24 150
$script:BtnReadme = New-EntryButton '使用说明（README）' 184 140
$script:BtnDir    = New-EntryButton '打开安装目录' 334 104
$script:BtnCheck  = New-EntryButton '检查环境' 448 86
$script:BtnCfg    = New-EntryButton '编辑配置' 544 86
$script:BtnViewer = New-EntryButton '虚拟桌面监视窗' 640 134

$script:LblStatus = New-Object System.Windows.Forms.Label
$script:LblStatus.Text = '安装目录：' + $script:AppDir
$script:LblStatus.Font = (New-UiFont 8.5 $false)
$script:LblStatus.ForeColor = $script:ColMuted
$script:LblStatus.AutoSize = $true
$script:LblStatus.Location = New-Object System.Drawing.Point(24, 600)
$script:Form.Controls.Add($script:LblStatus)

# ---- 事件
$script:CmbAi.Add_SelectedIndexChanged({
    $script:TxtPrompt.Text = (Get-Prompt ([string]$script:CmbAi.SelectedItem))
})

$script:CopyTimer = New-Object System.Windows.Forms.Timer
$script:CopyTimer.Interval = 2400
$script:CopyTimer.Add_Tick({
    $script:CopyTimer.Stop()
    $script:BtnCopy.Text = '复制提示词'
})

$script:BtnCopy.Add_Click({
    $txt = $script:TxtPrompt.Text
    $ok = $false
    try { [System.Windows.Forms.Clipboard]::SetText($txt); $ok = $true } catch { }
    if (-not $ok) { try { Set-Clipboard -Value $txt; $ok = $true } catch { } }
    if ($ok) {
        $script:BtnCopy.Text = '已复制 ✓'
        $script:LblCopyHint.Text = '已把「' + [string]$script:CmbAi.SelectedItem + '」的接入提示词复制到剪贴板 —— 去粘贴给 AI 吧。'
        $script:CopyTimer.Stop()
        $script:CopyTimer.Start()
    } else {
        [void][System.Windows.Forms.MessageBox]::Show('复制到剪贴板失败（剪贴板被别的程序占用？）。请直接在文本框里 Ctrl+A → Ctrl+C。', 'MWCE', 'OK', 'Warning')
    }
})

$script:BtnLog.Add_Click({
    $p = Join-Path $script:AppDir 'tools\actlog_viewer.ps1'
    if (Test-Path -LiteralPath $p) {
        try { Start-Process -FilePath 'powershell.exe' -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $p + '"') -WindowStyle Hidden } catch { }
    } else {
        [void][System.Windows.Forms.MessageBox]::Show('没找到：' + $p, 'MWCE', 'OK', 'Warning')
    }
})

$script:BtnViewer.Add_Click({
    # v1.3.0：虚拟桌面监视窗（能看子会话画面 + 接管点一下）
    $p = Join-Path $script:AppDir 'tools\vdesk_viewer.ps1'
    if (Test-Path -LiteralPath $p) {
        try { Start-Process -FilePath 'powershell.exe' -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -STA -File "' + $p + '"') } catch { }
    } else { [void][System.Windows.Forms.MessageBox]::Show('没找到：' + $p, 'MWCE', 'OK', 'Warning') }
})

$script:BtnReadme.Add_Click({
    $p = Join-Path $script:AppDir 'README.md'
    if (Test-Path -LiteralPath $p) { try { Start-Process -FilePath $p } catch { } }
    else { [void][System.Windows.Forms.MessageBox]::Show('没找到：' + $p, 'MWCE', 'OK', 'Warning') }
})

$script:BtnDir.Add_Click({
    try { Start-Process -FilePath 'explorer.exe' -ArgumentList ('"' + $script:AppDir + '"') } catch { }
})

$script:BtnCfg.Add_Click({
    $p = Join-Path $script:AppDir 'config.local.json'
    if (-not (Test-Path -LiteralPath $p)) {
        $ex = Join-Path $script:AppDir 'config.example.json'
        if (Test-Path -LiteralPath $ex) { try { Copy-Item -LiteralPath $ex -Destination $p } catch { } }
    }
    if (Test-Path -LiteralPath $p) { try { Start-Process -FilePath 'notepad.exe' -ArgumentList ('"' + $p + '"') } catch { } }
    else { [void][System.Windows.Forms.MessageBox]::Show('没找到 config.local.json 和 config.example.json。', 'MWCE', 'OK', 'Warning') }
})

function Get-EnvReport {
    $L = New-Object System.Collections.Generic.List[string]
    $cfg = Join-Path $script:AppDir 'config.local.json'
    if (Test-Path -LiteralPath $cfg) {
        try {
            $c = Get-Content -LiteralPath $cfg -Raw -Encoding UTF8 | ConvertFrom-Json
            $L.Add('[OK] config.local.json 存在')
            $gd = [string]$c.game_dir
            if ($gd -and (Test-Path -LiteralPath $gd)) { $L.Add('[OK] game_dir 存在：' + $gd) }
            elseif ($gd) { $L.Add('[WARN] game_dir 目录不存在：' + $gd) }
            else { $L.Add('[WARN] game_dir 未配置') }
            if ($c.owid) { $L.Add('[OK] owid = ' + [string]$c.owid) }
            else { $L.Add('[WARN] owid 未配置（modgen run / heal 等需要；在 config.local.json 里填 "owid"）') }
            $L.Add('[INFO] vdesk = ' + [string]$c.vdesk + ' ; show_actlog = ' + [string]$c.show_actlog)
            if ($c.vdesk_password_dpapi) { $L.Add('[OK] 虚拟桌面密码：已用 DPAPI 保存') }
            else { $L.Add('[INFO] 虚拟桌面密码：未保存（空密码模式或还没填）') }
        } catch { $L.Add('[WARN] config.local.json 读取失败：' + $_.Exception.Message) }
    } else {
        $L.Add('[WARN] 没找到 config.local.json（重跑安装程序，或从 config.example.json 复制一份）')
    }

    $py = Join-Path $script:AppDir 'third_party\mwrc-main\.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $py) {
        $L.Add('[OK] venv Python 存在')
        try {
            $chk = & $py -c "import importlib.util as u,sys; sys.stdout.write('yes' if all(u.find_spec(m) for m in ('mwrc','miniworld_mcp','PIL')) else 'no')" 2>$null
            if (([string]$chk).Trim() -eq 'yes') { $L.Add('[OK] venv 依赖齐全（mwrc / miniworld_mcp / pillow）') }
            else { $L.Add('[WARN] venv 依赖不完整（可能没装完，重跑安装程序或 pip install -e）') }
        } catch { $L.Add('[WARN] venv Python 无法运行') }
    } else {
        $L.Add('[WARN] 没找到 venv Python：' + $py)
    }

    $listening = $false
    try {
        $t = New-Object System.Net.Sockets.TcpClient
        $iar = $t.BeginConnect('127.0.0.1', 11455, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne(400)) { $t.EndConnect($iar); $listening = $true }
        $t.Close()
    } catch { }
    if ($listening) { $L.Add('[OK] mwrc 服务在跑（127.0.0.1:11455 在监听）') }
    else { $L.Add('[INFO] mwrc 服务没起 —— 正常，等 AI 要用时会先跑 mwrc\start.ps1') }

    $inj = Join-Path $env:USERPROFILE 'mwrc_inject'
    $need = @('InjectorAPC.exe', 'MwrcLoader_mm.dll', 'inject.lua', 'mwrc_connect.json')
    $miss = @($need | Where-Object { -not (Test-Path -LiteralPath (Join-Path $inj $_)) })
    if ($miss.Count -eq 0) { $L.Add('[OK] 注入目录就绪：' + $inj) }
    else { $L.Add('[WARN] 注入目录缺文件：' + ($miss -join ', ')) }

    return ($L -join "`r`n")
}

$script:BtnCheck.Add_Click({
    try { $script:Form.Cursor = [System.Windows.Forms.Cursors]::WaitCursor } catch { }
    $rep = ''
    try { $rep = Get-EnvReport } catch { $rep = '检查失败：' + $_.Exception.Message }
    try { $script:Form.Cursor = [System.Windows.Forms.Cursors]::Default } catch { }
    [void][System.Windows.Forms.MessageBox]::Show($rep, 'MWCE 环境检查', 'OK', 'Information')
})

[void]$script:Form.ShowDialog()