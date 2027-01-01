param([Parameter(Mandatory=$true)][string]$Path, [switch]$Boxes)
# mwctl OCR 辅助脚本：用 Windows 自带 OCR（WinRT Windows.Media.Ocr，中文系统为 zh-Hans-CN）识别图片文字。
# 由 mwctl.py 调用：powershell -NoProfile -ExecutionPolicy Bypass -File ocr.ps1 <图片路径> [-Boxes]
# 标准输出：每行一条识别结果（UTF-8，无 BOM）。
#   -Boxes：带坐标输出，单位=图片像素（左上原点）：
#     LINE<TAB>x<TAB>y<TAB>w<TAB>h<TAB>行文字      （整行外接框）
#     WORD<TAB>x<TAB>y<TAB>w<TAB>h<TAB>词文字      （行内每个词/字的外接框）
#
# 2027-01-01 修复：本机 powershell.exe 可能被 IFEO 重定向到 PowerShell 7（pwsh-redirect.exe），
#   PS7 不支持 [类型, 命名空间, ContentType=WindowsRuntime] 这种 WinRT 类型字面量（报 Unable to find type），
#   此时自动回退到同目录 ocr_winrt.cs：用 .NET Framework 4.x 的 csc.exe 现场编译到 %TEMP%\mwce_ocr\ 再执行（输出格式不变）。
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false

function Invoke-OcrWinRtFallback {
  $here = $PSScriptRoot
  if (-not $here) { $here = Split-Path -Parent $MyInvocation.ScriptName }
  $src = Join-Path $here "ocr_winrt.cs"
  if (-not (Test-Path -LiteralPath $src)) {
    throw "Windows OCR 不可用（当前 PowerShell 不支持 WinRT 类型字面量），且同目录缺少 ocr_winrt.cs"
  }
  $fw = Join-Path $env:SystemRoot "Microsoft.NET\Framework64\v4.0.30319"
  $csc = Join-Path $fw "csc.exe"
  if (-not (Test-Path -LiteralPath $csc)) {
    $fw = Join-Path $env:SystemRoot "Microsoft.NET\Framework\v4.0.30319"
    $csc = Join-Path $fw "csc.exe"
  }
  if (-not (Test-Path -LiteralPath $csc)) { throw "Windows OCR 回退失败：找不到 .NET Framework csc.exe" }
  $wm = Join-Path $env:SystemRoot "System32\WinMetadata"
  $cache = Join-Path $env:TEMP "mwce_ocr"
  if (-not (Test-Path -LiteralPath $cache)) { $null = New-Item -ItemType Directory -Force -Path $cache }
  $hash = (Get-FileHash -LiteralPath $src -Algorithm SHA256).Hash.Substring(0, 12)
  $exe = Join-Path $cache ("ocr_winrt_" + $hash + ".exe")
  if (-not (Test-Path -LiteralPath $exe)) {
    $tmp = $exe + "." + $PID + ".tmp.exe"
    # 注意：PowerShell 里逗号优先级高于 +，每个 "a" + b 必须各自加括号，否则整组会被拼成一个参数
    $refs = @(
      ("/r:" + (Join-Path $fw "System.Runtime.dll")),
      ("/r:" + (Join-Path $fw "System.Runtime.WindowsRuntime.dll")),
      ("/r:" + (Join-Path $wm "Windows.Foundation.winmd")),
      ("/r:" + (Join-Path $wm "Windows.Media.winmd")),
      ("/r:" + (Join-Path $wm "Windows.Storage.winmd")),
      ("/r:" + (Join-Path $wm "Windows.Graphics.winmd"))
    )
    $cscArgs = @("/nologo", "/utf8output", "/target:exe", ("/out:" + $tmp)) + $refs + @($src)
    $co = & $csc @cscArgs 2>&1
    if (-not (Test-Path -LiteralPath $tmp)) { throw ("Windows OCR 回退编译失败：" + ($co -join " / ")) }
    Move-Item -Force -LiteralPath $tmp -Destination $exe
  }
  $exeArgs = @($Path)
  if ($Boxes) { $exeArgs += "-Boxes" }
  & $exe @exeArgs
  exit $LASTEXITCODE
}

$winrtOk = $false
try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime -ErrorAction Stop
  $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
  $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
  $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
  $winrtOk = $true
} catch {
  $winrtOk = $false
}
if (-not $winrtOk) { Invoke-OcrWinRtFallback }

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

$full = [System.IO.Path]::GetFullPath($Path)
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($full)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { Write-Error "NO_OCR_ENGINE"; exit 2 }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
if ($Boxes) {
  $tab = [char]9
  function Clean([string]$s) { return ($s -replace "[\t\r\n]+", " ") }
  foreach ($line in $result.Lines) {
    $minX = [double]::MaxValue; $minY = [double]::MaxValue; $maxX = 0.0; $maxY = 0.0
    foreach ($w in $line.Words) {
      $r = $w.BoundingRect
      if ($r.X -lt $minX) { $minX = $r.X }
      if ($r.Y -lt $minY) { $minY = $r.Y }
      if (($r.X + $r.Width) -gt $maxX) { $maxX = $r.X + $r.Width }
      if (($r.Y + $r.Height) -gt $maxY) { $maxY = $r.Y + $r.Height }
    }
    if ($maxX -lt $minX) { continue }
    Write-Output (@("LINE", [int]$minX, [int]$minY, [int]($maxX - $minX), [int]($maxY - $minY), (Clean $line.Text)) -join $tab)
    foreach ($w in $line.Words) {
      $r = $w.BoundingRect
      Write-Output (@("WORD", [int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height, (Clean $w.Text)) -join $tab)
    }
  }
} else {
  foreach ($line in $result.Lines) { Write-Output $line.Text }
}
