// vdesk_agent.cs — MWCE 虚拟桌面的「子会话内常驻代理」。
// 由 vdesk_launcher（SYSTEM 任务）投递到 child session 里运行，参数：<baseDir>（...\mwce_vdesk）。
// 轮询 <baseDir>\cmd.txt，执行后把结果写到 <baseDir>\res.txt（"ok|<payload>" 或 "err|<msg>"）。
// 命令（一行，| 分隔）：
//   shot|<png路径>
//   click|x|y[|l|r]      move|x|y        drag|x1|y1|x2|y2[|ms]
//   wheel|<notches>      key|<vkhex>     keydown|<vkhex>   keyup|<vkhex>
//   fg[|<标题子串>]      list            state             quit
// 说明：本进程跑在子会话里 → 光标/键鼠/前台窗口都属于子会话，不碰 session 1 的用户桌面。
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

class VdeskAgent
{
    [StructLayout(LayoutKind.Sequential)] struct POINT { public int X, Y; }
    delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")] static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lParam);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr hWnd, StringBuilder sb, int n);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr hWnd, StringBuilder sb, int n);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] static extern bool GetCursorPos(out POINT p);
    [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] static extern void mouse_event(uint flags, uint dx, uint dy, uint data, UIntPtr extra);
    [DllImport("user32.dll")] static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr hWnd, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] static extern bool BringWindowToTop(IntPtr hWnd);
    [DllImport("user32.dll")] static extern IntPtr SetFocus(IntPtr hWnd);
    [DllImport("user32.dll")] static extern void SwitchToThisWindow(IntPtr hWnd, bool altTab);
    [DllImport("user32.dll")] static extern int GetSystemMetrics(int idx);

    static string WinTitle(IntPtr h)
    {
        var sb = new StringBuilder(256);
        GetWindowText(h, sb, 256);
        return sb.ToString();
    }
    static string WinClass(IntPtr h)
    {
        var sb = new StringBuilder(128);
        GetClassName(h, sb, 128);
        return sb.ToString();
    }
    static string StateStr()
    {
        POINT p; GetCursorPos(out p);
        IntPtr fg = GetForegroundWindow();
        uint fpid; GetWindowThreadProcessId(fg, out fpid);
        return "cursor=" + p.X + "," + p.Y + " fg=" + WinTitle(fg) + " fgpid=" + fpid;
    }
    static IntPtr FindWin(string sub)
    {
        IntPtr found = IntPtr.Zero;
        EnumWindows((h, l) =>
        {
            if (!IsWindowVisible(h)) return true;
            var t = WinTitle(h);
            var c = WinClass(h);
            if ((t.IndexOf(sub, StringComparison.OrdinalIgnoreCase) >= 0) || (c.IndexOf(sub, StringComparison.OrdinalIgnoreCase) >= 0))
            { found = h; return false; }
            return true;
        }, IntPtr.Zero);
        return found;
    }
    static byte Vk(string s)
    {
        s = s.Trim();
        if (s.StartsWith("0x", StringComparison.OrdinalIgnoreCase)) s = s.Substring(2);
        if (s.Length == 1 && char.IsLetterOrDigit(s[0])) return (byte)char.ToUpper(s[0]);
        return Convert.ToByte(s, 16);
    }
    static string Do(string[] p)
    {
        string c = p[0].ToLower();
        if (c == "state") return "ok|" + StateStr();
        if (c == "list")
        {
            var sb = new StringBuilder();
            EnumWindows((h, l) =>
            {
                if (!IsWindowVisible(h)) return true;
                string t = WinTitle(h);
                if (t.Length == 0) return true;
                uint pid; GetWindowThreadProcessId(h, out pid);
                sb.AppendLine("hwnd=" + h + "\tpid=" + pid + "\tclass=" + WinClass(h) + "\ttitle=" + t);
                return true;
            }, IntPtr.Zero);
            return "ok|" + sb.ToString().TrimEnd();
        }
        if (c == "shot")
        {
            int w = GetSystemMetrics(0), hh = GetSystemMetrics(1);
            string path = p.Length > 1 ? p[1] : null;
            using (var bmp = new Bitmap(w, hh))
            {
                using (var g = Graphics.FromImage(bmp)) g.CopyFromScreen(0, 0, 0, 0, new Size(w, hh));
                if (path != null) bmp.Save(path, ImageFormat.Png);
            }
            return "ok|" + w + "x" + hh + " -> " + path;
        }
        if (c == "click")
        {
            int x = int.Parse(p[1]), y = int.Parse(p[2]);
            bool right = p.Length > 3 && p[3].ToLower().StartsWith("r");
            SetCursorPos(x, y);
            Thread.Sleep(100);
            mouse_event(right ? 0x0008u : 0x0002u, 0, 0, 0, UIntPtr.Zero);
            Thread.Sleep(45);
            mouse_event(right ? 0x0010u : 0x0004u, 0, 0, 0, UIntPtr.Zero);
            Thread.Sleep(60);
            return "ok|" + StateStr();
        }
        if (c == "move")
        {
            SetCursorPos(int.Parse(p[1]), int.Parse(p[2]));
            return "ok|" + StateStr();
        }
        if (c == "drag")
        {
            int x1 = int.Parse(p[1]), y1 = int.Parse(p[2]), x2 = int.Parse(p[3]), y2 = int.Parse(p[4]);
            int ms = p.Length > 5 ? int.Parse(p[5]) : 350;
            SetCursorPos(x1, y1); Thread.Sleep(80);
            mouse_event(0x0002u, 0, 0, 0, UIntPtr.Zero); Thread.Sleep(60);
            int steps = Math.Max(5, ms / 20);
            for (int i = 1; i <= steps; i++)
            {
                SetCursorPos(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps);
                Thread.Sleep(ms / steps);
            }
            mouse_event(0x0004u, 0, 0, 0, UIntPtr.Zero); Thread.Sleep(60);
            return "ok|" + StateStr();
        }
        if (c == "wheel")
        {
            int n = int.Parse(p[1]);
            mouse_event(0x0800u, 0, 0, unchecked((uint)(n * 120)), UIntPtr.Zero);
            return "ok|wheel " + n;
        }
        if (c == "key")
        {
            byte vk = Vk(p[1]);
            keybd_event(vk, 0, 0, UIntPtr.Zero); Thread.Sleep(60);
            keybd_event(vk, 0, 2, UIntPtr.Zero);
            return "ok|key " + vk;
        }
        if (c == "keydown") { keybd_event(Vk(p[1]), 0, 0, UIntPtr.Zero); return "ok|keydown"; }
        if (c == "keyup") { keybd_event(Vk(p[1]), 0, 2, UIntPtr.Zero); return "ok|keyup"; }
        if (c == "fg")
        {
            string sub = p.Length > 1 && p[1].Length > 0 ? p[1] : "迷你世界";
            IntPtr h = FindWin(sub);
            if (h == IntPtr.Zero) return "err|window not found: " + sub;
            IntPtr fg0 = GetForegroundWindow();
            uint fgPid; uint fgThread = GetWindowThreadProcessId(fg0, out fgPid);
            uint curThread = GetCurrentThreadId();
            bool att = AttachThreadInput(curThread, fgThread, true);
            ShowWindow(h, 9);
            SetForegroundWindow(h); BringWindowToTop(h); SetFocus(h);
            AttachThreadInput(curThread, fgThread, false);
            Thread.Sleep(250);
            if (GetForegroundWindow() != h) { SwitchToThisWindow(h, true); Thread.Sleep(250); }
            return "ok|" + StateStr();
        }
        return "err|unknown cmd: " + c;
    }

    static int Main(string[] args)
    {
        string baseDir = args.Length > 0 ? args[0] : Path.Combine(Path.GetTempPath(), "mwce_vdesk");
        string cmdF = Path.Combine(baseDir, "cmd.txt");
        string resF = Path.Combine(baseDir, "res.txt");
        string aj = Path.Combine(baseDir, "agent.json");
        var me = Process.GetCurrentProcess();
        File.WriteAllText(aj, "{\"pid\":" + me.Id + ",\"session\":" + me.SessionId + ",\"ts\":\"" + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "\"}");
        while (true)
        {
            try
            {
                if (File.Exists(cmdF))
                {
                    string txt = "";
                    try { txt = File.ReadAllText(cmdF, Encoding.UTF8).Trim(); } catch { }
                    try { File.Delete(cmdF); } catch { }
                    if (txt.Length == 0) { Thread.Sleep(40); continue; }
                    string[] p = txt.Split('|');
                    string res;
                    try { res = Do(p); }
                    catch (Exception ex) { res = "err|" + ex.GetType().Name + ": " + ex.Message; }
                    if (p[0].Trim().ToLower() == "quit") { File.WriteAllText(resF, "ok|bye", new UTF8Encoding(false)); break; }
                    File.WriteAllText(resF, res, new UTF8Encoding(false));
                }
            }
            catch { }
            Thread.Sleep(40);
        }
        return 0;
    }
}