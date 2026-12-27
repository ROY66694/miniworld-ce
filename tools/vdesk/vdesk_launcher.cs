// vdesk_launcher.cs — MWCE 虚拟桌面的「投递器」。
// 由 SYSTEM 计划任务（mwce_vdesk_launch）以 SYSTEM 身份运行：
//   读 <base>\launcher_job.txt（行1=sessionId，行2=命令行，行3=可选 cwd）
//   WTSQueryUserToken(sessionId) → DuplicateTokenEx(TokenPrimary) → CreateEnvironmentBlock → CreateProcessAsUser
// 关键（实测）：
//   - lpEnvironment 不能是 null：null 时子进程继承 SYSTEM 的环境（APPDATA/USERPROFILE 指向
//     C:\WINDOWS\system32\config\systemprofile），迷你世界就读不到用户的 miniworddata110 → 未登录、看不到世界。
//     必须用 CreateEnvironmentBlock(hdup) 给用户环境块；用完 DestroyEnvironmentBlock。
//   - lpDesktop 必须 null、不要 WaitForSingleObject。
// <base> = 本 exe 所在 bin 目录的上一级（...\mwce_vdesk），日志写 <base>\launcher.log。
using System;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

class VdeskLauncher
{
    [DllImport("wtsapi32.dll", SetLastError = true)]
    static extern bool WTSQueryUserToken(uint sessionId, out IntPtr Token);
    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool DuplicateTokenEx(IntPtr hExistingToken, uint dwDesiredAccess, IntPtr lpTokenAttributes, int ImpersonationLevel, int TokenType, out IntPtr phNewToken);
    [DllImport("advapi32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern bool CreateProcessAsUser(IntPtr hToken, string lpApplicationName, string lpCommandLine, IntPtr lpProcessAttributes, IntPtr lpThreadAttributes, bool bInheritHandles, uint dwCreationFlags, IntPtr lpEnvironment, string lpCurrentDirectory, ref STARTUPINFO lpStartupInfo, out PROCESS_INFORMATION lpProcessInformation);
    [DllImport("userenv.dll", SetLastError = true)]
    static extern bool CreateEnvironmentBlock(out IntPtr lpEnvironment, IntPtr hToken, bool bInherit);
    [DllImport("userenv.dll", SetLastError = true)]
    static extern bool DestroyEnvironmentBlock(IntPtr lpEnvironment);
    [DllImport("advapi32.dll", SetLastError = true)] static extern bool OpenProcessToken(IntPtr hProcess, uint acc, out IntPtr hToken);
    [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
    [DllImport("advapi32.dll", SetLastError = true)] static extern bool AdjustTokenPrivileges(IntPtr hToken, bool disableAll, ref TOKEN_PRIVILEGES newState, uint len, IntPtr prev, IntPtr retlen);
    [DllImport("advapi32.dll", SetLastError = true, CharSet = CharSet.Unicode)] static extern bool LookupPrivilegeValue(string host, string name, out LUID luid);

    [StructLayout(LayoutKind.Sequential)] struct LUID { public uint Low; public int High; }
    [StructLayout(LayoutKind.Sequential, Pack = 1)] struct TOKEN_PRIVILEGES { public int PrivilegeCount; public LUID Luid; public int Attributes; }
    [StructLayout(LayoutKind.Sequential)]
    struct STARTUPINFO
    {
        public int cb; public string lpReserved; public string lpDesktop; public string lpTitle;
        public int dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
        public short wShowWindow, cbReserved2; public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct PROCESS_INFORMATION { public IntPtr hProcess, hThread; public int dwProcessId, dwThreadId; }

    static void Enable(string name)
    {
        IntPtr h; OpenProcessToken(GetCurrentProcess(), 0x0028, out h);
        TOKEN_PRIVILEGES tp; tp.PrivilegeCount = 1; tp.Attributes = 2; LookupPrivilegeValue(null, name, out tp.Luid);
        AdjustTokenPrivileges(h, false, ref tp, 0, IntPtr.Zero, IntPtr.Zero);
    }

    static void Main()
    {
        string exe = Assembly.GetExecutingAssembly().Location;
        string bin = Path.GetDirectoryName(exe);
        string baseDir = Path.GetFullPath(Path.Combine(bin, ".."));
        string jobF = Path.Combine(baseDir, "launcher_job.txt");
        string logF = Path.Combine(baseDir, "launcher.log");
        try
        {
            Enable("SeAssignPrimaryTokenPrivilege");
            Enable("SeIncreaseQuotaPrivilege");
            string[] lines = File.ReadAllLines(jobF);
            uint sid = uint.Parse(lines[0].Trim());
            string cmd = lines[1];
            string cwd = lines.Length > 2 ? lines[2] : null;
            if (!string.IsNullOrEmpty(cwd) && cwd.Trim().Length == 0) cwd = null;
            string outl = "=== run " + DateTime.Now.ToString("HH:mm:ss") + " sid=" + sid + " cmd=" + cmd + "\r\n";
            IntPtr htok;
            bool ok = WTSQueryUserToken(sid, out htok);
            outl += "WTSQueryUserToken ok=" + ok + " err=" + Marshal.GetLastWin32Error() + "\r\n";
            if (ok)
            {
                IntPtr hdup;
                bool okd = DuplicateTokenEx(htok, 0x02000000, IntPtr.Zero, 2, 1, out hdup);
                outl += "DuplicateTokenEx ok=" + okd + " err=" + Marshal.GetLastWin32Error() + "\r\n";
                if (okd)
                {
                    IntPtr env = IntPtr.Zero;
                    bool oke = CreateEnvironmentBlock(out env, hdup, false);
                    outl += "CreateEnvironmentBlock ok=" + oke + " err=" + Marshal.GetLastWin32Error() + "\r\n";
                    if (!oke) env = IntPtr.Zero;
                    STARTUPINFO si = new STARTUPINFO();
                    si.cb = Marshal.SizeOf(typeof(STARTUPINFO));
                    si.lpDesktop = null;
                    // P1-1：cmd.exe 会弹控制台窗口盖在游戏上 → STARTF_USESHOWWINDOW + SW_HIDE，并加 CREATE_NO_WINDOW
                    si.dwFlags = 0x00000001;
                    si.wShowWindow = 0;
                    PROCESS_INFORMATION pi;
                    // 关键：CreateEnvironmentBlock 给的是 Unicode 环境块，必须带 CREATE_UNICODE_ENVIRONMENT(0x400)，
                    // 否则 CreateProcessAsUser 报 err=87(ERROR_INVALID_PARAMETER)。
                    // 再加 CREATE_NO_WINDOW(0x08000000)：子会话里投递的 cmd.exe 不显示黑框（不遮游戏/不抢焦点）。
                    uint flags = (env != IntPtr.Zero ? 0x00000400u : 0u) | 0x08000000u;
                    bool okc = CreateProcessAsUser(hdup, null, cmd, IntPtr.Zero, IntPtr.Zero, false, flags, env, cwd, ref si, out pi);
                    outl += "CreateProcessAsUser ok=" + okc + " err=" + Marshal.GetLastWin32Error() + " pid=" + pi.dwProcessId + " cwd=" + (cwd ?? "null") + " env=" + (env != IntPtr.Zero ? "user" : "null") + "\r\n";
                    if (env != IntPtr.Zero) DestroyEnvironmentBlock(env);
                }
            }
            File.AppendAllText(logF, outl);
        }
        catch (Exception ex) { try { File.AppendAllText(logF, "EXC " + ex.ToString() + "\r\n"); } catch { } }
    }
}