# detect_gamedir.ps1 — 探测迷你世界（启动器）目录并写入 -OutFile（UTF-8 with BOM；安装向导用 LoadStringsFromFile 读，中文路径不乱码）
param(
    [Parameter(Mandatory=$true)][string]$OutFile
)
$ErrorActionPreference = 'SilentlyContinue'
$d = ''
try {
    $procs = Get-Process -Name 'MiniGameApp','MicroMiniNew','miniworldLauncher' -ErrorAction SilentlyContinue
    foreach ($pr in $procs) {
        $exe = ''
        try { $exe = [string]$pr.Path } catch { }
        if ($exe) {
            $p = Split-Path -Parent $exe
            if (Test-Path -LiteralPath (Join-Path $p 'MicroMiniNew.exe')) { $d = $p; break }
            if (Test-Path -LiteralPath (Join-Path $p 'miniworldLauncher.exe')) { $d = $p; break }
        }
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
                if ($it.DisplayName -match '迷你世界|MiniWorld' -and $it.InstallLocation) {
                    $cand = ([string]$it.InstallLocation).Trim().Trim('"')
                    if ($cand -and (Test-Path -LiteralPath (Join-Path $cand 'MicroMiniNew.exe'))) { $d = $cand; break }
                    if ($cand -and (Test-Path -LiteralPath (Join-Path $cand 'miniworldLauncher.exe'))) { $d = $cand; break }
                }
            }
            if ($d) { break }
        }
    }
} catch { }
try { [IO.File]::WriteAllText($OutFile, [string]$d, (New-Object System.Text.UTF8Encoding($true))) } catch { }
exit 0