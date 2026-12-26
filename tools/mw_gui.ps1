# mw_gui.ps1 — 迷你世界窗口的"后台"操作助手（不抢焦点、不动用户鼠标）
# 用法：先 . 源引入，再调函数
#   . 'C:\Users\Roy\Doubao\chats\2026-12-20\new-chat\迷你世界控制台\tools\mw_gui.ps1'
#   Get-MWInfo
#   Invoke-MWShot -Path 'C:\...\shot.png'
#   Send-MWClick -X 1020 -Y 103        # 客户端坐标(相对窗口客户区左上角)
#   Send-MWClick -ScreenX 1500 -ScreenY 300
#
# 说明：
#   - 截图用 PrintWindow(PW_RENDERFULLCONTENT=2)，窗口被遮挡也能截
#   - 点击用 PostMessage(WM_LBUTTONDOWN/UP)——直接投递到窗口消息队列，不需要窗口在前台
#     有些游戏用 RawInput/DirectInput 不吃 PostMessage，那种就得用真鼠标(SendInput)

Add-Type -AssemblyName System.Drawing
if (-not ('MWGui' -as [type])) {
Add-Type @'
using System; using System.Text; using System.Runtime.InteropServices;
public class MWGui {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder sb, int n);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool ClientToScreen(IntPtr h, ref POINT p);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint flags);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L,T,R,B; }
  [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X,Y; }

  public static IntPtr FindGameWindow() {
    IntPtr found = IntPtr.Zero;
    EnumWindows((h, l) => {
      uint pid; GetWindowThreadProcessId(h, out pid);
      try {
        var p = System.Diagnostics.Process.GetProcessById((int)pid);
        if (p.ProcessName.ToLower().StartsWith("minigameapp") && IsWindowVisible(h)) {
          var sb = new StringBuilder(256); GetWindowText(h, sb, 256);
          if (sb.Length > 0) { found = h; return false; }
        }
      } catch {}
      return true;
    }, IntPtr.Zero);
    return found;
  }
}
'@
}

function Get-MWHwnd {
    $h = [MWGui]::FindGameWindow()
    if ($h -eq [IntPtr]::Zero) {
        # 兜底：拿 minigameapp 进程的 MainWindowHandle
        $p = Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -match '^minigameapp' -and $_.MainWindowHandle -ne 0 } | Select-Object -First 1
        if ($p) { $h = [IntPtr]$p.MainWindowHandle }
    }
    return $h
}

function Get-MWInfo {
    $h = Get-MWHwnd
    if ($h -eq [IntPtr]::Zero) { return 'NO_GAME_WINDOW' }
    $wr = New-Object MWGui+RECT; [void][MWGui]::GetWindowRect($h, [ref]$wr)
    $cr = New-Object MWGui+RECT; [void][MWGui]::GetClientRect($h, [ref]$cr)
    $pt = New-Object MWGui+POINT; [void][MWGui]::ClientToScreen($h, [ref]$pt)
    [pscustomobject]@{
        Hwnd = $h.ToInt64()
        WinX = $wr.L; WinY = $wr.T; WinW = ($wr.R - $wr.L); WinH = ($wr.B - $wr.T)
        ClientX = $pt.X; ClientY = $pt.Y; ClientW = $cr.R; ClientH = $cr.B
        Iconic = [MWGui]::IsIconic($h)
    }
}

function Invoke-MWShot {
    param([Parameter(Mandatory)][string]$Path)
    $h = Get-MWHwnd
    if ($h -eq [IntPtr]::Zero) { return 'NO_GAME_WINDOW' }
    $wr = New-Object MWGui+RECT; [void][MWGui]::GetWindowRect($h, [ref]$wr)
    $w = $wr.R - $wr.L; $hh = $wr.B - $wr.T
    $bmp = New-Object System.Drawing.Bitmap $w, $hh
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $hdc = $g.GetHdc()
    $ok = [MWGui]::PrintWindow($h, $hdc, 2)
    $g.ReleaseHdc($hdc); $g.Dispose()
    $bmp.Save($Path, [System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
    return "shot ok=$ok ${w}x${hh} -> $Path"
}

function Send-MWClick {
    param([int]$X = -1, [int]$Y = -1, [int]$ScreenX = -99999, [int]$ScreenY = -99999)
    $h = Get-MWHwnd
    if ($h -eq [IntPtr]::Zero) { return 'NO_GAME_WINDOW' }
    if ($ScreenX -ne -99999) {
        $pt = New-Object MWGui+POINT; [void][MWGui]::ClientToScreen($h, [ref]$pt)
        $X = $ScreenX - $pt.X; $Y = $ScreenY - $pt.Y
    }
    if ($X -lt 0) { return 'need X/Y (client) or ScreenX/ScreenY' }
    $lp = [IntPtr](($Y -shl 16) -bor ($X -band 0xFFFF))
    [void][MWGui]::PostMessage($h, 0x0200, [IntPtr]0, $lp)   # WM_MOUSEMOVE
    Start-Sleep -Milliseconds 30
    [void][MWGui]::PostMessage($h, 0x0201, [IntPtr]1, $lp)   # WM_LBUTTONDOWN (MK_LBUTTON=1)
    Start-Sleep -Milliseconds 60
    [void][MWGui]::PostMessage($h, 0x0202, [IntPtr]0, $lp)   # WM_LBUTTONUP
    return "click client=($X,$Y) hwnd=$($h.ToInt64())"
}

function Show-MWWindow {
    param([switch]$Restore, [switch]$Foreground)
    $h = Get-MWHwnd
    if ($h -eq [IntPtr]::Zero) { return 'NO_GAME_WINDOW' }
    if ($Restore -and [MWGui]::IsIconic($h)) { [void][MWGui]::ShowWindow($h, 9) }
    if ($Foreground) { [void][MWGui]::SetForegroundWindow($h) }
    return 'done'
}