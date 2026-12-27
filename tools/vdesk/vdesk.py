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


class _WTS_SESSION_INFOW(ctypes.Structure):
    _fields_ = [("SessionId", ctypes.c_ulong), ("pWinStationName", ctypes.c_wchar_p), ("State", ctypes.c_int)]


_wts.WTSEnumerateSessionsW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
                                        ctypes.POINTER(ctypes.POINTER(_WTS_SESSION_INFOW)),
                                        ctypes.POINTER(ctypes.c_ulong)]
_wts.WTSEnumerateSessionsW.restype = ctypes.c_int
_wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
_wts.WTSFreeMemory.restype = None

WTS_STATE_NAMES = {0: "Active", 1: "Connected", 2: "ConnectQuery", 3: "Shadow", 4: "Disconnected",
                   5: "Idle", 6: "Listen", 7: "Reset", 8: "Down", 9: "Init"}
# 算「真实存在、还占着槽位」的子会话状态（Listen=6 / Reset=7 / Down=8 不算）
_CHILD_ALIVE_STATES = (0, 1, 2, 3, 4, 5, 9)
# 算「已被别的虚拟桌面登录占用」的状态（Idle/Init 还没登录，不算占用）
_CHILD_OCCUPIED_STATES = (0, 1, 2, 3, 4)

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


def wts_sessions() -> dict:
    """WTSEnumerateSessionsW → {sid: (state:int, state_name:str, name:str)}；枚举失败返回 {}。"""
    pp = ctypes.POINTER(_WTS_SESSION_INFOW)()
    cnt = ctypes.c_ulong(0)
    if not _wts.WTSEnumerateSessionsW(None, 0, 1, ctypes.byref(pp), ctypes.byref(cnt)):
        return {}
    out = {}
    try:
        for i in range(cnt.value):
            try:
                s = pp[i]  # ctypes 的 POINTER(SI)[i] 直接返回 SI 实例（不是指针）
                st = int(s.State)
                out[int(s.SessionId)] = (st, WTS_STATE_NAMES.get(st, str(st)), s.pWinStationName or "")
            except (ValueError, AttributeError, OSError):
                continue
    finally:
        try:
            _wts.WTSFreeMemory(ctypes.cast(pp, ctypes.c_void_p))
        except Exception:
            pass
    return out


def raw_child_session_id() -> int:
    """WTSGetChildSessionId 的原值——可能 stale（API 说有、实际会话不存在）。"""
    x = ctypes.c_ulong(0)
    if _wts.WTSGetChildSessionId(ctypes.byref(x)):
        return int(x.value)
    return 0


def child_session_id() -> int:
    """真实存在的子会话 id；stale 的返回 0。

    坑（2026-12-27 实测）：子会话被系统断开后 WTSGetChildSessionId 仍返回旧 id（如 2），
    但 WTSEnumerateSessionsW 里根本没有这个会话 → 旧代码误判「被占用」，start 被卡死、
    kill-session 也清不掉。这里用枚举校验：必须出现在枚举里且不是 Listen/Reset/Down。
    """
    sid = raw_child_session_id()
    if sid <= 1:
        return 0
    ss = wts_sessions()
    if not ss:  # 枚举本身失败：退回 API 原值，别把能用的环境判死
        return sid
    st = ss.get(sid)
    if st is None or st[0] not in _CHILD_ALIVE_STATES:
        return 0
    return sid


def child_session_occupied() -> int:
    """真被占用（有登录用户/正在连）的子会话 id；只用来决定要不要拒绝 start。"""
    sid = child_session_id()
    if not sid:
        return 0
    ss = wts_sessions()
    if ss and ss.get(sid) and ss[sid][0] not in _CHILD_OCCUPIED_STATES:
        return 0
    return sid


def _active_cs(st=None) -> int:
    """state.json 里记的 / API 拿的 session id，必须仍在 WTS 枚举里活着，否则 0。"""
    if st is None:
        st = load_json(STATE) or {}
    sid = st.get("session_id") or child_session_id()
    if not sid:
        return 0
    ss = wts_sessions()
    if ss and (sid not in ss or ss[sid][0] not in _CHILD_ALIVE_STATES):
        return 0
    return int(sid)


def _launcher_tail(n=6):
    try:
        with open(os.path.join(BASE, "launcher.log"), "r", encoding="utf-8", errors="replace") as f:
            lines = [l.rstrip() for l in f if l.strip()]
        return lines[-n:]
    except Exception:
        return []


def _diag_logon_fail() -> str:
    """失败诊断：翻最近 15 分钟的 Security 4625 → 一句中文原因。取不到返回空串。"""
    try:
        import xml.etree.ElementTree as ET
        q = "*[System[(EventID=4625) and TimeCreated[timediff(@SystemTime) <= 900000]]]"
        r = run(["wevtutil", "qe", "Security", "/q:" + q, "/c:1", "/rd:true", "/f:xml"], timeout=20)
        if r.returncode != 0 or "<Event" not in (r.stdout or ""):
            return ""
        root = ET.fromstring(r.stdout.strip())
        ev = root if root.tag.endswith("Event") else None
        if ev is None:
            for ch in list(root):
                if ch.tag.endswith("Event"):
                    ev = ch
                    break
        if ev is None:
            return ""
        d = {}
        t_raw = ""
        for it in ev.iter():
            tag = it.tag.rsplit("}", 1)[-1]
            if tag == "Data" and it.get("Name"):
                d[it.get("Name")] = it.text or ""
            elif tag == "TimeCreated":
                t_raw = it.get("SystemTime") or ""
        t = t_raw[:19].replace("T", " ")
        try:
            from datetime import datetime, timezone
            t = datetime.fromisoformat(t_raw.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
        sub = (d.get("SubStatus") or "").strip().lower()
        mp = {"0xc000006a": "用户名或密码错误（凭据不可用）", "0xc000006d": "用户名或密码错误（凭据不可用）",
              "0xc0000234": "账户被锁定", "0xc0000072": "账户被禁用", "0xc000006f": "不在允许登录的时间段"}
        return ("安全日志 4625：%s 账户 %s 登录被拒【%s】（status=%s sub=%s logonType=%s ip=%s）"
                % (t, d.get("TargetUserName", "?"), mp.get(sub, "未知原因"),
                   d.get("Status", "?"), d.get("SubStatus", "?"), d.get("LogonType", "?"), d.get("IpAddress", "?")))
    except Exception:
        return ""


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

def _kill_pid(pid):
    try:
        pid = int(pid)
    except Exception:
        return
    if pid > 0 and proc_alive(pid):
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        time.sleep(0.2)


def _rm(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def _start_fail_cleanup(st, sid):
    """start 失败后的收尾：杀宿主 → 注销残余子会话 → 清 state/agent。返回中文清理说明列表。"""
    notes = []
    hp = (st or {}).get("host_pid")
    if hp and proc_alive(hp):
        _kill_pid(hp)
        notes.append("已杀宿主 pid=%s" % hp)
    if sid:
        try:
            if logoff(sid):
                notes.append("已注销子会话 %d" % sid)
        except Exception:
            pass
    save_state(None)
    _rm(AGENT_JSON)
    notes.append("已清 state.json / agent.json")
    return notes


def cmd_start(a):
    os.makedirs(BASE, exist_ok=True)
    ensure_built(a.verbose)
    ensure_task(a.verbose)
    st = load_json(STATE) or {}
    raw = raw_child_session_id()
    cs = child_session_occupied()
    if raw and not cs:
        ss = wts_sessions()
        stt = ss.get(raw)
        print("注意：WTSGetChildSessionId 残留返回 %d，但 WTSEnumerateSessions 里%s → 当作无子会话（stale 已忽略）"
              % (raw, ("状态是 %s，不算占用" % stt[1]) if stt else "没有这个会话"))
    if st and not proc_alive(st.get("host_pid")):
        print("清掉上次残留的 state.json（host pid=%s 已不在）" % st.get("host_pid"))
        save_state(None)
        _rm(AGENT_JSON)
        st = {}
    if cs and st.get("session_id") == cs and proc_alive(st.get("host_pid")):
        print("已在运行: session=%d host_pid=%d" % (cs, st["host_pid"]))
    else:
        if cs:
            raise SystemExit("已有子会话 %d 被占用（可能是豆包等别的虚拟桌面）。先执行: python vdesk.py kill-session" % cs)
        baseline = set(wts_sessions().keys())
        flags = [] if a.visible else ["-hidden"]
        p = subprocess.Popen([HOST_EXE] + flags, cwd=BIN)
        t0 = time.time()
        cs = 0
        while time.time() - t0 < 30:
            if p.poll() is not None:
                _rm(AGENT_JSON)
                raise RuntimeError("host 提前退出 code=%s（看 %%TEMP%%\\g25_host.log）" % p.returncode)
            cs = child_session_id()
            if not cs:
                # 兜底：WTSGetChildSessionId 可能还卡在旧 id 上 → 直接找枚举里新冒出来的会话
                for sid, v in wts_sessions().items():
                    if sid not in baseline and 1 < sid < 65536 and v[0] != 6:
                        cs = sid
                        break
            if cs:
                break
            time.sleep(0.3)
        if not cs:
            _kill_pid(p.pid)
            raise RuntimeError("等不到 child session（host 可能卡在 Connecting；看 %%TEMP%%\\g25_host.log）")
        st = {"host_pid": p.pid, "session_id": cs, "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
        save_state(st)
        print("host up: session=%d host_pid=%d" % (cs, p.pid))
    # 起 agent（若已在）
    aj = agent_info()
    if not (aj and proc_alive(aj.get("pid")) and aj.get("session") == cs):
        _rm(AGENT_JSON)
        # 坑：child session 刚出现时 WTSQueryUserToken 会报 err=1008（token 还没就绪，要等约 25s）→ 重试投递
        t0 = time.time()
        last_try = 0.0
        fail_why = ""
        while time.time() - t0 < 75:
            aj = agent_info()
            if aj and proc_alive(aj.get("pid")):
                break
            # 会话已经死了/被系统踢掉 → 立即失败，别空等 75 秒
            cur = wts_sessions().get(cs)
            if cur is None or cur[0] in (6, 7, 8):
                fail_why = ("子会话 %d 已消失/被系统断开（WTS 状态：%s）→ 多半是自动登录失败后被踢掉"
                            % (cs, cur[1] if cur else "不存在"))
                break
            if not proc_alive(st.get("host_pid")):
                fail_why = "宿主进程 host_pid=%s 已退出（RDP 连接断开）" % st.get("host_pid")
                break
            if time.time() - last_try > 4:
                run_in_session(cs, '"%s" "%s"' % (AGENT_EXE, BASE))
                last_try = time.time()
            time.sleep(0.3)
        if not (aj and proc_alive(aj.get("pid"))):
            diag = _diag_logon_fail()
            notes = _start_fail_cleanup(st, cs)
            msg = ["vdesk 启动失败：子会话 %d 里的 agent 没起来。" % cs]
            if fail_why:
                msg.append("原因：" + fail_why)
            if diag:
                msg.append("诊断：" + diag)
            tail = _launcher_tail()
            if tail:
                msg.append("launcher.log 末尾：\n  " + "\n  ".join(tail))
            msg.append("提示：子会话自动登录复用你当前登录会话的凭据 —— 如果这次开机是用 PIN/Windows Hello 登录的 console，"
                       "请改成用账户密码登录（锁屏界面选「密码」/ 注销重登）后再试。")
            msg.append("已清理：" + "；".join(notes))
            raise RuntimeError("\n".join(msg))
    print("vdesk ready: session=%d host_pid=%s agent_pid=%s" % (cs, st.get("host_pid"), aj.get("pid")))


def cmd_status(a):
    st = load_json(STATE) or {}
    raw = raw_child_session_id()
    cs = child_session_id()
    ss = wts_sessions()
    aj = agent_info()
    if raw and not cs:
        print("api.child_session_id : %s [stale：WTSEnumerateSessions 里没有这个会话/不算活跃，已忽略]" % raw)
    else:
        print("api.child_session_id : %s%s" % (cs or "-", (" [%s]" % ss[cs][1]) if cs and cs in ss else ""))
    print("WTS 会话             : " + ", ".join("%d=%s" % (k, v[1]) for k, v in sorted(ss.items())))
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
        raw = raw_child_session_id()
        if raw:
            print("没有可注销的子会话：WTSGetChildSessionId 残留 %d，但 WTSEnumerateSessions 里不存在/不算活跃（stale，可忽略；重启会消失）" % raw)
        else:
            print("当前没有子会话")
        return
    if cs not in wts_sessions():
        print("会话 %d 不存在（WTSEnumerateSessions 里没有）→ 无法注销" % cs)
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
    cs = _active_cs(st)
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
    cs = _active_cs(st)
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
    cs = _active_cs(st)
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