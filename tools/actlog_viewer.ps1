# actlog_viewer.ps1 — 「AI 干了什么」常驻置顶小窗 + 系统托盘图标（PowerShell + WinForms 单进程）
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\actlog_viewer.ps1
#   或双击 tools\actlog_viewer.cmd
#   带 -Settings 启动会直接弹出设置窗口
#
# 悬浮窗：无边框 / 置顶 / 不抢焦点（WS_EX_NOACTIVATE）/ 拖动标题栏移动 / 双击标题栏切换大小 /
#         右键菜单（设置 · 隐藏到托盘 · 回到右下角 · 缩小放大 · 清空显示 · 退出）/ 700ms 轮询
# 托盘图标：左键单击 = 显示/隐藏悬浮窗；右键菜单 = 显示/隐藏悬浮窗 · 设置… · 回到右下角 · 退出
# 设置：轮询间隔 / 最多显示条数 / 不透明度 / 始终置顶 / 日志详细度（精简·标准·详细）/ 只看失败
#       → 存到 modgen\logs\viewer_settings.json
# 显示：记录里有 zh 字段（中文标题/要点/原因/建议/日志摘录，见 modgen\actlog_zh.py）优先显示中文；
#       旧记录没有 zh 就回退显示 summary。三档详细度在设置窗口里选（立即生效）。
# 依赖：modgen\logs\actions.jsonl（modgen 与 tools 脚本运行时自动写入）
param(
    [string]$LogFile = '',
    [int]$IntervalMs = 700,
    [int]$MaxLines = 16,
    [switch]$Settings
)

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$script:Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if (-not $LogFile) { $LogFile = Join-Path $script:Root 'modgen\logs\actions.jsonl' }
$script:LogPath = $LogFile
$script:SettingsPath = Join-Path $script:Root 'modgen\logs\viewer_settings.json'

# 单实例（已有窗口就不重复开）
$script:createdNew = $false
$script:Mutex = New-Object System.Threading.Mutex($true, 'Local\Doubao_ActLogViewer', [ref]$script:createdNew)
if (-not $script:createdNew) { exit 0 }

if (-not ('Win32.ActLogU32' -as [type])) {
    Add-Type -Namespace Win32 -Name ActLogU32 -MemberDefinition @'
[DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr hWnd, int nIndex);
[DllImport("user32.dll")] public static extern int SetWindowLong(IntPtr hWnd, int nIndex, int dwNewLong);
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
'@
}

# ---- 配置：默认值 ← 命令行参数；再用设置文件覆盖 ----
$script:Cfg = @{
    IntervalMs = [Math]::Min(5000, [Math]::Max(200, [int]$IntervalMs))
    MaxLines   = [Math]::Min(60, [Math]::Max(3, [int]$MaxLines))
    Opacity    = 0.92
    TopMost    = $true
    Level      = 'std'
    OnlyFail   = $false
}
if (Test-Path -LiteralPath $script:SettingsPath) {
    try {
        $j = Get-Content -LiteralPath $script:SettingsPath -Encoding UTF8 -Raw | ConvertFrom-Json
        if ($null -ne $j.intervalMs) { $script:Cfg.IntervalMs = [Math]::Min(5000, [Math]::Max(200, [int]$j.intervalMs)) }
        if ($null -ne $j.maxLines) { $script:Cfg.MaxLines = [Math]::Min(60, [Math]::Max(3, [int]$j.maxLines)) }
        if ($null -ne $j.opacity) { $script:Cfg.Opacity = [Math]::Min(1.0, [Math]::Max(0.3, [double]$j.opacity)) }
        if ($null -ne $j.topMost) { $script:Cfg.TopMost = [bool]$j.topMost }
        if ($null -ne $j.level) {
            $lv0 = [string]$j.level
            if ($lv0 -eq 'min' -or $lv0 -eq 'std' -or $lv0 -eq 'detail') { $script:Cfg.Level = $lv0 }
        }
        if ($null -ne $j.onlyFail) { $script:Cfg.OnlyFail = [bool]$j.onlyFail }
    } catch {}
}

$C_BG   = [System.Drawing.Color]::FromArgb(22, 24, 29)
$C_HEAD = [System.Drawing.Color]::FromArgb(32, 37, 47)
$C_TEXT = [System.Drawing.Color]::FromArgb(216, 222, 233)
$C_DIM  = [System.Drawing.Color]::FromArgb(110, 118, 135)
$C_OK   = [System.Drawing.Color]::FromArgb(74, 222, 128)
$C_FAIL = [System.Drawing.Color]::FromArgb(248, 113, 113)
$C_TOOL = [System.Drawing.Color]::FromArgb(125, 211, 252)
$C_CMD  = [System.Drawing.Color]::FromArgb(251, 191, 36)

$script:W_BIG = 560; $script:H_BIG = 330
$script:W_SMALL = 380; $script:H_SMALL = 210
$script:big = $true

$form = New-Object System.Windows.Forms.Form
$form.Text = 'AI 操作记录'
$form.FormBorderStyle = [System.Windows.Forms.FormBorderStyle]::None
$form.StartPosition = [System.Windows.Forms.FormStartPosition]::Manual
$form.ShowInTaskbar = $false
$form.TopMost = [bool]$script:Cfg.TopMost
$form.BackColor = $C_BG
$form.Opacity = [double]$script:Cfg.Opacity
$form.Size = New-Object System.Drawing.Size($script:W_BIG, $script:H_BIG)

$title = New-Object System.Windows.Forms.Label
$title.Dock = 'Top'
$title.Height = 26
$title.BackColor = $C_HEAD
$title.ForeColor = $C_TOOL
$title.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 9, [System.Drawing.FontStyle]::Bold)
$title.TextAlign = [System.Drawing.ContentAlignment]::MiddleLeft
$title.Padding = New-Object System.Windows.Forms.Padding(8, 0, 0, 0)
$title.Text = 'AI 操作记录  ·  等待第一条记录…'

$rtb = New-Object System.Windows.Forms.RichTextBox
$rtb.Dock = 'Fill'
$rtb.ReadOnly = $true
$rtb.BorderStyle = [System.Windows.Forms.BorderStyle]::None
$rtb.BackColor = $C_BG
$rtb.ForeColor = $C_TEXT
$rtb.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 9)
$rtb.WordWrap = $true
$rtb.DetectUrls = $false
$rtb.ScrollBars = [System.Windows.Forms.RichTextBoxScrollBars]::Vertical

$form.Controls.Add($rtb)
$form.Controls.Add($title)

function Set-BottomRight {
    $wa = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
    $form.Left = $wa.Right - $form.Width - 18
    $form.Top = $wa.Bottom - $form.Height - 18
}

function Read-ActLog {
    if (-not (Test-Path -LiteralPath $script:LogPath)) { return @() }
    try {
        $fs = [System.IO.File]::Open($script:LogPath, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
        $sr = New-Object System.IO.StreamReader($fs, [System.Text.Encoding]::UTF8)
        $txt = $sr.ReadToEnd()
        $sr.Close(); $fs.Close()
        if ([string]::IsNullOrEmpty($txt)) { return @() }
        return @($txt -split "`r?`n" | Where-Object { $_.Trim().Length -gt 0 })
    } catch { return @() }
}

$script:lastSig = ''
$script:baseline = 0

function Add-RtbLine {
    param([string]$text, $color)
    try {
        $rtb.SelectionStart = $rtb.TextLength
        $rtb.SelectionLength = 0
        $rtb.SelectionColor = $color
        $rtb.AppendText($text + "`n")
    } catch {}
}

function Update-ActLog {
    $lines = @(Read-ActLog)
    $total = $lines.Count
    $lv = [string]$script:Cfg.Level
    $onlyFail = [bool]$script:Cfg.OnlyFail
    $sig = "$total|$($script:baseline)|$($form.Width)|$($form.Height)|$lv|$onlyFail"
    if ($sig -eq $script:lastSig) { return }
    $script:lastSig = $sig

    $slice = @($lines | Select-Object -Skip $script:baseline | Select-Object -Last ([int]$script:Cfg.MaxLines))
    $rtb.SuspendLayout()
    $rtb.Clear()
    $drawn = 0
    $lastTime = ''
    if ($slice.Count -eq 0) {
        Add-RtbLine '(暂无记录)' $C_DIM
        Add-RtbLine '' $C_DIM
        Add-RtbLine 'modgen / tools 脚本运行时会自动写入:' $C_DIM
        Add-RtbLine "$($script:LogPath)" $C_DIM
    }
    foreach ($ln in $slice) {
        try { $e = $ln | ConvertFrom-Json } catch { continue }
        $isFail = ($e.ok -eq $false)
        if ($onlyFail -and -not $isFail) { continue }
        $drawn++

        $t = [string]$e.time
        if ($t.Length -ge 19) { $t = $t.Substring(11) }
        $mark = '····'; $markColor = $C_DIM
        if ($e.ok -eq $true) { $mark = ' OK '; $markColor = $C_OK }
        elseif ($e.ok -eq $false) { $mark = 'FAIL'; $markColor = $C_FAIL }
        $ms = ''
        if ($null -ne $e.ms) {
            if ([double]$e.ms -lt 1000) { $ms = "$($e.ms)ms" } else { $ms = ('{0:N1}s' -f ([double]$e.ms / 1000.0)) }
        }

        # zh：中文人话（标题 / 要点 / 原因 / 建议 / 日志摘录）；旧记录没有就用 summary / detail
        $zh = $e.zh
        $titleText = ''
        if ($null -ne $zh -and $zh.title) { $titleText = [string]$zh.title }
        elseif ($null -ne $e.summary) { $titleText = [string]$e.summary }

        # —— 第 1 行：时间 [OK] tool cmd  中文标题 (耗时) ——
        $rtb.SelectionStart = $rtb.TextLength
        $rtb.SelectionLength = 0
        $rtb.SelectionColor = $C_DIM; $rtb.AppendText("$t ")
        $rtb.SelectionColor = $markColor; $rtb.AppendText("[$mark] ")
        $rtb.SelectionColor = $C_TOOL; $rtb.AppendText([string]$e.tool)
        if ($e.cmd) { $rtb.SelectionColor = $C_CMD; $rtb.AppendText(" $($e.cmd)") }
        $rtb.SelectionColor = $C_TEXT; $rtb.AppendText("  $titleText")
        if ($ms) { $rtb.SelectionColor = $C_DIM; $rtb.AppendText("  ($ms)") }
        $rtb.AppendText("`n")
        $lastTime = $t

        if ($lv -eq 'min') { continue }

        if ($null -ne $zh) {
            if ($zh.why) { Add-RtbLine ('      原因：' + [string]$zh.why) $C_FAIL }
            if ($zh.hint) { Add-RtbLine ('      建议：' + [string]$zh.hint) $C_OK }
            $bl = @()
            if ($null -ne $zh.bullets) { $bl = @($zh.bullets) }
            if ($bl.Count -gt 0) {
                $take = $bl.Count
                if ($lv -ne 'detail' -and $take -gt 3) { $take = 3 }
                for ($i = 0; $i -lt $take; $i++) { Add-RtbLine ('      · ' + [string]$bl[$i]) $C_TEXT }
                if ($lv -ne 'detail' -and $bl.Count -gt 3) {
                    Add-RtbLine ("      … 还有 $($bl.Count - 3) 条（设置里切「详细」可看）") $C_DIM
                }
            }
            if ($lv -eq 'detail' -and $null -ne $zh.logs) {
                $lg = @($zh.logs)
                $lt = [Math]::Min(3, $lg.Count)
                for ($i = 0; $i -lt $lt; $i++) { Add-RtbLine ('      日志：' + [string]$lg[$i]) $C_DIM }
            }
        }

        if ($lv -eq 'detail') {
            if ($null -ne $e.argv) {
                $av = @($e.argv)
                if ($av.Count -gt 0) {
                    $avText = (@($av | ForEach-Object { [string]$_ }) -join ' ')
                    if ($avText.Length -gt 180) { $avText = $avText.Substring(0, 179) + '…' }
                    Add-RtbLine ('      参数：' + $avText) $C_DIM
                }
            }
            if ($null -ne $e.detail) {
                $dText = [string]$e.detail
                if ($dText.Length -gt 220) { $dText = $dText.Substring(0, 219) + '…' }
                Add-RtbLine ('      原始：' + $dText) $C_DIM
            }
        }
    }
    if ($drawn -eq 0 -and $slice.Count -gt 0) {
        Add-RtbLine '(当前开着「只看失败」—— 这几条里没有失败记录)' $C_DIM
    }
    $rtb.SelectionStart = $rtb.TextLength
    $rtb.SelectionLength = 0
    $rtb.ScrollToCaret()
    $rtb.ResumeLayout()

    $shown = $total - $script:baseline
    if ($onlyFail -and $drawn -ne $shown) { $shownText = "$drawn 条失败 / 共 $shown 条" }
    else { $shownText = "$shown 条" }
    $lvName = '标准'
    if ($lv -eq 'min') { $lvName = '精简' } elseif ($lv -eq 'detail') { $lvName = '详细' }
    $title.Text = "AI 操作记录  ·  $shownText  ·  $lastTime  ·  详细度:$lvName  ·  [拖动移动 / 右键菜单]"
}

function Toggle-Size {
    $script:big = -not $script:big
    if ($script:big) {
        $form.Size = New-Object System.Drawing.Size($script:W_BIG, $script:H_BIG)
    } else {
        $form.Size = New-Object System.Drawing.Size($script:W_SMALL, $script:H_SMALL)
    }
}

function Apply-Cfg {
    try {
        $timer.Interval = [Math]::Max(200, [int]$script:Cfg.IntervalMs)
        $form.Opacity = [Math]::Min(1.0, [Math]::Max(0.3, [double]$script:Cfg.Opacity))
        $form.TopMost = [bool]$script:Cfg.TopMost
        $script:lastSig = ''
        Update-ActLog
    } catch {}
}

function Save-Cfg {
    try {
        $o = [ordered]@{
            intervalMs = [int]$script:Cfg.IntervalMs
            maxLines   = [int]$script:Cfg.MaxLines
            opacity    = [double]$script:Cfg.Opacity
            topMost    = [bool]$script:Cfg.TopMost
            level      = [string]$script:Cfg.Level
            onlyFail   = [bool]$script:Cfg.OnlyFail
        }
        $o | ConvertTo-Json | Set-Content -LiteralPath $script:SettingsPath -Encoding UTF8
    } catch {}
}

# ---- 显示 / 隐藏悬浮窗（SW_HIDE / SW_SHOWNOACTIVATE —— 不抢焦点） ----
$script:OverlayVisible = $true

function Toggle-Overlay {
    try {
        if ($script:OverlayVisible) {
            [void][Win32.ActLogU32]::ShowWindow($form.Handle, 0)
            $script:OverlayVisible = $false
        } else {
            [void][Win32.ActLogU32]::ShowWindow($form.Handle, 4)
            $script:OverlayVisible = $true
            $script:lastSig = ''
            Update-ActLog
        }
    } catch {}
    try { $tmiToggle.Text = $(if ($script:OverlayVisible) { '隐藏悬浮窗' } else { '显示悬浮窗' }) } catch {}
}

function Show-Overlay {
    if (-not $script:OverlayVisible) { Toggle-Overlay }
}

# ---- 设置窗口 ----
$script:SettingsForm = $null

function Open-Settings {
    if ($null -ne $script:SettingsForm -and -not $script:SettingsForm.IsDisposed) {
        try { $script:SettingsForm.Activate() } catch {}
        return
    }
    $sf = New-Object System.Windows.Forms.Form
    $sf.Text = 'AI 操作记录 · 设置'
    $sf.FormBorderStyle = [System.Windows.Forms.FormBorderStyle]::FixedDialog
    $sf.MaximizeBox = $false
    $sf.MinimizeBox = $false
    $sf.StartPosition = [System.Windows.Forms.FormStartPosition]::CenterScreen
    $sf.ClientSize = New-Object System.Drawing.Size(388, 312)
    $sf.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 9.5)
    $sf.TopMost = $true
    $sf.BackColor = [System.Drawing.Color]::FromArgb(246, 247, 250)

    $lbl1 = New-Object System.Windows.Forms.Label
    $lbl1.Text = '轮询间隔（毫秒）'
    $lbl1.Location = New-Object System.Drawing.Point(18, 22)
    $lbl1.Size = New-Object System.Drawing.Size(150, 24)

    $numInterval = New-Object System.Windows.Forms.NumericUpDown
    $numInterval.Minimum = 200
    $numInterval.Maximum = 5000
    $numInterval.Increment = 100
    $numInterval.Value = [Math]::Min(5000, [Math]::Max(200, [int]$script:Cfg.IntervalMs))
    $numInterval.Location = New-Object System.Drawing.Point(185, 20)
    $numInterval.Size = New-Object System.Drawing.Size(110, 26)

    $lbl2 = New-Object System.Windows.Forms.Label
    $lbl2.Text = '最多显示条数'
    $lbl2.Location = New-Object System.Drawing.Point(18, 58)
    $lbl2.Size = New-Object System.Drawing.Size(150, 24)

    $numLines = New-Object System.Windows.Forms.NumericUpDown
    $numLines.Minimum = 3
    $numLines.Maximum = 60
    $numLines.Value = [Math]::Min(60, [Math]::Max(3, [int]$script:Cfg.MaxLines))
    $numLines.Location = New-Object System.Drawing.Point(185, 56)
    $numLines.Size = New-Object System.Drawing.Size(110, 26)

    $lbl3 = New-Object System.Windows.Forms.Label
    $lbl3.Text = '不透明度（%）'
    $lbl3.Location = New-Object System.Drawing.Point(18, 94)
    $lbl3.Size = New-Object System.Drawing.Size(150, 24)

    $numOpacity = New-Object System.Windows.Forms.NumericUpDown
    $numOpacity.Minimum = 30
    $numOpacity.Maximum = 100
    $numOpacity.Value = [Math]::Min(100, [Math]::Max(30, [int][Math]::Round([double]$script:Cfg.Opacity * 100)))
    $numOpacity.Location = New-Object System.Drawing.Point(185, 92)
    $numOpacity.Size = New-Object System.Drawing.Size(110, 26)

    $lbl4 = New-Object System.Windows.Forms.Label
    $lbl4.Text = '日志详细度'
    $lbl4.Location = New-Object System.Drawing.Point(18, 130)
    $lbl4.Size = New-Object System.Drawing.Size(150, 24)

    $cmbLevel = New-Object System.Windows.Forms.ComboBox
    $cmbLevel.DropDownStyle = [System.Windows.Forms.ComboBoxStyle]::DropDownList
    [void]$cmbLevel.Items.Add('精简（一行标题）')
    [void]$cmbLevel.Items.Add('标准（标题+要点+原因）')
    [void]$cmbLevel.Items.Add('详细（要点+日志+参数）')
    switch ([string]$script:Cfg.Level) {
        'min' { $cmbLevel.SelectedIndex = 0 }
        'detail' { $cmbLevel.SelectedIndex = 2 }
        default { $cmbLevel.SelectedIndex = 1 }
    }
    $cmbLevel.Location = New-Object System.Drawing.Point(185, 128)
    $cmbLevel.Size = New-Object System.Drawing.Size(190, 26)

    $chkTop = New-Object System.Windows.Forms.CheckBox
    $chkTop.Text = '悬浮窗始终置顶'
    $chkTop.AutoSize = $true
    $chkTop.Checked = [bool]$script:Cfg.TopMost
    $chkTop.Location = New-Object System.Drawing.Point(18, 166)

    $chkFail = New-Object System.Windows.Forms.CheckBox
    $chkFail.Text = '只看失败（隐藏成功的记录）'
    $chkFail.AutoSize = $true
    $chkFail.Checked = [bool]$script:Cfg.OnlyFail
    $chkFail.Location = New-Object System.Drawing.Point(185, 166)

    $btnApply = New-Object System.Windows.Forms.Button
    $btnApply.Text = '应用'
    $btnApply.Location = New-Object System.Drawing.Point(18, 204)
    $btnApply.Size = New-Object System.Drawing.Size(64, 30)

    $btnDefault = New-Object System.Windows.Forms.Button
    $btnDefault.Text = '恢复默认'
    $btnDefault.Location = New-Object System.Drawing.Point(88, 204)
    $btnDefault.Size = New-Object System.Drawing.Size(80, 30)

    $btnClear = New-Object System.Windows.Forms.Button
    $btnClear.Text = '清空显示'
    $btnClear.Location = New-Object System.Drawing.Point(174, 204)
    $btnClear.Size = New-Object System.Drawing.Size(80, 30)

    $btnPos = New-Object System.Windows.Forms.Button
    $btnPos.Text = '回到右下角'
    $btnPos.Location = New-Object System.Drawing.Point(260, 204)
    $btnPos.Size = New-Object System.Drawing.Size(96, 30)

    $btnShowHide = New-Object System.Windows.Forms.Button
    $btnShowHide.Text = $(if ($script:OverlayVisible) { '隐藏悬浮窗' } else { '显示悬浮窗' })
    $btnShowHide.Location = New-Object System.Drawing.Point(18, 252)
    $btnShowHide.Size = New-Object System.Drawing.Size(96, 30)

    $btnClose = New-Object System.Windows.Forms.Button
    $btnClose.Text = '关闭'
    $btnClose.Location = New-Object System.Drawing.Point(294, 252)
    $btnClose.Size = New-Object System.Drawing.Size(76, 30)

    $sf.Controls.AddRange(@($lbl1, $numInterval, $lbl2, $numLines, $lbl3, $numOpacity,
                           $lbl4, $cmbLevel, $chkTop, $chkFail,
                           $btnApply, $btnDefault, $btnClear, $btnPos, $btnShowHide, $btnClose))

    # 注意：PowerShell 的 WinForms 事件处理器拿不到函数局部变量（实测全是 $null）
    #       → 控件存进 $script:SCtl，处理器里统一走 $script:SCtl / $script:SettingsForm
    $script:SCtl = @{
        Interval = $numInterval
        Lines    = $numLines
        Opacity  = $numOpacity
        Top      = $chkTop
        Level    = $cmbLevel
        Fail     = $chkFail
        ShowHide = $btnShowHide
    }

    $btnApply.Add_Click({
        $c = $script:SCtl
        $script:Cfg.IntervalMs = [int]$c.Interval.Value
        $script:Cfg.MaxLines = [int]$c.Lines.Value
        $script:Cfg.Opacity = [double]$c.Opacity.Value / 100.0
        $script:Cfg.TopMost = [bool]$c.Top.Checked
        $lvPick = @('min', 'std', 'detail')
        $idx = [int]$c.Level.SelectedIndex
        if ($idx -ge 0 -and $idx -le 2) { $script:Cfg.Level = $lvPick[$idx] }
        $script:Cfg.OnlyFail = [bool]$c.Fail.Checked
        Apply-Cfg
        Save-Cfg
    })
    $btnDefault.Add_Click({
        $c = $script:SCtl
        $c.Interval.Value = 700
        $c.Lines.Value = 16
        $c.Opacity.Value = 92
        $c.Top.Checked = $true
        $c.Level.SelectedIndex = 1
        $c.Fail.Checked = $false
    })
    $btnClear.Add_Click({
        $script:baseline = @(Read-ActLog).Count
        $script:lastSig = ''
        Update-ActLog
    })
    $btnPos.Add_Click({
        Show-Overlay
        Set-BottomRight
    })
    $btnShowHide.Add_Click({
        Toggle-Overlay
        $script:SCtl.ShowHide.Text = $(if ($script:OverlayVisible) { '隐藏悬浮窗' } else { '显示悬浮窗' })
    })
    $btnClose.Add_Click({ $script:SettingsForm.Close() })

    $script:SettingsForm = $sf
    $sf.Show()
}

function Exit-Viewer {
    try { $timer.Stop() } catch {}
    try { if ($null -ne $script:SettingsForm -and -not $script:SettingsForm.IsDisposed) { $script:SettingsForm.Close() } } catch {}
    try { $ni.Visible = $false; $ni.Dispose() } catch {}
    try { $form.Close() } catch {}
    try { [System.Windows.Forms.Application]::Exit() } catch {}
}

# ---- 托盘图标（自绘 32x32：深色圆 + 三条日志线） ----
function New-ActLogTrayIcon {
    $bmp = New-Object System.Drawing.Bitmap 32, 32
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.Clear([System.Drawing.Color]::Transparent)
    $brBg = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(24, 28, 36))
    $pen = New-Object System.Drawing.Pen ([System.Drawing.Color]::FromArgb(125, 211, 252)), 2
    $g.FillEllipse($brBg, 1, 1, 30, 30)
    $g.DrawEllipse($pen, 2, 2, 28, 28)
    $br1 = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(74, 222, 128))
    $br2 = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(125, 211, 252))
    $br3 = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(251, 191, 36))
    $g.FillRectangle($br1, 8, 9, 16, 3)
    $g.FillRectangle($br2, 8, 15, 12, 3)
    $g.FillRectangle($br3, 8, 21, 16, 3)
    $g.Dispose()
    $script:TrayBmp = $bmp
    return [System.Drawing.Icon]::FromHandle($bmp.GetHicon())
}

$ni = New-Object System.Windows.Forms.NotifyIcon
$ni.Icon = New-ActLogTrayIcon
$ni.Text = 'AI 操作记录（左键显示/隐藏 · 右键菜单）'
$ni.Visible = $true

$trayMenu = New-Object System.Windows.Forms.ContextMenuStrip
$tmiToggle = New-Object System.Windows.Forms.ToolStripMenuItem('隐藏悬浮窗')
$tmiSettings = New-Object System.Windows.Forms.ToolStripMenuItem('设置…')
$tmiTop = New-Object System.Windows.Forms.ToolStripMenuItem('回到右下角')
$tmiSep = New-Object System.Windows.Forms.ToolStripSeparator
$tmiExit = New-Object System.Windows.Forms.ToolStripMenuItem('退出')
[void]$trayMenu.Items.Add($tmiToggle)
[void]$trayMenu.Items.Add($tmiSettings)
[void]$trayMenu.Items.Add($tmiTop)
[void]$trayMenu.Items.Add($tmiSep)
[void]$trayMenu.Items.Add($tmiExit)
$ni.ContextMenuStrip = $trayMenu

$tmiToggle.Add_Click({ Toggle-Overlay })
$tmiSettings.Add_Click({ Open-Settings })
$tmiTop.Add_Click({ Show-Overlay; Set-BottomRight })
$tmiExit.Add_Click({ Exit-Viewer })
$ni.Add_MouseClick({ param($s, $e) if ($e.Button -eq [System.Windows.Forms.MouseButtons]::Left) { Toggle-Overlay } })

# 悬浮窗自己的右键菜单
$menu = New-Object System.Windows.Forms.ContextMenuStrip
$miSet = New-Object System.Windows.Forms.ToolStripMenuItem('设置…')
$miHide = New-Object System.Windows.Forms.ToolStripMenuItem('隐藏到托盘')
$miTop = New-Object System.Windows.Forms.ToolStripMenuItem('回到右下角')
$miSize = New-Object System.Windows.Forms.ToolStripMenuItem('缩小 / 放大')
$miClear = New-Object System.Windows.Forms.ToolStripMenuItem('清空显示')
$miSep = New-Object System.Windows.Forms.ToolStripSeparator
$miExit = New-Object System.Windows.Forms.ToolStripMenuItem('退出')
[void]$menu.Items.Add($miSet)
[void]$menu.Items.Add($miHide)
[void]$menu.Items.Add($miTop)
[void]$menu.Items.Add($miSize)
[void]$menu.Items.Add($miClear)
[void]$menu.Items.Add($miSep)
[void]$menu.Items.Add($miExit)
$miSet.Add_Click({ Open-Settings })
$miHide.Add_Click({ Toggle-Overlay })
$miTop.Add_Click({ Set-BottomRight })
$miSize.Add_Click({ Toggle-Size })
$miClear.Add_Click({ $script:baseline = @(Read-ActLog).Count; $script:lastSig = ''; Update-ActLog })
$miExit.Add_Click({ Exit-Viewer })

# 拖动 + 右键
$script:dragging = $false
$script:dx0 = 0
$script:dy0 = 0
$onDown = { param($s, $e)
    if ($e.Button -eq [System.Windows.Forms.MouseButtons]::Left) {
        $script:dragging = $true; $script:dx0 = $e.X; $script:dy0 = $e.Y
    } elseif ($e.Button -eq [System.Windows.Forms.MouseButtons]::Right) {
        $menu.Show($s, $e.Location)
    }
}
$onMove = { param($s, $e)
    if ($script:dragging) {
        $form.Left = $form.Left + ($e.X - $script:dx0)
        $form.Top = $form.Top + ($e.Y - $script:dy0)
    }
}
$onUp = { param($s, $e) $script:dragging = $false }
$title.Add_MouseDown($onDown)
$title.Add_MouseMove($onMove)
$title.Add_MouseUp($onUp)
$title.Add_DoubleClick({ Toggle-Size })
$rtb.Add_MouseDown($onDown)
$rtb.Add_MouseMove($onMove)
$rtb.Add_MouseUp($onUp)

# 定时轮询
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = [int]$script:Cfg.IntervalMs
$timer.Add_Tick({ Update-ActLog })

$form.Add_Shown({
    Set-BottomRight
    # WS_EX_NOACTIVATE：之后用户点这个窗口也不会抢走前台焦点（拖拽/右键照常可用）
    try {
        $ex = [Win32.ActLogU32]::GetWindowLong($form.Handle, -20)
        [void][Win32.ActLogU32]::SetWindowLong($form.Handle, -20, ($ex -bor 0x08000000))
    } catch {}
    Update-ActLog
    $timer.Start()
    if ($Settings) { Open-Settings }
})
$form.Add_FormClosed({ try { $timer.Stop() } catch {} })

[void]$form.Show()
[System.Windows.Forms.Application]::Run($form)