# detect_gamedir.ps1 — 探测迷你世界（启动器）目录并写入 -OutFile（UTF-8 with BOM；安装向导用 LoadStringsFromFile 读，中文路径不乱码）
# 线索来源：① 正在跑的游戏进程 ② 卸载注册表项（DisplayName 含 迷你世界/MiniWorld）的 InstallLocation / DisplayIcon / UninstallString
param(
    [Parameter(Mandatory=$true)][string]$OutFile
)
$ErrorActionPreference = 'SilentlyContinue'

function Clean-Path([string]$raw) {
    if (-not $raw) { return '' }
    $s = $raw.Trim()
    $qi = $s.IndexOf('"')
    if ($qi -ge 0) {
        $j = $s.IndexOf('"', $qi + 1)
        if ($j -gt $qi) { return $s.Substring($qi + 1, $j - $qi - 1).Trim() }
    }
    # 去掉图标资源序号，例如 "xxx.exe,0"
    $c = $s.LastIndexOf(',')
    if ($c -gt 0 -and $s.Substring($c + 1).Trim() -match '^-?\d+$') { $s = $s.Substring(0, $c) }
    return $s.Trim()
}

function Test-GameDir([string]$dir) {
    if (-not $dir) { return $false }
    if (-not (Test-Path -LiteralPath $dir -PathType Container)) { return $false }
    foreach ($n in @('MicroMiniNew.exe', 'minigameapp.exe', 'miniworldLauncher.exe')) {
        if (Test-Path -LiteralPath (Join-Path $dir $n)) { return $true }
    }
    return $false
}

function Try-Cand([string]$raw) {
    $p = Clean-Path $raw
    if (-not $p) { return '' }
    # 可能给的是 exe / 图标的完整路径 → 取它所在目录再验
    if (Test-Path -LiteralPath $p -PathType Leaf) { $p = Split-Path -Parent $p }
    if (Test-GameDir $p) { return $p }
    return ''
}

$d = ''
try {
    $procs = Get-Process -Name 'MiniGameApp','MicroMiniNew','miniworldLauncher' -ErrorAction SilentlyContinue
    foreach ($pr in $procs) {
        $exe = ''
        try { $exe = [string]$pr.Path } catch { }
        if ($exe) { $h = Try-Cand $exe; if ($h) { $d = $h; break } }
    }
    if (-not $d) {
        $keys = @(
            'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
        )
        foreach ($k in $keys) {
            $items = Get-ItemProperty -Path $k -ErrorAction SilentlyContinue
            foreach ($it in $items) {
                if ($it.DisplayName -match '迷你世界|MiniWorld') {
                    # 很多国产游戏只有 DisplayIcon（图标 exe 的路径），InstallLocation 是空的
                    foreach ($raw in @($it.InstallLocation, $it.DisplayIcon, $it.UninstallString)) {
                        $h = Try-Cand ([string]$raw)
                        if ($h) { $d = $h; break }
                    }
                }
                if ($d) { break }
            }
            if ($d) { break }
        }
    }
} catch { }
try { [IO.File]::WriteAllText($OutFile, [string]$d, (New-Object System.Text.UTF8Encoding($true))) } catch { }
exit 0