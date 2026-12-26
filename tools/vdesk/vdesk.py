#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""vdesk.py — MWCE 虚拟桌面（Windows 子会话 child session）开关 + 子会话内常驻 agent。

一条命令把《迷你世界》/mwctl 的鼠标键盘操作丢进「另一个桌面」：process 在同一个用户账户下，
但光标、窗口、前台都相互隔离 —— 模拟点击不会抢走用户当前的焦点/光标。

    python tools/vdesk/vdesk.py start              # 开：起 RDP 子会话宿主 → 拿 session id → 投递常驻 agent
    python tools/vdesk/vdesk.py status             # 看状态
    python tools/vdesk/vdesk.py stop               # 关：退 agent → 杀宿主 → 注销子会话
    python tools/vdesk/vdesk.py shot [out.png]     # 子会话桌面截图
    python tools/vdesk/vdesk.py click X Y [--button r] [--double]
    python tools/vdesk/vdesk.py move X Y
    python tools/vdesk/vdesk.py drag X1 Y1 X2 Y2 [--ms 350]
    python tools/vdesk/vdesk.py wheel NOTCHES
    python tools/vdesk/vdesk.py key VK [--hold 秒]     # VK 可写 0D / 0x0D / enter / w
    python tools/vdesk/vdesk.py keydown VK / keyup VK
    python tools/vdesk/vdesk.py fg [标题子串]      # 子会话内切前台（默认「迷你世界」）
    python tools/vdesk/vdesk.py list               # 子会话内可见窗口
    python tools/vdesk/vdesk.py state              # 子会话内 光标 + 前台窗口
    python tools/vdesk/vdesk.py exec "<命令行>" [--cwd DIR]   # 在子会话里起任意进程（SYSTEM 任务投递）
    python tools/vdesk/vdesk.py kill-session       # 注销占着子会话槽位的外部会话（如豆包的）

依赖：管理员权限（schtasks 建 SYSTEM 任务、WTSLogoffSession）。全部产物落在 %TEMP%\\mwce_vdesk\\。
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.join(os.environ.get("TEMP") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Temp"), "mwce_vdesk")
BIN = os.path.join(BASE, "bin")
STATE = os.path.join(BASE, "state.json")
CMD = os.path.join(BASE, "cmd.txt")
RES = os.path.join(BASE, "res.txt")
AGENT_JSON = os.path.join(BASE, "agent.json")
JOB = os.path.join(BASE, "launcher_job.txt")
TASK = "mwce_vdesk_launch"
CSC = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

HOST_EXE = os.path.join(BIN, "child_session_host.exe")
LAUNCHER_EXE = os.path.join(BIN, "vdesk_launcher.exe")
AGENT_EXE = os.path.join(BIN, "vdesk_agent.exe")

# ---- win32 ----
_wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
_wts.WTSGetChildSessionId.argtypes = [ctypes.POINTER(ctypes.c_ulong)]
_wts.WTSGetChildSessionId.restype = ctypes.c_int
_wts.WTSLogoffSession.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int]
_wts.WTSLogoffSession.restype = ctypes.c_int

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenProcess.restype = ctypes.c_void_p
_k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
_k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
_k32.CloseHandle.argtypes = [ctypes.c_void_p]

VK_NAMES = {
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20,
    "back": 0x08, "backspace": 0x08, "del": 0x2E, "delete": 0x2E, "ins": 0x2D, "home": 0x24,
    "end": 0x23, "pgup": 0x21, "pgdn": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "f1": 0x70, "f2": 0x71, "f3": 0x72,
    "f4": 0x73, "f5": 0x74, "f6": 0x75, "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79,
    "f11": 0x7A, "f12": 0x7B,
}


def child_session_id() -> int:
    x = ctypes.c_ulong(0)
    if _wts.WTSGetChildSessionId(ctypes.byref(x)):
        return int(x.value)
    return 0


def logoff(sid: int) -> bool:
    return bool(_wts.WTSLogoffSession(None, int(sid), 0))


def proc_alive(pid) -> bool:
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    h = _k32.OpenProcess(0x1000, 0, pid)
    if not h:
        return False
    code = ctypes.c_uint32(0)
    ok = _k32.GetExitCodeProcess(h, ctypes.byref(code))
    _k32.CloseHandle(h)
    return bool(ok) and code.value == 259


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def run(args, timeout=60, cwd=None):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, cwd=cwd)


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def save_state(st):
    os.makedirs(BASE, exist_ok=True)
    if st is None:
        try:
            os.remove(STATE)
        except FileNotFoundError:
            pass
        return
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def _stale(src, dst):
    return (not os.path.exists(dst)) or os.path.getmtime(src) > os.path.getmtime(dst) or os.path.getsize(dst) == 0


def ensure_built(verbose=False):
    os.makedirs(BIN, exist_ok=True)
    host_src = os.path.normpath(os.path.join(HERE, "..", "child_session", "child_session_host.cs"))
    jobs = [
        (host_src, HOST_EXE, ["/target:winexe", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll"]),
        (os.path.join(HERE, "vdesk_launcher.cs"), LAUNCHER_EXE, ["/target:exe"]),
        (os.path.join(HERE, "vdesk_agent.cs"), AGENT_EXE, ["/target:winexe", "/r:System.Drawing.dll"]),
    ]
    for src, dst, flags in jobs:
        if not os.path.exists(src):
            raise FileNotFoundError("源文件缺失: " + src)
        if not _stale(src, dst):
            continue
        cmd = [CSC, "/nologo"] + flags + ["/out:" + dst, src]
        r = run(cmd, timeout=120)
        if r.returncode != 0 or not os.path.exists(dst):
            raise RuntimeError("编译失败: %s\n%s\n%s" % (os.path.basename(src), r.stdout, r.stderr))
        if verbose:
            print("compiled", os.path.basename(dst))


def ensure_task(verbose=False):
    r = run(["schtasks", "/Query", "/TN", TASK], timeout=30)
    if r.returncode == 0:
        return
    r = run(["schtasks", "/Create", "/F", "/TN", TASK, "/SC", "ONCE", "/ST", "23:59",
             "/RU", "SYSTEM", "/RL", "HIGHEST", "/TR", '"%s"' % LAUNCHER_EXE], timeout=30)
    if r.returncode != 0:
        raise RuntimeError("schtasks 建任务失败: " + r.stdout + r.stderr)
    if verbose:
        print("created scheduled task", TASK)


def run_in_session(sid: int, cmdline: str, cwd: str = None):
    lines = [str(int(sid)), cmdline]
    if cwd:
        lines.append(cwd)
    with open(JOB, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    r = run(["schtasks", "/Run", "/TN", TASK], timeout=30)
    if r.returncode != 0:
        raise RuntimeError("schtasks /Run 失败: " + r.stdout + r.stderr)


# ---- agent 通道 ----

def agent_info():
    aj = load_json(AGENT_JSON)
    if not aj:
        return None
    return aj


def agent_alive():
    aj = agent_info()
    return bool(aj) and proc_alive(aj.get("pid"))


def send(cmd: str, timeout: float = 10.0) -> str:
    """发一条命令给子会话 agent，返回 payload（ok 后的内容）。"""
    if not agent_alive():
        raise RuntimeError("子会话 agent 不在（先 vdesk.py start，或 status 看状态）")
    try:
        os.remove(RES)
    except FileNotFoundError:
        pass
    tmp = CMD + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(cmd)
    os.replace(tmp, CMD)
    t0 = time.time()
    while time.time() - t0 < timeout:
        if os.path.exists(RES):
            try:
                with open(RES, "r", encoding="utf-8") as f:
                    txt = f.read().strip()
            except Exception:
                time.sleep(0.02)
                continue
            if txt.startswith("ok"):
                return txt[3:] if len(txt) > 3 and txt[2] == "|" else txt[2:]
            if txt.startswith("err"):
                raise RuntimeError(txt[4:] if len(txt) > 3 and txt[3] == "|" else txt[3:])
            raise RuntimeError("agent 返回异常: " + txt[:200])
        time.sleep(0.03)
    raise TimeoutError("agent 超时（%.1fs）: %s" % (timeout, cmd))


# ---- 子命令 ----

def cmd_start(a):
    os.makedirs(BASE, exist_ok=True)
    ensure_built(a.verbose)
    ensure_task(a.verbose)
    st = load_json(STATE) or {}
    cs = child_session_id()
    if cs and st.get("session_id") == cs and proc_alive(st.get("host_pid")):
        print("已在运行: session=%d host_pid=%d" % (cs, st["host_pid"]))
    else:
        if cs:
            raise SystemExit("已有子会话 %d 被占用（可能是豆包等别的虚拟桌面）。先执行: python vdesk.py kill-session" % cs)
        flags = [] if a.visible else ["-hidden"]
        p = subprocess.Popen([HOST_EXE] + flags, cwd=BIN)
        t0 = time.time()
        cs = 0
        while time.time() - t0 < 30:
            if p.poll() is not None:
                raise RuntimeError("host 提前退出 code=%s（看 %%TEMP%%\\g25_host.log）" % p.returncode)
            cs = child_session_id()
            if cs:
                break
            time.sleep(0.3)
        if not cs:
            raise RuntimeError("等不到 child session（host 可能卡在 Connecting）")
        st = {"host_pid": p.pid, "session_id": cs, "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
        save_state(st)
        print("host up: session=%d host_pid=%d" % (cs, p.pid))
    # 起 agent（若已在）
    aj = agent_info()
    if not (aj and proc_alive(aj.get("pid")) and aj.get("session") == cs):
        try:
            os.remove(AGENT_JSON)
        except FileNotFoundError:
            pass
        # 坑：child session 刚出现时 WTSQueryUserToken 会报 err=1008（token 还没就绪，要等约 25s）→ 重试投递
        t0 = time.time()
        last_try = 0.0
        while time.time() - t0 < 75:
            aj = agent_info()
            if aj and proc_alive(aj.get("pid")):
                break
            if time.time() - last_try > 4:
                run_in_session(cs, '"%s" "%s"' % (AGENT_EXE, BASE))
                last_try = time.time()
            time.sleep(0.3)
        if not (aj and proc_alive(aj.get("pid"))):
            raise RuntimeError("agent 没起来（看 %TEMP%\\mwce_vdesk\\launcher.log）")
    print("vdesk ready: session=%d host_pid=%s agent_pid=%s" % (cs, st.get("host_pid"), aj.get("pid")))


def cmd_status(a):
    st = load_json(STATE) or {}
    cs = child_session_id()
    aj = agent_info()
    print("api.child_session_id : %s" % (cs or "-"))
    print("state.json           : %s" % (st or "-"))
    if st:
        print("host alive           : %s (pid=%s)" % (proc_alive(st.get("host_pid")), st.get("host_pid")))
    print("agent.json           : %s" % (aj or "-"))
    if aj:
        print("agent alive          : %s" % proc_alive(aj.get("pid")))
    if cs and agent_alive():
        try:
            print("state                : " + send("state", 3))
        except Exception as e:
            print("state                : <err> " + str(e))


def cmd_stop(a):
    st = load_json(STATE) or {}
    if agent_alive():
        try:
            send("quit", 2)
            time.sleep(0.2)
        except Exception:
            pass
    hp = st.get("host_pid")
    if hp and proc_alive(hp):
        subprocess.run(["taskkill", "/PID", str(hp), "/F"], capture_output=True)
        time.sleep(0.3)
    cs = child_session_id()
    if cs and st:
        print("logoff session %d -> %s" % (cs, logoff(cs)))
    elif cs and not st:
        print("注意：有子会话 %d 但不是本工具起的（state 无记录），未注销。需要的话：python vdesk.py kill-session" % cs)
    save_state(None)
    for p in (AGENT_JSON, CMD, RES):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass
    print("stopped. child_session_id now:", child_session_id() or "-")


def cmd_kill_session(a):
    cs = a.sid or child_session_id()
    if not cs:
        print("当前没有子会话")
        return
    print("logoff %d -> %s" % (cs, logoff(cs)))


def _vk(s: str) -> str:
    s = str(s).strip()
    low = s.lower()
    if low in VK_NAMES:
        return "%02X" % VK_NAMES[low]
    if len(s) == 1 and s.isalnum():
        return "%02X" % ord(s.upper())
    if low.startswith("0x"):
        s = s[2:]
    int(s, 16)  # validate
    return s.upper()


def cmd_shot(a):
    out = a.out or os.path.join(BASE, "shot.png")
    print(send("shot|" + out, 15))


def cmd_click(a):
    btn = "r" if a.button == "r" else "l"
    print(send("click|%d|%d|%s" % (a.x, a.y, btn)))
    if a.double:
        time.sleep(0.08)
        print(send("click|%d|%d|%s" % (a.x, a.y, btn)))


def cmd_move(a):
    print(send("move|%d|%d" % (a.x, a.y)))


def cmd_drag(a):
    print(send("drag|%d|%d|%d|%d|%d" % (a.x1, a.y1, a.x2, a.y2, a.ms), 30))


def cmd_wheel(a):
    print(send("wheel|%d" % a.notches))


def cmd_key(a):
    vk = _vk(a.vk)
    if a.hold and a.hold > 0:
        send("keydown|" + vk)
        time.sleep(a.hold)
        print(send("keyup|" + vk))
    else:
        print(send("key|" + vk))


def cmd_keydown(a):
    print(send("keydown|" + _vk(a.vk)))


def cmd_keyup(a):
    print(send("keyup|" + _vk(a.vk)))


def cmd_fg(a):
    print(send("fg|" + (a.title or ""), 10))


def cmd_list(a):
    print(send("list", 10))


def cmd_state(a):
    print(send("state", 5))


def _mwctl_path():
    for c in (os.path.normpath(os.path.join(HERE, "..", "..", "scripts", "mwctl.py")),
              os.path.normpath(os.path.join(HERE, "..", "..", "mwctl.py"))):
        if os.path.exists(c):
            return c
    raise FileNotFoundError("找不到 mwctl.py（期望在 ../../scripts/mwctl.py 或 ../../mwctl.py）")


def _has_pil(py):
    try:
        r = subprocess.run([py, "-c", "import PIL"], capture_output=True, timeout=20)
        return r.returncode == 0
    except Exception:
        return False


def _child_python():
    env = os.environ.get("MWCE_PY")
    cands = []
    if env:
        cands.append(env)
    cands.append(os.path.normpath(os.path.join(HERE, "..", "..", "third_party", "mwrc-main", ".venv", "Scripts", "python.exe")))
    cands.append(sys.executable)
    for c in cands:
        if c and os.path.exists(c) and _has_pil(c):
            return c
    return sys.executable


def cmd_mwctl(a):
    """在子会话里跑 mwctl.py <args...>，把它的 stdout/stderr/退出码带回来。"""
    st = load_json(STATE) or {}
    cs = st.get("session_id") or child_session_id()
    if not cs:
        raise SystemExit("没有子会话，先 vdesk.py start")
    mwctl = _mwctl_path()
    py = _child_python()
    out = os.path.join(BASE, "mwctl_out.txt")
    rc = os.path.join(BASE, "mwctl_rc.txt")
    for p in (out, rc):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass
    argline = subprocess.list2cmdline(list(a.args))
    inner = '"%s" -X utf8 "%s" %s > "%s" 2>&1' % (py, mwctl, argline, out)
    script = '@echo off\r\nset MWCE_VDESK_INNER=1\r\ncd /d "%s"\r\n%s\r\necho %%ERRORLEVEL%% > "%s"\r\n' % (os.path.dirname(mwctl), inner, rc)
    sp = os.path.join(BASE, "run_mwctl.cmd")
    with open(sp, "w", encoding="mbcs", errors="replace", newline="") as f:
        f.write(script)
    ensure_task()
    run_in_session(cs, 'cmd.exe /c "%s"' % sp)
    t0 = time.time()
    while time.time() - t0 < a.timeout:
        if os.path.exists(rc) and os.path.getsize(rc) > 0:
            break
        time.sleep(0.25)
    if not os.path.exists(out):
        print("[vdesk] mwctl 无输出（超时 %.0fs?）cmd=%s" % (a.timeout, inner))
        return 1
    with open(out, "r", encoding="utf-8", errors="replace") as f:
        print(f.read().rstrip())
    code = -1
    try:
        with open(rc, "r", encoding="utf-8", errors="replace") as f:
            code = int(f.read().strip())
    except Exception:
        pass
    return code


def cmd_exec(a):
    st = load_json(STATE) or {}
    cs = st.get("session_id") or child_session_id()
    if not cs:
        raise SystemExit("没有子会话，先 vdesk.py start")
    ensure_task()
    run_in_session(cs, a.cmdline, cwd=a.cwd)
    print("sent to session %d: %s" % (cs, a.cmdline))


def cmd_run(a):
    """在子会话里跑任意命令行，把 stdout/stderr 原样带回来，并返回它的退出码。

    用法: vdesk.py run [--timeout N] [--cwd D] -- <exe> [args...]
    机制同 cmd_mwctl：写一个 .cmd（mbcs）→ SYSTEM 计划任务投递到子会话 → 轮询 rc 文件。
    脚本里设 MWCE_VDESK_INNER=1（给会自我转发的脚本做防递归标记）。
    """
    st = load_json(STATE) or {}
    cs = st.get("session_id") or child_session_id()
    if not cs:
        raise SystemExit("没有子会话，先 vdesk.py start")
    argv = list(a.argv or [])
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        raise SystemExit("用法: vdesk.py run [--timeout N] [--cwd D] -- <exe> [args...]")
    out = os.path.join(BASE, "run_out.txt")
    rc = os.path.join(BASE, "run_rc.txt")
    for p in (out, rc):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass
    argline = subprocess.list2cmdline(argv)
    inner = '%s > "%s" 2>&1' % (argline, out)
    cwd = a.cwd or os.getcwd()
    script = ('@echo off\r\nset MWCE_VDESK_INNER=1\r\nset PYTHONUTF8=1\r\ncd /d "%s"\r\n%s\r\necho %%ERRORLEVEL%% > "%s"\r\n'
              % (cwd, inner, rc))
    sp = os.path.join(BASE, "run_child.cmd")
    with open(sp, "w", encoding="mbcs", errors="replace", newline="") as f:
        f.write(script)
    ensure_task()
    run_in_session(cs, 'cmd.exe /c "%s"' % sp)
    t0 = time.time()
    while time.time() - t0 < a.timeout:
        if os.path.exists(rc) and os.path.getsize(rc) > 0:
            break
        time.sleep(0.25)
    if not os.path.exists(out):
        print("[vdesk] run 无输出（超时 %.0fs?）: %s" % (a.timeout, inner))
        return 1
    try:
        with open(out, "r", encoding="utf-8", errors="replace") as f:
            txt = f.read()
        sys.stdout.write(txt if txt.endswith("\n") else txt + "\n")
        sys.stdout.flush()
    except Exception as e:
        print("[vdesk] run 读输出失败: %s" % e)
    code = -1
    try:
        with open(rc, "r", encoding="utf-8", errors="replace") as f:
            code = int(f.read().strip())
    except Exception:
        pass
    return code


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vdesk.py", description="MWCE 虚拟桌面（Windows 子会话）")
    sub = ap.add_subparsers(dest="c", required=True)

    s = sub.add_parser("start", help="开虚拟桌面 + 投递 agent")
    s.add_argument("--visible", action="store_true", help="显示宿主窗口（默认隐藏，截图仍可用）")
    s.add_argument("--verbose", action="store_true")
    s.set_defaults(fn=cmd_start)

    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("stop").set_defaults(fn=cmd_stop)

    s = sub.add_parser("kill-session")
    s.add_argument("sid", nargs="?", type=int, default=0)
    s.set_defaults(fn=cmd_kill_session)

    s = sub.add_parser("shot"); s.add_argument("out", nargs="?", default=None); s.set_defaults(fn=cmd_shot)

    s = sub.add_parser("click")
    s.add_argument("x", type=int); s.add_argument("y", type=int)
    s.add_argument("--button", choices=["l", "r"], default="l")
    s.add_argument("--double", action="store_true")
    s.set_defaults(fn=cmd_click)

    s = sub.add_parser("move"); s.add_argument("x", type=int); s.add_argument("y", type=int); s.set_defaults(fn=cmd_move)

    s = sub.add_parser("drag")
    s.add_argument("x1", type=int); s.add_argument("y1", type=int)
    s.add_argument("x2", type=int); s.add_argument("y2", type=int)
    s.add_argument("--ms", type=int, default=350)
    s.set_defaults(fn=cmd_drag)

    s = sub.add_parser("wheel"); s.add_argument("notches", type=int); s.set_defaults(fn=cmd_wheel)

    s = sub.add_parser("key"); s.add_argument("vk"); s.add_argument("--hold", type=float, default=0.0); s.set_defaults(fn=cmd_key)
    s = sub.add_parser("keydown"); s.add_argument("vk"); s.set_defaults(fn=cmd_keydown)
    s = sub.add_parser("keyup"); s.add_argument("vk"); s.set_defaults(fn=cmd_keyup)

    s = sub.add_parser("fg"); s.add_argument("title", nargs="?", default=None); s.set_defaults(fn=cmd_fg)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    sub.add_parser("state").set_defaults(fn=cmd_state)

    s = sub.add_parser("exec"); s.add_argument("cmdline"); s.add_argument("--cwd", default=None); s.set_defaults(fn=cmd_exec)

    s = sub.add_parser("mwctl", help="在子会话里跑 mwctl.py（参数原样透传）")
    s.add_argument("args", nargs=argparse.REMAINDER)
    s.add_argument("--timeout", type=float, default=120.0)
    s.set_defaults(fn=cmd_mwctl)

    s = sub.add_parser("run", help="在子会话里跑任意命令并回传 stdout/stderr 与退出码")
    s.add_argument("--timeout", type=float, default=180.0)
    s.add_argument("--cwd", default=None)
    s.add_argument("argv", nargs=argparse.REMAINDER)
    s.set_defaults(fn=cmd_run)

    a = ap.parse_args(argv)
    if hasattr(a, "fn") is False:
        ap.print_help(); return 2
    try:
        rc = a.fn(a)
    except Exception as e:
        print("[vdesk] 失败:", e)
        return 1
    return rc if isinstance(rc, int) else 0


if __name__ == "__main__":
    sys.exit(main())