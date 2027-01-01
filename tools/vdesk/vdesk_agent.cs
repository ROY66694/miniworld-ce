// vdesk_agent.cs — MWCE 虚拟桌面的「子会话内常驻代理」（v1.3.0）。
// 由 vdesk_launcher（SYSTEM 任务）投递到 child session 里运行，参数：<baseDir>（...\mwce_vdesk）。
//
// v1.3.0 改动：
//   1) 请求队列 req\<id>.txt → resp\<id>.txt（vdesk.py send() 与监视窗 vdesk_viewer.ps1 共用；先到先做，按文件名排序）。
//      旧通道 cmd.txt → res.txt 仍保留（兼容老版 vdesk.py）；agent.json 写 "proto":2。
//   2) 实时预览线程：<baseDir>\live.on 存在且 25s 内被刷新过 → 每 ~800ms 截全屏缩到宽 960 写 live.jpg + live.json
//      （live.json: ts/epoch/sw/sh/w/h/fg/fgpid/cursor/busy/last_op/seq）。live.on 超过 25s 没人 touch → 自动停采。
//   3) live.json 的 busy/last_op 供监视窗判断「AI 正在操作」。
//
// 命令（一行，| 分隔）：
//   shot|<png路径>
//   click|x|y[|l|r]      move|x|y        drag|x1|y1|x2|y2[|ms]
//   wheel|<notches>      key|<vkhex>     keydown|<vkhex>   keyup|<vkhex>
//   fg[|<标题子串>]      list            state             ping              quit
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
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

    static volatile bool quitFlag = false;
    static int busy = 0;
    static long lastOpMs = 0;

    static long NowMs() { return (long)(DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalMilliseconds; }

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
    static string JW(string s)
    {
        if (s == null) return "";
        var sb = new StringBuilder();
        foreach (char ch in s)
        {
            if (ch == '"') sb.Append("\\\"");
            else if (ch == '\\') sb.Append("\\\\");
            else if (ch == '\n' || ch == '\r' || ch == '\t') sb.Append(' ');
            else if (ch < 32) sb.Append(' ');
            else sb.Append(ch);
        }
        return sb.ToString();
    }
    // 原子写文本：先写 .tmp 再替换（读方不会读到半截）
    static void WriteAtomic(string path, string text)
    {
        string tmp = path + ".tmp";
        File.WriteAllText(tmp, text, new UTF8Encoding(false));
        for (int i = 0; i < 5; i++)
        {
            try
            {
                if (File.Exists(path)) File.Delete(path);
                File.Move(tmp, path);
                return;
            }
            catch { Thread.Sleep(12); }
        }
        try { File.Copy(tmp, path, true); File.Delete(tmp); } catch { }
    }
    static void TryDel(string f) { try { File.Delete(f); } catch { } }

    static string Do(string[] p)
    {
        string c = p[0].Trim().ToLower();
        if (c == "state") return "ok|" + StateStr();
        if (c == "ping") return "ok|pong proto=2";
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

    // 执行一条命令并计时（更新 busy / lastOpMs 给监视窗看「AI 正在操作」）
    static string ExecOne(string[] p)
    {
        Interlocked.Increment(ref busy);
        try
        {
            string res;
            try { res = Do(p); }
            catch (Exception ex) { res = "err|" + ex.GetType().Name + ": " + ex.Message; }
            return res;
        }
        finally
        {
            lastOpMs = NowMs();
            Interlocked.Decrement(ref busy);
        }
    }

    // 队列通道：req\<id>.txt → resp\<id>.txt
    static bool HandleQueue(string reqDir, string respDir)
    {
        bool did = false;
        string[] files;
        try { files = Directory.GetFiles(reqDir, "*.txt"); } catch { return false; }
        if (files.Length == 0) return false;
        Array.Sort(files, StringComparer.Ordinal);
        foreach (string f in files)
        {
            if (quitFlag) break;
            string name = Path.GetFileNameWithoutExtension(f);
            string respF = Path.Combine(respDir, name + ".txt");
            if (File.Exists(respF)) { TryDel(f); continue; }   // 已回应过（上次写完 resp 还没删 req 就退出）
            string txt = "";
            try { txt = File.ReadAllText(f, Encoding.UTF8).Trim(); } catch { continue; }
            if (txt.Length == 0) { TryDel(f); continue; }
            string[] p = txt.Split('|');
            string c = p[0].Trim().ToLower();
            if (c == "quit")
            {
                lastOpMs = NowMs();
                WriteAtomic(respF, "ok|bye");
                TryDel(f);
                quitFlag = true;
                return true;
            }
            string res = ExecOne(p);
            WriteAtomic(respF, res);
            TryDel(f);
            did = true;
        }
        return did;
    }

    // 旧通道：cmd.txt → res.txt（兼容老版 vdesk.py）
    static bool HandleLegacy(string cmdF, string resF)
    {
        if (!File.Exists(cmdF)) return false;
        string txt = "";
        try { txt = File.ReadAllText(cmdF, Encoding.UTF8).Trim(); } catch { }
        TryDel(cmdF);
        if (txt.Length == 0) return false;
        string[] p = txt.Split('|');
        if (p[0].Trim().ToLower() == "quit") { lastOpMs = NowMs(); WriteAtomic(resF, "ok|bye"); quitFlag = true; return true; }
        string res = ExecOne(p);
        WriteAtomic(resF, res);
        return true;
    }

    // 实时预览线程：live.on 存在且 25s 内被 touch 过 → 每 ~800ms 抓一帧 live.jpg + live.json
    static void LiveLoop(string baseDir)
    {
        string onF = Path.Combine(baseDir, "live.on");
        string jpgF = Path.Combine(baseDir, "live.jpg");
        string tmpF = Path.Combine(baseDir, "live.jpg.tmp");
        string jsonF = Path.Combine(baseDir, "live.json");
        ImageCodecInfo jpeg = null;
        try
        {
            foreach (ImageCodecInfo ci in ImageCodecInfo.GetImageEncoders())
                if (ci.FormatID == ImageFormat.Jpeg.Guid) { jpeg = ci; break; }
        }
        catch { }
        EncoderParameters ep = null;
        if (jpeg != null)
        {
            ep = new EncoderParameters(1);
            ep.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, 55L);
        }
        int seq = 0;
        long lastCap = 0;
        while (!quitFlag)
        {
            try
            {
                if (File.Exists(onF))
                {
                    DateTime wt = File.GetLastWriteTimeUtc(onF);
                    bool fresh = (DateTime.UtcNow - wt).TotalSeconds <= 25.0;
                    long now = NowMs();
                    if (fresh && (now - lastCap) >= 800)
                    {
                        lastCap = now;
                        int sw = GetSystemMetrics(0), sh = GetSystemMetrics(1);
                        if (sw > 0 && sh > 0)
                        {
                            int tw = sw, th = sh;
                            if (sw > 960) { tw = 960; th = (int)((long)sh * 960 / sw); }
                            IntPtr fg = GetForegroundWindow();
                            uint fpid; GetWindowThreadProcessId(fg, out fpid);
                            string ftitle = WinTitle(fg);
                            POINT cp; GetCursorPos(out cp);
                            bool wrote = false;
                            try
                            {
                                using (var full = new Bitmap(sw, sh))
                                {
                                    using (var g0 = Graphics.FromImage(full)) g0.CopyFromScreen(0, 0, 0, 0, new Size(sw, sh));
                                    using (var small = new Bitmap(tw, th))
                                    {
                                        using (var g1 = Graphics.FromImage(small))
                                        {
                                            g1.InterpolationMode = InterpolationMode.Bilinear;
                                            g1.PixelOffsetMode = PixelOffsetMode.HighQuality;
                                            g1.DrawImage(full, 0, 0, tw, th);
                                        }
                                        if (jpeg != null && ep != null) small.Save(tmpF, jpeg, ep);
                                        else small.Save(tmpF, ImageFormat.Jpeg);
                                    }
                                }
                                for (int i = 0; i < 5; i++)
                                {
                                    try { if (File.Exists(jpgF)) File.Delete(jpgF); File.Move(tmpF, jpgF); wrote = true; break; }
                                    catch { Thread.Sleep(10); }
                                }
                                if (!wrote) { try { File.Copy(tmpF, jpgF, true); wrote = true; } catch { } }
                            }
                            catch { }
                            seq++;
                            string js = "{\"ts\":\"" + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "\",\"epoch\":" + (now / 1000) +
                                ",\"sw\":" + sw + ",\"sh\":" + sh + ",\"w\":" + tw + ",\"h\":" + th +
                                ",\"fg\":\"" + JW(ftitle) + "\",\"fgpid\":" + fpid +
                                ",\"cursor\":[" + cp.X + "," + cp.Y + "],\"busy\":" + (busy > 0 ? 1 : 0) +
                                ",\"last_op\":" + lastOpMs + ",\"seq\":" + seq + ",\"ok\":" + (wrote ? 1 : 0) + "}";
                            WriteAtomic(jsonF, js);
                        }
                    }
                }
            }
            catch { }
            Thread.Sleep(100);
        }
    }

    static int Main(string[] args)
    {
        string baseDir = args.Length > 0 ? args[0] : Path.Combine(Path.GetTempPath(), "mwce_vdesk");
        string cmdF = Path.Combine(baseDir, "cmd.txt");
        string resF = Path.Combine(baseDir, "res.txt");
        string aj = Path.Combine(baseDir, "agent.json");
        string reqDir = Path.Combine(baseDir, "req");
        string respDir = Path.Combine(baseDir, "resp");
        try { Directory.CreateDirectory(reqDir); Directory.CreateDirectory(respDir); } catch { }
        var me = Process.GetCurrentProcess();
        WriteAtomic(aj, "{\"pid\":" + me.Id + ",\"session\":" + me.SessionId + ",\"proto\":2,\"ts\":\"" + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "\"}");
        var live = new Thread(() => LiveLoop(baseDir));
        live.IsBackground = true;
        live.Start();
        while (!quitFlag)
        {
            bool did = false;
            try { if (HandleLegacy(cmdF, resF)) did = true; } catch { }
            try { if (HandleQueue(reqDir, respDir)) did = true; } catch { }
            if (!did) Thread.Sleep(40);
        }
        return 0;
    }
}
