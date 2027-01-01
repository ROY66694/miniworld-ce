#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""vdesk.py — MWCE 虚拟桌面（Windows 子会话 child session）开关 + 子会话内常驻 agent。

一条命令把《迷你世界》/mwctl 的鼠标键盘操作丢进「另一个桌面」：process 在同一个用户账户下，
但光标、窗口、前台都相互隔离 —— 模拟点击不会抢走用户当前的焦点/光标。

    python tools/vdesk/vdesk.py start              # 开：起 RDP 子会话宿主 → 拿 session id → 投递常驻 agent
    python tools/vdesk/vdesk.py status             # 看状态
    python tools/vdesk/vdesk.py stop               # 关：退 agent → 杀宿主 → 注销子会话（等 WTS 枚举消失）
    python tools/vdesk/vdesk.py restart            # v1.3.0：stop（等注销）→ start；子会话 Disconnected 一键恢复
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
    python tools/vdesk/vdesk.py set-password       # 保存 Windows 密码（DPAPI 当前用户加密进 config.local.json；不联网）
    python tools/vdesk/vdesk.py set-password --clear

凭据（vdesk 怎么登录子会话）：
  · 默认走「当前 console 登录会话的 SSO」——用 PIN/Windows Hello 登录的 console 会 4625（密码没缓存），别用 PIN。
  · 配了密码（set-password 或安装向导里填；config.local.json 的 vdesk_password_dpapi = Windows DPAPI 密文，
    只有本机当前 Windows 用户能解密，程序不上传任何网络）→ 启动子会话宿主时通过环境变量交给 RDP 控件
    （UserName + ClearTextPassword），不依赖 console 是密码还是 PIN 登录。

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
# v1.3.0：请求队列（vdesk.py send() 与监视窗共用）+ 实时预览
REQ_DIR = os.path.join(BASE, "req")
RESP_DIR = os.path.join(BASE, "resp")
LIVE_ON = os.path.join(BASE, "live.on")
LIVE_JPG = os.path.join(BASE, "live.jpg")
LIVE_JSON = os.path.join(BASE, "live.json")
AGENT_JSON = os.path.join(BASE, "agent.json")
JOB = os.path.join(BASE, "launcher_job.txt")
TASK = "mwce_vdesk_launch"
CSC = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

HOST_EXE = os.path.join(BIN, "child_session_host.exe")
LAUNCHER_EXE = os.path.join(BIN, "vdesk_launcher.exe")
AGENT_EXE = os.path.join(BIN, "vdesk_agent.exe")


# ---- runlog 运行档案（v1.3.0）：所有埋点都吞异常，绝不影响 vdesk 主流程 ----

def _rl():
    try:
        tools = os.path.normpath(os.path.join(HERE, ".."))
        if tools not in sys.path:
            sys.path.insert(0, tools)
        import runlog
        return runlog
    except Exception:
        return None


def _log(src, cat, msg, level="info", detail=None, dur_ms=None):
    rl = _rl()
    if rl is not None:
        try:
            return rl.emit(src, cat, msg, level=level, detail=detail, dur_ms=dur_ms)
        except Exception:
            pass
    return {}


def _phase(name):
    rl = _rl()
    if rl is not None:
        try:
            return rl.set_phase(name)
        except Exception:
            pass
    return {}


def _new_round(meta):
    rl = _rl()
    if rl is not None:
        try:
            return rl.new_round(meta)
        except Exception:
            pass
    return None


def _close_round(status, reason):
    rl = _rl()
    if rl is not None:
        try:
            return rl.close_round(status, reason)
        except Exception:
            pass
    return None


def wts_state(sid):
    """WTS 枚举里该会话的状态码（0=Active）；枚举不到/失败返回 None。"""
    try:
        sid = int(sid or 0)
    except Exception:
        return None
    if not sid:
        return None
    ss = wts_sessions()
    if not ss:
        return None
    v = ss.get(sid)
    return v[0] if v else None


def _wait_gone(sid, timeout=10.0):
    """等子会话真正消失/退出活跃态（注销是异步的）。返回是否已清干净。"""
    try:
        sid = int(sid or 0)
    except Exception:
        return True
    if not sid:
        return True
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = wts_state(sid)
        if st is None or st not in _CHILD_ALIVE_STATES:
            return True
        time.sleep(0.3)
    return False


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
    # P1-5：与 mwctl.py vk_of 对齐（反引号 = 切光标态/捕获态；之前只能写 0xC0）
    "`": 0xC0, "backquote": 0xC0, "backtick": 0xC0, "grave": 0xC0, "tilde": 0xC0,
    "backspace": 0x08, "capslock": 0x14, "pageup": 0x21, "pagedown": 0x22, "pause": 0x13,
    "-": 0xBD, "=": 0xBB, ",": 0xBC, ".": 0xBE, "/": 0xBF, ";": 0xBA, "'": 0xDE,
    "[": 0xDB, "]": 0xDD, "\\": 0xDC,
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


# ---- 本机配置 / Windows DPAPI 密码（只在本机加密保存，绝不上传） ----

def _config_path():
    return os.path.normpath(os.path.join(HERE, "..", "..", "config.local.json"))


def _load_cfg():
    """读 <PKG>/config.local.json（复用 modgen/mwce_config.py；读不到返回 {}）。"""
    try:
        p = os.path.normpath(os.path.join(HERE, "..", "..", "modgen"))
        if p not in sys.path:
            sys.path.insert(0, p)
        import mwce_config
        return mwce_config.load_local_config()
    except Exception:
        return {}


def _save_cfg(cfg):
    path = _config_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_char))]


_crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
_k32_local = ctypes.WinDLL("kernel32", use_last_error=True)
_k32_local.LocalFree.argtypes = [ctypes.c_void_p]
_k32_local.LocalFree.restype = ctypes.c_void_p
_crypt32.CryptProtectData.argtypes = [ctypes.POINTER(_DATA_BLOB), ctypes.c_wchar_p, ctypes.POINTER(_DATA_BLOB),
                                      ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_DATA_BLOB)]
_crypt32.CryptProtectData.restype = ctypes.c_int
_crypt32.CryptUnprotectData.argtypes = [ctypes.POINTER(_DATA_BLOB), ctypes.c_void_p, ctypes.POINTER(_DATA_BLOB),
                                        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_DATA_BLOB)]
_crypt32.CryptUnprotectData.restype = ctypes.c_int


def dpapi_protect(data: bytes) -> bytes:
    """CryptProtectData（CurrentUser 范围）：只有本机当前 Windows 用户能解密。"""
    if not data:
        raise ValueError("dpapi_protect: 空数据")
    buf = ctypes.create_string_buffer(data, len(data))
    inb = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    outb = _DATA_BLOB()
    if not _crypt32.CryptProtectData(ctypes.byref(inb), "MWCE vdesk password", None, None, None, 0x01, ctypes.byref(outb)):
        raise OSError("CryptProtectData 失败 err=%s" % ctypes.get_last_error())
    try:
        return ctypes.string_at(outb.pbData, outb.cbData)
    finally:
        _k32_local.LocalFree(outb.pbData)


def dpapi_unprotect(blob: bytes) -> bytes:
    """CryptUnprotectData（CurrentUser 范围）。"""
    if not blob:
        raise ValueError("dpapi_unprotect: 空数据")
    buf = ctypes.create_string_buffer(blob, len(blob))
    inb = _DATA_BLOB(len(blob), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    outb = _DATA_BLOB()
    if not _crypt32.CryptUnprotectData(ctypes.byref(inb), None, None, None, None, 0x01, ctypes.byref(outb)):
        raise OSError("CryptUnprotectData 失败 err=%s" % ctypes.get_last_error())
    try:
        return ctypes.string_at(outb.pbData, outb.cbData)
    finally:
        _k32_local.LocalFree(outb.pbData)


def _default_user():
    dom = (os.environ.get("USERDOMAIN") or "").strip()
    usr = (os.environ.get("USERNAME") or "").strip()
    return (dom + "\\" + usr) if dom else usr


def saved_credentials():
    """(user, password, source)：能拿到显式凭据就返回，否则 (None, None, '')。

    优先级：环境变量 MWCE_VDESK_PASSWORD（明文，仅测试/临时用）
            > config.local.json 的 vdesk_password_dpapi（DPAPI 密文，解密）
            > config.local.json 的 vdesk_blank_password=true（显式空密码，实验性）
    user：环境变量 MWCE_VDESK_USER > config vdesk_user > %USERDOMAIN%\\%USERNAME%。
    密码只在本机内存/环境变量里出现，不写日志、不发任何网络请求。
    """
    cfg = _load_cfg()
    user = (os.environ.get("MWCE_VDESK_USER") or "").strip() or str(cfg.get("vdesk_user") or "").strip() or _default_user()
    pw_env = os.environ.get("MWCE_VDESK_PASSWORD")
    if pw_env is not None:
        return user, pw_env, "环境变量 MWCE_VDESK_PASSWORD"
    blob = str(cfg.get("vdesk_password_dpapi") or "").strip()
    if blob:
        try:
            import base64
            pw = dpapi_unprotect(base64.b64decode(blob)).decode("utf-8")
            return user, pw, "DPAPI 加密保存的密码"
        except Exception as e:
            print("[vdesk] 注意：config.local.json 的 vdesk_password_dpapi 解不开（换了 Windows 用户/账户？）：%s" % e)
    if cfg.get("vdesk_blank_password") in (True, "true", "1", 1):
        return user, "", "空密码（实验性）"
    return None, None, ""


_adv = ctypes.WinDLL("advapi32", use_last_error=True)
_adv.LogonUserW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                            ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
_adv.LogonUserW.restype = ctypes.c_int


def verify_logon(user: str, password: str):
    """LogonUserW(LOGON32_LOGON_INTERACTIVE) 验证用户名+密码；返回 (ok, winerr)。"""
    dom, usr = None, (user or "").replace("/", "\\")
    if "\\" in usr:
        dom, usr = usr.split("\\", 1)
    tok = ctypes.c_void_p()
    ok = _adv.LogonUserW(usr, dom, password, 2, 0, ctypes.byref(tok))
    err = ctypes.get_last_error()
    if tok:
        _k32.CloseHandle(tok)
    return bool(ok), err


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
    """发一条命令给子会话 agent，返回 payload（ok 后的内容）。

    P0-2（v1.3.0）：发送前校验子会话 WTS 状态——Disconnected 等非 Active 状态直接中文报错，
    不再一路走到 SendInput 才抛 traceback。
    v1.3.0：agent.json 带 proto>=2 时走请求队列 req\\<id>.txt → resp\\<id>.txt（与监视窗共用，先到先做）；
    老 agent 回退旧单槽 cmd.txt / res.txt。
    """
    if not agent_alive():
        raise RuntimeError("子会话 agent 不在（先 vdesk.py start，或 status 看状态）")
    _aj = agent_info() or {}
    _sid = int(_aj.get("session") or 0)
    _st = wts_state(_sid) if _sid else None
    if _st is not None and _st != 0:
        _sname = WTS_STATE_NAMES.get(_st, str(_st))
        _msg = ("子会话 %d 当前状态是 %s（不是 Active）→ 没法执行「%s」。"
                "先 vdesk.py stop 再 start（或 vdesk.py restart）重建虚拟桌面。" % (_sid, _sname, cmd.split("|")[0]))
        _log("vdesk", "send", _msg, level="error", detail={"session_id": _sid, "state": _sname, "cmd": cmd[:80]})
        raise RuntimeError(_msg)
    if int(_aj.get("proto") or 1) >= 2:
        return _send_queue(cmd, timeout)
    return _send_legacy(cmd, timeout)


def _parse_res(txt: str, cmd: str) -> str:
    txt = (txt or "").strip()
    if txt.startswith("ok"):
        return txt[3:] if len(txt) > 3 and txt[2] == "|" else txt[2:]
    if txt.startswith("err"):
        _e = txt[4:] if len(txt) > 3 and txt[3] == "|" else txt[3:]
        _log("vdesk", "send", "agent 返回错误：%s" % _e, level="error", detail={"cmd": cmd[:80]})
        raise RuntimeError(_e)
    raise RuntimeError("agent 返回异常: " + txt[:200])


def _send_queue(cmd: str, timeout: float) -> str:
    """v1.3.0 队列通道：写 req\\<id>.txt，等 resp\\<id>.txt（监视窗也走同一队列）。"""
    import uuid
    try:
        os.makedirs(REQ_DIR, exist_ok=True)
        os.makedirs(RESP_DIR, exist_ok=True)
    except Exception:
        pass
    # 文件名按 19 位 .NET ticks 风格排序（与监视窗 [DateTime]::Now.Ticks 同量级 → 两边混发也能按先后排）
    _name = "%019d_%s" % (621355968000000000 + time.time_ns() // 100, uuid.uuid4().hex[:6])
    req = os.path.join(REQ_DIR, _name + ".txt")
    resp = os.path.join(RESP_DIR, _name + ".txt")
    tmp = req + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(cmd)
    os.replace(tmp, req)
    t0 = time.time()
    try:
        while time.time() - t0 < timeout:
            if os.path.exists(resp):
                try:
                    with open(resp, "r", encoding="utf-8") as f:
                        txt = f.read().strip()
                except Exception:
                    time.sleep(0.02)
                    continue
                try:
                    os.remove(req)
                except OSError:
                    pass
                try:
                    os.remove(resp)     # v1.3.0 实测修：读完即删，别让 resp\ 越堆越多
                except OSError:
                    pass
                return _parse_res(txt, cmd)
            time.sleep(0.03)
        _log("vdesk", "send", "agent 超时（%.1fs）: %s" % (timeout, cmd.split("|")[0]), level="error",
             detail={"cmd": cmd[:80], "via": "queue"})
        raise TimeoutError("agent 超时（%.1fs）: %s" % (timeout, cmd))
    finally:
        try:
            if os.path.exists(req):
                os.remove(req)      # 超时/异常离开时撤掉未处理的请求，避免监视窗/AI 的命令延后误触发
        except OSError:
            pass


def _send_legacy(cmd: str, timeout: float) -> str:
    """旧单槽通道（兼容 proto=1 的老 agent）。"""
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
            return _parse_res(txt, cmd)
        time.sleep(0.03)
    _log("vdesk", "send", "agent 超时（%.1fs）: %s" % (timeout, cmd.split("|")[0]), level="error",
         detail={"cmd": cmd[:80], "via": "legacy"})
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


def _require_active(sid=None):
    """确保子会话处于 Active(0) 才能投递命令/操作；返回 session id。不满足抛 SystemExit(中文说明)。"""
    st = load_json(STATE) or {}
    cs = int(sid or _active_cs(st) or 0)
    if not cs:
        raise SystemExit("没有子会话，先 vdesk.py start")
    stt = wts_state(cs)
    if stt is not None and stt != 0:
        sname = WTS_STATE_NAMES.get(stt, str(stt))
        msg = ("子会话 %d 当前状态是 %s（不是 Active）→ 无法在虚拟桌面里执行；"
               "先 vdesk.py stop 再 start（或 vdesk.py restart）。" % (cs, sname))
        _log("vdesk", "session", msg, level="error", detail={"session_id": cs, "state": sname})
        raise SystemExit(msg)
    return cs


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

    # P0-1（v1.3.0）：区分「真在运行」与「stale 残留」——真在运行要求 host 活着 + 会话存在 + WTS Active。
    #   · 我们自己的 host 在但会话不是 Active（Disconnected/Idle…）→ 自动清理后重启；
    #   · 别人的残留子会话（Disconnected/Idle/Init…）→ 自动注销清掉，不报「被占用」；
    #   · 别人的 Active/Connected 子会话 → 仍然拒绝（提示 kill-session）。
    already = False
    if cs:
        stt = wts_state(cs)
        st_name = WTS_STATE_NAMES.get(stt, str(stt)) if stt is not None else "?"
        ours = bool(st and st.get("session_id") == cs and proc_alive(st.get("host_pid")))
        if ours and stt == 0:
            already = True
            print("已在运行: session=%d host_pid=%d" % (cs, st["host_pid"]))
        elif ours or stt in (2, 3, 4, 5, 9) or stt is None:
            print("检测到 stale 子会话 %d（状态 %s）→ 自动清理后重启" % (cs, st_name))
            if st and proc_alive(st.get("host_pid")):
                _kill_pid(st.get("host_pid"))
            try:
                if logoff(cs):
                    print("已注销 stale 子会话 %d" % cs)
            except Exception:
                pass
            if not _wait_gone(cs, 10.0):
                _log("vdesk", "start", "stale 子会话 %d（%s）注销后仍未消失" % (cs, st_name), level="error",
                     detail={"session_id": cs, "state": st_name})
                raise SystemExit("子会话 %d 状态 %s 清理不掉（注销未生效？）。请用管理员身份执行 vdesk.py stop 或 vdesk.py kill-session %d 再试"
                                 % (cs, st_name, cs))
            save_state(None)
            _rm(AGENT_JSON)
            st = {}
            cs = 0
        else:
            raise SystemExit("已有子会话 %d 被占用（状态 %s，可能是豆包等别的虚拟桌面）。先执行: python vdesk.py kill-session"
                             % (cs, st_name))

    # runlog：真在运行且有 running 轮次 → 复用；否则开新轮（上一轮残留 running 标 aborted）
    rl = _rl()
    if rl is not None:
        try:
            cur = rl.current_round_id()
            cur_running = bool(cur and rl.status_info(cur).get("running"))
            if already and cur_running:
                pass
            else:
                if cur and cur_running:
                    rl.close_round("aborted", "stale-before-new-start", round_id=cur)
                rl.new_round({"started_by": "vdesk.py start"})
        except Exception:
            pass
    _log("vdesk", "start", "vdesk start：开始（%s）" % ("复用已在运行的虚拟桌面" if already else "新建虚拟桌面"))

    if not already:
        baseline = set(wts_sessions().keys())
        flags = [] if a.visible else ["-hidden"]
        env = os.environ.copy()
        cred_user, cred_pw, cred_src = saved_credentials()
        used_pw = cred_pw is not None
        if used_pw:
            env["MWCE_VDESK_USER"] = cred_user or ""
            env["MWCE_VDESK_PASSWORD"] = cred_pw
            print("凭据：%s（user=%s；只在本机内存/环境变量里使用，不联网）" % (cred_src, cred_user))
        else:
            print("凭据：未保存 Windows 密码 → 走当前登录会话 SSO（console 若是 PIN 登录会 4625；可 vdesk.py set-password）")
        _phase("starting")
        p = subprocess.Popen([HOST_EXE] + flags, cwd=BIN, env=env)
        t0 = time.time()
        cs = 0
        while time.time() - t0 < 30:
            if p.poll() is not None:
                _rm(AGENT_JSON)
                _log("vdesk", "start", "host 提前退出 code=%s" % p.returncode, level="error")
                _close_round("failed", "host-exited")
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
            _log("vdesk", "start", "等不到 child session（host 可能卡在 Connecting）", level="error")
            _close_round("failed", "no-child-session")
            raise RuntimeError("等不到 child session（host 可能卡在 Connecting；看 %%TEMP%%\\g25_host.log）")
        st = {"host_pid": p.pid, "session_id": cs, "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
        save_state(st)
        print("host up: session=%d host_pid=%d" % (cs, p.pid))
        _log("vdesk", "session", "子会话 %d 已建立（host pid=%d）" % (cs, p.pid),
             detail={"session_id": cs, "host_pid": p.pid})
    # 起 agent（若已在）
    aj = agent_info()
    if not (aj and proc_alive(aj.get("pid")) and aj.get("session") == cs):
        _phase("waiting_agent")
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
            _log("vdesk", "start", "vdesk 启动失败：子会话 %d 里的 agent 没起来（%s）" % (cs, fail_why or "原因未知"),
                 level="error", detail={"session_id": cs, "fail_why": fail_why, "diag": diag})
            _close_round("failed", fail_why or "agent-not-ready")
            msg = ["vdesk 启动失败：子会话 %d 里的 agent 没起来。" % cs]
            if fail_why:
                msg.append("原因：" + fail_why)
            if diag:
                msg.append("诊断：" + diag)
            tail = _launcher_tail()
            if tail:
                msg.append("launcher.log 末尾：\n  " + "\n  ".join(tail))
            if used_pw:
                msg.append("提示：本次已用显式密码登录（来源：%s），仍失败 —— 密码可能改过了（重新运行 vdesk.py set-password），"
                           "或用户名不对（vdesk.py set-password --user 电脑名\\用户名；当前=%s）。" % (cred_src, cred_user))
            else:
                msg.append("提示：没有保存 Windows 密码。子会话自动登录依赖当前 console 登录会话的凭据 —— 如果这次开机是用 PIN/Windows Hello "
                           "登录的 console，请改密码登录，或运行 vdesk.py set-password（DPAPI 本地加密保存，不联网）后再试。")
            msg.append("已清理：" + "；".join(notes))
            raise RuntimeError("\n".join(msg))
    # P0-1：就绪时再核对一次 WTS 状态：必须 Active，否则明确报出来（disconnected 的 agent 是假活）
    stt = wts_state(cs)
    if stt is not None and stt != 0:
        sname = WTS_STATE_NAMES.get(stt, str(stt))
        _log("vdesk", "session", "子会话 %d 就绪后 WTS 状态是 %s（非 Active）→ 操作会失败" % (cs, sname), level="warn")
        print("警告：子会话 %d 当前 WTS 状态是 %s（不是 Active）——agent 进程虽在，但桌面不可操作；建议 vdesk.py restart" % (cs, sname))
    _log("vdesk", "session", "虚拟桌面就绪：session=%d host_pid=%s agent_pid=%s" % (cs, st.get("host_pid"), aj.get("pid")),
         detail={"session_id": cs, "host_pid": st.get("host_pid"), "agent_pid": aj.get("pid")})
    _phase("idle")
    try:
        _maybe_start_viewer()
    except Exception:
        pass
    print("vdesk ready: session=%d host_pid=%s agent_pid=%s" % (cs, st.get("host_pid"), aj.get("pid")))


def cmd_viewer(a):
    """手动拉起虚拟桌面监视窗（vdesk start 时默认也会自动拉开；配置 vdesk_viewer=false 可关）。"""
    p = os.path.normpath(os.path.join(HERE, "..", "vdesk_viewer.ps1"))
    if not os.path.exists(p):
        print("找不到监视窗脚本：%s" % p)
        return 1
    # 用独立隐藏的 powershell 拉起（CREATE_NO_WINDOW），否则调用方 shell 会等到监视窗关闭
    subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-STA",
                      "-File", p], creationflags=0x08000000)  # CREATE_NO_WINDOW
    print("已拉起虚拟桌面监视窗：%s" % p)
    return 0


def _maybe_start_viewer():
    """vdesk start 成功后自动拉起虚拟桌面监视窗（配置 vdesk_viewer，默认开；已有实例不重复开）。"""
    try:
        cfg = _load_cfg()
        flag = cfg.get("vdesk_viewer", True)
        if os.environ.get("MWCE_VDESK_VIEWER", "").strip().lower() in ("0", "false", "off", "no"):
            flag = False
        if flag in (False, 0, "0", "false", "False", "off", "no"):
            return
        if os.environ.get("MWCE_VDESK_INNER") == "1":
            return
        # 已有监视窗在跑就不重复开
        r = run(["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | Where-Object { $_.CommandLine -like '*vdesk_viewer.ps1*' } | Select-Object -First 1 -ExpandProperty ProcessId"],
                timeout=15)
        if r.returncode == 0 and (r.stdout or "").strip():
            return
        p = os.path.normpath(os.path.join(HERE, "..", "vdesk_viewer.ps1"))
        if not os.path.exists(p):
            return
        subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-STA",
                          "-WindowStyle", "Hidden", "-File", p], creationflags=0x08000000)  # CREATE_NO_WINDOW
    except Exception:
        pass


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
        a_sid = int(aj.get("session") or 0)
        a_st = wts_state(a_sid) if a_sid else None
        a_desc = WTS_STATE_NAMES.get(a_st, str(a_st)) if a_st is not None else "?"
        alive = proc_alive(aj.get("pid"))
        warn = ""
        if alive and a_st is not None and a_st != 0:
            warn = "  ⚠ 子会话 %d 状态=%s（非 Active）→ agent 进程虽在但桌面不可操作；建议 vdesk.py restart" % (a_sid, a_desc)
        elif alive and cs and a_sid != cs:
            warn = "  ⚠ agent.json 记的 session=%s 与当前子会话 %s 不一致（stale）" % (a_sid, cs)
        print("agent alive          : %s%s" % (alive, warn))
    cfg = _load_cfg()
    if os.environ.get("MWCE_VDESK_PASSWORD") is not None:
        print("凭据                 : 环境变量 MWCE_VDESK_PASSWORD（明文）")
    elif str(cfg.get("vdesk_password_dpapi") or "").strip():
        try:
            import base64
            dpapi_unprotect(base64.b64decode(cfg["vdesk_password_dpapi"]))
            print("凭据                 : 已保存（DPAPI 当前用户加密，user=%s）" % (cfg.get("vdesk_user") or _default_user()))
        except Exception as e:
            print("凭据                 : vdesk_password_dpapi 解不开（%s）→ 重新 vdesk.py set-password" % e)
    elif cfg.get("vdesk_blank_password") in (True, "true", "1", 1):
        print("凭据                 : 空密码（实验性；需允许空密码回环登录）")
    else:
        print("凭据                 : 未保存（走 console 会话 SSO；PIN 登录会失败 → vdesk.py set-password）")
    _cs_st = wts_state(cs) if cs else None
    if cs and agent_alive() and (_cs_st is None or _cs_st == 0):
        try:
            print("state                : " + send("state", 3))
        except Exception as e:
            print("state                : <err> " + str(e))
    elif cs and agent_alive() and _cs_st != 0:
        print("state                : <skipped> 子会话 %d 是 %s（非 Active），无法查询" % (cs, WTS_STATE_NAMES.get(_cs_st, str(_cs_st))))
    # v1.3.0：顺带打印运行档案一句话状态
    rl = _rl()
    if rl is not None:
        try:
            info = rl.status_info()
            if info.get("round"):
                print("运行档案             : %s | 阶段 %s | %s" % (info["round"], info.get("phase") or "-", info.get("judge_text")))
        except Exception:
            pass


def cmd_stop(a):
    _phase("stopping")
    _log("vdesk", "stop", "vdesk stop：开始关闭虚拟桌面")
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
    gone = True
    if cs and st:
        ok = logoff(cs)
        print("logoff session %d -> %s" % (cs, ok))
        gone = _wait_gone(cs, 10.0) if ok else False
        if gone:
            print("子会话 %d 已注销（WTS 枚举已消失）" % cs)
        else:
            print("警告：子会话 %d 注销后 10s 仍未消失（可能还在注销中）" % cs)
        _log("vdesk", "stop", "注销子会话 %d：%s" % (cs, "已消失" if gone else "仍残留"),
             level="info" if gone else "warn", detail={"session_id": cs, "logoff": bool(ok), "gone": gone})
    elif cs and not st:
        print("注意：有子会话 %d 但不是本工具起的（state 无记录），未注销。需要的话：python vdesk.py kill-session" % cs)
    save_state(None)
    for p in (AGENT_JSON, CMD, RES):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass
    _close_round("closed", "normal")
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
    ok = logoff(cs)
    print("logoff %d -> %s" % (cs, ok))
    gone = _wait_gone(cs, 10.0) if ok else False
    print("子会话 %d %s" % (cs, "已注销（WTS 枚举已消失）" if gone else "注销后 10s 仍未消失"))
    # P0-1（v1.3.0）：kill-session 后把 state/agent 记录一并清掉，避免 start/status 误判“已在运行”
    st = load_json(STATE) or {}
    if st and int(st.get("session_id") or 0) == int(cs):
        save_state(None)
        _rm(AGENT_JSON)
        _rm(CMD); _rm(RES)
        print("已清掉 state.json / agent.json（会话 %d 已注销）" % cs)
    _log("vdesk", "kill-session", "已注销子会话 %d（gone=%s）" % (cs, gone), level="warn",
         detail={"session_id": cs, "gone": gone})


def cmd_restart(a):
    """vdesk.py restart：stop（轮询等注销）→ start。P0-2 的一键恢复入口。"""
    cmd_stop(a)
    time.sleep(0.5)
    return cmd_start(a)


def cmd_set_password(a):
    """保存 / 清除 Windows 密码（DPAPI 当前用户加密 → config.local.json；不联网不上传）。"""
    cfg = _load_cfg()
    cfg_path = _config_path()
    if a.clear:
        cfg.pop("vdesk_password_dpapi", None)
        cfg.pop("vdesk_blank_password", None)
        _save_cfg(cfg)
        print("已清除保存的 vdesk 密码（%s）" % cfg_path)
        return 0
    user = (a.user or "").strip() or str(cfg.get("vdesk_user") or "").strip() or _default_user()
    if a.stdin or not sys.stdin.isatty():
        pw = sys.stdin.readline().rstrip("\r\n")
    else:
        try:
            import getpass
            pw = getpass.getpass("Windows 密码（%s，输入不回显）: " % user)
        except Exception as e:
            print("读密码失败：%s（可用 --stdin 从标准输入传一行）" % e)
            return 1
    ok, err = verify_logon(user, pw)
    if not ok and not a.force:
        why = "用户名或密码错误" if err == 1326 else ("Win32 错误 %s" % err)
        print("校验失败（LogonUser）：%s —— 没有保存。确认是当前 Windows 账户的登录密码（不是 PIN）；"
              "账户名不对可加 --user 电脑名\\用户名；确实要强行保存加 --force。" % why)
        return 1
    if not ok and a.force:
        print("警告：LogonUser 校验失败（err=%s），按 --force 仍然保存。" % err)
    if pw == "":
        cfg["vdesk_blank_password"] = True
        cfg.pop("vdesk_password_dpapi", None)
        print("已保存：显式空密码模式（只适用于没有密码的本机账户；免密码登录依赖系统允许空密码回环登录，属实验性）。")
    else:
        import base64
        cfg["vdesk_user"] = user
        cfg["vdesk_password_dpapi"] = base64.b64encode(dpapi_protect(pw.encode("utf-8"))).decode("ascii")
        cfg.pop("vdesk_blank_password", None)
        print("已保存：DPAPI（当前 Windows 用户）加密进 %s —— 只有本机这个 Windows 用户能解密；不联网、不上传。" % cfg_path)
    _save_cfg(cfg)
    return 0


def _vk(s: str) -> str:
    s = str(s).strip()
    low = s.lower()
    if low in VK_NAMES:
        return "%02X" % VK_NAMES[low]
    if len(s) == 1 and s.isalnum():
        return "%02X" % ord(s.upper())
    if low.startswith("0x"):
        s = s[2:]
    elif s.isdigit():
        return "%02X" % int(s)
    int(s, 16)  # validate
    return s.upper()


def cmd_shot(a):
    out = a.out or os.path.join(BASE, "shot.png")
    try:
        os.remove(out)
    except FileNotFoundError:
        pass
    t0 = time.time()
    print(send("shot|" + out, 15))
    # P0-2（v1.3.0）：确认截图确实是这一次新写的（防 Disconnected 时残留在盘上的旧帧被当新图）
    try:
        if not os.path.exists(out) or os.path.getmtime(out) < t0 - 1.0 or os.path.getsize(out) == 0:
            msg = "截图未更新（旧帧/未生成）: %s —— 子会话可能失联，执行 vdesk.py status 看状态" % out
            _log("vdesk", "shot", msg, level="warn", detail={"out": out})
            raise RuntimeError(msg)
    except RuntimeError:
        raise
    except Exception:
        pass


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


_ENV_SKIP = {"MWCE_VDESK_PASSWORD"}   # 密码不落盘进 .cmd 脚本


def _passthrough_env_lines():
    """P0-3：经计划任务投递到子会话的 .cmd 不继承调用方环境块（SYSTEM→WTSQueryUserToken→
    CreateProcessAsUser 用的是用户默认环境）→ MINIDIVE_ROOT / MWCE_* 全丢。这里显式写进 .cmd：
    set "K=V"（引号包住，空格/&/| 安全；含换行的值跳过；跳过密码）。"""
    lines = []
    for k in sorted(os.environ):
        ku = k.upper()
        if not (ku.startswith("MWCE_") or ku.startswith("MINIDIVE") or ku == "MODGEN_OP"):
            continue
        if ku in _ENV_SKIP:
            continue
        v = os.environ.get(k) or ""
        if "\r" in v or "\n" in v:
            continue
        v = v.replace('"', "")
        lines.append('set "%s=%s"' % (k, v))
    return lines


def cmd_mwctl(a):
    """在子会话里跑 mwctl.py <args...>，把它的 stdout/stderr/退出码带回来。"""
    cs = _require_active()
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
    envlines = "\r\n".join(["set MWCE_VDESK_INNER=1"] + _passthrough_env_lines())
    script = '@echo off\r\n%s\r\ncd /d "%s"\r\n%s\r\necho %%ERRORLEVEL%% > "%s"\r\n' % (envlines, os.path.dirname(mwctl), inner, rc)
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
    cs = _require_active()
    ensure_task()
    run_in_session(cs, a.cmdline, cwd=a.cwd)
    print("sent to session %d: %s" % (cs, a.cmdline))


def cmd_run(a):
    """在子会话里跑任意命令行，把 stdout/stderr 原样带回来，并返回它的退出码。

    用法: vdesk.py run [--timeout N] [--cwd D] -- <exe> [args...]
    机制同 cmd_mwctl：写一个 .cmd（mbcs）→ SYSTEM 计划任务投递到子会话 → 轮询 rc 文件。
    脚本里设 MWCE_VDESK_INNER=1（给会自我转发的脚本做防递归标记）。
    """
    cs = _require_active()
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
    envlines = "\r\n".join(["set MWCE_VDESK_INNER=1", "set PYTHONUTF8=1"] + _passthrough_env_lines())
    script = ('@echo off\r\n%s\r\ncd /d "%s"\r\n%s\r\necho %%ERRORLEVEL%% > "%s"\r\n'
              % (envlines, cwd, inner, rc))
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
    s = sub.add_parser("restart", help="stop（等子会话注销完成）→ start（子会话 Disconnected 时的一键恢复）")
    s.add_argument("--visible", action="store_true")
    s.add_argument("--verbose", action="store_true")
    s.set_defaults(fn=cmd_restart)

    s = sub.add_parser("kill-session")
    s.add_argument("sid", nargs="?", type=int, default=0)
    s.set_defaults(fn=cmd_kill_session)

    sub.add_parser("viewer", help="打开虚拟桌面监视窗（vdesk start 成功会自动拉起；能看画面+接管点一下）").set_defaults(fn=cmd_viewer)

    s = sub.add_parser("set-password", help="保存 Windows 密码（DPAPI 本地加密进 config.local.json，不联网）")
    s.add_argument("--user", default=None, help="账户名，默认 当前 域\\用户名；也可写 电脑名\\用户名")
    s.add_argument("--stdin", action="store_true", help="从标准输入读一行密码")
    s.add_argument("--force", action="store_true", help="跳过 LogonUser 校验强行保存")
    s.add_argument("--clear", action="store_true", help="清除已保存的密码")
    s.set_defaults(fn=cmd_set_password)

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