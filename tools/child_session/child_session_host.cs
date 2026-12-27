using System;
using System.IO;
using System.Text;
using System.Windows.Forms;
using System.Runtime.InteropServices;

[ComImport, Guid("302D8188-0052-4807-806A-362B628F9AC5"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMsRdpExtendedSettings
{
    [PreserveSig] int put_Property([MarshalAs(UnmanagedType.BStr)] string name, [MarshalAs(UnmanagedType.Struct)] ref object v);
    [PreserveSig] int get_Property([MarshalAs(UnmanagedType.BStr)] string name, [MarshalAs(UnmanagedType.Struct)] out object v);
}

// IMsTscNonScriptable (IID C1E6743A-41C1-4A74-832A-0DD06C1C7A0E): vtable order dumped from mstscax.dll type library.
// Slot 0 = put_ClearTextPassword. Other slots are placeholders to keep the vtable offsets right (never called).
[ComImport, Guid("C1E6743A-41C1-4A74-832A-0DD06C1C7A0E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMsTscNonScriptable
{
    [PreserveSig] int put_ClearTextPassword([MarshalAs(UnmanagedType.BStr)] string newClearTextPass);
    [PreserveSig] int put_PortablePassword([MarshalAs(UnmanagedType.Struct)] ref object v);
    [PreserveSig] int get_PortablePassword([MarshalAs(UnmanagedType.Struct)] out object v);
    [PreserveSig] int put_PortableSalt([MarshalAs(UnmanagedType.Struct)] ref object v);
    [PreserveSig] int get_PortableSalt([MarshalAs(UnmanagedType.Struct)] out object v);
    [PreserveSig] int put_BinaryPassword([MarshalAs(UnmanagedType.Struct)] ref object v);
    [PreserveSig] int get_BinaryPassword([MarshalAs(UnmanagedType.Struct)] out object v);
    [PreserveSig] int put_BinarySalt([MarshalAs(UnmanagedType.Struct)] ref object v);
    [PreserveSig] int get_BinarySalt([MarshalAs(UnmanagedType.Struct)] out object v);
    [PreserveSig] int ResetPassword();
}

public class RdpAx : AxHost
{
    public RdpAx(string clsid) : base(clsid) { }
    public object Oc { get { return GetOcx(); } }
}

class G25Host
{
    static readonly string LOG = Path.Combine(Path.GetTempPath(), "g25_host.log");

    static void L(string s)
    {
        try { File.AppendAllText(LOG, DateTime.Now.ToString("HH:mm:ss.fff") + " " + s + "\r\n", Encoding.UTF8); } catch { }
    }

    static bool TrySet(Type t, object o, string name, object val)
    {
        try { t.InvokeMember(name, System.Reflection.BindingFlags.SetProperty, null, o, new object[] { val }); L("  set " + name + "=" + val + " ok"); return true; }
        catch (Exception ex) { var ie = ex.InnerException ?? ex; L("  set " + name + " FAIL hr=0x" + ie.HResult.ToString("X8") + " " + ie.Message); return false; }
    }

    // sensitive value (password): never log the value itself, only ok / length
    static bool TrySetSecret(Type t, object o, string name, object val)
    {
        try { t.InvokeMember(name, System.Reflection.BindingFlags.SetProperty, null, o, new object[] { val }); return true; }
        catch (Exception)
        {
            try { t.InvokeMember(name, System.Reflection.BindingFlags.PutDispProperty, null, o, new object[] { val }); return true; }
            catch (Exception ex2) { var ie = ex2.InnerException ?? ex2; L("  set " + name + " FAIL hr=0x" + ie.HResult.ToString("X8") + " " + ie.Message); return false; }
        }
    }

    static object TryGet(Type t, object o, string name)
    {
        try { object v = t.InvokeMember(name, System.Reflection.BindingFlags.GetProperty, null, o, null); L("  get " + name + "=" + v); return v; }
        catch (Exception ex) { var ie = ex.InnerException ?? ex; L("  get " + name + " FAIL hr=0x" + ie.HResult.ToString("X8") + " " + ie.Message); return null; }
    }

    [DllImport("wtsapi32.dll")]
    static extern bool WTSGetChildSessionId(out int pSessionId);

    [STAThread]
    static void Main(string[] args)
    {
        bool hidden = false;
        int delayMs = 1500;
        string serverVal = "localhost";
        string clsid = "A0C63C30-F08D-4AB4-907C-34905D770C7D";
        foreach (var a in args)
        {
            if (a == "-hidden") hidden = true;
            if (a.StartsWith("-delay=")) int.TryParse(a.Substring(7), out delayMs);
            if (a.StartsWith("-server=")) serverVal = a.Substring(8);
            if (a.StartsWith("-clsid=")) clsid = a.Substring(7);
        }
        if (serverVal == "none") serverVal = null;
        // optional credentials: vdesk.py decrypts DPAPI blob from config.local.json and passes via env (not cmdline; never logged)
        string userVal = Environment.GetEnvironmentVariable("MWCE_VDESK_USER");
        string passVal = Environment.GetEnvironmentVariable("MWCE_VDESK_PASSWORD");
        bool hasPass = passVal != null;
        var me = System.Diagnostics.Process.GetCurrentProcess();
        L("=== start session=" + me.SessionId + " pid=" + me.Id + " hidden=" + hidden + " delay=" + delayMs + " clsid=" + clsid
          + " cred=" + (hasPass ? "explicit" : "sso") + " user=" + (string.IsNullOrEmpty(userVal) ? "-" : userVal));
        int csid; bool ok = WTSGetChildSessionId(out csid);
        L("WTSGetChildSessionId ok=" + ok + " id=" + csid);
        try
        {
            var form = new Form();
            form.Text = "G25 child host";
            form.ShowInTaskbar = false;
            form.StartPosition = FormStartPosition.Manual;
            form.Location = new System.Drawing.Point(0, 0);
            form.Size = new System.Drawing.Size(hidden ? 160 : 400, hidden ? 120 : 300);
            if (hidden) form.Opacity = 0;

            var ax = new RdpAx(clsid);
            ax.Dock = DockStyle.Fill;
            form.Controls.Add(ax);

            object ocx = null;
            form.Load += (s, e) =>
            {
                try
                {
                    ocx = ax.Oc;
                    L("GetOcx ok=" + (ocx != null));
                    if (ocx == null) return;
                    Type t = ocx.GetType();
                    try
                    {
                        var ext = (IMsRdpExtendedSettings)ocx;
                        object v = true;
                        int hr = ext.put_Property("ConnectToChildSession", ref v);
                        L("put ConnectToChildSession hr=0x" + hr.ToString("X8"));
                        object rv;
                        int hr2 = ext.get_Property("ConnectToChildSession", out rv);
                        L("get ConnectToChildSession hr=0x" + hr2.ToString("X8") + " val=" + rv);
                        object v2 = true;
                        int hr3 = ext.put_Property("IgnoreServerGeneratedMouseMoves", ref v2);
                        L("put IgnoreServerGeneratedMouseMoves hr=0x" + hr3.ToString("X8"));
                    }
                    catch (Exception ex) { L("ext err " + ex); }

                    if (serverVal != null) TrySet(t, ocx, "Server", serverVal);
                    // explicit credentials: UserName / Domain + ClearTextPassword (IMsTscNonScriptable, write-only). Skips console-session SSO.
                    if (!string.IsNullOrEmpty(userVal))
                    {
                        string uname = userVal, udom = null;
                        int bs = userVal.IndexOf('\\');
                        if (bs > 0) { udom = userVal.Substring(0, bs); uname = userVal.Substring(bs + 1); }
                        TrySet(t, ocx, "UserName", uname);
                        if (!string.IsNullOrEmpty(udom)) TrySet(t, ocx, "Domain", udom);
                    }
                    if (hasPass)
                    {
                        try
                        {
                            IMsTscNonScriptable ns = (IMsTscNonScriptable)ocx;
                            int phr = ns.put_ClearTextPassword(passVal);
                            L("  explicit password: put_ClearTextPassword hr=0x" + phr.ToString("X8") + " len=" + passVal.Length);
                        }
                        catch (Exception ex)
                        {
                            var ie = ex.InnerException ?? ex;
                            L("  explicit password FAIL hr=0x" + ie.HResult.ToString("X8") + " " + ie.Message);
                        }
                    }
                    TrySet(t, ocx, "DesktopWidth", 1920);
                    TrySet(t, ocx, "DesktopHeight", 1080);
                    TrySet(t, ocx, "ColorDepth", 32);

                    object adv = TryGet(t, ocx, "AdvancedSettings8");
                    if (adv != null)
                    {
                        Type at = adv.GetType();
                        TrySet(at, adv, "EnableCredSspSupport", true);
                        TrySet(at, adv, "EnableAutoReconnect", false);
                        TrySet(at, adv, "RedirectClipboard", false);
                        TrySet(at, adv, "RedirectDrives", false);
                    }
                    else
                    {
                        object adv2 = TryGet(t, ocx, "AdvancedSettings");
                        L("AdvancedSettings fallback=" + (adv2 != null));
                        if (adv2 != null)
                        {
                            Type at = adv2.GetType();
                            TrySet(at, adv2, "EnableCredSspSupport", true);
                        }
                    }
                }
                catch (Exception ex) { L("Load handler err " + ex); }
            };

            form.Shown += (s, e) =>
            {
                L("form shown; scheduling connect in " + delayMs + "ms");
                var tt = new System.Windows.Forms.Timer();
                tt.Interval = delayMs;
                tt.Tick += (s2, e2) =>
                {
                    tt.Stop();
                    try
                    {
                        Type t = ocx.GetType();
                        L("pre-connect: Server=" + SafeGet(t, ocx, "Server") + " Connected=" + SafeGet(t, ocx, "Connected"));
                        t.InvokeMember("Connect", System.Reflection.BindingFlags.InvokeMethod, null, ocx, null);
                        L("Connect called ok");
                    }
                    catch (Exception ex)
                    {
                        var ie = ex.InnerException ?? ex;
                        L("Connect err: " + ie.GetType().FullName + " hr=0x" + ie.HResult.ToString("X8") + " msg=" + ie.Message);
                    }
                };
                tt.Start();

                var poll = new System.Windows.Forms.Timer();
                poll.Interval = 1000;
                int tick = 0;
                poll.Tick += (s3, e3) =>
                {
                    tick++;
                    try
                    {
                        Type t = ocx.GetType();
                        int cs; bool ok2 = WTSGetChildSessionId(out cs);
                        L("poll#" + tick + " Connected=" + SafeGet(t, ocx, "Connected") + " childSessionId=" + (ok2 ? cs.ToString() : "false"));
                    }
                    catch (Exception ex) { L("poll err " + ex.Message); }
                };
                poll.Start();
            };

            Application.Run(form);
        }
        catch (Exception ex) { L("FATAL " + ex); }
    }

    static string SafeGet(Type t, object ocx, string name)
    {
        try { return Convert.ToString(t.InvokeMember(name, System.Reflection.BindingFlags.GetProperty, null, ocx, null)); }
        catch (Exception ex) { return "ERR:" + ex.Message; }
    }
}