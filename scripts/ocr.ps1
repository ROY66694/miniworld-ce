param([Parameter(Mandatory=$true)][string]$Path, [switch]$Boxes)
# mwctl OCR 辅助脚本：用 Windows 自带 OCR（WinRT Windows.Media.Ocr，中文系统为 zh-Hans-CN）识别图片文字。
# 由 mwctl.py 调用：powershell -NoProfile -ExecutionPolicy Bypass -File ocr.ps1 <图片路径> [-Boxes]
# 标准输出：每行一条识别结果（UTF-8，无 BOM）。
#   -Boxes：带坐标输出，单位=图片像素（左上原点）：
#     LINE<TAB>x<TAB>y<TAB>w<TAB>h<TAB>行文字      （整行外接框）
#     WORD<TAB>x<TAB>y<TAB>w<TAB>h<TAB>词文字      （行内每个词/字的外接框）
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]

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