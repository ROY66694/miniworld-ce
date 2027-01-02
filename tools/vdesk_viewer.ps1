# vdesk_viewer.ps1 — MWCE 虚拟桌面监视窗（v1.14.0）
#
# 用法：powershell -NoProfile -ExecutionPolicy Bypass -STA -File tools\vdesk_viewer.ps1
#       （vdesk.py start 成功会自动拉起；也可 vdesk.py viewer 手动开；单实例互斥）
#
# 能看：agent 每 ~0.8s 抓的子会话画面 live.jpg（宽 960，走 live.on 开关）
#       + 状态条（轮次 / 阶段 / 会话 / agent / bridge / 心跳 / 最后事件 / 卡点判定）
#       + 最近事件列表
# 能点：点「进入接管模式」（整条变红）后，在画面上点击/拖动/滚轮/按键 → 经 req\<id>.txt → resp\<id>.txt 队列
#       发给子会话 agent（与 vdesk.py send 同一条队列，先到先做）。
#       · 默认只读：不进接管，画面区域完全不发命令
#       · AI 正在操作（live.json busy=1 或 last_op <1.5s）时接管输入会被拦截并提示
#       · 窗口失焦 / 10 分钟无操作 / 按 Esc → 自动退出接管
#         （无操作超时可用环境变量 MWCE_TAKEOVER_IDLE_MIN 改，单位分钟，默认 10；测试时可设 0.05）
# 「已手动处理」：把文本框内容写 runlog user_hint（events src=user cat=hint + %TEMP%\mwce_vdesk\user_hint.txt）
#       → AI 的 runlog status / 等待循环能读到
# 每 5s 写一次 runlog heartbeat（只证明监视窗活着，不掩盖卡点判定）
$ErrorActionPreference = 'SilentlyContinue'

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()

$script:Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$script:Root = Split-Path -Parent $script:Here
$script:Base = Join-Path $env:TEMP 'mwce_vdesk'
$script:VenvPy = Join-Path $script:Root 'modgen\.venv\Scripts\python.exe'
$script:RunlogPy = Join-Path $script:Root 'tools\runlog.py'
$script:RlRoot = if ($env:MWCE_RUNLOG_ROOT) { $env:MWCE_RUNLOG_ROOT } else { Join-Path $env:LOCALAPPDATA 'MWCE\logs\rounds' }
$script:LiveOn = Join-Path $script:Base 'live.on'
$script:HintFile = Join-Path $script:Base 'user_hint.txt'
# 接管无操作自动退出阈值（分钟）：默认 10；测试可用 MWCE_TAKEOVER_IDLE_MIN=0.05 缩短验证
$script:TakeoverIdleMin = 10.0
if ($env:MWCE_TAKEOVER_IDLE_MIN) {
    try { $v = [double]$env:MWCE_TAKEOVER_IDLE_MIN; if ($v -gt 0) { $script:TakeoverIdleMin = $v } } catch { }
}

# ---- 单实例互斥 ----
$script:Mutex = New-Object System.Threading.Mutex($false, 'Local\MWCE_vdesk_viewer')
if (-not $script:Mutex.WaitOne(0, $false)) { exit 0 }

# =========================================================================== 小工具
function Get-Py {
    if (Test-Path -LiteralPath $script:VenvPy) { return $script:VenvPy }
    $c = Get-Command python -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    $c = Get-Command python3 -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    return $null
}

function Quote-Arg([string]$a) {
    if ($null -eq $a) { return '""' }
    if ($a -notmatch '[\s"]') { return $a }
    $s = $a -replace '(\\*)"', '$1$1\"'
    $s = $s -replace '(\\+)$', '$1$1'
    return '"' + $s + '"'
}

function Invoke-Py([string[]]$argList, [int]$timeoutMs = 8000, [string]$stdinText = $null) {
    $py = Get-Py
    if (-not $py) { return @{ code = -1; out = ''; err = 'no python' } }
    try {
        $psi = New-Object Diagnostics.ProcessStartInfo
        $psi.FileName = $py
        $quoted = @()
        foreach ($a in $argList) { $quoted += (Quote-Arg $a) }
        $psi.Arguments = ($quoted -join ' ')
        $psi.UseShellExecute = $false
        $psi.CreateNoWindow = $true
        $psi.RedirectStandardOutput = $true
        $psi.RedirectStandardError = $true
        $psi.StandardOutputEncoding = [Text.Encoding]::UTF8
        $psi.StandardErrorEncoding = [Text.Encoding]::UTF8
        if ($null -ne $stdinText) {
            $psi.RedirectStandardInput = $true
            try { $psi.EnvironmentVariables['PYTHONIOENCODING'] = 'utf-8' } catch { }
            try { $psi.StandardInputEncoding = New-Object Text.UTF8Encoding($false) } catch { }
        }
        $p = [Diagnostics.Process]::Start($psi)
        if ($null -ne $stdinText) {
            try { $p.StandardInput.Write($stdinText); $p.StandardInput.Close() } catch { }
        }
        if (-not $p.WaitForExit($timeoutMs)) { try { $p.Kill() } catch { }; return @{ code = -2; out = ''; err = 'timeout' } }
        $o = $p.StandardOutput.ReadToEnd(); $e = $p.StandardError.ReadToEnd()
        return @{ code = $p.ExitCode; out = $o; err = $e }
    } catch {
        return @{ code = -3; out = ''; err = "$_" }
    }
}

function Read-JsonFile([string]$p) {
    try {
        if (-not (Test-Path -LiteralPath $p)) { return $null }
        $s = [IO.File]::ReadAllText($p, [Text.Encoding]::UTF8)
        if (-not $s -or -not $s.Trim()) { return $null }
        return ($s | ConvertFrom-Json)
    } catch { return $null }
}

function Get-CurrentRound {
    try {
        $cf = Join-Path $script:RlRoot 'current.txt'
        if (Test-Path -LiteralPath $cf) {
            $r = [IO.File]::ReadAllText($cf, [Text.Encoding]::UTF8).Trim()
            if ($r) { return $r }
        }
    } catch { }
    return $null
}

# 读 events.jsonl 末尾（最多 96KB，坏行跳过）
function Get-EventsTail([string]$rid, [int]$maxLines = 120) {
    $list = New-Object System.Collections.ArrayList
    if (-not $rid) { return $list }
    $ev = Join-Path (Join-Path $script:RlRoot $rid) 'events.jsonl'
    if (-not (Test-Path -LiteralPath $ev)) { return $list }
    $txt = ''
    try {
        $fs = [IO.File]::Open($ev, 'Open', 'Read', [IO.FileShare]::ReadWrite)
        try {
            $len = $fs.Length
            $take = [Math]::Min([int64]98304, $len)
            [void]$fs.Seek($len - $take, [IO.SeekOrigin]::Begin)
            $buf = New-Object byte[] $take
            $read = $fs.Read($buf, 0, $take)
            $txt = [Text.Encoding]::UTF8.GetString($buf, 0, $read)
        } finally { $fs.Close() }
    } catch { return $list }
    $arr = $txt -split "`n"
    $start = 0
    if ($arr.Length -gt 0 -and $txt -notmatch '^\s*\{') { $start = 1 }
    $from = [Math]::Max($start, $arr.Length - $maxLines)
    for ($i = $from; $i -lt $arr.Length; $i++) {
        $ln = $arr[$i].Trim()
        if (-not $ln) { continue }
        try { $o = $ln | ConvertFrom-Json; if ($o) { [void]$list.Add($o) } } catch { }
    }
    return $list
}

function Get-AgeS($ts) {
    try {
        if (-not $ts) { return 99999.0 }
        $d = [DateTimeOffset]::Parse([string]$ts, [Globalization.CultureInfo]::InvariantCulture)
        return [Math]::Max(0.0, ([DateTimeOffset]::Now - $d).TotalSeconds)
    } catch { return 99999.0 }
}

function Get-NowMs {
    return [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
}

# =========================================================================== 队列发送（与 vdesk.py send 同一队列）
function Send-AgentCmd([string]$cmd, [int]$timeoutMs = 2500) {
    $reqD = Join-Path $script:Base 'req'
    $respD = Join-Path $script:Base 'resp'
    try {
        [void][IO.Directory]::CreateDirectory($reqD)
        [void][IO.Directory]::CreateDirectory($respD)
    } catch { }
    $name = [DateTime]::Now.Ticks.ToString('D19') + '_' + ([Guid]::NewGuid().ToString('N').Substring(0, 6))
    $req = Join-Path $reqD ($name + '.txt')
    $resp = Join-Path $respD ($name + '.txt')
    try {
        [IO.File]::WriteAllText($req + '.tmp', $cmd, (New-Object Text.UTF8Encoding($false)))
        [IO.File]::Move($req + '.tmp', $req)
    } catch { return $null }
    $sw = [Diagnostics.Stopwatch]::StartNew()
    while ($sw.ElapsedMilliseconds -lt $timeoutMs) {
        if ([IO.File]::Exists($resp)) {
            $t = $null
            try { $t = [IO.File]::ReadAllText($resp, [Text.Encoding]::UTF8).Trim() } catch { Start-Sleep -Milliseconds 20; continue }
            try { if ([IO.File]::Exists($req)) { [IO.File]::Delete($req) } } catch { }
            try { if ([IO.File]::Exists($resp)) { [IO.File]::Delete($resp) } } catch { }
            return $t
        }
        Start-Sleep -Milliseconds 25
    }
    try { if ([IO.File]::Exists($req)) { [IO.File]::Delete($req) } } catch { }
    return $null
}

function Test-AiBusy {
    $lv = $script:Live
    if (-not $lv) { return $false }
    # 自己刚通过接管发出去的命令也会把 agent 的 busy/last_op 顶起来；1.7s 内算回声，不算 AI 在操作，
    # 否则连续点击/连打按键会被自己的回声误拦。
    if ([DateTime]::Now -lt $script:OwnEchoUntil) { return $false }
    if ([int]$lv.busy -eq 1) { return $true }
    try {
        if ($lv.last_op -and ((Get-NowMs) - [int64]$lv.last_op) -lt 1500) { return $true }
    } catch { }
    return $false
}

# =========================================================================== UI
$cBg = [Drawing.Color]::FromArgb(22, 24, 28)
$cPanel = [Drawing.Color]::FromArgb(32, 35, 41)
$cFg = [Drawing.Color]::FromArgb(232, 234, 238)
$cDim = [Drawing.Color]::FromArgb(150, 156, 168)
$cBtn = [Drawing.Color]::FromArgb(52, 57, 66)
$script:FontMain = New-Object Drawing.Font('Microsoft YaHei', 9)
$script:FontBold = New-Object Drawing.Font('Microsoft YaHei', 9, [Drawing.FontStyle]::Bold)
$script:FontSmall = New-Object Drawing.Font('Microsoft YaHei', 8.25)
$script:FontMono = New-Object Drawing.Font('Consolas', 9)

$form = New-Object Windows.Forms.Form
$form.Text = 'MWCE 虚拟桌面监视窗 v1.14.0'
$form.Size = New-Object Drawing.Size(1000, 830)
$form.MinimumSize = New-Object Drawing.Size(780, 620)
$form.StartPosition = 'CenterScreen'
$form.BackColor = $cBg
$form.ForeColor = $cFg
$form.Font = $script:FontMain
$form.TopMost = $true
$form.KeyPreview = $true

$tbl = New-Object Windows.Forms.TableLayoutPanel
$tbl.Dock = 'Fill'
$tbl.ColumnCount = 1
$tbl.RowCount = 5
$tbl.BackColor = $cBg
[void]$tbl.ColumnStyles.Add((New-Object Windows.Forms.ColumnStyle([Windows.Forms.SizeType]::Percent, 100)))
[void]$tbl.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Absolute, 88)))
[void]$tbl.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Absolute, 28)))
[void]$tbl.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Percent, 100)))
[void]$tbl.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Absolute, 102)))
[void]$tbl.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Absolute, 140)))

# --- 行 0：状态条（3 行） ---
$pnlStatus = New-Object Windows.Forms.TableLayoutPanel
$pnlStatus.Dock = 'Fill'
$pnlStatus.ColumnCount = 1
$pnlStatus.RowCount = 3
$pnlStatus.BackColor = $cPanel
$pnlStatus.Margin = New-Object Windows.Forms.Padding(0)
[void]$pnlStatus.ColumnStyles.Add((New-Object Windows.Forms.ColumnStyle([Windows.Forms.SizeType]::Percent, 100)))
[void]$pnlStatus.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Absolute, 30)))
[void]$pnlStatus.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Absolute, 29)))
[void]$pnlStatus.RowStyles.Add((New-Object Windows.Forms.RowStyle([Windows.Forms.SizeType]::Absolute, 29)))

function New-Lbl([string]$t, $font, [Drawing.Color]$col) {
    $l = New-Object Windows.Forms.Label
    $l.Text = $t
    $l.Font = $font
    $l.ForeColor = $col
    $l.BackColor = [Drawing.Color]::Transparent
    $l.Dock = 'Fill'
    $l.AutoSize = $false
    $l.AutoEllipsis = $true
    $l.TextAlign = [Drawing.ContentAlignment]::MiddleLeft
    $l.Margin = New-Object Windows.Forms.Padding(8, 0, 8, 0)
    return $l
}

$script:LblL1 = New-Lbl '轮次 - ｜ 阶段 - ｜ 会话 - ｜ agent -' $script:FontBold $cFg
$script:LblL2 = New-Lbl 'bridge: - ｜ 心跳: - ｜ 最后事件: -' $script:FontMain $cDim
$script:LblL3 = New-Lbl '判定: [-] -' $script:FontBold $cDim
$pnlStatus.Controls.Add($script:LblL1, 0, 0)
$pnlStatus.Controls.Add($script:LblL2, 0, 1)
$pnlStatus.Controls.Add($script:LblL3, 0, 2)
$tbl.Controls.Add($pnlStatus, 0, 0)

# --- 行 1：模式条（只读 / 接管红底 / 画面暂停） ---
$script:LblMode = New-Lbl '只读监视：画面仅查看，点画面不会发给游戏。' $script:FontBold ([Drawing.Color]::FromArgb(190, 198, 214))
$script:LblMode.BackColor = [Drawing.Color]::FromArgb(42, 46, 56)
$script:LblMode.Margin = New-Object Windows.Forms.Padding(0)
$script:LblMode.Padding = New-Object Windows.Forms.Padding(10, 0, 10, 0)
$tbl.Controls.Add($script:LblMode, 0, 1)

# --- 行 2：画面 ---
$script:Pic = New-Object Windows.Forms.PictureBox
$script:Pic.Dock = 'Fill'
$script:Pic.BackColor = [Drawing.Color]::FromArgb(8, 8, 10)
$script:Pic.SizeMode = [Windows.Forms.PictureBoxSizeMode]::Zoom
$script:Pic.Margin = New-Object Windows.Forms.Padding(0)
$tbl.Controls.Add($script:Pic, 0, 2)

# --- 行 3：按钮 + 手动提示 ---
$pnlBottom = New-Object Windows.Forms.Panel
$script:PnlBottom = $pnlBottom
$pnlBottom.Dock = 'Fill'
$pnlBottom.BackColor = $cPanel
$pnlBottom.Margin = New-Object Windows.Forms.Padding(0)

function New-Btn([string]$t, [int]$x, [int]$w) {
    $b = New-Object Windows.Forms.Button
    $b.Text = $t
    $b.Location = New-Object Drawing.Point($x, 8)
    $b.Size = New-Object Drawing.Size($w, 30)
    $b.FlatStyle = [Windows.Forms.FlatStyle]::Flat
    $b.BackColor = $cBtn
    $b.ForeColor = $cFg
    $b.FlatAppearance.BorderColor = [Drawing.Color]::FromArgb(86, 92, 104)
    $b.FlatAppearance.MouseOverBackColor = [Drawing.Color]::FromArgb(70, 76, 88)
    $b.Font = $script:FontMain
    $b.TabStop = $false
    return $b
}

$script:BtnPause = New-Btn '暂停画面' 8 100
$script:BtnTakeover = New-Btn '进入接管模式' 114 150
$script:BtnHandled = New-Btn '已手动处理' 270 110
$script:BtnReplay = New-Btn '打开本轮回放' 386 120
$pnlBottom.Controls.Add($script:BtnPause)
$pnlBottom.Controls.Add($script:BtnTakeover)
$pnlBottom.Controls.Add($script:BtnHandled)
$pnlBottom.Controls.Add($script:BtnReplay)

$script:TxtHint = New-Object Windows.Forms.TextBox
$script:TxtHint.Location = New-Object Drawing.Point(8, 46)
$script:TxtHint.Size = New-Object Drawing.Size(920, 26)
# 注意：这里不用 Anchor Left|Right —— 初始布局时 Panel 宽度还没定，WinForms 会按错误基准反复拉宽（真机撑到 1744px）；
# 改由 Panel.Resize 事件显式设置宽度（见下方 Set-HintLayout）
$script:TxtHint.BackColor = [Drawing.Color]::FromArgb(18, 20, 24)
$script:TxtHint.ForeColor = $cFg
$script:TxtHint.BorderStyle = [Windows.Forms.BorderStyle]::FixedSingle
$script:TxtHint.Font = $script:FontMain
$script:TxtHint.MaxLength = 300
$pnlBottom.Controls.Add($script:TxtHint)

$script:LblHintInfo = New-Lbl 'user_hint: （空）—— 在文本框写一句「你手动做了什么」，再点「已手动处理」，AI 的 status 能读到' $script:FontSmall $cDim
$script:LblHintInfo.Dock = [Windows.Forms.DockStyle]::None
$script:LblHintInfo.Location = New-Object Drawing.Point(8, 76)
$script:LblHintInfo.Size = New-Object Drawing.Size(920, 20)
$script:LblHintInfo.Margin = New-Object Windows.Forms.Padding(0)
$script:LblHintInfo.Padding = New-Object Windows.Forms.Padding(2, 0, 0, 0)
$pnlBottom.Controls.Add($script:LblHintInfo)
function Set-HintLayout {
    try {
        $w = $script:PnlBottom.ClientSize.Width
        if ($w -lt 160) { $w = 160 }
        $script:TxtHint.Location = New-Object Drawing.Point(8, 46)
        $script:TxtHint.Size = New-Object Drawing.Size(($w - 16), 26)
        $script:LblHintInfo.Location = New-Object Drawing.Point(8, 76)
        $script:LblHintInfo.Size = New-Object Drawing.Size(($w - 16), 20)
    } catch { }
}
$pnlBottom.Add_Resize({ Set-HintLayout })
$tbl.Controls.Add($pnlBottom, 0, 3)

# --- 行 4：最近事件 ---
$script:LstEvents = New-Object Windows.Forms.ListBox
$script:LstEvents.Dock = 'Fill'
$script:LstEvents.BackColor = [Drawing.Color]::FromArgb(14, 15, 18)
$script:LstEvents.ForeColor = [Drawing.Color]::FromArgb(205, 210, 220)
$script:LstEvents.Font = $script:FontMono
$script:LstEvents.BorderStyle = [Windows.Forms.BorderStyle]::None
$script:LstEvents.IntegralHeight = $false
$script:LstEvents.HorizontalScrollbar = $true
$script:LstEvents.Margin = New-Object Windows.Forms.Padding(0)
$tbl.Controls.Add($script:LstEvents, 0, 4)

$form.Controls.Add($tbl)

# =========================================================================== 状态
$script:Live = $null
$script:LastSeq = -1
$script:ImgW = 0; $script:ImgH = 0; $script:Sw = 0; $script:Sh = 0
$script:ImgMs = $null
$script:Paused = $false
$script:Takeover = $false
$script:AgentAlive = $false
$script:RoundId = $null
$script:EventsKey = ''
$script:HeldKeys = New-Object System.Collections.ArrayList
$script:LastInputUtc = [DateTime]::UtcNow
$script:DownPt = $null
$script:DownViewX = 0; $script:DownViewY = 0
$script:Dragging = $false
$script:DragStart = [DateTime]::Now
$script:LastSent = ''
$script:BlockedUntil = [DateTime]::MinValue
$script:OwnEchoUntil = [DateTime]::MinValue
$script:HbProc = $null
$script:ModeKey = ''

# =========================================================================== 业务函数
function Update-ModeBar {
    $lv = $script:Live
    $aiBusy = Test-AiBusy
    $frameStale = $true
    if ($lv -and $lv.epoch) {
        try { $frameStale = (((Get-NowMs) / 1000.0) - [double]$lv.epoch) -gt 4.0 } catch { }
    }
    $blocked = ([DateTime]::Now - $script:BlockedUntil).TotalSeconds -lt 1.2
    $txt = ''; $bg = [Drawing.Color]::FromArgb(42, 46, 56); $fg = [Drawing.Color]::FromArgb(190, 198, 214)
    if ($script:Takeover) {
        $bg = [Drawing.Color]::FromArgb(150, 24, 24); $fg = [Drawing.Color]::White
        if ($blocked -or $aiBusy) {
            $txt = '接管中 ● AI 正在操作 —— 你的点击已被拦截，等它这一步做完（或先等画面停）'
        } else {
            $txt = '接管中 ● 点击/拖动/滚轮/按键 直接发给子会话 ｜ 失焦、Esc 或 10 分钟无操作自动退出'
        }
        if ($script:LastSent) { $txt += ' ｜ 上次: ' + $script:LastSent }
    } elseif ($script:Paused) {
        $txt = '画面已暂停（点「继续画面」恢复刷新；仍可进入接管模式）'
        $fg = [Drawing.Color]::FromArgb(230, 190, 110)
    } else {
        $txt = '只读监视：画面仅查看，点画面不会发给游戏。要操作请点「进入接管模式」。'
        if ($aiBusy) { $txt += ' ｜ AI 正在操作…' }
    }
    if ($frameStale -and -not $script:Paused) {
        $txt += ' ｜ ⚠ 画面超过 4s 没更新（agent 没跑 / live.on 未刷新）'
        $fg = [Drawing.Color]::FromArgb(240, 160, 120)
    }
    $key = $txt + '|' + $bg.ToArgb()
    if ($key -ne $script:ModeKey) {
        $script:ModeKey = $key
        $script:LblMode.Text = $txt
        $script:LblMode.BackColor = $bg
        $script:LblMode.ForeColor = $fg
    }
}

function Update-Frame {
    $lv = Read-JsonFile (Join-Path $script:Base 'live.json')
    if ($lv) {
        $script:Live = $lv
        if (-not $script:Paused -and [int]$lv.ok -eq 1 -and [int]$lv.seq -ne $script:LastSeq) {
            $jp = Join-Path $script:Base 'live.jpg'
            try {
                $fs = [IO.File]::Open($jp, 'Open', 'Read', [IO.FileShare]::ReadWrite)
                $ms = New-Object IO.MemoryStream
                $fs.CopyTo($ms)
                $fs.Close()
                $ms.Position = 0
                $img = [Drawing.Image]::FromStream($ms)
                $old = $script:Pic.Image
                $script:Pic.Image = $img
                if ($old) { try { $old.Dispose() } catch { } }
                if ($script:ImgMs) { try { $script:ImgMs.Dispose() } catch { } }
                $script:ImgMs = $ms
                $script:LastSeq = [int]$lv.seq
                $script:ImgW = [int]$lv.w
                $script:ImgH = [int]$lv.h
                $script:Sw = [int]$lv.sw
                $script:Sh = [int]$lv.sh
            } catch { }
        }
    }
    Update-ModeBar
}

function Update-Status {
    $st = Read-JsonFile (Join-Path $script:Base 'state.json')
    $aj = Read-JsonFile (Join-Path $script:Base 'agent.json')
    $sessTxt = '-'
    # state.json 的键是 session_id（v1.3.0 实测修：原来误读 session → 永远显示 -）；没有再退 agent.json 的 session
    if ($st -and $st.session_id) { $sessTxt = [string]$st.session_id }
    elseif ($aj -and $aj.session) { $sessTxt = [string]$aj.session }
    $alive = $false; $agentTxt = 'agent 无记录'
    if ($aj -and $aj.pid) {
        $alive = [bool](Get-Process -Id ([int]$aj.pid) -ErrorAction SilentlyContinue)
        $agentTxt = "agent pid=$($aj.pid)@s$($aj.session) " + $(if ($alive) { '在' } else { '已不在' })
    }
    $script:AgentAlive = $alive
    $rid = Get-CurrentRound
    $script:RoundId = $rid

    $evs = Get-EventsTail $rid 120
    $phase = '-'; $bridge = '（无 mwrc 事件）'; $last = $null; $hbTs = $null; $hintTxt = ''
    foreach ($e in $evs) {
        if ($e.cat -eq 'heartbeat') { $hbTs = $e.ts; continue }
        $last = $e
        if (($e.cat -eq 'phase' -or $e.level -eq 'phase') -and $e.detail -and $e.detail.phase) { $phase = [string]$e.detail.phase }
        if ($e.src -eq 'mwrc') {
            $m = [string]$e.msg
            if ($m.Length -gt 42) { $m = $m.Substring(0, 42) + '…' }
            $bridge = $m
        }
    }
    try {
        if (Test-Path -LiteralPath $script:HintFile) {
            $h = [IO.File]::ReadAllText($script:HintFile, [Text.Encoding]::UTF8).Trim()
            if ($h.Length -gt 60) { $h = $h.Substring(0, 60) + '…' }
            $hintTxt = $h
        }
    } catch { }

    $rj = $null
    if ($rid) { $rj = Read-JsonFile (Join-Path (Join-Path $script:RlRoot $rid) 'round.json') }
    $running = ($rj -and ([string]$rj.status -eq 'running'))
    # v1.3.0 真机补：轮次在跑但 agent 不在了（子会话断开/被杀）→ 写 agent_dead 标记 + emit 一条 warn；
    # runlog status 与监视窗都能立刻按「卡住：agent 不在」显示，而不是等 30s/60s 阈值。正常 vdesk stop（stopping 阶段）不报。
    $deadMark = $null
    if ($rid) { $deadMark = Join-Path (Join-Path $script:RlRoot $rid) 'agent_dead' }
    try {
        if ($deadMark -and $running -and $aj -and $aj.pid -and (-not $alive) -and ($phase -ne 'stopping')) {
            if (-not (Test-Path -LiteralPath $deadMark)) {
                $stamp = "agent pid=$($aj.pid)@s$($aj.session) 不在了 @ $(Get-Date -Format 'HH:mm:ss')"
                [IO.File]::WriteAllText($deadMark, $stamp, (New-Object Text.UTF8Encoding($false)))
                if ((Get-Py) -and (Test-Path -LiteralPath $script:RunlogPy)) {
                    $lm0 = '（无）'
                    if ($last) {
                        $lm0 = "[$($last.src)/$($last.cat)] $([string]$last.msg)（$([int](Get-AgeS $last.ts))s 前）"
                    }
                    $m = "agent 不在：子会话可能已断开或被杀（$stamp）—— 卡点看最后事件 $lm0"
                    [void](Invoke-Py @($script:RunlogPy, 'emit', '--src', 'vdesk', '--cat', 'agent', '--level', 'warn', '--msg', $m, '--round', $rid) 6000)
                }
            }
        } elseif ($deadMark -and (Test-Path -LiteralPath $deadMark)) {
            try { [IO.File]::Delete($deadMark) } catch { }
        }
    } catch { }
    $judge = 'none'; $judgeTxt = '无进行中的轮次'; $judgeCol = $cDim
    if ($rid -and $running) {
        $age = 99999.0
        if ($last -and $last.ts) { $age = Get-AgeS ($last.ts) }
        elseif ($rj.start) { $age = Get-AgeS ($rj.start) }
        $isDead = $false
        try { $isDead = [bool]($deadMark -and (Test-Path -LiteralPath $deadMark)) } catch { }
        if ($isDead) {
            $deadTxt = 'agent 不在（子会话可能已断开/被杀）'
            try { $deadTxt = ([IO.File]::ReadAllText($deadMark, [Text.Encoding]::UTF8).Trim()) } catch { }
            $judge = 'stuck'
            $judgeTxt = "卡住：$deadTxt —— 看最后一条事件停在哪（已 $([int]$age)s 无新事件）"
            $judgeCol = [Drawing.Color]::FromArgb(255, 107, 107)
        }
        elseif ($age -gt 60) { $judge = 'stuck'; $judgeTxt = "卡住：已 $([int]$age)s 没有任何新事件（>60s）—— 看最后一条事件停在哪"; $judgeCol = [Drawing.Color]::FromArgb(255, 107, 107) }
        elseif ($age -gt 30) { $judge = 'warn'; $judgeTxt = "注意：已 $([int]$age)s 没有新事件（>30s）"; $judgeCol = [Drawing.Color]::FromArgb(255, 176, 80) }
        else { $judge = 'ok'; $judgeTxt = "正常（最后事件 $([Math]::Round($age, 1))s 前）"; $judgeCol = [Drawing.Color]::FromArgb(120, 220, 140) }
    } elseif ($rid) {
        $judge = 'closed'
        $judgeTxt = "轮次已结束（status=$($rj.status) / $($rj.close_reason)）"
        $judgeCol = $cDim
    }
    $hbTxt = '无'
    if ($hbTs) { $hbTxt = ("{0:N1}s 前" -f (Get-AgeS ($hbTs))) }
    $lastTxt = '无'
    if ($last) {
        $la = [Math]::Round((Get-AgeS $last.ts), 1)
        $lm = [string]$last.msg
        if ($lm.Length -gt 40) { $lm = $lm.Substring(0, 40) + '…' }
        $lastTxt = "${la}s 前 [$($last.src)/$($last.cat)] $lm"
    }
    $script:LblL1.Text = "轮次 $rid ｜ 阶段 $phase ｜ 会话 $sessTxt ｜ $agentTxt ｜ 画面 #$($script:LastSeq)"
    $script:LblL2.Text = "bridge: $bridge ｜ 心跳: $hbTxt ｜ 最后事件: $lastTxt"
    $script:LblL3.Text = "判定: [$judge] $judgeTxt ｜ 手动提示: " + $(if ($hintTxt) { $hintTxt } else { '（空）' })
    $script:LblL3.ForeColor = $judgeCol

    # 最近事件列表（跳过 heartbeat，只显示最后 12 条非心跳）
    $items = New-Object System.Collections.ArrayList
    $keyParts = @()
    $n = 0
    for ($i = $evs.Count - 1; $i -ge 0 -and $n -lt 12; $i--) {
        $e = $evs[$i]
        if ($e.cat -eq 'heartbeat') { continue }
        $n++
        $hms = ''
        if ($e.ts) { $hms = ([string]$e.ts).Substring(11, [Math]::Min(8, ([string]$e.ts).Length - 11)) }
        $dur = ''
        if ($null -ne $e.dur_ms) { $dur = " ($($e.dur_ms)ms)" }
        $msg = [string]$e.msg
        if ($msg.Length -gt 90) { $msg = $msg.Substring(0, 90) + '…' }
        [void]$items.Add("$hms [$($e.src)/$($e.cat)] $msg$dur")
        $keyParts += [string]$e.seq
    }
    $key = $keyParts -join ','
    if ($key -ne $script:EventsKey) {
        $script:EventsKey = $key
        $script:LstEvents.BeginUpdate()
        $script:LstEvents.Items.Clear()
        foreach ($it in $items) { [void]$script:LstEvents.Items.Add($it) }
        $script:LstEvents.EndUpdate()
    }
}

function Update-HintLabel {
    try {
        if (Test-Path -LiteralPath $script:HintFile) {
            $h = [IO.File]::ReadAllText($script:HintFile, [Text.Encoding]::UTF8).Trim()
            if ($h.Length -gt 70) { $h = $h.Substring(0, 70) + '…' }
            if ($h) { $script:LblHintInfo.Text = "user_hint: $h" }
        }
    } catch { }
}

function Get-ScreenPoint($e) {
    if ($script:ImgW -le 0 -or $script:ImgH -le 0 -or $script:Sw -le 0 -or $script:Sh -le 0) { return $null }
    $pw = $script:Pic.ClientSize.Width; $ph = $script:Pic.ClientSize.Height
    if ($pw -le 0 -or $ph -le 0) { return $null }
    $s = [Math]::Min($pw / $script:ImgW, $ph / $script:ImgH)
    $dw = $script:ImgW * $s; $dh = $script:ImgH * $s
    $ox = ($pw - $dw) / 2.0; $oy = ($ph - $dh) / 2.0
    $ix = ($e.X - $ox) / $s; $iy = ($e.Y - $oy) / $s
    if ($ix -lt 0 -or $iy -lt 0 -or $ix -ge $script:ImgW -or $iy -ge $script:ImgH) { return $null }
    $kx = $script:Sw / $script:ImgW; $ky = $script:Sh / $script:ImgH
    return @{ X = [int]($ix * $kx); Y = [int]($iy * $ky) }
}

function Invoke-AgentInput([string]$cmd) {
    if (-not $script:Takeover) { return }
    if (Test-AiBusy) {
        $script:BlockedUntil = [DateTime]::Now
        Update-ModeBar
        try { [Console]::Beep(880, 50) } catch { }
        return
    }
    $script:LastInputUtc = [DateTime]::UtcNow
    $r = Send-AgentCmd $cmd 2500
    $script:OwnEchoUntil = [DateTime]::Now.AddMilliseconds(1700)
    if ($null -eq $r) { $script:LastSent = "$cmd → 超时（agent 没回）" }
    elseif ($r.Length -gt 34) { $script:LastSent = "$cmd → " + $r.Substring(0, 34) }
    else { $script:LastSent = "$cmd → $r" }
    Update-ModeBar
}

function Enter-Takeover {
    if (-not $script:AgentAlive) {
        $script:LastSent = 'agent 不在，无法接管（先 vdesk.py start）'
        Update-ModeBar
        return
    }
    $script:Takeover = $true
    $script:LastInputUtc = [DateTime]::UtcNow
    $script:LastSent = ''
    $script:BtnTakeover.Text = '退出接管 (Esc)'
    $script:BtnTakeover.BackColor = [Drawing.Color]::FromArgb(170, 36, 36)
    Update-ModeBar
}

function Exit-Takeover([string]$why) {
    if (-not $script:Takeover) { return }
    $script:Takeover = $false
    # 把还按着的键松开
    foreach ($vk in @($script:HeldKeys)) {
        [void](Send-AgentCmd ("keyup|0x{0:X2}" -f [int]$vk) 800)
    }
    $script:HeldKeys.Clear()
    $script:DownPt = $null
    $script:Dragging = $false
    $script:BtnTakeover.Text = '进入接管模式'
    $script:BtnTakeover.BackColor = $cBtn
    $script:LastSent = "已退出接管（$why）"
    Update-ModeBar
}

function Do-Handled {
    $txt = ''
    try { $txt = $script:TxtHint.Text.Trim() } catch { }
    if (-not $txt) { $txt = '监视窗：已手动处理当前异常/卡点，AI 请重新读状态后继续' }
    $ok = $false
    if ((Get-Py) -and (Test-Path -LiteralPath $script:RunlogPy)) {
        $r = Invoke-Py @($script:RunlogPy, 'hint', '-') 6000 $txt
        if ($r.code -eq 0) { $ok = $true }
    }
    if (-not $ok) {
        try { [IO.File]::WriteAllText($script:HintFile, $txt + "`n", (New-Object Text.UTF8Encoding($false))) } catch { }
    }
    $script:BtnHandled.Text = '已写入 ✓'
    $script:HandledAt = [DateTime]::Now
    $script:LblHintInfo.Text = "user_hint 已写入 ($(Get-Date -Format 'HH:mm:ss'))" + $(if ($ok) { '' } else { ' [仅文件：runlog 不可用]' }) + "：$txt"
    try { $script:TxtHint.Text = '' } catch { }
    $script:EventsKey = ''      # 强制下一拍刷新事件列表
}

function Do-Replay {
    $rid = $script:RoundId
    if (-not $rid) { $rid = Get-CurrentRound }
    if (-not $rid) { $script:LblHintInfo.Text = '没有可打开的轮次（current.txt 为空）'; return }
    $tp = Join-Path (Join-Path $script:RlRoot $rid) 'timeline.html'
    if (-not (Test-Path -LiteralPath $tp)) {
        if ((Get-Py) -and (Test-Path -LiteralPath $script:RunlogPy)) {
            [void](Invoke-Py @($script:RunlogPy, 'render', '--round', $rid) 8000)
        }
    }
    if (Test-Path -LiteralPath $tp) { Start-Process -FilePath $tp }
    else { $script:LblHintInfo.Text = "找不到 $tp（本轮还没生成 timeline.html）" }
}

function Send-Heartbeat {
    if (-not (Test-Path -LiteralPath $script:RunlogPy)) { return }
    if (-not (Get-Py)) { return }
    try {
        if ($script:HbProc -and -not $script:HbProc.HasExited) { return }
        $psi = New-Object Diagnostics.ProcessStartInfo
        $psi.FileName = (Get-Py)
        $psi.Arguments = (Quote-Arg $script:RunlogPy) + ' heartbeat'
        $psi.UseShellExecute = $false
        $psi.CreateNoWindow = $true
        $psi.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
        $script:HbProc = [Diagnostics.Process]::Start($psi)
    } catch { }
}

function Touch-LiveOn {
    try {
        if (-not (Test-Path -LiteralPath $script:Base)) { [void][IO.Directory]::CreateDirectory($script:Base) }
        if (-not (Test-Path -LiteralPath $script:LiveOn)) {
            [IO.File]::WriteAllText($script:LiveOn, 'viewer', (New-Object Text.UTF8Encoding($false)))
        } else {
            [IO.File]::SetLastWriteTimeUtc($script:LiveOn, [DateTime]::UtcNow)
        }
    } catch { }
}

# =========================================================================== 画面鼠标/键盘（接管模式）
$script:Pic.Add_MouseDown({
    param($s, $e)
    if (-not $script:Takeover) { return }
    $pt = Get-ScreenPoint $e
    if (-not $pt) { return }
    if ($e.Button -eq [Windows.Forms.MouseButtons]::Left) {
        $script:DownPt = $pt
        $script:DownViewX = $e.X
        $script:DownViewY = $e.Y
        $script:Dragging = $false
        $script:DragStart = [DateTime]::Now
    } elseif ($e.Button -eq [Windows.Forms.MouseButtons]::Right) {
        Invoke-AgentInput ("click|{0}|{1}|r" -f $pt.X, $pt.Y)
    }
})

$script:Pic.Add_MouseMove({
    param($s, $e)
    if (-not $script:Takeover -or -not $script:DownPt) { return }
    if (-not $script:Dragging) {
        $dx = $e.X - $script:DownViewX; $dy = $e.Y - $script:DownViewY
        if (($dx * $dx + $dy * $dy) -gt 36) { $script:Dragging = $true }
    }
})

$script:Pic.Add_MouseUp({
    param($s, $e)
    if (-not $script:Takeover -or -not $script:DownPt) { return }
    if ($e.Button -ne [Windows.Forms.MouseButtons]::Left) { return }
    $pt = Get-ScreenPoint $e
    $start = $script:DownPt
    $wasDrag = $script:Dragging
    $ms = [int](([DateTime]::Now - $script:DragStart).TotalMilliseconds)
    $script:DownPt = $null
    $script:Dragging = $false
    if (-not $pt) { return }
    if ($wasDrag) {
        if ($ms -lt 120) { $ms = 120 }
        if ($ms -gt 1500) { $ms = 1500 }
        Invoke-AgentInput ("drag|{0}|{1}|{2}|{3}|{4}" -f $start.X, $start.Y, $pt.X, $pt.Y, $ms)
    } else {
        Invoke-AgentInput ("click|{0}|{1}|l" -f $pt.X, $pt.Y)
    }
})

# 滚轮：PictureBox 不可获焦，WinForms 的 WM_MOUSEWHEEL 会发给有焦点的控件 → 挂到窗体级（窗体默认持有焦点）
$form.Add_MouseWheel({
    param($s, $e)
    if (-not $script:Takeover) { return }
    $n = [int]($e.Delta / 120)
    if ($n -eq 0) { $n = $(if ($e.Delta -gt 0) { 1 } else { -1 }) }
    Invoke-AgentInput ("wheel|$n")
})

$form.Add_KeyDown({
    param($s, $e)
    if ($e.KeyCode -eq [Windows.Forms.Keys]::Escape -and $script:Takeover) {
        Exit-Takeover 'Esc'
        $e.Handled = $true
        $e.SuppressKeyPress = $true
        return
    }
    if (-not $script:Takeover) { return }
    if ($script:TxtHint.Focused) { return }
    if ($e.Alt) { return }
    $vk = [int]$e.KeyCode
    if (-not $script:HeldKeys.Contains($vk)) {
        [void]$script:HeldKeys.Add($vk)
        Invoke-AgentInput ("keydown|0x{0:X2}" -f $vk)
    }
    $e.Handled = $true
    $e.SuppressKeyPress = $true
})

$form.Add_KeyUp({
    param($s, $e)
    if (-not $script:Takeover) { return }
    $vk = [int]$e.KeyCode
    if ($script:HeldKeys.Contains($vk)) {
        $script:HeldKeys.Remove($vk)
        Invoke-AgentInput ("keyup|0x{0:X2}" -f $vk)
    }
})

# 失焦 → 自动退出接管
$form.Add_Deactivate({
    if ($script:Takeover) { Exit-Takeover '窗口失焦' }
})

# 按钮
$script:BtnPause.Add_Click({
    $script:Paused = -not $script:Paused
    $script:BtnPause.Text = $(if ($script:Paused) { '继续画面' } else { '暂停画面' })
    $script:BtnPause.BackColor = $(if ($script:Paused) { [Drawing.Color]::FromArgb(96, 78, 30) } else { $cBtn })
    $script:ModeKey = ''
    Update-ModeBar
})

$script:BtnTakeover.Add_Click({
    if ($script:Takeover) { Exit-Takeover '手动' } else { Enter-Takeover }
})

$script:BtnHandled.Add_Click({ Do-Handled })
$script:BtnReplay.Add_Click({ Do-Replay })

$form.Add_Shown({
    Touch-LiveOn
    Set-HintLayout
    Update-Frame
    Update-Status
    Update-HintLabel
    $script:BtnHandled.Text = '已手动处理'
})

$form.Add_FormClosing({
    if ($script:Takeover) { Exit-Takeover '关闭窗口' }
    try { if (Test-Path -LiteralPath $script:LiveOn) { Remove-Item -LiteralPath $script:LiveOn -Force } } catch { }
    try { $script:Mutex.ReleaseMutex() } catch { }
})

# =========================================================================== 定时器
$script:TmrFrame = New-Object Windows.Forms.Timer
$script:TmrFrame.Interval = 500
$script:TmrFrame.Add_Tick({ Update-Frame })

$script:TmrStatus = New-Object Windows.Forms.Timer
$script:TmrStatus.Interval = 1000
$script:TmrStatus.Add_Tick({
    try { Update-Status } catch { }
    try { Touch-LiveOn } catch { }
    try {
        if ($script:Takeover -and ([DateTime]::UtcNow - $script:LastInputUtc).TotalMinutes -ge $script:TakeoverIdleMin) {
            Exit-Takeover ("{0:0.##} 分钟无操作" -f $script:TakeoverIdleMin)
        }
    } catch { }
    # 已手动处理按钮 2.5s 后复位
    try {
        if ($script:BtnHandled.Text -ne '已手动处理') {
            if (-not $script:HandledAt) { $script:HandledAt = [DateTime]::Now }
            elseif (([DateTime]::Now - $script:HandledAt).TotalSeconds -gt 2.5) { $script:BtnHandled.Text = '已手动处理'; $script:HandledAt = $null }
        }
    } catch { }
})

$script:TmrHb = New-Object Windows.Forms.Timer
$script:TmrHb.Interval = 5000
$script:TmrHb.Add_Tick({ Send-Heartbeat })

$script:TmrFrame.Start()
$script:TmrStatus.Start()
$script:TmrHb.Start()

[void]$form.ShowDialog()
