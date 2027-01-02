# build.ps1 — 打包 MWCE Windows 安装程序（Inno Setup 6）
#
# 用法（仓库根目录或任意位置）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File installer\build.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File installer\build.ps1 -Version 1.10.0 -KeepStage
#
# 做的事：
#   1) installer\*.ps1 与 mwce.iss 统一转成 UTF-8 with BOM（Windows PowerShell 5.1 读中文需要 BOM）
#   2) 用 Windows PowerShell 5.1 的语法解析器自检 install_config.ps1 / uninstall_cleanup.ps1 / detect_gamedir.ps1
#   3) robocopy 把仓库文件 stage 到 installer\build\stage
#      （排除 .git / dist / installer / build / decrypted / venv / .venv / __pycache__ / logs / config.local.json / *.pyc / *.log 等）
#   4) 安全检查：stage 里不得出现 config.local.json 或 vdesk_password_dpapi 密文
#   5) 调 ISCC.exe 编译 installer\mwce.iss → dist\MWCE-Setup-<Version>.exe
#
# 依赖：Inno Setup 6（winget install -e --id JRSoftware.InnoSetup）；installer\ChineseSimplified.isl 已在仓库里。
param(
    [string]$RepoDir = '',
    [string]$Version = '1.10.0',
    [string]$Iscc = '',
    [switch]$KeepStage
)
$ErrorActionPreference = 'Stop'
$scriptDir = $PSScriptRoot
if (-not $RepoDir) { $RepoDir = (Resolve-Path (Join-Path $scriptDir '..')).Path }
$RepoDir = (Resolve-Path -LiteralPath $RepoDir).Path

function Say([string]$m) { Write-Host "[build] $m" }

# ---------- 0) 找 ISCC
if (-not $Iscc) {
    $cands = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
        (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
        (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe')
    )
    foreach ($c in $cands) { if ($c -and (Test-Path -LiteralPath $c)) { $Iscc = $c; break } }
    if (-not $Iscc) {
        $cmd = Get-Command iscc.exe -ErrorAction SilentlyContinue
        if ($cmd) { $Iscc = $cmd.Source }
    }
}
if (-not $Iscc -or -not (Test-Path -LiteralPath $Iscc)) {
    throw '没找到 Inno Setup 6 的 ISCC.exe。安装：winget install -e --id JRSoftware.InnoSetup，或用 -Iscc 指定路径。'
}
Say "ISCC = $Iscc"

# ---------- 1) UTF-8 BOM（PS 5.1 正确读中文）
$utf8Bom = New-Object System.Text.UTF8Encoding($true)
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
foreach ($name in @('install_config.ps1', 'uninstall_cleanup.ps1', 'detect_gamedir.ps1', 'mwce.iss')) {
    $p = Join-Path $scriptDir $name
    if (-not (Test-Path -LiteralPath $p)) { throw "缺少 installer\$name" }
    $txt = [IO.File]::ReadAllText($p, $utf8NoBom)
    if ($txt.Length -gt 0 -and $txt[0] -eq [char]0xFEFF) { $txt = $txt.Substring(1) }
    $txt = ($txt -replace "`r?`n", "`r`n")
    [IO.File]::WriteAllText($p, $txt, $utf8Bom)
}
Say 'UTF-8 BOM 已写入 installer\*.ps1 与 mwce.iss'

# ---------- 2) Windows PowerShell 5.1 语法自检
$ps51 = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
$chk = @'
param([string]$Dir)
$bad = 0
foreach ($n in @('install_config.ps1', 'uninstall_cleanup.ps1', 'detect_gamedir.ps1')) {
    $p = Join-Path $Dir $n
    $tokens = $null; $errs = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile($p, [ref]$tokens, [ref]$errs)
    if ($errs -and $errs.Count -gt 0) {
        $bad++
        Write-Output ("[SYNTAX-FAIL] " + $n)
        $errs | Select-Object -First 8 | ForEach-Object { Write-Output ("  line " + $_.Extent.StartLineNumber + ": " + $_.Message) }
    } else { Write-Output ("[SYNTAX-OK] " + $n) }
}
if ($bad -gt 0) { exit 1 } else { exit 0 }
'@
$chkFile = Join-Path $env:TEMP 'mwce_check_ps1.ps1'
[IO.File]::WriteAllText($chkFile, $chk, $utf8Bom)
& $ps51 -NoProfile -ExecutionPolicy Bypass -File $chkFile -Dir $scriptDir
if ($LASTEXITCODE -ne 0) { throw 'PowerShell 5.1 语法自检未通过' }

# ---------- 3) stage
$buildDir = Join-Path $scriptDir 'build'
$stage = Join-Path $buildDir 'stage'
if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
New-Item -ItemType Directory -Path $stage -Force | Out-Null
$rcArgs = @($RepoDir, $stage, '/E', '/NFL', '/NDL', '/NJH', '/NJS', '/NP', '/R:1', '/W:1',
    '/XD', '.git', 'dist', 'installer', 'build', 'decrypted', 'venv', '.venv', '__pycache__', 'logs', 'node_modules', '.idea', '.vscode',
    '/XF', 'config.local.json', '*.pyc', '*.pyo', '*.log', '*.tmp', 'Thumbs.db', '.DS_Store')
& robocopy @rcArgs | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy stage 失败（exit $LASTEXITCODE）" }
Say "stage 完成：$stage"

# 安全检查：stage 里不能带个人配置 / DPAPI 密文
if (Test-Path -LiteralPath (Join-Path $stage 'config.local.json')) { throw 'stage 里出现 config.local.json，拒绝打包！' }
$leak = Get-ChildItem -LiteralPath $stage -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Length -lt 2MB -and $_.Extension -notin @('.png', '.jpg', '.jpeg', '.zip', '.exe', '.dll', '.ico') } |
    Select-String -Pattern '"vdesk_password_dpapi"\s*:\s*"[A-Za-z0-9+/=]{8,}' -List -ErrorAction SilentlyContinue
if ($leak) { throw ('stage 里发现 DPAPI 密文字段，拒绝打包：' + ((($leak | ForEach-Object { $_.Path }) | Select-Object -First 3) -join ', ')) }
Say '安全检查通过（无 config.local.json / DPAPI 密文）'

$stageFiles = @(Get-ChildItem -LiteralPath $stage -Recurse -File)
$stageMB = [math]::Round((($stageFiles | Measure-Object -Property Length -Sum).Sum / 1MB), 1)
Say ("stage 文件数 = " + $stageFiles.Count + "，大小 = " + $stageMB + " MB")

# ---------- 4) 编译
$distDir = Join-Path $RepoDir 'dist'
New-Item -ItemType Directory -Path $distDir -Force | Out-Null
Push-Location $scriptDir
try {
    & $Iscc "/DMyAppVersion=$Version" "/O$distDir" (Join-Path $scriptDir 'mwce.iss')
    $isccRc = $LASTEXITCODE
} finally { Pop-Location }
if ($isccRc -ne 0) { throw "ISCC 编译失败（exit $isccRc）" }
$outExe = Join-Path $distDir ("MWCE-Setup-$Version.exe")
if (-not (Test-Path -LiteralPath $outExe)) { throw "没有生成 $outExe" }
$fi = Get-Item -LiteralPath $outExe
$sha = (Get-FileHash -LiteralPath $outExe -Algorithm SHA256).Hash
Say ("生成：" + $fi.FullName)
Say ("大小：" + [math]::Round($fi.Length / 1MB, 2) + " MB")
Say ("SHA256：" + $sha)
if (-not $KeepStage) { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
Write-Output $outExe