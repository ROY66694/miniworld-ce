# -*- coding: utf-8 -*-
"""mwctl —— 迷你世界(PC) 桌面控制台 v5

v2 三大件（保留）：
  1) 窗口自适应坐标：不管窗口被拉成什么形状，坐标按 k=min(客户区宽/1280, 客户区高/720) 等比缩放，
     再按锚点(横向 l左/c中/r右 × 纵向 t上/c中/b下)换算。固定分辨率下的老坐标 = 设计坐标。
  2) PrintWindow 截图：窗口被别的窗口挡住也能截到真实画面。
  3) 最小化支持：`do 短语` 时若窗口已最小化，会自动「无焦点唤醒」→ 干活 → 干完再最小化回去。

v3 新增（更快、更像真人操作）：
  4) 界面状态自动识别 classify()：confirm 确认框 / debug 调试面板 / pause 暂停卡片 / editor 脚本编辑器 /
     world 世界编辑(光标) / world_captured 世界编辑(准星) / play 试玩(准星) / play_cursor 试玩(光标) / unknown。
     命令 `state`（短语 `状态`）。
  5) 条件等待：`wait <状态> [超时]`（短语 `等到 <状态> [超时]`）；短语内部全部改为「轮询到条件即走」，
     不再盲等固定秒数。保存会盯着磁盘 .script 的 mtime 判断是否真的存上。
  6) Windows OCR（ocr.ps1，WinRT Windows.Media.Ocr）：`ocr-logs`（旧 logs；短语 `读日志`）把调试面板【屏幕上】
     的日志读成文字；`等日志 <文本> [超时]` 轮询 OCR 等出现；`跑脚本 <lua> [期待文本]` 自动校验。
     P1-2 起 `logs` = 读游戏内真实脚本调试日志（ScriptLog 缓存，转发 `modgen.py logs`：--grep/--component/--tail）。
  7) 智能状态机 `跑脚本`：先 `state` 看当前在哪 → 试玩中就退出、编辑器已开就跳过、确认框就点确定 →
     导入 → 保存 → 返回 → 试玩 → 看日志 → [等日志]。
  8) 更多短语：重跑、看日志(自动开全量监控)、关面板、按键/发键/长按/打字/点击/移动/拖动/视角/滚轮；
     批次文件 `batch file.txt`（一个 Python 进程里顺序跑多行短语，省去反复启动+反复唤醒窗口）。

v4 新增（看懂屏幕 + 听懂人话）：
  9) `see`（短语 `读屏`）：界面状态 + OCR 画面文字（每行带设计/屏幕坐标）+ 当前界面可点的已知地标(带说明)。
 10) `find <文字> [--click] [--index N]`（短语 `找 <文字>`）：OCR 模糊找字并点击（忽略空格/全半角/大小写，
     多尺度 4x/2x + 二值化 + 字符覆盖率兜底）。
 11) `ask "<自然语言>"`（短语 `做 <一句话>`）：把「帮我改一下代码 C:\a.lua 看到 OK / 看日志 / 退出试玩 /
     打开代码界面 / 跑一下」这类模糊需求拆句 → 映射成短语序列 → 执行。
 12) `改代码 [lua] [期待文本]`：给 lua=跑脚本那套（导入→保存→试玩→看日志→[等日志]）；不给=打开脚本编辑器。

v5 新增（不抢鼠标）：
 13) 鼠标礼让：点击/拖动/滚轮前先看用户有没有在动鼠标——在动就等光标停稳(默认 0.35s)再干；
     操作完立刻把光标放回用户原来的位置；一条命令结束时再恢复用户原来的前台窗口（focus/launch 除外）。
     环境变量：MWCTL_YIELD=0 关闭礼让；MWCTL_YIELD_IDLE 停稳判定秒数；MWCTL_YIELD_MAX 最多让多久。
 14) 本工具同时打包成标准 Skill（SKILL.md + references + scripts），任何 AI 读 SKILL.md 即可上手。

v5.1 新增（界面层级理解，不用读屏就知道哪里有什么）：
 15) `ui [状态]`：界面层级地图——每个界面有哪些区域/元素（设计坐标+锚点+hit 地标名+作用）+ 此界面能达成的目标。
     纯本地知识 0 秒，不截屏不 OCR（`地图` / `界面地图` 短语）。
 16) `what <目标>`：目标地图——「想做 X → 用哪条短语 / 点哪个地标 / 路径是什么 / 从哪些状态起作用 / 到哪」（`怎么 <目标>` 短语）。
 17) `see` 末尾也会列出当前界面能达成的目标；文档 references/ui-tree.md 是同一份知识的人读版。

坐标规则（重要）：
  * 所有坐标都以「参考窗口 1296x759（客户区 1280x720，边框 8/31）」的像素为单位 → 叫「设计坐标」。
  * 到别的窗口尺寸/形状时自动换算：k = min(cw/1280, ch/720)
      左锚: X=(x-8)*k          右锚: X=cw-(1280-(x-8))*k       居中: X=cw/2+((x-8)-640)*k
      上锚: Y=(y-31)*k         下锚: Y=ch-(720-(y-31))*k       居中: Y=ch/2+((y-31)-360)*k
  * 锚点 "px" = 不缩放的原样像素（CEF 脚本编辑器的菜单/侧栏就是固定像素，不随窗口缩放）。

常用示例：
    python mwctl.py info
    python mwctl.py state                          # 现在在哪个界面？
    python mwctl.py shot shot.png
    python mwctl.py click 741 100                 # 设计坐标，默认 lt(左上锚)
    python mwctl.py do "跑脚本 C:\\work\\ice.lua MWCTL-OK"
    python mwctl.py do "重跑 MWCTL-OK"
    python mwctl.py batch steps.txt
"""
import argparse
import ctypes
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from ctypes import wintypes

from PIL import Image, ImageGrab, ImageOps

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

# PowerShell 管道下默认编码可能不是 UTF-8，强制 UTF-8 输出以免中文丢失
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
gdi32 = ctypes.windll.gdi32

GAME_TITLE = "迷你世界"
GAME_CLASS = "WinPlayer"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OCR_PS1 = os.path.join(BASE_DIR, "ocr.ps1")   # Windows OCR 辅助脚本（与本文件同目录）
# 不能直接写 "powershell"：本机 python subprocess 走 CreateProcess 搜索时可能解析到 pwsh 7（参数集不同，rc=64）。
# 固定用 Windows PowerShell 的绝对路径；若被 IFEO 重定向到 PS7，ocr.ps1 内部会自动回退到 ocr_winrt.cs。
_PS_EXE = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                       "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
if not os.path.isfile(_PS_EXE):
    _PS_EXE = "powershell.exe"


def _load_local_config():
    """读 <PKG>/config.local.json（不存在/坏了都返回 {}）。"""
    import json
    for rel in (("..", "config.local.json"), ("config.local.json",), ("..", "..", "config.local.json")):
        p = os.path.normpath(os.path.join(BASE_DIR, *rel))
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8-sig") as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    return d
            except Exception:
                pass
    return {}


def game_launch_paths():
    """游戏启动器 (exe, dir)：环境变量 MWCE_GAME_DIR > config.local.json 的 game_dir；没配返回 (None, None)。"""
    d = (os.environ.get("MWCE_GAME_DIR") or "").strip() or str(_load_local_config().get("game_dir") or "").strip()
    if not d:
        return None, None
    return os.path.join(d, "MicroMiniNew.exe"), d


def _require_vdesk():
    """是否强制必须走 vdesk：环境变量 MWCE_REQUIRE_VDESK（1/0，空=未设）> config.local.json 的 "vdesk" > False。"""
    env = (os.environ.get("MWCE_REQUIRE_VDESK") or "").strip()
    if env != "":
        return env == "1"
    raw = _load_local_config().get("vdesk")
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        return raw.strip().lower() in ("1", "true", "yes", "on", "y", "是")
    return False

# 设计参考：窗口 1296x759（客户区 1280x720，边框左8上31）
REF_W, REF_H = 1296, 759
REF_CW, REF_CH = 1280, 720
REF_BX, REF_BY = 8, 31

# ---------------- Win32 结构 ----------------
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
ME_MOVE, ME_LDOWN, ME_LUP, ME_RDOWN, ME_RUP, ME_WHEEL = 0x0001, 0x0002, 0x0004, 0x0008, 0x0010, 0x0800
ME_ABS = 0x8000
KF_EXT, KF_UP, KF_UNICODE = 0x0001, 0x0002, 0x0004


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.PrintWindow.restype = wintypes.BOOL
user32.GetWindowDC.argtypes = [wintypes.HWND]
user32.GetWindowDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]


def _send(inp):
    n = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    if n != 1:
        raise OSError("SendInput failed, err=%d" % ctypes.get_last_error())


def _mouse(flags, dx=0, dy=0, data=0):
    _send(INPUT(type=INPUT_MOUSE, u=_U(MOUSEINPUT(dx, dy, data, flags, 0, 0))))


# ---------------- 窗口 ----------------
def list_windows():
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    out = []

    def cb(h, l):
        if user32.IsWindowVisible(h):
            t = ctypes.create_unicode_buffer(256)
            c = ctypes.create_unicode_buffer(128)
            user32.GetWindowTextW(h, t, 256)
            user32.GetClassNameW(h, c, 128)
            r = wintypes.RECT()
            user32.GetWindowRect(h, ctypes.byref(r))
            out.append({"hwnd": h, "title": t.value, "cls": c.value,
                        "left": r.left, "top": r.top, "width": r.right - r.left, "height": r.bottom - r.top})
        return True

    user32.EnumWindows(proto(cb), 0)
    return out


def game_window():
    wins = list_windows()
    cand = [w for w in wins if w["cls"] == GAME_CLASS and w["title"] == GAME_TITLE]
    if not cand:
        cand = [w for w in wins if w["title"] == GAME_TITLE and w["width"] >= 600 and w["height"] >= 400]
    return cand[0] if cand else None


def need_window():
    w = game_window()
    if not w:
        sys.exit("[mwctl] 没找到迷你世界窗口：先 python mwctl.py launch，或手动打开游戏")
    return w


def geom(hwnd=None):
    """当前窗口几何：rect / client / 客户区屏幕原点 / 缩放系数 k / 是否最小化"""
    if hwnd is None:
        hwnd = need_window()["hwnd"]
    wr = wintypes.RECT()
    cr = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(wr))
    user32.GetClientRect(hwnd, ctypes.byref(cr))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    cw, ch = cr.right, cr.bottom
    k = min(cw / float(REF_CW), ch / float(REF_CH)) if cw > 0 and ch > 0 else 1.0
    return {"hwnd": hwnd, "left": wr.left, "top": wr.top, "w": wr.right - wr.left, "h": wr.bottom - wr.top,
            "cw": cw, "ch": ch, "ox": pt.x, "oy": pt.y,
            "bx": pt.x - wr.left, "by": pt.y - wr.top,
            "iconic": bool(user32.IsIconic(hwnd)), "k": k}


def design_to_screen(x, y, anchor="lt", g=None):
    """设计坐标(1296x759 参考系) → 屏幕坐标。anchor: 横 l/c/r + 纵 t/c/b；"px"=不缩放固定像素"""
    g = g or geom()
    if anchor == "px":
        return int(round(g["ox"] + (x - REF_BX))), int(round(g["oy"] + (y - REF_BY)))
    k, cw, ch = g["k"], g["cw"], g["ch"]
    dx, dy = x - REF_BX, y - REF_BY
    ah = anchor[0] if anchor else "l"
    av = anchor[1] if anchor and len(anchor) > 1 else "t"
    if ah == "l":
        cx = dx * k
    elif ah == "r":
        cx = cw - (REF_CW - dx) * k
    else:
        cx = cw / 2.0 + (dx - REF_CW / 2.0) * k
    if av == "t":
        cy = dy * k
    elif av == "b":
        cy = ch - (REF_CH - dy) * k
    else:
        cy = ch / 2.0 + (dy - REF_CH / 2.0) * k
    return int(round(g["ox"] + cx)), int(round(g["oy"] + cy))


def to_screen(w, x, y, norm=False):
    """老式：相对窗口左上角。norm=True 用 0~1000 千分比。"""
    if norm:
        return (w["left"] + int(round(x * (w["width"] - 1) / 1000)),
                w["top"] + int(round(y * (w["height"] - 1) / 1000)))
    return w["left"] + int(round(x)), w["top"] + int(round(y))


def cursor_pos():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def clip_rect():
    r = wintypes.RECT()
    ok = user32.GetClipCursor(ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom) if ok else None


def is_captured():
    """鼠标是否处于‘捕获/准星’态：clip 被裁到比整屏小才算（等于整屏=没限制）。"""
    clip = clip_rect()
    if clip is None:
        return False
    sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    return clip[0] > 0 or clip[1] > 0 or clip[2] < sw or clip[3] < sh


def focus_window(hwnd):
    global _ORIG_FG
    fg = user32.GetForegroundWindow()
    if _ORIG_FG is None and fg and fg != hwnd:
        _ORIG_FG = fg      # 记下用户原来的前台窗口，命令结束后还回去
    tid_fg = user32.GetWindowThreadProcessId(fg, None)
    tid_me = kernel32.GetCurrentThreadId()
    user32.AttachThreadInput(tid_me, tid_fg, True)
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.BringWindowToTop(hwnd)
    ok = user32.SetForegroundWindow(hwnd)
    user32.AttachThreadInput(tid_me, tid_fg, False)
    time.sleep(0.2)
    return ok


def ensure_awake():
    """窗口最小化时：还原(SW_SHOWNOACTIVATE) → 切前台 → 临时置顶，让后续点击能落到它身上。
    返回 True 表示做了唤醒（调用方结束时可以再最小化回去）。"""
    w = need_window()
    hwnd = w["hwnd"]
    if not user32.IsIconic(hwnd):
        return False
    user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE：先不激活地还原
    time.sleep(0.5)
    focus_window(hwnd)           # 关键：必须真正切到前台，否则第一次点击只会「激活窗口」而点不到按钮
    # 临时置顶（不激活），防止被别的窗口盖住
    user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # HWND_TOPMOST, NOSIZE|NOMOVE|NOACTIVATE
    time.sleep(0.25)
    return True


def ensure_foreground():
    """确保游戏窗口在前台：不在前台就切过来（否则第一下点击只会「激活窗口」点不到按钮）。"""
    w = need_window()
    hwnd = w["hwnd"]
    if user32.GetForegroundWindow() != hwnd:
        focus_window(hwnd)
        return True
    return False


def reminimize(hwnd):
    """把窗口取消置顶并重新最小化。"""
    user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # HWND_NOTOPMOST
    user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
    time.sleep(0.3)


# ---------------- 截图（PrintWindow，遮挡也能截） ----------------
def printwindow_capture(hwnd, w, h, flags=2):
    """PrintWindow 抓窗口 → (ok, PIL.Image)。flags=2 是 PW_RENDERFULLCONTENT。"""
    hdc = user32.GetWindowDC(hwnd)
    mfc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mfc, bmp)
    ok = user32.PrintWindow(hwnd, mfc, flags)
    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(bi)
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32
    bi.biCompression = 0
    buf = ctypes.create_string_buffer(w * h * 4)
    n = gdi32.GetDIBits(mfc, bmp, 0, h, buf, ctypes.byref(bi), 1)
    gdi32.SelectObject(mfc, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mfc)
    user32.ReleaseDC(hwnd, hdc)
    img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    return bool(ok and n), img


_PW_BLOCKED_UNTIL = 0.0   # PrintWindow 看门狗：游戏加载/卡顿时 WM_PRINT 会跟着卡几十秒，期间改用屏幕抓


def _pw_try(g, timeout):
    """在守护线程里跑 PrintWindow，最多等 timeout 秒 → (done, ok, img)。没跑完就放弃（线程留它自己结束）。"""
    box = {}

    def work():
        try:
            box["r"] = printwindow_capture(g["hwnd"], g["w"], g["h"], 2)
        except Exception:
            box["r"] = (False, None)

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive() or "r" not in box:
        return False, False, None
    return True, box["r"][0], box["r"][1]


def _grab_window_image(g):
    """按给定几何 g 抓窗口图：PrintWindow 优先（被遮挡也能截），带看门狗（0.9s 不回就放弃）；
    超时 / 失败 / 全黑 → 回退 ImageGrab 屏幕抓。"""
    global _PW_BLOCKED_UNTIL
    ok, img = False, None
    now = time.time()
    if now >= _PW_BLOCKED_UNTIL:
        done, ok, img = _pw_try(g, 0.9)
        if not done:
            _PW_BLOCKED_UNTIL = now + 2.5
            print("  [mwctl] PrintWindow 超时（游戏正忙），先改用屏幕截图", file=sys.stderr)
            ok, img = False, None
    if (not ok) or img is None or img.convert("L").getextrema()[1] < 10:  # 全黑 = PrintWindow 没拿到画面
        img = ImageGrab.grab(bbox=(g["left"], g["top"], g["left"] + g["w"], g["top"] + g["h"]))
    return img


def capture_window(auto_awake=True):
    """截游戏窗口真实内容：优先 PrintWindow（被遮挡也行）；最小化时自动唤醒→截→再最小化。"""
    g = geom()
    was_min = g["iconic"]
    if was_min:
        if not auto_awake:
            sys.exit("[mwctl] 窗口最小化中，无法截图")
        ensure_awake()
        g = geom()
    img = _grab_window_image(g)
    if was_min:
        reminimize(g["hwnd"])
    return img


def snapshot():
    """一次采样：截窗口 + 几何 + 是否捕获态 → (img, g, captured)。
    窗口最小化时自动「唤醒→采样→缩回」，几何 g 是采样当下（已唤醒）的几何。"""
    w = need_window()
    hwnd = w["hwnd"]
    was_min = bool(user32.IsIconic(hwnd))
    if was_min:
        ensure_awake()
    try:
        g = geom(hwnd)
        img = _grab_window_image(g)
        captured = is_captured()
    finally:
        if was_min:
            reminimize(hwnd)
    return img, g, captured


# ---------------- 界面状态识别（像素特征，实测标定过 6 种窗口形状） ----------------
# 状态名: confirm 确认框 / debug 调试面板 / pause 暂停卡片 / editor 脚本编辑器 /
#         world 世界编辑(光标) / world_captured 世界编辑(准星) / play 试玩(准星) / play_cursor 试玩(光标) / unknown
STATE_DESC = {
    "confirm": "导入覆盖确认框（脚本编辑器）",
    "debug": "调试面板（试玩中）",
    "main_menu": "主菜单/大厅（未进世界）",
    "world_list": "开始游戏·世界列表（世界卡片网格）",
    "loading": "加载画面（启动/更新/进世界加载中）",
    "pause": "暂停卡片（试玩中）",
    "menu": "开发者菜单（世界编辑视图·右侧面板）",
    "editor": "脚本编辑器",
    "world": "世界编辑视图·光标模式",
    "world_captured": "世界编辑视图·准星模式",
    "play": "试玩中·准星模式",
    "play_cursor": "试玩中·光标模式",
    "unknown": "未知界面",
}
STATE_ALIASES = {
    "confirm": {"confirm"}, "确认": {"confirm"}, "确认框": {"confirm"},
    "debug": {"debug"}, "调试": {"debug"}, "调试面板": {"debug"},
    "main_menu": {"main_menu"}, "主菜单": {"main_menu"}, "主界面": {"main_menu"}, "大厅": {"main_menu"},
    "world_list": {"world_list"}, "世界列表": {"world_list"}, "开始游戏": {"world_list"}, "选世界": {"world_list"},
    "loading": {"loading"}, "加载": {"loading"}, "加载中": {"loading"}, "加载画面": {"loading"}, "载入": {"loading"},
    "pause": {"pause"}, "暂停": {"pause"}, "暂停卡片": {"pause"},
    "menu": {"menu"}, "菜单": {"menu"}, "开发者菜单": {"menu"},
    "editor": {"editor"}, "编辑器": {"editor"}, "脚本编辑器": {"editor"},
    "world": {"world", "world_captured"}, "世界": {"world", "world_captured"}, "编辑视图": {"world", "world_captured"},
    "world_cursor": {"world"}, "world_captured": {"world_captured"}, "准星": {"world_captured"},
    "play": {"play", "play_cursor"}, "试玩": {"play", "play_cursor"}, "play_cursor": {"play_cursor"},
    "试玩光标": {"play_cursor"}, "试玩准星": {"play"},
}


def _patch(img, g, x, y, anchor, r=1):
    """按设计坐标取 3x3 像素均值 RGB；越界返回 None。"""
    sx, sy = design_to_screen(x, y, anchor, g)
    ix, iy = int(sx - g["left"]), int(sy - g["top"])
    w, h = img.size
    if ix < 0 or iy < 0 or ix >= w or iy >= h:
        return None
    px = img.load()
    rs = gs = bs = n = 0
    for yy in range(max(0, iy - r), min(h, iy + r + 1)):
        for xx in range(max(0, ix - r), min(w, ix + r + 1)):
            p = px[xx, yy]
            rs += p[0]; gs += p[1]; bs += p[2]; n += 1
    return (rs / float(n), gs / float(n), bs / float(n))


def _warm_yellow_btn(img, g):
    """主菜单「进入游戏」黄色按钮（650,545±50）三点都是暖黄；加载画面的亮水色/大厅青色按钮都不满足。"""
    pts = [_patch(img, g, 600, 545, "lt"), _patch(img, g, 650, 545, "lt"), _patch(img, g, 700, 545, "lt")]
    return all(p and p[0] >= 170 and p[1] >= 105 and p[2] <= 155
               and (p[0] - p[2]) >= 55 and (p[0] - p[1]) >= 8 for p in pts)


def _world_list_art(img, g):
    """v1.7.0：开始游戏·世界卡片列表页——右上「发布作品」薄荷绿按钮的 4 个采样点（排除按钮中间文字）。
    实测 1.6 全部 13 张世界列表截图 0.821 命中率，其余界面（主菜单/大厅/编辑/试玩）全 0。"""
    pts = [_patch(img, g, x, 74, "rt") for x in (1020, 1040, 1160, 1180)]
    return all(p and p[1] >= 165 and p[2] >= 120 and p[0] <= 120
               and (p[1] - p[0]) >= 70 and (p[1] - p[2]) >= 5 for p in pts)


def _lobby_art(img, g):
    """v1.7.0：大厅主页（不是主菜单首屏、不是加载画面、不是世界列表）——中部亮青蓝 + 右上亮色，且左上/右上不是夜空。
    冬季版大厅整屏很亮、中部不是深蓝，旧逻辑会落到 unknown；实测 13 张历史大厅截图全命中，其他界面 0 误报。"""
    if _warm_yellow_btn(img, g):
        return False

    def _dark(p):
        return bool(p and p[0] <= 70 and p[1] <= 90 and p[2] <= 130 and (p[2] - p[0]) >= 30)

    tl = _patch(img, g, 120, 70, "lt")
    tr = _patch(img, g, 1100, 70, "rt")
    if tl and tr and _dark(tl) and _dark(tr):
        return False
    m = _patch(img, g, 600, 500, "cc")
    return bool(m and m[2] >= 220 and m[1] >= 180 and m[0] <= 120
                and tr and (sum(tr) / 3.0) >= 120 and not _dark(tr))


def classify(img, captured, g=None):
    """看截图+captured 判断当前是什么界面（见 STATE_DESC）。"""
    g = g or geom()
    # 0) 启动/切换白屏过渡（整窗接近纯白）：v1.4.0 实测重启加载时曾误判 pause（白色采到了右侧面板探针）
    w0 = _patch(img, g, 600, 500, "cc")
    w1 = _patch(img, g, 250, 350, "cc")
    w2 = _patch(img, g, 950, 350, "cc")
    w3 = _patch(img, g, 650, 150, "cc")
    if all(p and min(p) >= 235 and (max(p) - min(p)) <= 12 for p in (w0, w1, w2, w3)):
        return "loading"

    # 0.5) v1.7.0：开始游戏·世界卡片列表页。旧判据把顶栏白色图标（如 741,100）当成世界编辑工具箱 → 误判 world。
    if _world_list_art(img, g):
        return "world_list"

    def _dark_sky(p):
        return bool(p and p[0] <= 70 and p[1] <= 90 and p[2] <= 130 and (p[2] - p[0]) >= 30)

    def _loading_art():
        """启动/更新/进世界加载画面：主视觉插画（左上/右上深蓝夜空 + 中部亮蓝水面），且没有主菜单黄色按钮/大厅顶栏。
        v1.4.0 实测：加载画面与主菜单共用同一张背景图，旧判据「主菜单亮横条」在加载画面也成立 → 曾误判 main_menu。"""
        if _warm_yellow_btn(img, g):
            return False
        tl = _patch(img, g, 120, 70, "lt")
        tr = _patch(img, g, 1100, 70, "rt")
        if not (tl and tr and _dark_sky(tl) and _dark_sky(tr)):
            return False
        m = _patch(img, g, 600, 500, "cc")
        if m and m[2] >= 220 and m[1] >= 130 and (m[2] - m[0]) >= 60:
            return True
        c0 = _patch(img, g, 300, 380, "lt")
        code0 = _patch(img, g, 700, 300, "px")
        return bool(c0 and c0[2] >= 120 and (c0[2] - c0[0]) >= 60
                    and code0 and (sum(code0) / 3.0) >= 150)

    # 1) 确认框：居中浅薄荷色卡片 + 青色「确定」按钮
    card = _patch(img, g, 650, 380, "cc")
    okb = _patch(img, g, 481, 506, "cc")
    if card and okb and min(card) >= 190 and (okb[1] - okb[0] >= 60) and okb[1] >= 140:
        return "confirm"
    # 1.5) v1.7.0：大厅主页（含冬季亮色大厅）→ main_menu；旧逻辑掉到 unknown 时无法自动导航
    if _lobby_art(img, g):
        return "main_menu"
    # 2) 调试面板：整屏深藏青底 (52,61,86)-ish
    mid = _patch(img, g, 600, 500, "cc")
    if mid and (mid[2] - mid[0] >= 20) and 30 <= mid[0] <= 80 and mid[1] <= 95 and mid[2] <= 115:
        # P2-1（v1.3.0）：主界面/大厅也是深蓝底 → 以前误报 debug。先看大厅/主菜单的「明亮大按钮横条」特征：
        #   v1.4.0 复核：加载画面与主菜单同一张夜空背景，行2 (795,270) 在两者都是亮色 → 不能再单靠行2。
        #   「进入游戏」黄色按钮三点暖黄才最特异；大厅「开始游戏」亮块需同时右上角顶栏是亮的（加载画面右上角是深蓝夜空）。
        def _bright_row(x, y):
            a = _patch(img, g, x - 50, y, "lt")
            b = _patch(img, g, x, y, "lt")
            c = _patch(img, g, x + 50, y, "lt")
            return all(p and (sum(p) / 3.0) >= 150 for p in (a, b, c))
        if _loading_art():
            return "loading"
        tr0 = _patch(img, g, 1100, 70, "rt")
        top_bright = bool(tr0 and (sum(tr0) / 3.0) >= 150)
        if (not captured) and (_warm_yellow_btn(img, g) or (_bright_row(795, 270) and top_bright)):
            return "main_menu"
        return "debug"
    # 3) 暂停卡片 / 开发者菜单：右侧浅薄荷色面板。面板按 k 缩放、锚定「右上角」，
    #    所以探测点必须用 rt 锚（不能用 rb：820x1000 窄高窗下面板在右上，rb 会落到草地上）。
    #    4 种形状实测：面板开= (223,239,239)/(222,239,236)；世界/试玩/调试的负样本均值 ≤ 205 或 channel 差 ≥ 38。
    pa = _patch(img, g, 950, 100, "rt")
    pb = _patch(img, g, 950, 180, "rt")
    if (pa and pb
            and sum(pa) / 3.0 >= 222 and (max(pa) - min(pa)) <= 28
            and sum(pb) / 3.0 >= 222 and (max(pb) - min(pb)) <= 28):
        # 再靠「左上角触发器黄色图标」区分——可见=编辑视图的开发者菜单（背景被压暗成 (181,163,6)），不可见=试玩中的暂停卡片
        tz0 = _patch(img, g, 105, 92, "lt")
        if tz0 and tz0[0] >= 150 and tz0[1] >= 130 and tz0[2] <= 60:
            return "menu"
        return "pause"
    # 4) 脚本编辑器：顶部白色菜单栏(固定像素) + （左侧蓝边栏 或 深色代码区）
    menu = _patch(img, g, 300, 52, "px")
    menu_white = bool(menu and min(menu) >= 210 and (max(menu) - min(menu)) <= 14)
    side = _patch(img, g, 30, 400, "px")
    code = _patch(img, g, 700, 300, "px")
    side_blue = bool(side and side[2] >= 90 and side[2] - side[0] >= 50 and side[2] - side[1] >= 25)
    if menu_white and (side_blue or (code is not None and max(code) <= 80)):
        return "editor"
    # 5) 世界编辑视图：左上角「触发器」黄色图标 (244,220,8)——完整/简易两套布局、6 种形状实测一致；
    #    旧探针 (741,100) 白色工具箱图标只对「完整」布局有效（简易布局工具箱挪到 (287,92)），保留作兜底
    tz = _patch(img, g, 105, 92, "lt")
    worldish = bool(tz and tz[0] >= 150 and tz[1] >= 130 and tz[2] <= 60 and (tz[0] - tz[2]) >= 120)
    tb = _patch(img, g, 741, 100, "lt")
    tb_white = bool(tb and (sum(tb) / 3.0 >= 170) and (max(tb) - min(tb)) <= 30)
    if (worldish or tb_white) and not menu_white:
        return "world_captured" if captured else "world"
    # 6) 试玩：左上角血条（红色横条）
    b1 = _patch(img, g, 100, 48, "lt")
    if b1 and b1[0] >= 150 and b1[0] - b1[1] >= 60 and b1[0] - b1[2] >= 60:
        return "play" if captured else "play_cursor"
    if _loading_art():
        return "loading"
    if captured:
        return "world_captured"   # 没识别出别的但被捕获：最可能是世界编辑准星态
    return "unknown"


def state_simple():
    """截一帧并识别当前状态（最小化时自动唤醒采样后缩回）。"""
    img, g, cap = snapshot()
    return classify(img, cap, g)


def _wait_state(targets, timeout, interval=0.15):
    """轮询直到状态 ∈ targets。返回 (最后状态, 耗时秒)。"""
    if isinstance(targets, str):
        targets = {targets}
    t0 = time.time()
    st = "unknown"
    while True:
        st = state_simple()
        if st in targets or (time.time() - t0) >= timeout:
            return st, time.time() - t0
        time.sleep(interval)


def _toggle_on(img, g):
    """调试面板「全量监控」开关是否开着：开关附近青色像素占比 ≥ 25%（开≈0.6，关=0）。"""
    sx, sy = design_to_screen(1144, 84, "rt", g)
    ix, iy = int(sx - g["left"]), int(sy - g["top"])
    k = max(0.3, g["k"])
    w, h = img.size
    px = img.load()
    n = teal = 0
    for yy in range(max(0, int(iy - 6 * k)), min(h, int(iy + 6 * k) + 1)):
        for xx in range(max(0, int(ix - 22 * k)), min(w, int(ix + 22 * k) + 1)):
            r, gg, b = px[xx, yy]
            n += 1
            if gg - r >= 55 and gg >= 110 and b >= 90:
                teal += 1
    return n > 0 and teal / float(n) >= 0.25


# ---------------- OCR（Windows 自带 OCR，中文系统 zh-Hans-CN） ----------------
_OCR_MAX_PIXELS = 16000000   # 放大后面积上限（16MP）——防 --up 40 / 大图把 PIL resize 撑到 MemoryError
_OCR_MAX_SIDE = 8192


def _safe_resize(img, scale=2):
    """P1-2：给 OCR 放大图片，但先把倍率夹进安全范围（面积≤16MP、边长≤8192），
    仍抛 MemoryError 就逐级降倍，最后退回原图（k=1）。返回 (图, 实际倍率)。"""
    try:
        k = float(scale or 1)
    except Exception:
        k = 1.0
    w, h = int(img.width), int(img.height)
    if k <= 1.0 or w <= 0 or h <= 0:
        return img, 1.0
    k = min(k, _OCR_MAX_SIDE / float(max(w, h)))
    k = min(k, (_OCR_MAX_PIXELS / float(w * h)) ** 0.5)
    k = max(1.0, k)
    while k > 1.0:
        try:
            return img.resize((max(1, int(w * k)), max(1, int(h * k))), Image.LANCZOS), k
        except (MemoryError, OSError):
            k = k * 0.5
            if k < 1.0:
                k = 1.0
    return img, 1.0


def _ocr_lines(img, scale=2):
    """识别图片文字 → list[str]。小窗文字太小，默认放大 2 倍再识别（实测 1500x520 下 2x 才认得全）。"""
    if not os.path.isfile(OCR_PS1):
        raise SystemExit("[mwctl] 缺少 ocr.ps1（应和 mwctl.py 放在同一目录）")
    tmp = os.path.join(tempfile.gettempdir(), "mwctl_ocr_%d.png" % os.getpid())
    im, _k = _safe_resize(img, scale)
    im.convert("RGB").save(tmp)
    try:
        r = subprocess.run([_PS_EXE, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", OCR_PS1, tmp],
                           capture_output=True, timeout=60, creationflags=0x08000000)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    out = r.stdout.decode("utf-8", "replace")
    return [ln.strip() for ln in out.splitlines() if ln.strip()]


_DASH_MAP = {"—": "-", "–": "-", "―": "-", "－": "-", "−": "-", "‐": "-", "‑": "-", "‒": "-", "_": "-",
             "：": ":", "﹕": ":", "；": ";", "，": ",", "．": ".", "。": ".", "（": "(", "）": ")",
             "【": "[", "】": "]", "＝": "=", "＋": "+"}


def norm_text(s):
    """OCR 文本归一化：全角→半角、破折号→'-'、去掉所有空白、转大写（OCR 会在汉字间插空格）。"""
    s = str(s)
    for a, b in _DASH_MAP.items():
        s = s.replace(a, b)
    s = re.sub(r"\s+", "", s)
    return s.upper()


def _compact_text(s):
    """v1.7.0：更宽松的 OCR 比对键（去掉空格/下划线/标点，只保留字母数字和汉字）。
    例：世界名 `modgen_test` 常被 OCR 读成 `modgen test` / `modgen-test`，精确匹配会漏。"""
    return re.sub(r"[^0-9A-Z\u4e00-\u9fff]+", "", norm_text(s))


def ocr_log_lines(img=None, scale=2):
    """识别当前画面里的日志行（含 Log / 时间戳 的行）→ (日志行列表, 全部行)"""
    if img is None:
        img = capture_window()
    lines = _ocr_lines(img, scale)
    logs = []
    for l in lines:
        n = norm_text(l)
        if "LOG" in n or re.search(r"\d{1,2}:\d{2}:\d{2}", n):
            logs.append(l)
    return logs, lines


def wait_log(expect, timeout=15.0, scale=2):
    """反复截图+OCR 直到画面文字（归一化后）包含 expect。返回 (ok, 耗时, 命中的行)。"""
    target = norm_text(expect)
    t0 = time.time()
    while True:
        img = capture_window()
        lines = _ocr_lines(img, scale)
        for l in lines:
            if target in norm_text(l):
                return True, time.time() - t0, l
        if time.time() - t0 >= timeout:
            return False, time.time() - t0, ""
        time.sleep(0.3)


# ---------------- v4 屏幕理解：OCR 带坐标 / 找字 / 读屏 / 模糊需求 ----------------
def _ocr_boxes(img, scale=2):
    """OCR 带坐标 → list[{text,x,y,w,h,words:[{text,x,y,w,h}]}]（坐标=原图像素，左上原点）。"""
    if not os.path.isfile(OCR_PS1):
        raise SystemExit("[mwctl] 缺少 ocr.ps1（应和 mwctl.py 放在同一目录）")
    tmp = os.path.join(tempfile.gettempdir(), "mwctl_ocrb_%d.png" % os.getpid())
    im, used_scale = _safe_resize(img, scale)
    im.convert("RGB").save(tmp)
    try:
        r = subprocess.run([_PS_EXE, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", OCR_PS1, tmp, "-Boxes"],
                           capture_output=True, timeout=60, creationflags=0x08000000)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    out = r.stdout.decode("utf-8", "replace")
    lines = []
    for raw in out.splitlines():
        parts = raw.split("\t")
        if len(parts) < 6:
            continue
        try:
            x, y, w, h = int(parts[1]), int(parts[2]), int(parts[3]), int(parts[4])
        except ValueError:
            continue
        text = "\t".join(parts[5:]).strip()
        if not text:
            continue
        box = {"text": text, "x": x / float(used_scale), "y": y / float(used_scale),
               "w": w / float(used_scale), "h": h / float(used_scale)}
        if parts[0] == "LINE":
            box["words"] = []
            lines.append(box)
        elif parts[0] == "WORD" and lines:
            lines[-1]["words"].append(box)
    return lines


# 每个界面状态下「屏幕上可点的已知地标」（地标名→见 P 表）+ 人话说明
STATE_ELEMENTS = {
    "world": ["toolbox", "toolbox_simple", "play"],
    "world_captured": ["play"],
    "editor": ["file_menu", "file_open", "file_save", "editor_back"],
    "confirm": ["confirm_ok", "confirm_cancel"],
    "pause": ["pause_editmap", "pause_modmanage"],
    "menu": ["pause_editmap", "pause_modmanage"],
    "debug": ["debug_fullmon", "debug_close"],
    "play": ["monitor_bug"],
    "play_cursor": ["monitor_bug"],
}
ELEMENT_DESC = {
    "toolbox": "完整布局·工具箱（下拉有 脚本/商店设置）",
    "toolbox_simple": "简易布局·工具箱（下拉有 脚本/商店设置）",
    "play": "左下 ▶ 试玩",
    "file_menu": "脚本编辑器·文件菜单（打开/保存/导出/清空）",
    "file_open": "文件菜单·打开（弹原生对话框）",
    "file_save": "文件菜单·保存",
    "editor_back": "脚本编辑器·返回箭头（回世界编辑视图）",
    "confirm_ok": "覆盖确认框·确定",
    "confirm_cancel": "覆盖确认框·取消",
    "pause_editmap": "暂停卡片·编辑地图（menu 状态下同一位置是「试玩」）",
    "pause_modmanage": "暂停卡片·模组管理",
    "debug_fullmon": "调试面板·全量监控开关",
    "debug_close": "调试面板·关闭 ✕",
    "monitor_bug": "试玩中·右上监控机器人（开调试面板）",
}


def _hit_from_line(ln, idx, nt, g, k):
    """OCR 行 → 命中框（有 idx 且词框能对齐时用词框，否则整行框）；返回屏幕/设计坐标+中心。"""
    bx, by, bw, bh = ln["x"], ln["y"], ln["w"], ln["h"]
    words = ln.get("words") or []
    if idx is not None and words:
        pos = 0
        sel = []
        for wb in words:
            wn = norm_text(wb["text"])
            if pos + len(wn) > idx and pos < idx + len(nt):
                sel.append(wb)
            pos += len(wn)
        if sel and pos == len(norm_text(ln["text"])):
            bx = min(b["x"] for b in sel)
            by = min(b["y"] for b in sel)
            bw = max(b["x"] + b["w"] for b in sel) - bx
            bh = max(b["y"] + b["h"] for b in sel) - by
    cx, cy = bx + bw / 2.0, by + bh / 2.0
    dx, dy = _design_from_img(cx, cy, g, k)
    return {
        "text": ln["text"],
        "sx": int(g["left"] + cx), "sy": int(g["top"] + cy),
        "dx": dx, "dy": dy,
        "w": int(bw), "h": int(bh),
    }


def _char_cover(target_n, line_n):
    """模糊匹配分：目标字符在候选行里的字符重叠覆盖率 0~1（「文件」vs「文亻牛」=0.5）。"""
    ct, cl = Counter(target_n), Counter(line_n)
    return sum(min(ct[c], cl[c]) for c in ct) / float(len(target_n))


def _binarize(img, thr=128):
    """灰度→自动对比度→二值化：游戏里黑字白底的小菜单字二值化后 OCR 更稳。"""
    g = ImageOps.autocontrast(img.convert("L"))
    return g.point(lambda p: 0 if p < thr else 255).convert("RGB")


def find_text_all(target, img, g, scale=None):
    """在画面里找文字（OCR + 归一化子串匹配：忽略空格/全半角/大小写）→ 命中列表（阅读顺序）。
    scale=None 自动：先 4x → 2x 精确子串；都没有 → 4x 模糊字符覆盖率(≥0.5，行长≤目标+2) → 二值化图再来一遍。
    每项: {text, sx, sy(屏幕), dx, dy(设计坐标), w, h(原图像素)[, fuzzy 分数]}。"""
    nt = norm_text(target)
    if not nt:
        return []
    k = g["k"] or 1.0

    def scan(im, sc):
        out = []
        for ln in _ocr_boxes(im, sc):
            idx = norm_text(ln["text"]).find(nt)
            if idx >= 0:
                out.append(_hit_from_line(ln, idx, nt, g, k))
        return out

    def fuzzy(im, sc):
        scored = []
        for ln in _ocr_boxes(im, sc):
            nline = norm_text(ln["text"])
            if len(nt) <= len(nline) <= len(nt) + 2:      # 只跟「长度差不多」的行比，避免长代码行里某个字蹭分
                c = _char_cover(nt, nline)
                if c >= 0.5:
                    scored.append((c, ln))
        scored.sort(key=lambda t: -t[0])
        return scored

    hits = []
    if scale:
        return scan(img, scale)
    for sc in (4, 2):
        hits = scan(img, sc)
        if hits:
            return hits
    # v1.7.0：宽松比对（忽略下划线/空格/标点差异，如 modgen_test vs OCR 的 modgen test）
    # 再兜底：OCR 常漏字/认错字（如「冰封末日mod」→「冰封末日m」），用紧凑串相似度匹配。
    nc = _compact_text(target)
    if len(nc) >= 2:
        import difflib
        best = []
        for sc in (4, 2):
            exact = []
            for ln in _ocr_boxes(img, sc):
                lc = _compact_text(ln["text"])
                if not lc:
                    continue
                if lc == nc:
                    h = _hit_from_line(ln, None, nt, g, k)
                    h["loose"] = True
                    exact.append(h)
                    continue
                if len(nc) >= 3 and len(lc) >= 3:
                    ratio = difflib.SequenceMatcher(None, nc, lc).ratio()
                    if ratio >= 0.75:
                        best.append((ratio, sc, ln))
            if exact:
                return exact
        if best:
            best.sort(key=lambda t: -t[0])
            ratio, sc, ln = best[0]
            h = _hit_from_line(ln, None, nt, g, k)
            h["loose"] = True
            h["loose_ratio"] = round(ratio, 2)
            return [h]
    scored = fuzzy(img, 4)
    if not scored:
        bimg = _binarize(img)
        hits = scan(bimg, 4)
        if hits:
            return hits
        scored = fuzzy(bimg, 4)
    for c, ln in scored[:3]:
        h = _hit_from_line(ln, None, nt, g, k)
        h["fuzzy"] = round(c, 2)
        hits.append(h)
    return hits


# ---------------- v5.1 界面层级 / 目标地图（不读屏也能知道「哪有什么、怎么达成」） ----------------
# UI_TREE：界面状态 → 区域 → 元素（名字 / 设计坐标+锚点 / hit 地标名 / 作用）。纯本地知识，0 秒，不截屏不 OCR。
#   * at 的坐标都是实测标定过的（4 种窗口形状）；desc 里写「未标定」的就别硬写坐标，用 see/find 现场找。
# GOAL_MAP：目标 → 说法(ask/短语) → 做法(how) → 从哪些状态起作用(from) → 到哪(to)。`what <目标>` 就是查这张表。
UI_TREE = {
    "world": {
        "title": "世界编辑视图（光标模式）",
        "summary": "地图编辑主界面：顶栏工具箱 + 左侧分类 + 左下 ▶ 试玩。光标模式，能点 UI。",
        "regions": [
            {"name": "顶栏（完整工具栏布局）", "items": [
                {"name": "触发器", "at": (195, 100, "lt"), "desc": "触发器编辑（没绑地标，click 195 100）"},
                {"name": "资源库", "at": (282, 100, "lt")},
                {"name": "界面", "at": (370, 100, "lt")},
                {"name": "玩法", "at": (457, 100, "lt")},
                {"name": "模组", "at": (568, 100, "lt")},
                {"name": "帮助", "at": (655, 100, "lt")},
                {"name": "工具箱", "at": (741, 100, "lt"), "hit": "toolbox", "desc": "下拉：商店设置(824,110) / 脚本(919,110)"},
                {"name": "下拉·脚本", "at": (919, 110, "lt"), "hit": "toolbox_script", "desc": "→ 脚本编辑器 editor"},
                {"name": "下拉·商店设置", "at": (824, 110, "lt"), "hit": "toolbox_shop"},
            ]},
            {"name": "左列（完整工具栏布局）", "items": [
                {"name": "搭建", "at": (101, 192, "lt")},
                {"name": "高级", "at": (101, 290, "lt")},
                {"name": "选择", "at": (101, 410, "lt")},
            ]},
            {"name": "左上（简易布局：同账号新建/简易编辑器）", "items": [
                {"name": "触发器（黄色圆图标）", "at": (105, 92, "lt")},
                {"name": "问号", "at": (202, 92, "lt")},
                {"name": "工具箱", "at": (287, 92, "lt"), "hit": "toolbox_simple", "desc": "下拉：商店设置(372,130) / 脚本(462,125)"},
                {"name": "下拉·脚本", "at": (462, 125, "lt"), "hit": "toolbox_script_simple", "desc": "→ editor"},
                {"name": "下拉·商店设置", "at": (372, 130, "lt"), "hit": "toolbox_shop_simple"},
            ]},
            {"name": "左下", "items": [
                {"name": "▶ 试玩", "at": (101, 669, "lb"), "hit": "play", "desc": "→ 试玩 play（等 captured=True）"},
            ]},
            {"name": "顶部提示条（光标模式时）", "items": [
                {"name": "「提示：ESC或~返回准星模式」", "desc": "看到它就说明现在是光标模式，能点 UI"},
            ]},
        ],
    },
    "world_captured": {
        "title": "世界编辑视图（准星模式 / captured=True）",
        "summary": "光标锁在窗口中心，点不到 UI。先 切光标 回 world 再操作。",
        "regions": [
            {"name": "怎么切回", "items": [
                {"name": "切光标", "desc": "do \"切光标\"（= 发键 `）→ world（光标模式）"},
            ]},
        ],
    },
    "menu": {
        "title": "开发者菜单（世界编辑视图 + 右侧浅蓝面板）",
        "summary": "world 下 发键 esc 打开；再 发键 esc 关掉回 world。面板右上锚定。",
        "regions": [
            {"name": "右侧面板", "items": [
                {"name": "试玩（同暂停卡片的「编辑地图」位）", "at": (918, 452, "rt"), "hit": "pause_editmap", "desc": "→ 试玩 play"},
                {"name": "模组管理", "at": (1040, 452, "rt"), "hit": "pause_modmanage"},
                {"name": "面板其它内容", "desc": "坐标未标定 → 用 see 读屏 / find <字> --click"},
            ]},
        ],
    },
    "pause": {
        "title": "暂停卡片（试玩中）",
        "summary": "试玩里 Esc 呼出（Esc 语义随世界不同，见 ui-map §6）。卡片右上锚定 + 按 k 缩放。",
        "regions": [
            {"name": "卡片按钮", "items": [
                {"name": "编辑地图", "at": (918, 452, "rt"), "hit": "pause_editmap", "desc": "→ world（游戏加载世界编辑器 20~47s，别补点）"},
                {"name": "模组管理", "at": (1040, 452, "rt"), "hit": "pause_modmanage"},
            ]},
        ],
    },
    "editor": {
        "title": "脚本编辑器（CEF）",
        "summary": "写 Lua 的地方。不能打字/粘贴键盘（CEF 吃不到 SendInput）→ 代码只能「导入 .lua」进来。",
        "regions": [
            {"name": "顶部菜单栏（游戏 UI，px 锚点不缩放）", "items": [
                {"name": "文件", "at": (200, 52, "px"), "hit": "file_menu", "desc": "下拉：打开 / 保存 / 导出 / 清空"},
                {"name": "文件→打开", "at": (218, 72, "px"), "hit": "file_open", "desc": "弹原生「打开」对话框 → dlgopen 填路径"},
                {"name": "文件→保存", "at": (218, 108, "px"), "hit": "file_save", "desc": "保存（盯磁盘 .script mtime）"},
                {"name": "文件→导出 / 清空", "desc": "同在文件下拉里、保存下方两行，坐标未标定 → 用 find 或 see"},
                {"name": "帮助 / 调试", "desc": "顶部菜单栏里，坐标未标定"},
            ]},
            {"name": "左侧栏", "items": [
                {"name": "返回箭头", "at": (108, 90, "px"), "hit": "editor_back", "desc": "→ world（并切回光标模式）"},
                {"name": "脚本列表/组件栏", "desc": "左侧蓝边栏（探针 (30,400,px)），具体项用 see 看"},
            ]},
            {"name": "代码区（CEF 子窗口，窗口相对约 x=295,y=25 起 1120×737）", "items": [
                {"name": "代码文本", "desc": "可点/可滚轮；不能 SendInput 打字/粘贴；OCR 能读（see 实测 ~86 行）"},
            ]},
        ],
    },
    "confirm": {
        "title": "「未保存文本，继续导入将会覆盖」确认框",
        "summary": "导入时编辑器里有未保存内容会弹；确定=覆盖，取消=不导入。",
        "regions": [
            {"name": "按钮（居中锚定 cc）", "items": [
                {"name": "确定", "at": (481, 506, "cc"), "hit": "confirm_ok", "desc": "→ 继续导入，回 editor"},
                {"name": "取消", "at": (818, 506, "cc"), "hit": "confirm_cancel"},
            ]},
        ],
    },
    "debug": {
        "title": "调试面板（试玩中）",
        "summary": "看 print 日志的地方：点右上监控机器人打开；全量监控开关要开着日志才全（看日志 短语已自动开）。",
        "regions": [
            {"name": "面板按钮（右上锚定 rt）", "items": [
                {"name": "全量监控开关", "at": (1144, 84, "rt"), "hit": "debug_fullmon", "desc": "日志分类开关（开着才全）"},
                {"name": "关闭 ✕", "at": (1246, 84, "rt"), "hit": "debug_close", "desc": "→ 回 play_cursor"},
            ]},
            {"name": "面板内容（OCR 可读）", "items": [
                {"name": "分类文字：触发器 / 脚本 / 全量监控 / 耗时日志 / 系统日志", "desc": "用 ocr-logs 读（OCR）；真实脚本日志用 modgen logs / mwctl logs"},
                {"name": "日志行：[07:00:42.741]Log: 文本", "desc": "脚本 print() 出现在这里"},
            ]},
        ],
    },
    "play": {
        "title": "试玩中（准星模式）",
        "summary": "玩/测试状态：光标锁定，SendInput 键盘无效 → 用 发键（PostMessage）。",
        "regions": [
            {"name": "HUD", "items": [
                {"name": "左上血条（探针 100,48 lt 红色）", "desc": "识别试玩态用"},
                {"name": "右上监控机器人", "at": (1026, 75, "rt"), "hit": "monitor_bug", "desc": "→ 调试面板 debug（通常先 切光标 再点，看日志 已包办）"},
            ]},
        ],
    },
    "play_cursor": {
        "title": "试玩中（光标模式）",
        "summary": "试玩里切了光标：能点 UI，顶部有「提示：ESC或~返回准星模式」。",
        "regions": [
            {"name": "HUD", "items": [
                {"name": "右上监控机器人", "at": (1026, 75, "rt"), "hit": "monitor_bug", "desc": "→ 调试面板 debug"},
            ]},
        ],
    },
    "unknown": {
        "title": "未知界面（转场/加载瞬间）",
        "summary": "刚切场景/加载时探针可能都不中；等 0.5~1s 再 state。一直 unknown 就 see 看看。",
        "regions": [],
    },
}

# 目标 → 做法。`what <关键词>` 查这张表；`ui` 末尾也会按当前状态列出能达成的目标。
GOAL_MAP = [
    {"goal": "看当前在哪个界面", "say": "状态 / state / 现在在哪", "how": "state（~0.2s 本地）", "from": ["any"], "to": "不变"},
    {"goal": "不读屏看界面里有什么", "say": "界面地图 / 地图 / ui / 层级", "how": "ui [状态]（0 秒，本地知识，不截屏不 OCR）", "from": ["any"], "to": "不变"},
    {"goal": "打开脚本编辑器（代码界面）", "say": "打开脚本 / 打开代码界面 / 脚本编辑器 / 改代码(不给路径)", "how": "do \"打开脚本\"（或 ask 打开代码界面），实测 ~1.3s。路径：完整布局 工具箱(741,100 lt)→脚本(919,110 lt)；简易布局 工具箱(287,92 lt)→脚本(462,125 lt)", "from": ["world", "world_captured", "menu", "editor"], "to": "editor"},
    {"goal": "把磁盘 lua 灌进编辑器、试玩并校验日志（全流程）", "say": "改代码 <lua> 看到 <标记> / 跑脚本 <lua> <标记> / 一键", "how": "ask 帮我改一下代码 <lua绝对路径> 看到 <标记>（= do \"跑脚本 <lua> <标记>\"）。内部：退出试玩→打开脚本→导入→保存→返回→试玩→看日志→等日志", "from": ["any"], "to": "play（调试面板开着）"},
    {"goal": "导入 lua 覆盖编辑器当前内容", "say": "导入 <lua> / 粘贴 <lua>", "how": "do \"导入 <lua>\"（文件→打开→dlgopen 对话框→[覆盖确认 确定]）", "from": ["editor"], "to": "editor"},
    {"goal": "保存脚本", "say": "保存", "how": "do \"保存\"（= hit file_menu 200,52 px → hit file_save 218,108 px）；同内容 2.5s 不重写不算失败", "from": ["editor"], "to": "editor"},
    {"goal": "关掉脚本编辑器回世界视图", "say": "返回", "how": "do \"返回\"（= hit editor_back 108,90 px）", "from": ["editor"], "to": "world"},
    {"goal": "改完编辑器里的代码重跑验证", "say": "重跑 <标记>", "how": "do \"重跑 <标记>\"（保存→返回→试玩→看日志→等日志，7.6s）", "from": ["editor"], "to": "play（调试面板开着）"},
    {"goal": "开始试玩", "say": "试玩 / 开始测试 / 测试", "how": "do \"试玩\"（= hit play 101,669 lb，轮询等 captured）", "from": ["world", "editor"], "to": "play"},
    {"goal": "看调试日志 / 打开调试面板", "say": "看日志 / 调试面板", "how": "do \"看日志\"（切光标→点 monitor_bug 1026,75 rt→自动开全量监控）", "from": ["play", "play_cursor"], "to": "debug"},
    {"goal": "读调试面板上的日志文字（OCR 屏幕）", "say": "读日志 / ocr-logs", "how": "ocr-logs [--expect 文本 --timeout 15]；要真实脚本日志（不靠看屏幕）用 modgen logs / mwctl logs", "from": ["debug"], "to": "debug"},
    {"goal": "关掉调试面板", "say": "关面板", "how": "do \"关面板\"（= hit debug_close 1246,84 rt）", "from": ["debug"], "to": "play_cursor"},
    {"goal": "退出试玩回编辑地图", "say": "退出试玩 / 回地图 / 编辑地图 / 不玩了", "how": "do \"退出试玩\"（Esc→暂停卡片→编辑地图；兼容两种 Esc 语义；加载慢 20~47s 别补点）", "from": ["play", "play_cursor", "pause", "menu", "debug"], "to": "world"},
    {"goal": "从准星切到光标（能点 UI 了）", "say": "切光标", "how": "do \"切光标\"（= 发键 `）", "from": ["world_captured", "play"], "to": "world / play_cursor"},
    {"goal": "切回准星模式（继续玩）", "say": "准星", "how": "do \"发键 \\`\"", "from": ["world", "play_cursor"], "to": "world_captured / play"},
    {"goal": "呼出暂停卡片", "say": "暂停", "how": "do \"发键 esc\"", "from": ["play"], "to": "pause"},
    {"goal": "打开/关闭开发者菜单", "say": "开发者菜单", "how": "do \"发键 esc\"（world 下开/关）", "from": ["world"], "to": "menu"},
    {"goal": "点屏幕上的某段文字", "say": "找 <文字> / find <文字> --click", "how": "find <文字> --click（OCR 1~2s，模糊；多命中加 --index N）", "from": ["any"], "to": "不变"},
    {"goal": "读屏看屏幕文字+地标", "say": "读屏 / see / 看懂", "how": "see（OCR ~1-2s；先在 ui 查地图，地图不够再 see）", "from": ["any"], "to": "不变"},
    {"goal": "在试玩里移动/按键/转头", "say": "发键 / 长按 / 视角", "how": "do \"发键 w 3\" / do \"长按 w 2\" / do \"视角 300 0\"", "from": ["play", "play_cursor"], "to": "不变"},
    {"goal": "点已知固定按钮", "say": "hit <地标名>", "how": "hit 地标名（名字见 ui 或 commands.md 地标表：play / file_save / pause_editmap / monitor_bug …）", "from": ["any"], "to": "看地标"},
    {"goal": "新建/换成一份新脚本", "say": "新建脚本 / 换一份脚本 / 写新脚本", "how": "自己写好 .lua（母本 scripts/examples/template.lua，OnStart 里 print 一个 ASCII 标记）→ ask 帮我改一下代码 <lua> 看到 <标记>（全流程）", "from": ["any"], "to": "play（调试面板开着）"},
    {"goal": "窗口最小化/被挡住时跑", "say": "最小化 / 后台 / 遮挡", "how": "不用管：do/batch 自动 唤醒→干活→缩回并把焦点还给原窗口；单命令 state/shot/see 会唤醒采样但不缩回", "from": ["any"], "to": "不变"},
    {"goal": "窗口被拉成各种形状/挪了位置", "say": "窗口变形 / 缩放 / 怪形状", "how": "不用管：设计坐标(参考 1296×759) + 锚点自动换算 k=min(客户区宽/1280, 客户区高/720)；px 锚点不缩放（CEF 菜单）", "from": ["any"], "to": "不变"},
    {"goal": "游戏卡死/没启动", "say": "重启 / launch", "how": "Stop-Process -Name minigameapp -Force → launch → 导航 进入游戏(650,545)→（大厅活动弹窗 X 1205,134）→开始游戏(795,270)→世界卡片(568,320)→编辑模式(715,555)（仅 1296×759 实测）", "from": ["any"], "to": "world / editor"},
]


def _ui_item_line(it):
    s = "    - " + it["name"]
    if it.get("at"):
        s += "  (%d,%d %s)" % (it["at"][0], it["at"][1], it["at"][2])
    if it.get("hit"):
        s += " [hit %s]" % it["hit"]
    if it.get("desc"):
        s += "：" + it["desc"]
    return s


def _print_ui_tree(st, show_goals=True):
    node = UI_TREE.get(st)
    if not node:
        print("没有这个界面的地图: %r（可用: %s）" % (st, " ".join(UI_TREE)))
        return
    print("== %s · %s ==" % (st, node["title"]))
    print(node["summary"])
    for rg in node.get("regions", []):
        print("  [%s]" % rg["name"])
        for it in rg["items"]:
            print(_ui_item_line(it))
    if show_goals:
        gs = [g for g in GOAL_MAP if st in g["from"] or "any" in g["from"]]
        print("  这个界面能达成的目标（不用读屏，先查这里；细节 what <目标>）:")
        for gg in gs:
            print("    → %s | 说法: %s | 做法: %s" % (gg["goal"], gg.get("say", ""), gg["how"]))


def _ui_state_norm(s):
    return s if s in UI_TREE else (sorted(STATE_ALIASES.get(s, set()))[0] if s in STATE_ALIASES else s)


def cmd_ui(args):
    """ui [状态]：界面层级地图（当前状态或指定状态有哪些区域/元素/可达成目标），纯本地知识 0 秒。"""
    if getattr(args, "state", None):
        st = _ui_state_norm(args.state)
    else:
        st = state_simple()
        print("当前界面: %s (%s)" % (st, STATE_DESC.get(st, st)))
    _print_ui_tree(st)


def _match_goals(q):
    """目标关键词匹配：命中目标名 +3，命中说法 +2，命中做法 +1；按分降序返回 [(score, goal)]。"""
    kws = [k for k in re.split(r"[\s，,。；;]+", q.strip().lower()) if k]
    if not kws:
        return []
    scored = []
    for gg in GOAL_MAP:
        gl, say, how = gg["goal"].lower(), gg.get("say", "").lower(), gg["how"].lower()
        sc = 0
        for k in kws:
            if k in gl:
                sc += 3
            elif k in say:
                sc += 2
            elif k in how:
                sc += 1
        if sc:
            scored.append((sc, gg))
    scored.sort(key=lambda t: -t[0])
    return scored


def cmd_what(args):
    """what <目标关键词>：查「目标 → 怎么做」（短语/地标/路径/进入什么状态）。"""
    q = " ".join(args.text).strip()
    if not q:
        for gg in GOAL_MAP:
            print("- %s | 说法: %s | 做法: %s" % (gg["goal"], gg.get("say", ""), gg["how"]))
        return
    scored = _match_goals(q)
    if not scored:
        print("目标地图里没有「%s」。全部目标:" % q)
        for gg in GOAL_MAP:
            print("- %s | 说法: %s" % (gg["goal"], gg.get("say", "")))
        sys.exit(2)
    for _sc, gg in scored[:5]:
        print("目标: %s" % gg["goal"])
        print("  说法(ask/短语): %s" % gg.get("say", ""))
        print("  做法: %s" % gg["how"])
        print("  适用状态: %s → 结果: %s" % ("/".join(gg["from"]), gg["to"]))
        print("")


def phrase_ui(args=None):
    """界面地图 / 地图 [状态]：打印界面层级 + 可达成目标（本地知识，不读屏）。"""
    if args:
        _print_ui_tree(_ui_state_norm(args[0]))
    else:
        _print_ui_tree(state_simple())


def phrase_what(args=None):
    """怎么 <目标>：查目标地图（同 what 命令）。"""
    if not args:
        for gg in GOAL_MAP:
            print("- %s | 做法: %s" % (gg["goal"], gg["how"]))
        return
    scored = _match_goals(" ".join(args))
    if not scored:
        raise PhraseError("目标地图里没有「%s」（试试 what 无参数看全部目标）" % " ".join(args))
    for _sc, gg in scored[:3]:
        print("目标: %s" % gg["goal"])
        print("  做法: %s  （适用状态: %s → %s）" % (gg["how"], "/".join(gg["from"]), gg["to"]))


def _design_from_img(cx, cy, g, k=None):
    """窗口截图坐标 (cx,cy) → 设计坐标。必须与 design_to_screen 互为逆变换（v1.7.0 修正）。"""
    k = float(k or g.get("k") or 1.0)
    bx = float(g.get("bx", REF_BX))
    by = float(g.get("by", REF_BY))
    return int(round((cx - bx) / k + REF_BX)), int(round((cy - by) / k + REF_BY))


def describe_screen(print_out=True):
    """读屏：识别当前界面状态 + OCR 出画面文字(带设计坐标) + 列出当前界面可点的已知地标。返回 dict。"""
    img, g, cap = snapshot()
    st = classify(img, cap, g)
    k = g["k"] or 1.0
    texts = []
    for ln in _ocr_boxes(img, 4):
        cx, cy = ln["x"] + ln["w"] / 2.0, ln["y"] + ln["h"] / 2.0
        dx, dy = _design_from_img(cx, cy, g, k)
        texts.append({
            "text": ln["text"],
            "dx": dx, "dy": dy,
            "sx": int(g["left"] + cx), "sy": int(g["top"] + cy),
            "w": int(round(ln["w"] / k)), "h": int(round(ln["h"] / k)),
        })
    lms = []
    for key in STATE_ELEMENTS.get(st, []):
        x, y, a = P[key]
        sx, sy = design_to_screen(x, y, a, g)
        lms.append({"key": key, "desc": ELEMENT_DESC.get(key, ""), "x": x, "y": y, "anchor": a,
                    "sx": int(sx), "sy": int(sy)})
    if print_out:
        print("状态: %s (%s) | 窗口 %dx%d k=%.3f captured=%s" % (st, STATE_DESC.get(st, st), g["w"], g["h"], k, cap))
        print("屏幕文字（OCR %d 行；设计坐标=1296x759 参考系，屏幕坐标=现在的绝对像素）:" % len(texts))
        for i, t in enumerate(texts, 1):
            print("  [%2d] 设计(%4d,%4d) 屏幕(%4d,%4d) %dx%d  %s" % (i, t["dx"], t["dy"], t["sx"], t["sy"], t["w"], t["h"], t["text"]))
        print("当前界面可点的已知地标（hit <名字> 即可点）:")
        for l in lms:
            print("  %-16s 设计(%4d,%4d) %-2s 屏幕(%4d,%4d)  %s" % (l["key"], l["x"], l["y"], l["anchor"], l["sx"], l["sy"], l["desc"]))
        if lms:
            print("  （以上任意名字都能直接 hit；文字用 `find <文字>` 或短语 `找 <文字>` 点）")
        gs = [gg for gg in GOAL_MAP if st in gg["from"] and "any" not in gg["from"]]
        if gs:
            print("此界面能达成的目标（不读屏查地图: ui / what <目标>）:")
            for gg in gs:
                print("  → %s：%s" % (gg["goal"], gg["how"]))
    return {"state": st, "texts": texts, "landmarks": lms, "g": g}


def phrase_see(args=None):
    """读屏 / 看懂：打印当前界面的文字+地标。"""
    describe_screen()


def phrase_find(args=None):
    """找 <文字>：OCR 在屏幕上找这段文字（模糊：忽略空格/全半角/大小写，子串匹配）→ 点它中心。"""
    if not args:
        raise PhraseError("找 需要文字，例如: 找 文件 / 找 保存")
    target = " ".join(args)
    img, g, _cap = snapshot()
    hits = find_text_all(target, img, g)
    if not hits:
        raise PhraseError("屏幕上没找到文字「%s」（可先用 `读屏` 看看有什么）" % target)
    h = hits[0]
    ensure_foreground()
    click_screen(h["sx"], h["sy"])
    more = "" if len(hits) == 1 else "（共 %d 处命中，点的是最上面那处）" % len(hits)
    fz = "（OCR 模糊命中 %.2f）" % h["fuzzy"] if h.get("fuzzy") else ""
    print("  → 点文字「%s」: 设计(%d,%d) 屏幕(%d,%d)%s  行内容: %s%s" % (target, h["dx"], h["dy"], h["sx"], h["sy"], fz, h["text"], more))


def _extract_lua_path(text):
    m = re.search(r'"([^"]+\.lua)"|“([^”]+\.lua)”|「([^」]+\.lua)」', text, re.I)
    if m:
        return next(g for g in m.groups() if g)
    m = re.search(r'(?:[A-Za-z]:[\\/])?[^\s，,。；;：:]+\.lua', text, re.I)
    return m.group(0) if m else None


def _extract_expect(text):
    """从「看到 MWCTL-OK / 打印 XXX / 有 XXX」里提取要等的日志文本。"""
    m = re.search(r'(?:看到|出现|包含|打印|输出|有)\s*[「“"\'‘]?([A-Za-z0-9_\-]{3,})', text)
    if m:
        tok = m.group(1)
        if not tok.lower().endswith(".lua"):
            return tok
    return None


def _q(arg):
    return '"%s"' % arg if (" " in arg) else arg


def _is_edit_code(flat):
    return ("代码" in flat or "脚本" in flat) and any(k in flat for k in ("改", "换", "更新", "写", "修", "替换"))


def plan_request(text):
    """自然语言需求 → (理解说明列表, 短语列表)；听不懂返回 (None, 听不懂的那句)。
    支持「然后/接着/最后/，/；」拆多句。"""
    path = _extract_lua_path(text)
    expect = _extract_expect(text)
    clauses = [c.strip() for c in re.split(r"[，,；;。]|然后|接着|之后|最后|并且|顺便|另外", text) if c.strip()]
    if not clauses:
        return None, text
    st = None
    plan, notes = [], []

    def cur_state():
        nonlocal st
        if st is None:
            st = state_simple()
        return st

    for c in clauses:
        flat = re.sub(r"\s+", "", c).lower()
        if _is_edit_code(flat):
            if path:
                plan.append("跑脚本 %s%s" % (_q(path), (" " + expect) if expect else ""))
                notes.append("改代码→导入 %s → 保存 → 试玩 → 看日志%s" % (os.path.basename(path), (" → 等日志 " + expect) if expect else ""))
            else:
                plan.append("打开脚本")
                notes.append("改代码→打开脚本编辑器（没给 .lua 路径）")
        elif any(k in flat for k in ("关面板", "关闭面板", "关掉面板", "关掉调试", "关调试", "收起面板", "关掉日志", "关日志")):
            plan.append("关面板"); notes.append("关调试面板")
        elif any(k in flat for k in ("退出", "回地图", "编辑地图", "停止试玩", "结束试玩", "不玩了")):
            plan.append("退出试玩"); notes.append("退出试玩回世界编辑视图")
        elif "保存" in flat:
            plan.append("保存"); notes.append("保存脚本")
        elif any(k in flat for k in ("日志", "调试面板")):
            if cur_state() == "debug":
                plan.append("读日志"); notes.append("读日志(面板已开着)")
            else:
                plan.append("看日志"); notes.append("打开调试面板看日志")
        elif any(k in flat for k in ("返回", "回到世界", "回世界")):
            plan.append("返回"); notes.append("返回世界编辑视图")
        elif any(k in flat for k in ("跑", "运行", "测试", "重跑", "试试", "试一下", "试下")):
            if path:
                plan.append("跑脚本 %s%s" % (_q(path), (" " + expect) if expect else ""))
                notes.append("跑脚本 %s%s" % (os.path.basename(path), (" → 等日志 " + expect) if expect else ""))
            elif cur_state() == "editor":
                plan.append("重跑%s" % ((" " + expect) if expect else "")); notes.append("重跑（保存→试玩→看日志）")
            else:
                plan.append("试玩"); plan.append("看日志")
                if expect:
                    plan.append("等日志 %s 20" % expect)
                notes.append("试玩 → 看日志%s" % (" → 等日志 " + expect if expect else ""))
        elif "进入游戏" in flat:
            plan.append("进入游戏"); notes.append("主菜单点「进入游戏」到大厅")
        elif "开始游戏" in flat:
            plan.append("开始游戏"); notes.append("大厅点「开始游戏」到世界列表")
        elif any(k in flat for k in ("打开脚本", "打开代码", "代码界面", "脚本界面", "脚本编辑器", "打开编辑器", "代码框", "脚本框")):
            plan.append("打开脚本"); notes.append("打开脚本编辑器")
        elif "试玩" in flat or "开始测试" in flat:
            plan.append("试玩"); notes.append("开始试玩")
        elif any(k in flat for k in ("状态", "在哪", "什么界面", "什么情况")):
            plan.append("状态"); notes.append("看当前界面状态")
        elif any(k in flat for k in ("读屏", "屏幕上有什么", "看懂", "看看屏幕", "识别屏幕", "屏幕")):
            plan.append("读屏"); notes.append("读屏（OCR 屏幕文字+地标）")
        elif "光标" in flat:
            plan.append("切光标"); notes.append("切到光标模式")
        else:
            return None, c
    return plan, notes


def phrase_ask(args=None):
    """做 <自然语言>：模糊需求 → 自动匹配成短语并执行。如: 做 帮我改一下代码 C:\\my.lua 看到 MWCTL-OK"""
    if not args:
        raise PhraseError("做 需要一句话，如: 做 打开代码界面 / 做 帮我改一下代码 C:\\a.lua")
    text = " ".join(args)
    plan, notes = plan_request(text)
    if not plan:
        raise PhraseError("没听懂「%s」（能听懂: 改代码/打开脚本/跑一下/看日志/退出试玩/保存/关面板/状态/读屏/试玩/返回/切光标…）" % notes)
    print("  → 理解为: " + "；".join(notes))
    rc = _run_sentences(plan)
    if rc == 1:
        raise PhraseError("按理解执行时某步失败（计划: %s）" % " → ".join(plan))
    if rc != 0:
        raise PhraseError("计划里的短语不认识: %s" % " → ".join(plan))


def phrase_edit_code(args=None):
    """改代码 [lua] [期待文本]：给了 lua = 跑脚本 那套（导入→保存→试玩→看日志[→等日志]）；没给 = 打开脚本编辑器。"""
    if args and args[0]:
        phrase_run(args)
    else:
        phrase_open_script()


# ---------------- 鼠标 ----------------
# v5 鼠标礼让（不抢用户的鼠标）：游戏只认系统级 SendInput（PostMessage 鼠标消息实测无效，CEF 也只吃 SendInput），
# 所以点击必须真的移动光标；但我们做到「借一下马上还 + 你在用就等」：
#   * 点击/拖动/滚轮：先看用户有没有在动鼠标 → 等光标停稳(idle) → 移过去操作 → 立刻把光标放回原处；
#   * 一条命令结束（main finally）：光标还回用户位置 + 把前台窗口还给用户原来的窗口（focus/launch 除外）；
#   * 环境变量 MWCTL_YIELD=0 可关掉礼让（默认开）。
_ETIQUETTE_ON = os.environ.get("MWCTL_YIELD", "1").lower() not in ("0", "off", "false", "no")
_YIELD_IDLE = float(os.environ.get("MWCTL_YIELD_IDLE", "0.35"))
_YIELD_MAX = float(os.environ.get("MWCTL_YIELD_MAX", "6"))
_LAST_AUTO_POS = None      # 我们最后一次把光标放到的位置（拿来判断用户是不是自己动了鼠标）
_USER_CURSOR = None        # 用户的光标位置（借走之前）
_ORIG_FG = None            # 我们切前台之前，用户的前台窗口


def _set_auto_pos(p=None):
    global _LAST_AUTO_POS
    _LAST_AUTO_POS = tuple(p) if p is not None else cursor_pos()


def _yield_to_user():
    """发现用户自己动了鼠标（光标不在我们上次放的位置）→ 等他停手（光标 idle 秒没动）再动。"""
    if not _ETIQUETTE_ON:
        return
    global _LAST_AUTO_POS
    cur = cursor_pos()
    if _LAST_AUTO_POS is None:
        _LAST_AUTO_POS = cur
        return
    if abs(cur[0] - _LAST_AUTO_POS[0]) <= 4 and abs(cur[1] - _LAST_AUTO_POS[1]) <= 4:
        return
    t0 = time.time()
    still = time.time()
    last = cur
    while time.time() - t0 < _YIELD_MAX:
        time.sleep(0.05)
        c = cursor_pos()
        if abs(c[0] - last[0]) > 1 or abs(c[1] - last[1]) > 1:
            last = c
            still = time.time()
        elif time.time() - still >= _YIELD_IDLE:
            break
    _set_auto_pos()


def _restore_cursor(keep=None):
    """把光标放回用户的位置（keep 没给就用命令开始时的位置）。"""
    if not _ETIQUETTE_ON:
        return
    p = keep if keep is not None else _USER_CURSOR
    if p is None:
        return
    if cursor_pos() != (int(p[0]), int(p[1])):
        user32.SetCursorPos(int(p[0]), int(p[1]))
    _set_auto_pos()


def restore_user_env(keep_foreground=False):
    """命令收尾：光标还给用户 + 前台窗口还给用户（若被我们切走过；keep_foreground=用户就是要游戏在前台）。"""
    global _ORIG_FG
    _restore_cursor()
    if not keep_foreground and _ORIG_FG and user32.IsWindow(_ORIG_FG) and user32.GetForegroundWindow() != _ORIG_FG:
        try:
            user32.SetForegroundWindow(_ORIG_FG)
        except Exception:
            pass
    _ORIG_FG = None


def _borrow_cursor():
    """借光标前：先礼让，再记下用户光标位置（捕获态/关闭礼让 时不还）。返回 keep 或 None。"""
    _yield_to_user()
    if not _ETIQUETTE_ON or is_captured():
        return None
    return cursor_pos()


def move_abs(sx, sy):
    user32.SetCursorPos(int(sx), int(sy))
    _set_auto_pos()


def click_screen(sx, sy, button="left", n=1, delay=0.09):
    keep = _borrow_cursor()
    try:
        move_abs(sx, sy)
        time.sleep(0.06)
        down, up = (ME_LDOWN, ME_LUP) if button == "left" else (ME_RDOWN, ME_RUP)
        for _ in range(n):
            _mouse(down)
            time.sleep(0.04)
            _mouse(up)
            time.sleep(delay)
    finally:
        if keep is not None:
            _restore_cursor(keep)


def abs_click_screen(sx, sy, button="left"):
    """把 绝对移动+按下+抬起 塞进同一批 SendInput（应对游戏每帧把光标拉回中心的情况）。"""
    keep = _borrow_cursor()
    sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    ax = int(round(sx * 65535 / (sw - 1)))
    ay = int(round(sy * 65535 / (sh - 1)))
    down, up = (ME_LDOWN, ME_LUP) if button == "left" else (ME_RDOWN, ME_RUP)
    arr = (INPUT * 3)()
    arr[0].type = INPUT_MOUSE
    arr[0].u = _U(MOUSEINPUT(ax, ay, 0, ME_MOVE | ME_ABS, 0, 0))
    arr[1].type = INPUT_MOUSE
    arr[1].u = _U(MOUSEINPUT(0, 0, 0, down, 0, 0))
    arr[2].type = INPUT_MOUSE
    arr[2].u = _U(MOUSEINPUT(0, 0, 0, up, 0, 0))
    n = user32.SendInput(3, arr, ctypes.sizeof(INPUT))
    if keep is not None:
        _restore_cursor(keep)
    return n


def rel_move(dx, dy, steps=1):
    steps = max(1, int(steps))
    for _ in range(steps):
        _mouse(ME_MOVE, dx=int(round(dx / steps)), dy=int(round(dy / steps)))
        time.sleep(0.02)
    _set_auto_pos()   # 相对移动是故意的（转头/视角），不还原


def drag_screen(x1, y1, x2, y2, dur=0.35, button="left"):
    keep = _borrow_cursor()
    try:
        move_abs(x1, y1)
        time.sleep(0.08)
        down, up = (ME_LDOWN, ME_LUP) if button == "left" else (ME_RDOWN, ME_RUP)
        _mouse(down)
        n = max(8, int(dur * 60))
        for i in range(1, n + 1):
            t = i / n
            move_abs(round(x1 + (x2 - x1) * t), round(y1 + (y2 - y1) * t))
            time.sleep(dur / n)
        time.sleep(0.05)
        _mouse(up)
    finally:
        if keep is not None:
            _restore_cursor(keep)


def scroll_screen(sx, sy, notches):
    keep = _borrow_cursor()
    try:
        move_abs(sx, sy)
        time.sleep(0.05)
        _mouse(ME_WHEEL, data=int(notches * 120))
        time.sleep(0.05)
    finally:
        if keep is not None:
            _restore_cursor(keep)


# ---------------- 键盘 ----------------
VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11, "alt": 0x12,
    "pause": 0x13, "capslock": 0x14, "esc": 0x1B, "space": 0x20, "pageup": 0x21, "pagedown": 0x22,
    "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "insert": 0x2D, "delete": 0x2E, "win": 0x5B, "apps": 0x5D,
    "numlock": 0x90, "scrolllock": 0x91,
    "lshift": 0xA0, "rshift": 0xA1, "lctrl": 0xA2, "rctrl": 0xA3, "lalt": 0xA4, "ralt": 0xA5,
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
    "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
}
for _i in range(1, 13):
    VK["f%d" % _i] = 0x6F + _i
# P1-5：与 vdesk.py _vk 对齐（反引号切光标/捕获态；vdesk key 也接受 backquote / ` / 0xC0）
VK.update({"backquote": 0xC0, "backtick": 0xC0, "grave": 0xC0, "tilde": 0xC0})
EXT_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5D, 0x90, 0xA3, 0xA5}


def vk_of(k):
    k = str(k).strip().lower()
    if k in VK:
        return VK[k]
    if len(k) == 1:
        return ord(k.upper())
    try:
        if k.startswith("0x"):
            return int(k, 16)
        if k.isdigit():
            return int(k)
    except ValueError:
        pass
    raise SystemExit("[mwctl] 不认识的按键: %r" % k)


def _key(vk, up=False, scan=None):
    if scan is not None:  # Unicode 文字注入
        flags = KF_UNICODE | (KF_UP if up else 0)
        _send(INPUT(type=INPUT_KEYBOARD, u=_U(ki=KEYBDINPUT(0, scan, flags, 0, 0))))
    else:
        sc = user32.MapVirtualKeyW(vk, 0) & 0xFF  # 带上扫描码：部分游戏只认扫描码
        flags = (KF_EXT if vk in EXT_VKS else 0) | (KF_UP if up else 0)
        _send(INPUT(type=INPUT_KEYBOARD, u=_U(ki=KEYBDINPUT(vk, sc, flags, 0, 0))))


def tap(key, hold=0.04, n=1, gap=0.06):
    vk = vk_of(key)
    for _ in range(int(n)):
        _key(vk)
        time.sleep(hold)
        _key(vk, up=True)
        time.sleep(gap)


def hold(key, seconds):
    vk = vk_of(key)
    _key(vk)
    time.sleep(float(seconds))
    _key(vk, up=True)


def hotkey(*keys):
    vks = [vk_of(k) for k in keys]
    for vk in vks:
        _key(vk)
        time.sleep(0.03)
    for vk in reversed(vks):
        _key(vk, up=True)
        time.sleep(0.03)


def type_text(s):
    data = str(s).encode("utf-16-le")
    for i in range(0, len(data), 2):
        code = data[i] | (data[i + 1] << 8)
        _key(0, scan=code)
        time.sleep(0.012)
        _key(0, up=True, scan=code)
        time.sleep(0.012)


# ---------------- 命令 ----------------
def cmd_info(args):
    w = game_window()
    if w:
        g = geom(w["hwnd"])
        print("游戏窗口: hwnd=%s  rect=(%d,%d) %dx%d  client=%dx%d  边框=(%d,%d)" % (
            w["hwnd"], g["left"], g["top"], g["w"], g["h"], g["cw"], g["ch"], g["bx"], g["by"]))
        print("缩放系数 k=%.4f  最小化=%s" % (g["k"], g["iconic"]))
        if g["w"] != REF_W or g["h"] != REF_H:
            print("窗口尺寸: %dx%d ≠ 标准 %dx%d → 设计坐标按 k 自动换算；建议 `mwctl fixwin` 恢复标准尺寸" % (
                g["w"], g["h"], REF_W, REF_H))
        else:
            print("窗口尺寸: 标准 %dx%d（k=1，坐标不用换算）" % (REF_W, REF_H))
    else:
        print("游戏窗口: 未找到（没运行？）")
    fg = user32.GetForegroundWindow()
    t = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(fg, t, 256)
    print("前台窗口: %s (hwnd=%s)" % (t.value, fg))
    cx, cy = cursor_pos()
    clip = clip_rect()
    captured = is_captured()
    print("光标: (%d,%d)  捕获(captured): %s  clip=%s" % (cx, cy, captured, clip))
    if captured:
        print("提示: 捕获态点击会被当成视角/攻击 → 先 `mwctl cursor release`（或 click 加 --ensure-cursor）")
    try:
        si = session_status()
        print("会话: session=%s vdesk=%s vdesk_session=%s game_session=%s game_sessions=%s%s" % (
            si["session"], si["vdesk"], si["vdesk_session"] or "-", si.get("game_session") or "-",
            si["game_sessions"] or [],
            "  ⚠ 正在 Console 会话直接操作（未走 vdesk）" if si["downgraded"] else ""))
    except Exception:
        pass
    if w:
        print("光标窗口相对坐标: (%d,%d)" % (cx - w["left"], cy - w["top"]))
        if not g["iconic"]:
            try:
                st = classify(_grab_window_image(g), captured, g)
                print("界面状态: %s (%s)" % (st, STATE_DESC.get(st, st)))
            except MemoryError:
                # P1-2（v1.3.0）：大厅/高画质场景截图可能 MemoryError → 不再裸抛/只打空括号，基础信息已输出
                print("界面状态: 识别失败（内存不足 MemoryError —— 大厅/高画质场景常见；以上基础信息已输出，可忽略界面状态）")
            except Exception as e:
                print("界面状态: 识别失败 (%s)" % e)
    # v1.8.0：user_hint 通过 runlog.status_info 取「当前轮」的元数据（round/ts）；
    # 上一轮遗留的 user_hint.txt 不再跨轮显示（runlog.new_round 会归档清理，status_info 也只认当前轮）。
    try:
        _rl = _load_runlog()
        if _rl is not None:
            _ri = _rl.status_info()
            if _ri.get("user_hint") and _ri.get("hint_current", True):
                print("用户手动提示(user_hint, round=%s, ts=%s): %s" % (
                    _ri.get("hint_round_id") or _ri.get("round") or "-",
                    _ri.get("hint_ts") or "-", str(_ri.get("user_hint"))[:200]))
            if _ri.get("round"):
                print("运行档案: %s | 阶段 %s | 判定 [%s] %s" % (
                    _ri.get("round"), _ri.get("phase") or "-", _ri.get("judge"), _ri.get("judge_text") or ""))
    except Exception:
        pass


def _task_procs(name):
    """tasklist 查某映像名的进程（pid/session）。不依赖 psutil。"""
    out = []
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq %s" % name, "/FO", "CSV", "/NH"],
                           capture_output=True, timeout=8)
        txt = r.stdout.decode("mbcs", errors="replace") if r.stdout else ""
        for line in txt.splitlines():
            parts = [x.strip().strip('"') for x in line.split('","')]
            if len(parts) >= 4 and name.lower() in parts[0].lower():
                out.append({"name": parts[0], "pid": parts[1], "session": parts[2], "sid": parts[3]})
    except Exception:
        pass
    return out


def _launch_procs():
    return _task_procs("MiniGameApp.exe") + _task_procs("MicroMiniNew.exe")


def _procs_brief():
    ps = _launch_procs()
    if not ps:
        return "（没有 MiniGameApp / MicroMiniNew 进程）"
    return ", ".join("%s(pid=%s,sid=%s)" % (p["name"], p["pid"], p["sid"]) for p in ps)


def _cleanup_launch_residue():
    """P1-1（v1.3.0）：超时后清理残留的无窗口 MicroMiniNew.exe（启动器/更新器进程挂着但不给窗口）。不动 MiniGameApp（真实游戏进程）。"""
    killed = []
    for p in _task_procs("MicroMiniNew.exe"):
        try:
            r = subprocess.run(["taskkill", "/PID", str(p["pid"]), "/F"], capture_output=True, timeout=8)
            if r.returncode == 0:
                killed.append(str(p["pid"]))
        except Exception:
            pass
    if killed:
        print("已清理残留 MicroMiniNew.exe（pid=%s）" % ",".join(killed))
    else:
        print("没有可清理的 MicroMiniNew.exe 残留进程")


def cmd_launch(args):
    if game_window():
        print("游戏窗口已在：", "跳过启动")
        return
    # P0-3（v1.3.0）：启用「必须走 vdesk」时，拒绝在当前 Console 会话直接启动游戏（会抢焦点 + 把游戏开到 session 1）
    if _require_vdesk():
        try:
            si = session_status()
        except Exception:
            si = None
        if not (si and (si.get("vdesk") or si.get("game_in_vdesk"))):
            print("[mwctl] 已启用「必须走 vdesk」：拒绝在当前会话（session %s）直接启动游戏 —— "
                  "会把游戏开到 Console 桌面并抢焦点。\n"
                  "        请先 vdesk.py start，再用 vdesk.py mwctl launch（在子会话里启动）。"
                  % (si.get("session") if si else "?"))
            sys.exit(1)
    exe, d = game_launch_paths()
    if not exe or not os.path.isfile(exe):
        print('找不到游戏启动器：设环境变量 MWCE_GAME_DIR，或在 <PKG>/config.local.json 写 "game_dir"'
              '（该目录里要有 MicroMiniNew.exe，形如 ...\\miniworldLauncher）')
        return
    timeout = getattr(args, "timeout", None)
    if timeout is None:
        try:
            timeout = float(os.environ.get("MWCTL_LAUNCH_TIMEOUT") or 120)
        except Exception:
            timeout = 120.0
    no_wait = bool(getattr(args, "no_wait", False))
    p = subprocess.Popen([exe], cwd=d)
    print("已启动:", exe)
    if no_wait:
        return
    # P1-1（v1.3.0）：轮询 WinPlayer 窗口就绪（不再启动完就撒手）；超时打印进程状态并清理无窗口残留
    t0 = time.time()
    last_note = t0
    while time.time() - t0 < timeout:
        w = game_window()
        if w:
            print("游戏窗口就绪（%.1fs）: %s hwnd=%s" % (time.time() - t0, w.get("title"), w.get("hwnd")))
            return
        if time.time() - last_note >= 10:
            print("  ...等游戏窗口（%.0fs）: %s" % (time.time() - t0, _procs_brief()))
            sys.stdout.flush()
            last_note = time.time()
        time.sleep(0.5)
    print("等待游戏窗口超时（%.0fs）—— 可能卡在「正在为您更新游戏资源」/启动器弹窗/未登录。进程状态: %s"
          % (timeout, _procs_brief()))
    _cleanup_launch_residue()
    sys.exit(4)


def cmd_focus(args):
    w = need_window()
    ok = focus_window(w["hwnd"])
    print("已切前台:", ok)


def cmd_ensure_play(args):
    """v1.5.0：自动 focus → 关掉可关闭覆盖层（pause/debug/confirm/menu）→ 循环按 ` 直到 captured=true。
    退出码：0=成功进入捕获态；2=当前不在试玩阶段（editor/world/...）；3=已聚焦但仍进不了准星捕获态。"""
    w = need_window()
    hwnd = w["hwnd"]
    timeout = float(getattr(args, "timeout", 15.0) or 15.0)
    max_toggles = max(1, int(getattr(args, "retries", 4) or 4))
    t0 = time.time()
    attempts = 0

    def _fg():
        return user32.GetForegroundWindow() == hwnd

    def _focus_if_needed():
        if not _fg():
            ensure_foreground()
            time.sleep(0.2)

    _focus_if_needed()
    while time.time() - t0 < timeout:
        _focus_if_needed()
        st = state_simple()
        if st in ("editor", "world", "world_captured"):
            print("ensure-play: FAIL 当前不在试玩阶段（state=%s）；先在编辑器点「试玩」再跑" % STATE_DESC.get(st, st))
            sys.exit(2)
        if st == "menu":
            _close_menu()
            time.sleep(0.25)
            continue
        if st == "confirm":
            _click_key("confirm_ok", 0.2)
            time.sleep(0.25)
            continue
        if st in ("pause", "debug"):
            # 暂停卡片/调试面板：Esc 关掉回到 play_cursor
            post_key(hwnd, vk_of("esc"), 0.05)
            time.sleep(0.3)
            continue
        if st in ("loading", "main_menu", "unknown"):
            time.sleep(0.25)
            continue
        if st in ("play", "play_cursor"):
            if is_captured():
                print("ensure-play: ok state=%s captured=True (%.2fs)" % (state_simple(), time.time() - t0))
                return
            if attempts >= max_toggles:
                break
            attempts += 1
            # 先 SendInput tap（正常路径），不行再用 PostMessage（部分捕获态只吃消息）
            if _fg():
                tap("`")
            else:
                ensure_foreground()
                post_key(hwnd, vk_of("`"), 0.05)
            time.sleep(0.25)
            if not is_captured():
                post_key(hwnd, vk_of("`"), 0.05)
                time.sleep(0.25)
            if is_captured():
                print("ensure-play: ok state=%s captured=True attempts=%d (%.2fs)"
                      % (state_simple(), attempts, time.time() - t0))
                return
            continue
        time.sleep(0.2)
    st = state_simple()
    if st not in ("play", "play_cursor"):
        print("ensure-play: FAIL 超时仍不在试玩阶段（state=%s）" % STATE_DESC.get(st, st))
        sys.exit(2)
    print("ensure-play: FAIL 已聚焦并清理可关闭覆盖层，但尝试 %d 次 ` 仍未进入准星捕获态（state=%s captured=%s）；"
          "若有自定义 UI 残留，可先 modgen run --fresh-ui 或用 modgen ui test-open --close --uiid <id>"
          % (attempts, st, is_captured()))
    sys.exit(3)


def fix_window_to_ref(hwnd=None, w=REF_W, h=REF_H):
    """把游戏窗口恢复成参考尺寸 1296x759（保持左上角；跑到屏幕外就拉回来）。返回 (before, after, moved)。"""
    if hwnd is None:
        hwnd = need_window()["hwnd"]
    g0 = geom(hwnd)
    before = (g0["left"], g0["top"], g0["w"], g0["h"])
    moved = False
    if g0["w"] != w or g0["h"] != h:
        if g0["iconic"]:
            ensure_awake()
        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        left, top = g0["left"], g0["top"]
        if left < 0 or left + w > sw:
            left = max(0, (sw - w) // 2)
        if top < 0 or top + h > sh:
            top = max(0, (sh - h) // 2)
        # SWP_NOZORDER=0x0004 | SWP_NOACTIVATE=0x0010 → 不抢焦点不改 z 序
        moved = bool(user32.SetWindowPos(hwnd, 0, int(left), int(top), int(w), int(h), 0x0004 | 0x0010))
        time.sleep(0.35)
    g1 = geom(hwnd)
    return before, (g1["left"], g1["top"], g1["w"], g1["h"]), moved


def cmd_fixwin(args):
    """P2-13：窗口被莫名缩小（1296x759 → 664x542 …）会把设计坐标全弄歪 → 一键恢复标准尺寸。"""
    w = need_window()
    ww = getattr(args, "width", None) or REF_W
    hh = getattr(args, "height", None) or REF_H
    before, after, moved = fix_window_to_ref(w["hwnd"], ww, hh)
    print("窗口尺寸: (%d,%d) %dx%d → (%d,%d) %dx%d%s" % (
        before[0], before[1], before[2], before[3], after[0], after[1], after[2], after[3],
        "" if moved else ("（本来就是标准尺寸）" if (before[2], before[3]) == (after[2], after[3]) else "（没改成功？）")))


def cmd_cursor(args):
    """P1-8：光标态管理。`mwctl cursor release` = 按 ` 把「捕获/准星」切回光标模式（UI 按钮才点得到）。"""
    act = getattr(args, "action", None) or "status"
    cap0 = is_captured()
    if act == "release":
        _to_cursor_mode()
        cap1 = is_captured()
        print("cursor release: captured=%s -> %s%s" % (
            cap0, cap1, "" if not cap1 else "（没解除？试试 mwctl postkey ` 或手动按 ` 键）"))
        if cap1:
            sys.exit(3)
    else:
        print("captured=%s  (释放光标: mwctl cursor release)" % cap0)


def cmd_shot(args):
    if args.full:
        img = ImageGrab.grab()
    elif args.screen:
        w = need_window()
        img = ImageGrab.grab(bbox=(w["left"], w["top"], w["left"] + w["width"], w["top"] + w["height"]))
    else:
        img = capture_window()
    if args.crop:
        x1, y1, x2, y2 = args.crop
        img = img.crop((int(x1), int(y1), int(x2), int(y2)))
    path = os.path.abspath(args.file)
    img.save(path)
    print("saved %s %dx%d" % (path, img.width, img.height))


def _resolve_xy(args):
    """click/move/drag/scroll 的坐标解析：--norm 走千分比，否则设计坐标+锚点。"""
    if getattr(args, "norm", False):
        w = need_window()
        return to_screen(w, args.x, args.y, True)
    anchor = getattr(args, "anchor", "lt")
    if geom()["iconic"]:
        ensure_awake()
    return design_to_screen(args.x, args.y, anchor)


def cmd_click(args):
    # P1-5：--interact = 捕获态右键交互（等价 --right --allow-captured）
    if getattr(args, "interact", False):
        args.right = True
        args.allow_captured = True
    # P1-8/9：「捕获/准星」态下点击会被游戏当成视角/攻击 → 坐标点不到 UI，还静默把视角拖歪。
    if is_captured() and not getattr(args, "allow_captured", False):
        if getattr(args, "ensure_cursor", False):
            _to_cursor_mode()
            print("cursor released (captured was True)")
        else:
            sys.stderr.write(
                "[mwctl] 拒绝点击：鼠标正处于「捕获/准星」态（captured=true）—— 此时左键=攻击/交互（如 PlayerClickBlock）、\n"
                "        右键=使用/交互方块，都点不到 2D UI。先释放光标：mwctl cursor release（等价于按 ` 键）再重试；\n"
                "        或直接加 --ensure-cursor 自动释放；确实要在捕获态点（游戏内操作）加 --allow-captured，\n"
                "        或加 --interact（= --right --allow-captured，捕获态右键交互）。\n")
            sys.exit(2)
    sx, sy = _resolve_xy(args)
    button = "right" if args.right else "left"
    if args.atomic:
        n = abs_click_screen(sx, sy, button)
        print("atomic click (%d,%d) sent=%d" % (sx, sy, n))
    else:
        click_screen(sx, sy, button, 2 if args.double else 1)
        print("click (%s,%s) anchor=%s -> screen (%d,%d)" % (args.x, args.y, getattr(args, "anchor", "lt"), sx, sy))


def cmd_move(args):
    sx, sy = _resolve_xy(args)
    move_abs(sx, sy)
    print("move -> screen (%d,%d)" % (sx, sy))


def cmd_drag(args):
    if getattr(args, "norm", False):
        w = need_window()
        x1, y1 = to_screen(w, args.x1, args.y1, True)
        x2, y2 = to_screen(w, args.x2, args.y2, True)
    else:
        if geom()["iconic"]:
            ensure_awake()
        a = getattr(args, "anchor", "lt")
        x1, y1 = design_to_screen(args.x1, args.y1, a)
        x2, y2 = design_to_screen(args.x2, args.y2, a)
    drag_screen(x1, y1, x2, y2, args.dur)
    print("drag (%d,%d) -> (%d,%d)" % (x1, y1, x2, y2))


def cmd_scroll(args):
    sx, sy = _resolve_xy(args)
    scroll_screen(sx, sy, args.notches)
    print("scroll", args.notches, "at", (sx, sy))


def cmd_key(args):
    tap(args.key, n=args.times)
    print("key", args.key, "x", args.times)


def cmd_hold(args):
    hold(args.key, args.seconds)
    print("hold", args.key, args.seconds, "s")


def cmd_hotkey(args):
    hotkey(*args.keys)
    print("hotkey", "+".join(args.keys))


def cmd_type(args):
    type_text(args.text)
    print("typed", len(args.text), "chars")


def cmd_relmove(args):
    rel_move(args.dx, args.dy, args.steps)
    print("relmove", args.dx, args.dy, "steps", args.steps)


def post_key(hwnd, vk, hold=0.06):
    """用 PostMessage 发 WM_KEYDOWN/WM_KEYUP：试玩(准星/鼠标捕获)模式下 SendInput 失效时用这个。"""
    sc = user32.MapVirtualKeyW(vk, 0) & 0xFF
    ext = 1 if vk in EXT_VKS else 0
    lp_down = 1 | (sc << 16) | (ext << 24)
    lp_up = lp_down | (1 << 30) | (1 << 31)
    user32.PostMessageW(hwnd, 0x0100, vk, lp_down)
    time.sleep(hold)
    user32.PostMessageW(hwnd, 0x0101, vk, lp_up)


def cmd_postkey(args):
    w = need_window()
    vk = vk_of(args.key)
    for _ in range(args.times):
        post_key(w["hwnd"], vk, args.hold)
        time.sleep(0.05)
    print("postkey", args.key, "x", args.times)


# ---------------- 文件对话框（编辑器「文件→打开」用） ----------------
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]


def _child_windows(h):
    out = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(c, l):
        out.append(c)
        return True

    user32.EnumChildWindows(h, proto(cb), 0)
    return out


def _win_text(h):
    b = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(h, b, 512)
    return b.value


def _win_cls(h):
    b = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(h, b, 128)
    return b.value


def find_open_dialog(timeout=6.0):
    """找资源管理器风格的「打开」文件对话框（#32770，标题 打开/Open）"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        for w in list_windows():
            if w["cls"] == "#32770" and w["title"] in ("打开", "Open") and w["width"] > 200:
                return w["hwnd"]
        time.sleep(0.1)
    return None


def dlg_fill_and_accept(dlg, path):
    """WM_SETTEXT 填文件名 + BM_CLICK 点打开按钮。成功返回 True。"""
    edit = btn = None
    for c in _child_windows(dlg):
        cls = _win_cls(c)
        if cls == "Edit" and user32.IsWindowVisible(c):
            edit = c
        elif cls == "Button" and user32.IsWindowVisible(c) and ("打开" in _win_text(c) or "Open" in _win_text(c)):
            btn = c
    if not edit or not btn:
        return False
    buf = ctypes.create_unicode_buffer(path)
    user32.SendMessageW(edit, 0x000C, 0, ctypes.addressof(buf))  # WM_SETTEXT
    time.sleep(0.15)
    user32.PostMessageW(btn, 0x00F5, 0, 0)  # BM_CLICK
    return True


def cmd_dlgopen(args):
    dlg = find_open_dialog(args.timeout)
    if not dlg:
        sys.exit("[mwctl] 没找到「打开」文件对话框（先在编辑器里点 文件→打开）")
    if not dlg_fill_and_accept(dlg, os.path.abspath(args.path)):
        sys.exit("[mwctl] 对话框控件不匹配：没找到文件名 Edit 或「打开」按钮")
    print("dlgopen ok:", args.path)


def cmd_sleep(args):
    time.sleep(args.seconds)


# ---------------- 地标表（设计坐标 1296x759 参考系 + 锚点） ----------------
# 锚点两字母 = 横(l左/c中/r右) + 纵(t上/c中/b下)；"px" = 固定像素不缩放(CEF 编辑器)
P = {
    "toolbox":         (741, 100, "lt"),   # 世界编辑视图·顶栏·工具箱（完整工具栏布局）
    "toolbox_script":  (919, 110, "lt"),   # 工具箱下拉·脚本（完整布局）
    "toolbox_shop":    (824, 110, "lt"),   # 工具箱下拉·商店设置（完整布局）
    "toolbox_simple":        (287, 92, "lt"),    # 世界编辑视图·简易布局·左上角工具箱（触发器/?/工具箱 三图标）
    "toolbox_script_simple": (462, 125, "lt"),   # 简易布局·工具箱下拉·脚本
    "toolbox_shop_simple":   (372, 130, "lt"),   # 简易布局·工具箱下拉·商店设置
    "file_menu":       (200, 52, "px"),    # 脚本编辑器·文件
    "file_open":       (218, 72, "px"),    # 文件菜单·打开
    "file_save":       (218, 108, "px"),   # 文件菜单·保存
    "editor_back":     (108, 90, "px"),    # 脚本编辑器·返回箭头
    "confirm_ok":      (481, 506, "cc"),   # 「未保存文本，继续导入将会覆盖」确定
    "confirm_cancel":  (818, 506, "cc"),   # 取消
    "play":            (101, 669, "lb"),   # 世界编辑视图·左下 ▶ 试玩
    "monitor_bug":     (1026, 75, "rt"),   # 试玩中·右上监控机器人图标（右锚+上锚，1500x520 实测验证）
    "pause_editmap":   (918, 452, "rt"),   # 暂停卡片·编辑地图（面板右上锚定；4 种形状实测 917~920, 451~453）
    "pause_modmanage": (1040, 452, "rt"),  # 暂停卡片·模组管理（同面板，1040, 451.5）
    "debug_close":     (1246, 84, "rt"),   # 调试面板·右上 ✕（4 种窗口尺寸实测一致：图像检测 bbox 中心）
    "debug_fullmon":   (1144, 84, "rt"),   # 调试面板·全量监控开关中心（4 种窗口尺寸实测一致）
}


# ---------------- 短语 / 连招（一句话多步） ----------------

class PhraseError(RuntimeError):
    """短语执行失败（cmd_do 会捕获并打印在第几步失败、退出码 1）。"""


def _wait_until(cond, timeout, interval=0.2):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            return True, time.time() - t0
        time.sleep(interval)
    return False, time.time() - t0


def _click_key(key, wait=0.0, anchor=None):
    """按地标名点击（自动换算当前窗口尺寸/形状）；不在前台会先切前台。"""
    ensure_foreground()
    x, y, a = P[key]
    sx, sy = design_to_screen(x, y, anchor or a)
    click_screen(sx, sy)
    if wait:
        time.sleep(wait)


def _clean_arg(s):
    return str(s).strip().strip('"').strip("'").strip("“”").strip("「」")


_ARG_RE = re.compile(r'"([^"]*)"|“([^”]*)”|「([^」]*)」|\'([^\']*)\'|(\S+)')


def _split_args(rest):
    """把短语后面的参数串拆成列表，支持 "带 空格 的路径" / 「带 空格 的路径」/ '...'。"""
    out = []
    for m in _ARG_RE.finditer(rest):
        for gp in m.groups():
            if gp is not None:
                out.append(gp)
                break
    return out


def _to_cursor_mode():
    """准星(捕获)模式 → 光标模式；已经是光标模式就不动。轮询到解除捕获立刻返回。"""
    if is_captured():
        post_key(need_window()["hwnd"], vk_of("`"))
        _wait_until(lambda: not is_captured(), 2.0, 0.08)


def _close_menu():
    """关掉世界编辑视图的开发者菜单（右侧浅蓝面板，Esc 开关）。"""
    post_key(need_window()["hwnd"], vk_of("esc"))
    _wait_state({"world", "world_captured"}, 1.5, 0.1)


def phrase_cursor(args=None):
    _to_cursor_mode()


def _world_layout():
    """世界编辑视图下判断工具栏布局：'full' 完整(工具箱在 741,100 白色图标) / 'simple' 简易(工具箱在 287,92)。"""
    img, g, cap = snapshot()
    tb = _patch(img, g, 741, 100, "lt")
    if tb and (sum(tb) / 3.0 >= 170) and (max(tb) - min(tb)) <= 30:
        return "full"
    return "simple"


def phrase_open_script(args=None):
    """世界编辑视图(光标模式)下：点 工具箱 → 脚本。已在编辑器则跳过；在试玩里先退出。"""
    st = state_simple()
    if st == "editor":
        print("  → 脚本编辑器已经开着，跳过")
        return
    if st in ("play", "play_cursor", "pause", "debug"):
        phrase_stop()
    elif st == "confirm":
        _click_key("confirm_ok", 0.25)
    elif st == "menu":
        _close_menu()
    _to_cursor_mode()
    t0 = time.time()
    full = _world_layout() == "full"
    tb_key = "toolbox" if full else "toolbox_simple"
    sc_key = "toolbox_script" if full else "toolbox_script_simple"
    _click_key(tb_key, 0.5)       # 工具箱 → 下拉
    _click_key(sc_key, 0.0)       # 脚本
    st2, _dt = _wait_state({"editor"}, 2.6, 0.12)
    if st2 != "editor":
        # 兜底：可能进视图前工具箱下拉本来就开着（第一下反而把它点了关掉），或第一下被吞
        # → 按 Esc 收拾干净（下拉→关下拉；没下拉→开菜单再关菜单）再走一遍
        post_key(need_window()["hwnd"], vk_of("esc"))
        time.sleep(0.3)
        if state_simple() == "menu":
            _close_menu()
        _click_key(tb_key, 0.55)
        _click_key(sc_key, 0.0)
        st2, _dt = _wait_state({"editor"}, 3.0, 0.12)
    if st2 != "editor":
        raise PhraseError("没打开脚本编辑器（当前状态: %s）" % STATE_DESC.get(state_simple(), "?"))
    time.sleep(0.3)   # CEF 页面刚出现时头 0.2~0.3s 可能还不吃点击，稳一下
    print("  → 已打开脚本编辑器（%.1fs）" % (time.time() - t0))


def phrase_import(args=None):
    """脚本编辑器里：文件 → 打开 → [原生对话框] 填路径 → [覆盖确认「确定」]"""
    if not args or not args[0]:
        raise PhraseError("需要 lua 文件路径，例如: 导入 C:\\work\\ice.lua")
    path = os.path.abspath(_clean_arg(args[0]))
    if not os.path.isfile(path):
        raise PhraseError("找不到文件: " + path)
    t0 = time.time()
    dlg = None
    for attempt in (1, 2):
        _click_key("file_menu", 0.35)     # 文件
        _click_key("file_open", 0.0)      # 打开
        dlg = find_open_dialog(2.2 if attempt == 1 else 4.0)
        if dlg:
            break
        # 没弹对话框：点一下菜单栏空白处把可能还开着的菜单收掉，再试一次
        sx, sy = design_to_screen(700, 52, "px")
        click_screen(sx, sy)
        time.sleep(0.25)
    if not dlg:
        raise PhraseError("没等到「打开」对话框（现在是不是不在脚本编辑器界面？状态: %s）" % STATE_DESC.get(state_simple(), "?"))
    if not dlg_fill_and_accept(dlg, path):
        raise PhraseError("对话框控件不匹配")
    # 编辑器里有未保存文本时会弹「继续导入将会覆盖」确认框；没有弹就直接算导入完
    st2, _dt = _wait_state({"confirm"}, 1.8, 0.08)
    if st2 == "confirm":
        _click_key("confirm_ok", 0.0)
        _wait_state({"editor"}, 2.5, 0.1)
    print("  → 已导入 %s（%.1fs）" % (path, time.time() - t0))


def _scripts_snapshot():
    """扫 %APPDATA%\\miniworddata110\\data\\*\\ugc\\scene\\logic\\components\\scripts\\*.script 的 mtime+size。"""
    base = os.path.join(os.environ.get("APPDATA", ""), "miniworddata110", "data")
    snap = {}
    try:
        entries = os.listdir(base)
    except OSError:
        return None
    for d in entries:
        p = os.path.join(base, d, "ugc", "scene", "logic", "components", "scripts")
        if not os.path.isdir(p):
            continue
        try:
            files = os.listdir(p)
        except OSError:
            continue
        for f in files:
            if f.endswith(".script"):
                fp = os.path.join(p, f)
                try:
                    stt = os.stat(fp)
                    snap[fp] = (stt.st_mtime_ns, stt.st_size)
                except OSError:
                    pass
    return snap or None


def phrase_save(args=None):
    """文件 → 保存。盯着磁盘 .script 的 mtime：一变就立刻返回（比盲等 1.2s 快且能验证真存上了）。"""
    before = _scripts_snapshot()
    t0 = time.time()
    _click_key("file_menu", 0.3)      # 文件
    _click_key("file_save", 0.0)      # 保存
    if before:
        while time.time() - t0 < 2.5:
            time.sleep(0.1)
            now = _scripts_snapshot()
            if now and now != before:
                print("  → 已保存（%.1fs 检测到 .script 文件更新）" % (time.time() - t0))
                return
        print("  → 点了保存（2.5s 内磁盘 .script 没变化：内容可能与上次完全相同，游戏就不重写文件）")
        return
    time.sleep(1.0)
    print("  → 已保存（没找到脚本目录，无法校验）")


def phrase_back(args=None):
    """脚本编辑器 → 左上角返回箭头 → 世界编辑视图（自动切回光标模式）"""
    t0 = time.time()
    _click_key("editor_back", 0.0)    # 左上角返回箭头
    st, _dt = _wait_state({"world", "world_captured", "play", "play_cursor"}, 4.0, 0.12)
    if st == "editor":
        raise PhraseError("点返回箭头后仍停在脚本编辑器")
    _to_cursor_mode()                 # 返回后默认是准星/捕获态，切回光标模式便于点 UI
    print("  → 已返回世界编辑视图·光标模式（%.1fs）" % (time.time() - t0))


def phrase_test(args=None):
    """点左下角 ▶ 试玩，等到进入试玩（captured 变 True，最多等 timeout 秒）"""
    timeout = float(args[0]) if args else 40.0
    _to_cursor_mode()                 # 必须在光标模式点 ▶
    t0 = time.time()
    _click_key("play", 0.0)           # 左下 ▶
    ok, dt = _wait_until(is_captured, timeout, 0.2)
    if not ok:
        raise PhraseError("等了 %.0f 秒还没进入试玩（当前: %s）" % (timeout, STATE_DESC.get(state_simple(), "?")))
    print("  → 已进入试玩（等了 %.1f 秒）" % (time.time() - t0))


def phrase_enter_game(args=None):
    """主菜单 → 点黄色「进入游戏」→ 到大厅。已过主菜单（大厅/世界列表/世界内）则跳过。"""
    st = state_simple()
    passed = ("world_list", "world", "world_captured", "editor", "menu", "play", "play_cursor", "pause", "debug")
    if st in passed:
        print("  → 已经过了主菜单（当前: %s），跳过「进入游戏」" % STATE_DESC.get(st, st))
        return
    if st == "loading":
        st, _dt = _wait_state({"main_menu", "world_list"} | set(passed), 25.0, 0.3)
        if st in passed:
            print("  → 加载完成后已经过了主菜单（当前: %s），跳过" % STATE_DESC.get(st, st))
            return
    if st != "main_menu":
        raise PhraseError("当前不是主菜单/大厅（%s），点不了「进入游戏」" % STATE_DESC.get(st, st))
    img, g, _cap = snapshot()
    if not _warm_yellow_btn(img, g):
        print("  → 已在大厅（没有主菜单黄色「进入游戏」按钮），跳过")
        return
    hit = _click_text_targets(["进入游戏"], timeout=0.5)
    if hit:
        print("  → 点击「进入游戏」文字 屏幕(%d,%d)" % (hit["hit"]["sx"], hit["hit"]["sy"]))
    else:
        sx, sy = design_to_screen(650, 545, "lt", g)
        ensure_foreground()
        click_screen(sx, sy)
        print("  → OCR 未命中，点击「进入游戏」设计(650,545) -> 屏幕(%d,%d)" % (sx, sy))
    t0 = time.time()
    dl = time.time() + 12.0
    while time.time() < dl:
        time.sleep(0.5)
        im2, g2, c2 = snapshot()
        s2 = classify(im2, c2, g2)
        if s2 != "main_menu" or not _warm_yellow_btn(im2, g2):
            print("  → 已离开主菜单首屏（现在: %s，%.1fs）" % (STATE_DESC.get(s2, s2), time.time() - t0))
            return
    raise PhraseError("点击「进入游戏」后 12 秒仍停在主菜单首屏")


def phrase_start_game(args=None):
    """大厅 → 点「开始游戏」→ 到世界卡片列表（world_list）。已在世界内/已在列表则跳过。"""
    st = state_simple()
    inside = ("world", "world_captured", "editor", "menu", "play", "play_cursor", "pause", "debug")
    if st == "world_list":
        print("  → 已经在世界列表（world_list），跳过「开始游戏」")
        return
    if st in inside:
        print("  → 已经在世界内（%s），跳过「开始游戏」" % STATE_DESC.get(st, st))
        return
    if st == "loading":
        st, _dt = _wait_state({"main_menu", "world_list"} | set(inside), 25.0, 0.3)
    if st == "world_list":
        print("  → 已经在世界列表（world_list），跳过")
        return
    if st in inside:
        print("  → 已经在世界内（%s），跳过" % STATE_DESC.get(st, st))
        return
    if st != "main_menu":
        raise PhraseError("当前不是大厅/世界列表（%s），点不了「开始游戏」" % STATE_DESC.get(st, st))
    img, g, _cap = snapshot()
    if _warm_yellow_btn(img, g):
        phrase_enter_game()
        ok, dt = _wait_until(lambda: state_simple() == "main_menu" and not _warm_yellow_btn(capture_window(), geom()), 10.0, 0.3)
        if not ok:
            raise PhraseError("进入大厅超时（当前: %s）" % STATE_DESC.get(state_simple(), "?"))
        img, g, _cap = snapshot()
    hit = _click_text_targets(["开始游戏"], timeout=0.5)
    if hit:
        print("  → 点击「开始游戏」文字 屏幕(%d,%d)" % (hit["hit"]["sx"], hit["hit"]["sy"]))
    else:
        sx, sy = design_to_screen(795, 300, "lt", g)
        ensure_foreground()
        click_screen(sx, sy)
        print("  → OCR 未命中，点击「开始游戏」设计(795,300) -> 屏幕(%d,%d)" % (sx, sy))
    t0 = time.time()
    st2, dt = _wait_state({"world_list"}, 12.0, 0.25)
    if st2 != "world_list":
        raise PhraseError("点了「开始游戏」但没等到世界列表（world_list），当前: %s" % STATE_DESC.get(st2, st2))
    print("  → 已进入世界列表（world_list，%.1fs）" % (time.time() - t0))


def phrase_log(args=None):
    """试玩中(光标模式)点右上角监控机器人 → 调试面板；保证「全量监控」是开的（不然 print 不显示）。"""
    t0 = time.time()
    if state_simple() != "debug":
        _to_cursor_mode()
        _click_key("monitor_bug", 0.0)
        st, _dt = _wait_state({"debug"}, 3.0, 0.12)
        if st != "debug":
            _to_cursor_mode()
            _click_key("monitor_bug", 0.0)
            st, _dt = _wait_state({"debug"}, 3.0, 0.12)
        if st != "debug":
            raise PhraseError("没能打开调试面板（当前: %s）" % STATE_DESC.get(state_simple(), "?"))
    img = capture_window()
    g = geom()
    if not _toggle_on(img, g):
        _click_key("debug_fullmon", 0.0)
        for _ in range(10):
            time.sleep(0.12)
            if _toggle_on(capture_window(), geom()):
                print("  → 调试面板已打开，并自动打开了「全量监控」（%.1fs）" % (time.time() - t0))
                break
        else:
            raise PhraseError("调试面板打开了，但「全量监控」开关没点开")
    else:
        print("  → 调试面板已打开（全量监控 已开）（%.1fs）" % (time.time() - t0))
    if args:
        out = os.path.abspath(_clean_arg(args[0]))
        capture_window().save(out)
        print("  → 面板截图:", out)


def phrase_readlog(args=None):
    """读日志（OCR）：截当前窗口 → Windows OCR → 打印含 Log / 时间戳的行。"""
    logs, _all = ocr_log_lines(capture_window())
    if logs:
        for l in logs:
            print("   " + l)
        print("  → 共 %d 行日志（OCR 可能有个别错字）" % len(logs))
    else:
        print("  → 没识别到日志行（调试面板开着吗？当前: %s）" % STATE_DESC.get(state_simple(), "?"))


def phrase_waitlog(args=None):
    """等日志 <文本> [超时秒]：反复 OCR 直到画面出现该文本（调试面板要开着）。"""
    if not args or not args[0]:
        raise PhraseError("等日志 需要文本，例如: 等日志 MWCTL-PHRASE-OK 20")
    expect = _clean_arg(args[0])
    timeout = float(args[1]) if len(args) > 1 else 15.0
    ok, dt, hit = wait_log(expect, timeout)
    if ok:
        print("  → ✅ 等到日志「%s」（%.1fs）: %s" % (expect, dt, hit))
    else:
        raise PhraseError("等了 %.0f 秒没在屏幕里 OCR 到「%s」" % (timeout, expect))


def phrase_close_log(args=None):
    """关闭调试面板（✕）。"""
    st = state_simple()
    if st != "debug":
        print("  → 调试面板没开着（当前: %s）" % STATE_DESC.get(st, st))
        return
    _click_key("debug_close", 0.0)
    st2, dt = _wait_state({"play_cursor", "play"}, 2.5, 0.12)
    if st2 == "debug":
        raise PhraseError("点 ✕ 没关掉调试面板")
    print("  → 调试面板已关闭（%.1fs）" % dt)


def phrase_state(args=None):
    img, g, cap = snapshot()
    st = classify(img, cap, g)
    print("  → 当前界面: %s（captured=%s, %dx%d, k=%.3f）" % (STATE_DESC.get(st, st), cap, g["w"], g["h"], g["k"]))


def phrase_wait_state(args=None):
    """等到 <状态> [超时秒]：如 等到 试玩 40 / 等到 编辑器 10"""
    if not args:
        raise PhraseError("等到 需要状态名，如: 等到 试玩 40（可用: 试玩/编辑器/世界/调试/暂停/确认框/play/editor/world/debug/pause/confirm）")
    targets = STATE_ALIASES.get(args[0]) or {args[0]}
    timeout = float(args[1]) if len(args) > 1 else 15.0
    st, dt = _wait_state(targets, timeout, 0.15)
    if st in targets:
        print("  → 已到达「%s」（%.1fs）" % (STATE_DESC.get(st, st), dt))
    else:
        raise PhraseError("等 %.0f 秒仍没到「%s」，当前: %s" % (timeout, "/".join(targets), STATE_DESC.get(st, st)))


def _pause_card_visible():
    """暂停卡片是否已弹出（v3: 直接用状态识别）。"""
    try:
        return state_simple() == "pause"
    except SystemExit:
        return False


def _esc_until_pause(hwnd):
    """按 Esc（不够就再按）直到出现暂停卡片。
    注意：调试面板开着时第一发 Esc 只关面板（状态会变成 play_cursor）→ 检测到就立刻补按下一发。"""
    for i in range(3):
        post_key(hwnd, vk_of("esc"))
        t0 = time.time()
        while time.time() - t0 < 1.5:
            st = state_simple()
            if st == "pause":
                return True
            if st == "play_cursor" and i == 0:
                break          # 只是关掉了调试面板 → 别等满 1.5s，马上再按
            time.sleep(0.08)
    return False


def phrase_stop(args=None):
    """试玩中：Esc → 暂停卡片 → 编辑地图 → 回世界编辑视图(光标模式)。已经不在试玩就直接跳过。"""
    hwnd = need_window()["hwnd"]
    st = state_simple()
    if st == "menu":
        _close_menu()
        _to_cursor_mode()
        print("  → 关掉了开发者菜单（本来就不在试玩）")
        return
    if st in ("world", "world_captured", "editor"):
        if st == "world_captured":
            _to_cursor_mode()
        print("  → 当前本来就不在试玩（%s），无需退出" % STATE_DESC.get(st, st))
        return
    t0 = time.time()
    ok = False
    OUT = {"world", "world_captured", "editor", "menu"}   # 这些都算「已经不在试玩」（menu=编辑视图+右侧面板）
    for _rnd in range(3):
        st = state_simple()
        if st in OUT:                      # 上一轮点了「编辑地图」后，游戏慢吞吞地切过去了
            ok = True
            break
        if st != "pause" and not _esc_until_pause(hwnd):
            continue
        _click_key("pause_editmap", 0.0)   # 编辑地图（暂停卡片）
        # 点完「编辑地图」游戏要加载世界编辑器，UI 线程可能忙十几秒 → 多给点时间，别急着再点
        st3, _dt = _wait_state(OUT, 6.0, 0.12)
        if st3 in OUT:
            ok = True
            break
    if ok and state_simple() == "menu":
        _close_menu()
    _to_cursor_mode()
    if ok:
        print("  → 已退出试玩，回到世界编辑视图（%.1fs）" % (time.time() - t0))
    else:
        raise PhraseError("退出试玩没成功（3 轮），当前: %s" % STATE_DESC.get(state_simple(), "?"))


def phrase_sleep(args=None):
    sec = float(args[0]) if args else 1.0
    time.sleep(sec)


def phrase_shot(args=None):
    out = os.path.abspath(_clean_arg(args[0]) if args else "shot.png")
    capture_window().save(out)
    print("  → 截图:", out)


def phrase_key(args=None):
    """按 <key> [次数]：SendInput 按键（菜单/输入框有效）"""
    if not args:
        raise PhraseError("按 需要按键名，如: 按 enter")
    tap(args[0], n=int(args[1]) if len(args) > 1 else 1)
    print("  → 按键 %s x%s" % (args[0], args[1] if len(args) > 1 else 1))


def phrase_postkey(args=None):
    """发键 <key> [次数]：PostMessage 送键（试玩/准星态用）"""
    if not args:
        raise PhraseError("发键 需要按键名，如: 发键 esc")
    hwnd = need_window()["hwnd"]
    n = int(args[1]) if len(args) > 1 else 1
    for _ in range(n):
        post_key(hwnd, vk_of(args[0]))
        time.sleep(0.08)
    print("  → 发键 %s x%d" % (args[0], n))


def phrase_hold(args=None):
    """长按 <key> <秒>：如 长按 w 2（试玩里前进）"""
    if len(args) < 2:
        raise PhraseError("长按 需要 键 和 秒数，如: 长按 w 2")
    hold(args[0], float(args[1]))
    print("  → 长按 %s %.1fs" % (args[0], float(args[1])))


def phrase_type(args=None):
    if not args:
        raise PhraseError("打字 需要文字")
    text = " ".join(args)
    type_text(text)
    print("  → 打字:", text)


def phrase_click(args=None):
    """点击 <x> <y> [锚点]：设计坐标点击（锚点默认 lt）"""
    if len(args) < 2:
        raise PhraseError("点击 需要 x y [锚点]，如: 点击 741 100")
    anchor = args[2] if len(args) > 2 else "lt"
    sx, sy = design_to_screen(float(args[0]), float(args[1]), anchor)
    click_screen(sx, sy)
    print("  → 点击 (%s,%s) %s -> 屏幕 (%d,%d)" % (args[0], args[1], anchor, sx, sy))


def phrase_move(args=None):
    if len(args) < 2:
        raise PhraseError("移动 需要 x y [锚点]")
    anchor = args[2] if len(args) > 2 else "lt"
    sx, sy = design_to_screen(float(args[0]), float(args[1]), anchor)
    move_abs(sx, sy)
    print("  → 移动 (%s,%s) %s -> 屏幕 (%d,%d)" % (args[0], args[1], anchor, sx, sy))


def phrase_drag(args=None):
    """拖动 <x1> <y1> <x2> <y2> [锚点]"""
    if len(args) < 4:
        raise PhraseError("拖动 需要 x1 y1 x2 y2 [锚点]")
    anchor = args[4] if len(args) > 4 else "lt"
    x1, y1 = design_to_screen(float(args[0]), float(args[1]), anchor)
    x2, y2 = design_to_screen(float(args[2]), float(args[3]), anchor)
    drag_screen(x1, y1, x2, y2)
    print("  → 拖动 (%d,%d) -> (%d,%d)" % (x1, y1, x2, y2))


def phrase_look(args=None):
    """视角 <dx> <dy>：相对移动鼠标（准星/试玩态转头）"""
    if len(args) < 2:
        raise PhraseError("视角 需要 dx dy")
    dx, dy = float(args[0]), float(args[1])
    steps = max(1, int(max(abs(dx), abs(dy)) / 12))
    rel_move(dx, dy, steps)
    print("  → 视角转 (%s,%s) steps=%d" % (args[0], args[1], steps))


def phrase_scroll(args=None):
    """滚轮 <格数>（窗口中心滚） 或 滚轮 <x> <y> <格数> [锚点]"""
    if not args:
        raise PhraseError("滚轮 需要 格数 或 x y 格数 [锚点]")
    if len(args) == 1:
        x, y, n, anchor = 650, 380, float(args[0]), "cc"
    elif len(args) == 2:
        raise PhraseError("滚轮 用法: 滚轮 <格数> 或 滚轮 <x> <y> <格数> [锚点]")
    else:
        x, y, n = float(args[0]), float(args[1]), float(args[2])
        anchor = args[3] if len(args) > 3 else "lt"
    sx, sy = design_to_screen(x, y, anchor)
    scroll_screen(sx, sy, n)
    print("  → 滚轮 %.1f 格 @ (%d,%d)" % (n, sx, sy))


def phrase_rerun(args=None):
    """重跑 [期待文本]：编辑器里改完 → 保存 → 返回 → 试玩 → 看日志 → [等日志]。
    适合「改一行 → 重跑看效果」的循环。"""
    expect = _clean_arg(args[0]) if args and args[0] else None
    st = state_simple()
    if st != "editor":
        raise PhraseError("重跑 需要先停在脚本编辑器里（当前: %s）→ 用「跑脚本 <lua>」" % STATE_DESC.get(st, st))
    t0 = time.time()
    phrase_save()
    phrase_back()
    phrase_test()
    phrase_log()
    if expect:
        phrase_waitlog([expect, str(args[1]) if len(args) > 1 else "20"])
    print("[重跑] 完成，总耗时 %.1f 秒" % (time.time() - t0))


def phrase_run(args=None):
    """智能一键：自动识别当前界面 → (在试玩就退出) → (编辑器没开就打开脚本) → 导入 → 保存 → 返回 → 试玩 → 看日志
    [→ 等日志 期待文本]。用法: 跑脚本 C:\\work\\ice.lua [期待文本] [等日志超时秒]"""
    if not args or not args[0]:
        raise PhraseError("跑脚本 需要 lua 文件路径，例如: 跑脚本 C:\\work\\ice.lua")
    lua = _clean_arg(args[0])
    if not os.path.isfile(lua):
        raise PhraseError("找不到文件: %s" % lua)
    expect = _clean_arg(args[1]) if len(args) > 1 and args[1] else None
    exp_timeout = float(args[2]) if len(args) > 2 else 20.0
    t_all = time.time()
    st = state_simple()
    print("  · 当前界面: %s" % STATE_DESC.get(st, st))
    if st in ("play", "play_cursor", "pause", "debug"):
        phrase_stop()
        st = state_simple()
    if st == "confirm":
        _click_key("confirm_ok", 0.25)
        st = state_simple()
    if st != "editor":
        phrase_open_script()
    phrase_import([lua])
    phrase_save()
    phrase_back()
    phrase_test()
    phrase_log()
    if expect:
        ok, dt, hit = wait_log(expect, exp_timeout)
        if not ok:
            raise PhraseError("进入试玩并打开了日志面板，但 %.0f 秒内没 OCR 到「%s」" % (exp_timeout, expect))
        print("  → ✅ 日志校验通过「%s」（%.1fs）: %s" % (expect, dt, hit))
    print("[跑脚本] 完成，总耗时 %.1f 秒" % (time.time() - t_all))


PHRASES = {
    # 状态 / 等待
    "状态": phrase_state, "state": phrase_state,
    "等到": phrase_wait_state, "等待状态": phrase_wait_state,
    # 光标
    "切光标": phrase_cursor, "光标": phrase_cursor, "光标模式": phrase_cursor, "释放光标": phrase_cursor,
    # 脚本编辑器
    "打开脚本": phrase_open_script, "打开脚本框": phrase_open_script, "脚本": phrase_open_script, "脚本编辑器": phrase_open_script,
    "导入": phrase_import, "粘贴": phrase_import, "导入文件": phrase_import,
    "保存": phrase_save,
    "返回": phrase_back,
    # 试玩 / 日志 / 冷启动导航
    "进入游戏": phrase_enter_game, "进游戏": phrase_enter_game,
    "开始游戏": phrase_start_game,
    "试玩": phrase_test, "开始测试": phrase_test, "测试": phrase_test,
    "看日志": phrase_log, "日志": phrase_log, "调试": phrase_log, "调试面板": phrase_log,
    "读日志": phrase_readlog, "日志内容": phrase_readlog, "ocr": phrase_readlog,
    "等日志": phrase_waitlog, "等待日志": phrase_waitlog,
    "关面板": phrase_close_log, "关闭面板": phrase_close_log, "关调试": phrase_close_log,
    "退出试玩": phrase_stop, "编辑地图": phrase_stop,
    # 一键连招
    "重跑": phrase_rerun, "再跑": phrase_rerun,
    "跑脚本": phrase_run, "一键": phrase_run, "run": phrase_run,
    # 杂项 / 输入
    "等": phrase_sleep, "等待": phrase_sleep, "sleep": phrase_sleep,
    "截图": phrase_shot,
    "按": phrase_key, "按键": phrase_key,
    "发键": phrase_postkey,
    "长按": phrase_hold,
    "打字": phrase_type, "输入": phrase_type,
    "点击": phrase_click, "移动": phrase_move, "拖动": phrase_drag, "视角": phrase_look, "滚轮": phrase_scroll,
    # v4：屏幕理解 / 自然语言
    "读屏": phrase_see, "看懂": phrase_see, "看看屏幕": phrase_see, "屏幕": phrase_see,
    "找": phrase_find, "找字": phrase_find, "点文字": phrase_find,
    "做": phrase_ask, "想要": phrase_ask, "帮我": phrase_ask,
    "改代码": phrase_edit_code, "改脚本": phrase_edit_code, "修改代码": phrase_edit_code,
    # v5.1：界面层级 / 目标地图（0 秒本地知识）
    "界面地图": phrase_ui, "地图": phrase_ui, "界面层级": phrase_ui,
    "怎么": phrase_what, "怎么做": phrase_what, "怎么达成": phrase_what,
}
FILLERS = {"然后", "再", "接着", "并", "之后", "最后", "先", "并且"}

_SEPS = ("；", "。", "\n", "|", "，", ",")


def _split_sentence(sentence):
    for sep in _SEPS:
        sentence = sentence.replace(sep, ";")
    return [x.strip() for x in sentence.split(";") if x.strip()]


def _run_sentences(sentences):
    """顺序执行若干句子（每句再按分隔符拆短语）。窗口最小化时自动唤醒→跑完→缩回。
    返回退出码：0 成功；1 某步失败；2 不认识的短语。"""
    segs_all = []
    for s in sentences:
        segs_all.extend(_split_sentence(s))
    if not segs_all:
        print("[do] 空句子")
        return 2
    # 最小化支持：开始前若窗口最小化 → 唤醒并切前台；结束后再最小化回去、把焦点还给原来的窗口
    w = need_window()
    hwnd = w["hwnd"]
    was_min = bool(user32.IsIconic(hwnd))
    prev_fg = user32.GetForegroundWindow() if was_min else 0
    if was_min:
        print("[do] 窗口是最小化的 → 唤醒并切前台……")
        ensure_awake()
    else:
        ensure_foreground()
    rc = 0
    try:
        n = len(segs_all)
        for i, seg in enumerate(segs_all, 1):
            parts = _split_args(seg)
            while parts and parts[0] in FILLERS:
                parts.pop(0)
            if not parts:
                continue
            name, rest = parts[0], parts[1:]
            fn = PHRASES.get(name) or PHRASES.get(name.lower())
            if not fn:
                print("[do] 不认识的短语: %r（可用: %s）" % (name, " ".join(PHRASES)))
                return 2
            print("[%d/%d] %s%s" % (i, n, name, (" " + " ".join(rest)) if rest else ""))
            try:
                fn(rest)
            except PhraseError as e:
                print("[do] ✗ 第 %d/%d 步「%s」失败: %s" % (i, n, name, e))
                return 1
        print("[do] 完成，共 %d 步" % n)
        return 0
    finally:
        if was_min:
            reminimize(hwnd)
            if prev_fg and prev_fg != hwnd:
                try:
                    user32.SetForegroundWindow(prev_fg)   # 把焦点还给原来的窗口
                except Exception:
                    pass
            print("[do] 窗口已重新最小化回去")


def cmd_do(args):
    sys.exit(_run_sentences([" ".join(args.sentence)]))


def cmd_batch(args):
    """一次跑一个文本文件：每行一句短语（# 开头为注释）。整个文件只启动一次 Python、只唤醒一次窗口。"""
    try:
        with open(args.file, "r", encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    except UnicodeDecodeError:
        with open(args.file, "r", encoding="gbk", errors="replace") as f:
            lines = f.read().splitlines()
    sents = [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]
    if not sents:
        print("[batch] 空文件")
        return
    rc = _run_sentences(sents)
    if rc:
        sys.exit(rc)


def cmd_state(args):
    img, g, cap = snapshot()
    st = classify(img, cap, g)
    print("状态: %s (%s)" % (st, STATE_DESC.get(st, st)))
    print("captured=%s  window=%dx%d  k=%.4f  iconic=%s" % (cap, g["w"], g["h"], g["k"], g["iconic"]))


def cmd_wait(args):
    """wait <状态> [超时]：轮询到该状态（状态别名见 STATE_ALIASES）"""
    targets = set(STATE_ALIASES.get(args.state) or {args.state})
    st, dt = _wait_state(targets, args.timeout, 0.15)
    if st in targets:
        print("ok: %s (%s)  %.2fs" % (st, STATE_DESC.get(st, st), dt))
    else:
        print("timeout %.1fs: 现在还是 %s (%s)" % (dt, st, STATE_DESC.get(st, st)))
        sys.exit(1)


def cmd_ocr(args):
    if args.file:
        img = Image.open(args.file).convert("RGB")
    else:
        img = capture_window()
    for ln in _ocr_lines(img, args.up):
        print(ln)


# ---------------- v1.2.0 轻量视觉校验：固定 ROI 的 OCR 断言 + 回归截图 ----------------
def _design_roi_to_img(g, roi):
    """设计坐标 ROI (x1,y1,x2,y2 ∈ 1296×759 参考系) → 窗口截图像素框 (ix1,iy1,ix2,iy2)。
    capture_window() 得到的是整窗图（含边框：客户区原点在 (bx,by)、缩放系数 k）。"""
    x1, y1, x2, y2 = [float(v) for v in roi]
    k, bx, by = g["k"], g["bx"], g["by"]
    ix1 = int(round(bx + x1 * k))
    iy1 = int(round(by + y1 * k))
    ix2 = int(round(bx + x2 * k))
    iy2 = int(round(by + y2 * k))
    if ix2 < ix1:
        ix1, ix2 = ix2, ix1
    if iy2 < iy1:
        iy1, iy2 = iy2, iy1
    return ix1, iy1, ix2, iy2


def _roi_crop_from_snapshot(roi, img=None, g=None):
    """截一次窗口（或复用传入的 img/g）→ 裁出 ROI。返回 (crop, px_box)。"""
    if img is None or g is None:
        img, g, _cap = snapshot()
    ix1, iy1, ix2, iy2 = _design_roi_to_img(g, roi)
    ix1 = max(0, min(img.width - 1, ix1)); iy1 = max(0, min(img.height - 1, iy1))
    ix2 = max(0, min(img.width, ix2));     iy2 = max(0, min(img.height, iy2))
    if ix2 - ix1 < 2 or iy2 - iy1 < 2:
        raise SystemExit("[mwctl] ROI 太小/在窗口外: 设计坐标 %s → 图像像素 (%d,%d)-(%d,%d)（窗口 %dx%d）"
                         % (list(roi), ix1, iy1, ix2, iy2, img.width, img.height))
    return img.crop((ix1, iy1, ix2, iy2)), (ix1, iy1, ix2, iy2)


def _roi_eval(lines, expects, greps):
    """对 OCR 行做断言：missing=expects 里没在任何一行（归一化后）出现的；matched=过 --grep 过滤后的行。"""
    nlines = [norm_text(l) for l in lines]
    missing = [e for e in expects if not any(norm_text(e) in n for n in nlines)]
    if greps:
        ng = [norm_text(g) for g in greps]
        matched = [l for l, n in zip(lines, nlines) if any(g in n for g in ng)]
    else:
        matched = list(lines)
    return matched, missing


def cmd_ocr_roi(args):
    """v1.2.0：只对固定 ROI（设计坐标 1296×759）做 OCR；--expect 断言（可多个=AND，轮询到 --timeout）；
    --grep 过滤输出行；--json 输出单行 JSON（给脚本/CI）；--save 存 ROI 裁剪图（回归证据）。退出码 0=ok / 1=expect 没等到。"""
    import json as _json
    roi = [int(v) for v in args.roi]
    expects = list(getattr(args, "expect", None) or [])
    greps = list(getattr(args, "grep", None) or [])
    timeout = float(getattr(args, "timeout", 8.0) or 0) if expects else 0.0
    poll = max(0.05, float(getattr(args, "poll", 0.4) or 0.4))
    t0 = time.time()
    crop = px = lines = None
    matched, missing = [], expects
    while True:
        crop, px = _roi_crop_from_snapshot(roi)
        lines = _ocr_lines(crop, args.up)
        matched, missing = _roi_eval(lines, expects, greps)
        if not expects or not missing or (time.time() - t0) >= timeout:
            break
        time.sleep(poll)
    elapsed = round(time.time() - t0, 2)
    ok = (not expects) or (not missing)
    saved = None
    if getattr(args, "save", None):
        saved = os.path.abspath(args.save)
        d = os.path.dirname(saved)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        crop.save(saved)
    res = {"ok": bool(ok), "roi": roi, "px_roi": list(px), "expect": expects, "missing": missing,
           "matched": matched, "lines": lines, "elapsed": elapsed, "saved": saved, "up": args.up}
    if getattr(args, "json", False):
        print(_json.dumps(res, ensure_ascii=False))
    else:
        if expects:
            print(("MATCH (%.1fs): %s" % (elapsed, " / ".join(expects))) if ok
                  else ("NO MATCH in %.1fs: 还缺 %s" % (elapsed, " / ".join(missing))))
        print("ROI %s → px %s  %dx%d  行数 %d" % (roi, list(px), crop.width, crop.height, len(lines)))
        for l in matched:
            print("  | " + l)
        if saved:
            print("saved " + saved)
    if not ok:
        sys.exit(1)


def _default_snaps_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(here, "..", "modgen", "logs", "snaps"), os.path.join(here, "modgen", "logs", "snaps")):
        cand = os.path.normpath(cand)
        if os.path.isdir(os.path.dirname(cand)):
            return cand
    return os.path.join(os.getcwd(), "snaps")


def cmd_snap(args):
    """v1.2.0 回归截图：按标签在关键节点存一张 PNG（可 --roi 只截一块）。
    默认目录 <PKG>\\modgen\\logs\\snaps\\<YYYYmmdd_HHMMSS>_<标签>.png；--json 输出 {ok,path,w,h}。
    v1.5.0：截前自动 focus 唤醒窗口；结果带 window_foreground / frame_age_ms 便于发现旧帧。"""
    import json as _json
    ensure_foreground()
    time.sleep(0.12)
    _t_cap = time.time()
    img, g, _cap = snapshot()
    _age_ms = int(round((time.time() - _t_cap) * 1000))
    try:
        _fg_now = (user32.GetForegroundWindow() == need_window()["hwnd"])
    except Exception:
        _fg_now = False
    px = None
    if getattr(args, "roi", None):
        img, px = _roi_crop_from_snapshot(args.roi, img=img, g=g)
    label = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+", "_", str(args.label or "snap")).strip("_")[:60] or "snap"
    d = os.path.abspath(args.dir) if getattr(args, "dir", None) else _default_snaps_dir()
    if not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    name = "%s_%s.png" % (time.strftime("%Y%m%d_%H%M%S"), label)
    path = os.path.join(d, name)
    n = 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(d, "%s_%s_%d.png" % (time.strftime("%Y%m%d_%H%M%S"), label, n))
    img.save(path)
    res = {"ok": True, "path": path, "w": img.width, "h": img.height, "roi": getattr(args, "roi", None) or None,
           "px_roi": list(px) if px else None,
           "window_foreground": bool(_fg_now), "frame_age_ms": _age_ms,
           "captured_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    if getattr(args, "json", False):
        print(_json.dumps(res, ensure_ascii=False))
    else:
        print("saved %s %dx%d (foreground=%s, frame_age=%dms)"
              % (path, img.width, img.height, _fg_now, _age_ms))


def _mwce_root_and_modgen():
    here = os.path.dirname(os.path.abspath(__file__))
    for c in (os.path.join(here, "..", "modgen", "modgen.py"), os.path.join(here, "modgen", "modgen.py")):
        c = os.path.normpath(c)
        if os.path.exists(c):
            return c
    return None


def _mwce_python():
    """能跑 modgen 的 python：MWCE_PY > 安装目录第三方便携 venv > 当前解释器。"""
    env = os.environ.get("MWCE_PY")
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [env] if env else []
    cands.append(os.path.normpath(os.path.join(here, "..", "third_party", "mwrc-main", ".venv", "Scripts", "python.exe")))
    cands.append(os.path.normpath(os.path.join(here, "third_party", "mwrc-main", ".venv", "Scripts", "python.exe")))
    for c in cands:
        if c and os.path.exists(c):
            return c
    return sys.executable


def cmd_logs_real(args):
    """P1-2：`mwctl logs` = 真实脚本调试日志（ScriptLog 缓存），转发给 `modgen.py logs`（同一套排序/tail）。
    旧「OCR 读屏上调试面板」改名为 `ocr-logs`。
    v1.5.0：读之前先 focus 唤醒窗口（避免窗口失焦时游戏暂停/日志不刷新），并透传 --wait-new/--follow。"""
    modgen = _mwce_root_and_modgen()
    if not modgen:
        sys.exit("[mwctl] 找不到 modgen.py（mwctl logs 依赖它；或改用 mwctl ocr-logs 读屏上文字）")
    try:
        ensure_foreground()
        time.sleep(0.1)
    except Exception:
        pass
    passthru = []
    if getattr(args, "grep", None):
        passthru += ["--grep", args.grep]
    if getattr(args, "component", None):
        passthru += ["--component", args.component]
    if getattr(args, "level", None):
        passthru += ["--level", args.level]
    passthru += ["--tail", str(getattr(args, "tail", 50))]
    if getattr(args, "clear", False):
        passthru += ["--clear"]
    if getattr(args, "wait_new", False):
        passthru += ["--wait-new"]
    if getattr(args, "follow", False):
        passthru += ["--follow"]
    if getattr(args, "interval", None) is not None:
        passthru += ["--interval", str(args.interval)]
    if getattr(args, "timeout", None) is not None:
        passthru += ["--timeout", str(args.timeout)]
    cmd = [_mwce_python(), "-X", "utf8", modgen, "logs"] + passthru
    r = subprocess.run(cmd, cwd=os.path.dirname(os.path.dirname(modgen)))
    sys.exit(r.returncode)


def cmd_logs(args):
    """【旧 OCR 语义，命令名已改 ocr-logs】[--expect 文本] [--timeout 15] [--up 2]：OCR 调试面板日志；带 --expect 时先轮询等它出现。"""
    rc = 0
    if args.expect:
        ok, dt, hit = wait_log(args.expect, args.timeout, args.up)
        if ok:
            print("MATCH (%.1fs): %s" % (dt, hit))
        else:
            print("NO MATCH in %.0fs: %s" % (args.timeout, args.expect))
            rc = 1
    img = Image.open(args.file).convert("RGB") if args.file else capture_window()
    logs, _all = ocr_log_lines(img, args.up)
    if logs:
        print("--- 日志行 (%d) ---" % len(logs))
        for l in logs:
            print(l)
    else:
        print("(没识别到日志行)")
    sys.exit(rc)


def cmd_hit(args):
    """hit <地标名> [--wait 秒]：按地标表 P 里的名字点击（自动锚点换算）"""
    if args.name not in P:
        sys.exit("未知地标: %s（可用: %s）" % (args.name, " ".join(P)))
    _click_key(args.name, args.wait)
    print("hit", args.name)


def cmd_see(args):
    describe_screen()


def cmd_find(args):
    target = " ".join(args.text)
    img, g, _cap = snapshot()
    hits = find_text_all(target, img, g)
    if not hits:
        sys.exit("没找到文字「%s」（先用 see 看看屏幕上有什么）" % target)
    for i, h in enumerate(hits, 1):
        fz = " [模糊%.2f]" % h["fuzzy"] if h.get("fuzzy") else ""
        print("%d) 设计(%d,%d) 屏幕(%d,%d)%s  行: %s" % (i, h["dx"], h["dy"], h["sx"], h["sy"], fz, h["text"]))
    if args.click:
        ensure_foreground()
        click_screen(hits[args.index - 1]["sx"], hits[args.index - 1]["sy"])
        print("已点击第 %d 处: 屏幕(%d,%d)" % (args.index, hits[args.index - 1]["sx"], hits[args.index - 1]["sy"]))


def _click_text_targets(targets, timeout=0.0, poll=0.4):
    """v1.7.0：OCR 轮询找文字并点第一处命中；targets 按顺序优先。返回 {target, hit, elapsed} 或 None。"""
    if isinstance(targets, str):
        targets = [targets]
    t0 = time.time()
    while True:
        try:
            ensure_foreground()
        except Exception:
            pass
        img, g, _cap = snapshot()
        for target in targets:
            hits = find_text_all(target, img, g)
            if hits:
                h = hits[0]
                click_screen(h["sx"], h["sy"])
                return {"target": target, "hit": h, "elapsed": round(time.time() - t0, 2)}
        if (time.time() - t0) >= float(timeout or 0):
            return None
        time.sleep(max(0.05, float(poll or 0.4)))


def cmd_enter_world(args):
    """v1.7.0：冷启动一条龙。主菜单「进入游戏」→ 大厅「开始游戏」→ 世界卡片 → 详情「打开地图」（默认）
    或「编辑模式」（--edit）→ 等到进入世界。已在目标界面时直接成功返回。"""
    world_name = " ".join(getattr(args, "name", None) or []).strip()
    edit = bool(getattr(args, "edit", False))
    timeout = float(getattr(args, "timeout", 90.0) or 90.0)
    if not world_name:
        print("enter-world: 需要世界名，如 `mwctl enter-world modgen_test --edit`")
        return 1
    t0 = time.time()
    last_state = None
    mode_zh = "编辑模式" if edit else "打开地图/游玩"

    def _is_target(st):
        if edit:
            return st in ("world", "world_captured", "menu", "editor")
        return st in ("play", "play_cursor", "pause", "debug")

    def _wait_target(seconds):
        dl = time.time() + max(0.1, seconds)
        st = "unknown"
        while True:
            img, g, cap = snapshot()
            st = classify(img, cap, g)
            if _is_target(st):
                return True, st, img, g, cap
            if time.time() >= dl:
                return False, st, img, g, cap
            time.sleep(0.45)

    try:
        ensure_foreground()
    except Exception:
        pass
    while time.time() - t0 < timeout:
        img, g, cap = snapshot()
        st = classify(img, cap, g)
        if st != last_state:
            print("  [state] %s (%s)" % (st, STATE_DESC.get(st, st)), flush=True)
            last_state = st
        if _is_target(st):
            print("enter-world: 成功（%s）— 当前 %s；耗时 %.1fs"
                  % (mode_zh, STATE_DESC.get(st, st), time.time() - t0), flush=True)
            return 0
        if st == "loading":
            time.sleep(0.8)
            continue
        if st == "main_menu":
            if _warm_yellow_btn(img, g):
                print("  [1] 主菜单：点击「进入游戏」...", flush=True)
                hit = _click_text_targets(["进入游戏"], timeout=0.6)
                if hit:
                    print("      已点文字「进入游戏」屏幕(%d,%d)" % (hit["hit"]["sx"], hit["hit"]["sy"]), flush=True)
                else:
                    sx, sy = design_to_screen(650, 545, "lt", g)
                    ensure_foreground()
                    click_screen(sx, sy)
                    print("      OCR 未命中，按设计坐标 (650,545) → 屏幕(%d,%d)" % (sx, sy), flush=True)
                dl = time.time() + min(12.0, max(1.0, timeout - (time.time() - t0)))
                moved = False
                while time.time() < dl:
                    time.sleep(0.5)
                    im2, g2, c2 = snapshot()
                    s2 = classify(im2, c2, g2)
                    if s2 != "main_menu" or not _warm_yellow_btn(im2, g2):
                        moved = True
                        break
                if not moved:
                    print("      点击后仍停在主菜单（可能加载/弹窗），继续重试...", flush=True)
                continue
            print("  [2] 大厅：点击「开始游戏」...", flush=True)
            hit = _click_text_targets(["开始游戏"], timeout=0.6)
            if hit:
                print("      已点文字「开始游戏」屏幕(%d,%d)" % (hit["hit"]["sx"], hit["hit"]["sy"]), flush=True)
            else:
                sx, sy = design_to_screen(795, 300, "lt", g)
                ensure_foreground()
                click_screen(sx, sy)
                print("      OCR 未命中，按设计坐标 (795,300) → 屏幕(%d,%d)" % (sx, sy), flush=True)
            dl = time.time() + min(12.0, max(1.0, timeout - (time.time() - t0)))
            moved = False
            while time.time() < dl:
                time.sleep(0.5)
                im2, g2, c2 = snapshot()
                s2 = classify(im2, c2, g2)
                if s2 == "world_list" or _is_target(s2):
                    moved = True
                    break
            if not moved:
                print("      点击「开始游戏」后未识别到 world_list，继续重试...", flush=True)
            continue
        if st == "world_list":
            print("  [3] 世界列表：寻找世界卡片「%s」..." % world_name, flush=True)
            hit = _click_text_targets([world_name], timeout=2.0)
            if not hit:
                print("enter-world: 世界列表里没找到「%s」（可先 `mwctl see` 看卡片文字；注意名字要匹配卡片标题）"
                      % world_name, flush=True)
                return 1
            print("      点击世界卡片屏幕(%d,%d)" % (hit["hit"]["sx"], hit["hit"]["sy"]), flush=True)
            btn = "编辑模式" if edit else "打开地图"
            dl = time.time() + min(12.0, max(2.0, timeout - (time.time() - t0)))
            clicked_btn = False
            while time.time() < dl:
                time.sleep(0.45)
                h = _click_text_targets([btn], timeout=0.0)
                if h:
                    clicked_btn = True
                    print("  [4] 详情弹窗：点击「%s」屏幕(%d,%d)"
                          % (btn, h["hit"]["sx"], h["hit"]["sy"]), flush=True)
                    break
            if not clicked_btn:
                bx, by = (697, 555) if edit else (895, 555)
                sx, sy = design_to_screen(bx, by, "cc", g)
                ensure_foreground()
                click_screen(sx, sy)
                print("  [4] 详情「%s」OCR 未命中，按参考坐标 (%d,%d) → 屏幕(%d,%d)"
                      % (btn, bx, by, sx, sy), flush=True)
            wait_s = max(3.0, min(35.0, timeout - (time.time() - t0)))
            ok, s2, _, _, _ = _wait_target(wait_s)
            if ok:
                print("enter-world: 成功（%s）— 当前 %s；耗时 %.1fs"
                      % (mode_zh, STATE_DESC.get(s2, s2), time.time() - t0), flush=True)
                return 0
            print("enter-world: 点了「%s」但 %.0fs 内未到达目标界面（当前 %s）"
                  % (btn, wait_s, STATE_DESC.get(s2, s2)), flush=True)
            return 1
        if st in ("world", "world_captured", "menu", "editor") and not edit:
            print("enter-world: 当前已在世界内（%s），不是「打开地图」后的游玩态；要进世界编辑器请加 --edit"
                  % STATE_DESC.get(st, st), flush=True)
            return 1
        if st in ("confirm", "pause"):
            print("enter-world: 当前停在覆盖层 %s（%s），请先手动关闭后再试"
                  % (st, STATE_DESC.get(st, st)), flush=True)
            return 1
        time.sleep(0.5)
    print("enter-world: 超时 %.0fs（最后状态: %s）"
          % (timeout, STATE_DESC.get(last_state, last_state or "?")), flush=True)
    return 1


def cmd_ask(args):
    text = " ".join(args.text)
    plan, notes = plan_request(text)
    if not plan:
        print("[ask] 没听懂: %r" % notes)
        sys.exit(2)
    print("[ask] 理解为: " + "；".join(notes))
    print("[ask] 计划: " + " → ".join(plan))
    sys.exit(_run_sentences(plan))


def build_parser():
    p = argparse.ArgumentParser(prog="mwctl", description="迷你世界 PC 桌面控制台 v5.1（自适应坐标 + PrintWindow + 最小化 + 状态识别 + OCR 日志 + 条件等待 + 智能连招 + 读屏/找字/自然语言 ask + 鼠标礼让不抢鼠标 + 界面层级/目标地图 ui/what）")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info", help="显示窗口位置/客户区/缩放系数/前台/光标/捕获状态").set_defaults(fn=cmd_info)
    s = sub.add_parser("launch", help="启动迷你世界（未运行时）；轮询 WinPlayer 窗口就绪 + 超时诊断/清残留（v1.3.0）")
    s.add_argument("--timeout", type=float, default=None, help="等 WinPlayer 窗口出现的超时秒数（默认环境变量 MWCTL_LAUNCH_TIMEOUT 或 120）")
    s.add_argument("--no-wait", action="store_true", help="启动后立即返回（不轮询窗口就绪）")
    s.set_defaults(fn=cmd_launch)
    sub.add_parser("focus", help="把游戏窗口切到前台").set_defaults(fn=cmd_focus)
    s = sub.add_parser("ensure-play", help="v1.5.0：自动 focus → 关 pause/debug/confirm 等可关闭覆盖层 → 循环按 ` 直到准星捕获态（退出码 0成功/2不在试玩/3进不了捕获态）")
    s.add_argument("--timeout", type=float, default=15.0, help="最长尝试秒数（默认 15）")
    s.add_argument("--retries", type=int, default=4, help="最多按 ` 轮数（默认 4，每轮先 tap 再 PostMessage）")
    s.set_defaults(fn=cmd_ensure_play)

    s = sub.add_parser("shot", help="截屏（PrintWindow，遮挡也能截；最小化会自动唤醒截完再最小化）")
    s.add_argument("file", nargs="?", default="shot.png")
    s.add_argument("--full", action="store_true", help="截整个屏幕（ImageGrab）")
    s.add_argument("--screen", action="store_true", help="用 ImageGrab 截窗口（老办法）")
    s.add_argument("--crop", nargs=4, type=int, metavar=("X1", "Y1", "X2", "Y2"), help="窗口相对坐标裁剪")
    s.set_defaults(fn=cmd_shot)

    s = sub.add_parser("click", help="点击（坐标=设计坐标 1296x759 参考系，自动按窗口尺寸换算；--anchor 定锚点）")
    s.add_argument("x", type=float); s.add_argument("y", type=float)
    s.add_argument("--anchor", default="lt", help="锚点: lt/rt/lb/rb/ct/cb/cc/lc/rc/px（默认 lt）")
    s.add_argument("--norm", action="store_true", help="用 0~1000 千分比窗口坐标（老办法）")
    s.add_argument("--right", action="store_true")
    s.add_argument("--double", action="store_true")
    s.add_argument("--atomic", action="store_true", help="绝对移动+按下+抬起 一批发送（应对鼠标被捕获）")
    s.add_argument("--ensure-cursor", dest="ensure_cursor", action="store_true",
                   help="点击前若鼠标在捕获/准星态 → 先自动释放光标（= mwctl cursor release）")
    s.add_argument("--allow-captured", dest="allow_captured", action="store_true",
                   help="确实要在捕获态点击（游戏内操作）时加；默认捕获态直接拒绝并提示先释放光标")
    s.add_argument("--interact", action="store_true",
                   help="捕获态右键交互：等价 --right --allow-captured（左键=攻击/交互，右键=使用/交互）")
    s.set_defaults(fn=cmd_click)

    s = sub.add_parser("cursor", help="光标态：status（默认）/ release（= 按 ` 释放光标，回到能点 UI 的光标模式）")
    s.add_argument("action", nargs="?", default="status", choices=["status", "release"])
    s.set_defaults(fn=cmd_cursor)

    s = sub.add_parser("fixwin", help="把游戏窗口恢复成标准 1296x759（窗口被莫名缩小导致坐标歪时用）")
    s.add_argument("--width", type=int, default=None)
    s.add_argument("--height", type=int, default=None)
    s.set_defaults(fn=cmd_fixwin)

    s = sub.add_parser("move", help="移动鼠标（设计坐标）")
    s.add_argument("x", type=float); s.add_argument("y", type=float)
    s.add_argument("--anchor", default="lt"); s.add_argument("--norm", action="store_true")
    s.set_defaults(fn=cmd_move)

    s = sub.add_parser("drag", help="按住拖动（设计坐标）")
    s.add_argument("x1", type=float); s.add_argument("y1", type=float)
    s.add_argument("x2", type=float); s.add_argument("y2", type=float)
    s.add_argument("--anchor", default="lt")
    s.add_argument("--norm", action="store_true"); s.add_argument("--dur", type=float, default=0.35)
    s.set_defaults(fn=cmd_drag)

    s = sub.add_parser("scroll", help="滚轮（设计坐标）")
    s.add_argument("x", type=float); s.add_argument("y", type=float); s.add_argument("notches", type=int)
    s.add_argument("--anchor", default="lt"); s.add_argument("--norm", action="store_true")
    s.set_defaults(fn=cmd_scroll)

    s = sub.add_parser("key", help="按一个键（enter/esc/tab/space/字母数字/f1..）")
    s.add_argument("key"); s.add_argument("--times", type=int, default=1)
    s.set_defaults(fn=cmd_key)

    s = sub.add_parser("hold", help="按住某键 N 秒（如 hold w 2 前进）")
    s.add_argument("key"); s.add_argument("seconds", type=float)
    s.set_defaults(fn=cmd_hold)

    s = sub.add_parser("hotkey", help="组合键：hotkey ctrl s")
    s.add_argument("keys", nargs="+")
    s.set_defaults(fn=cmd_hotkey)

    s = sub.add_parser("type", help="输入文字（Unicode 注入，不需要输入法）")
    s.add_argument("text")
    s.set_defaults(fn=cmd_type)

    s = sub.add_parser("relmove", help="相对移动鼠标（鼠标被捕获时喂给游戏的相对位移）")
    s.add_argument("dx", type=int); s.add_argument("dy", type=int); s.add_argument("--steps", type=int, default=1)
    s.set_defaults(fn=cmd_relmove)

    s = sub.add_parser("postkey", help="PostMessage 送按键（试玩/捕获态用；key 无效时用它）")
    s.add_argument("key"); s.add_argument("--times", type=int, default=1); s.add_argument("--hold", type=float, default=0.06)
    s.set_defaults(fn=cmd_postkey)

    s = sub.add_parser("dlgopen", help="给「打开」文件对话框填路径并点打开（配合编辑器 文件→打开）")
    s.add_argument("path"); s.add_argument("--timeout", type=float, default=6.0)
    s.set_defaults(fn=cmd_dlgopen)

    s = sub.add_parser("sleep", help="等待 N 秒")
    s.add_argument("seconds", type=float)
    s.set_defaults(fn=cmd_sleep)

    s = sub.add_parser("do", aliases=["短语"], help="短语连招：一句话多步。如 do \"跑脚本 C:\\a.lua MWCTL-OK\"")
    s.add_argument("sentence", nargs="+")
    s.set_defaults(fn=cmd_do)

    s = sub.add_parser("batch", help="批次：文本文件每行一句短语（# 注释），一次进程/一次唤醒跑完")
    s.add_argument("file")
    s.set_defaults(fn=cmd_batch)

    sub.add_parser("state", help="识别当前界面状态（confirm/debug/loading/pause/editor/world/world_list/world_captured/play/play_cursor/main_menu/unknown）").set_defaults(fn=cmd_state)

    s = sub.add_parser("enter-world", help="v1.7.0：冷启动一条龙——主菜单「进入游戏」→大厅「开始游戏」→世界卡片→详情「打开地图」（默认）/「编辑模式」（--edit）")
    s.add_argument("name", nargs="+", help="世界名（卡片标题文字；可含空格）")
    s.add_argument("--edit", action="store_true", help="点详情弹窗「编辑模式」进世界编辑器；默认点「打开地图」进游玩")
    s.add_argument("--timeout", type=float, default=90.0, help="总超时秒（默认 90）")
    s.set_defaults(fn=cmd_enter_world)

    s = sub.add_parser("wait", help="轮询等待某状态出现：wait 试玩 40 / wait editor 10 / wait world_list 10")
    s.add_argument("state"); s.add_argument("timeout", nargs="?", type=float, default=15.0)
    s.set_defaults(fn=cmd_wait)

    s = sub.add_parser("ocr", help="对当前窗口(或指定 png)做 Windows OCR，逐行打印文字")
    s.add_argument("file", nargs="?")
    s.add_argument("--up", type=float, default=2.0, help="放大倍数（默认 2）")
    s.set_defaults(fn=cmd_ocr)

    s = sub.add_parser("ocr-roi", help="v1.2.0：只对固定 ROI（设计坐标 1296x759）做 OCR + 关键词断言（--expect 可多次=AND，轮询到 --timeout；--json 给脚本用）")
    s.add_argument("roi", nargs=4, type=int, metavar=("X1", "Y1", "X2", "Y2"), help="设计坐标 ROI（1296x759 参考系，随窗口缩放自动换算）")
    s.add_argument("--expect", action="append", default=[], help="ROI 内必须出现的文字（可多次=全部都要有）；会轮询到 --timeout")
    s.add_argument("--grep", action="append", default=[], help="只输出含此子串的行（可多次=任一命中）；不影响 --expect 判定")
    s.add_argument("--timeout", type=float, default=8.0, help="--expect 时最多等多少秒（默认 8）")
    s.add_argument("--poll", type=float, default=0.4, help="轮询间隔秒（默认 0.4）")
    s.add_argument("--up", type=float, default=2.0, help="OCR 放大倍数（默认 2）")
    s.add_argument("--json", action="store_true", help="输出单行 JSON（ok/roi/px_roi/missing/matched/lines/elapsed/saved）")
    s.add_argument("--save", default=None, help="把 ROI 裁剪图存到该路径（回归证据）")
    s.set_defaults(fn=cmd_ocr_roi)

    s = sub.add_parser("snap", help="v1.2.0 回归截图：按标签存一张 PNG（默认 <PKG>\\modgen\\logs\\snaps\\<时间>_<标签>.png；可 --roi）")
    s.add_argument("label", help="标签，如 ui_open / toast_insufficient / bench_100")
    s.add_argument("--dir", default=None, help="输出目录（默认 <PKG>\\modgen\\logs\\snaps）")
    s.add_argument("--roi", nargs=4, type=int, metavar=("X1", "Y1", "X2", "Y2"), help="只截这个设计坐标 ROI")
    s.add_argument("--json", action="store_true", help="输出单行 JSON（ok/path/w/h）")
    s.set_defaults(fn=cmd_snap)

    s = sub.add_parser("logs", help="读游戏内真实脚本调试日志（ScriptLog 缓存；内部调 modgen.py logs，不是 OCR）")
    s.add_argument("--grep", default=None, help="只留消息里含该子串的条目")
    s.add_argument("--component", default=None, help="只留某组件（displayName 或 cmpid，子串匹配）")
    s.add_argument("--level", default=None, choices=["print", "warn", "error"], help="最低级别（error 只留 error）")
    s.add_argument("--tail", type=int, default=50, help="时间排序后取最后 N 条（默认 50；0=全部）")
    s.add_argument("--clear", action="store_true", help="读完后清空游戏内调试日志缓存")
    s.add_argument("--wait-new", dest="wait_new", action="store_true", help="v1.5.0：等待新出现的匹配日志再返回（超时退出码 1）")
    s.add_argument("--follow", action="store_true", help="v1.5.0：持续收集新匹配日志直到 --timeout")
    s.add_argument("--interval", type=float, default=0.5, help="--wait-new/--follow 轮询间隔秒（默认 0.5）")
    s.add_argument("--timeout", type=float, default=15.0, help="--wait-new/--follow 最长等待秒（默认 15）")
    s.set_defaults(fn=cmd_logs_real)

    s = sub.add_parser("ocr-logs", help="OCR 读调试面板【屏幕上的】日志（旧 logs 的语义；--expect 文本：先轮询等它出现）")
    s.add_argument("file", nargs="?"); s.add_argument("--up", type=float, default=2.0)
    s.add_argument("--expect"); s.add_argument("--timeout", type=float, default=15.0)
    s.set_defaults(fn=cmd_logs)

    s = sub.add_parser("hit", help="按地标名点击（如 hit monitor_bug / hit pause_editmap / hit debug_close）")
    s.add_argument("name"); s.add_argument("--wait", type=float, default=0.0)
    s.set_defaults(fn=cmd_hit)

    sub.add_parser("see", help="读屏：界面状态 + OCR 画面文字(带设计/屏幕坐标) + 当前界面可点的已知地标").set_defaults(fn=cmd_see)

    s = sub.add_parser("find", help="OCR 在屏幕上找文字（模糊匹配）→ 列出命中；--click 直接点")
    s.add_argument("text", nargs="+")
    s.add_argument("--click", action="store_true")
    s.add_argument("--index", type=int, default=1, help="点第几处命中（默认 1=最上面）")
    s.set_defaults(fn=cmd_find)

    s = sub.add_parser("ask", help="自然语言需求 → 自动匹配短语并执行，如 ask 帮我改一下代码 C:\\a.lua 看到 MWCTL-OK")
    s.add_argument("text", nargs="+")
    s.set_defaults(fn=cmd_ask)

    s = sub.add_parser("ui", help="界面层级地图（当前状态或指定状态：有哪些区域/元素/能达成什么目标）——本地知识 0 秒，不截屏不 OCR")
    s.add_argument("state", nargs="?", default=None, help="状态名（不填=当前状态；如 ui editor / ui world / ui play）")
    s.set_defaults(fn=cmd_ui)

    s = sub.add_parser("what", help="目标地图：what <目标关键词> → 怎么做（短语/地标/路径/进入什么状态），不截屏")
    s.add_argument("text", nargs="*", default=[])
    s.set_defaults(fn=cmd_what)
    return p


# ---------------- 会话 / vdesk 降级保护（P0-4 / P2-18） ----------------
def _proc_session_id(pid=None):
    try:
        s = wintypes.DWORD(0)
        if pid is None:
            pid = kernel32.GetCurrentProcessId()
        if kernel32.ProcessIdToSessionId(int(pid), ctypes.byref(s)):
            return int(s.value)
    except Exception:
        pass
    return None


def _game_sessions():
    """迷你世界进程所在 Windows 会话号集合（tasklist，不依赖 psutil）。"""
    sids = set()
    for nm in ("MicroMiniNew.exe", "minigameapp.exe"):
        try:
            r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq %s" % nm, "/FO", "CSV", "/NH"],
                               capture_output=True, timeout=8)
            txt = r.stdout.decode("mbcs", errors="replace") if r.stdout else ""
            for line in txt.splitlines():
                parts = [x.strip().strip('"') for x in line.split('","')]
                if len(parts) >= 2 and nm.lower() in parts[0].lower():
                    try:
                        sid = _proc_session_id(int(parts[1]))
                        if sid is not None:
                            sids.add(sid)
                    except Exception:
                        pass
        except Exception:
            pass
    return sorted(sids)


def _vdesk_state_sid():
    try:
        import json
        base = os.path.join(os.environ.get("TEMP") or tempfile.gettempdir(), "mwce_vdesk")
        stf = os.path.join(base, "state.json")
        if os.path.exists(stf):
            with open(stf, "r", encoding="utf-8") as f:
                return int(json.load(f).get("session_id") or 0)
    except Exception:
        pass
    return 0


def session_status():
    """会话状态。P0-1：区分「游戏在 vdesk 子会话」和「本命令进程在 vdesk 子会话」。
    mwctl 的键鼠是发给**本进程所在会话**的（转发到子会话才能打到游戏），所以 vdesk 字段仍表示
    本进程是否在子会话；但游戏已在子会话里时不算「Console 降级」（downgraded=False）。"""
    cur = _proc_session_id()
    vsid = _vdesk_state_sid()
    gs = _game_sessions()
    in_vdesk = bool(vsid and cur == vsid)
    game_in_vdesk = bool(vsid and vsid in gs)
    game_session = vsid if game_in_vdesk else (gs[0] if gs else cur)
    return {"session": cur, "vdesk_session": vsid, "vdesk": in_vdesk,
            "game_sessions": gs, "game_in_vdesk": game_in_vdesk, "game_session": game_session,
            "downgraded": (not in_vdesk) and (not game_in_vdesk) and bool(gs)}


def _vdesk_forward(argv):
    """MWCE 虚拟桌面（child session）正在运行时：若当前进程不在那个子会话里，
    就把这次 mwctl 调用原样转给 tools/vdesk/vdesk.py 在子会话里执行。
    这样 mwctl 的点击/按键/截图全在隔离桌面里发生，不抢用户焦点/光标。
    返回 None = 不转发（本机执行）；整数 = 已转发，值为退出码。
    关掉改道：设环境变量 MWCE_NO_VDESK=1。"""
    if os.environ.get("MWCE_VDESK_INNER") == "1" or os.environ.get("MWCE_NO_VDESK") == "1":
        return None
    try:
        import json
        sid = wintypes.DWORD(0)
        if not kernel32.ProcessIdToSessionId(kernel32.GetCurrentProcessId(), ctypes.byref(sid)):
            return None
        base = os.path.join(os.environ.get("TEMP") or tempfile.gettempdir(), "mwce_vdesk")
        stf = os.path.join(base, "state.json")
        if not os.path.exists(stf):
            return None
        with open(stf, "r", encoding="utf-8") as f:
            st = json.load(f)
        target = int(st.get("session_id") or 0)
        if not target or int(sid.value) == target:
            return None
        vdesk = os.environ.get("MWCE_VDESK_PY")
        if not vdesk:
            here = os.path.dirname(os.path.abspath(__file__))
            for c in (os.path.join(here, "tools", "vdesk", "vdesk.py"),          # 工作副本布局：mwctl.py 在根
                      os.path.join(here, "..", "tools", "vdesk", "vdesk.py")):   # 仓库布局：mwctl.py 在 scripts/
                if os.path.exists(c):
                    vdesk = os.path.normpath(c)
                    break
        if not vdesk or not os.path.exists(vdesk):
            return None
        r = subprocess.run([sys.executable, "-X", "utf8", vdesk, "mwctl"] + list(argv or []))
        return r.returncode
    except Exception:
        return None


def _load_runlog():
    """v1.3.0：定位并 import tools/runlog.py（找不到返回 None，绝不抛）。"""
    try:
        cand = [os.path.normpath(os.path.join(BASE_DIR, "..", "tools")),
                os.path.normpath(os.path.join(BASE_DIR, "tools")),
                os.path.normpath(os.path.join(BASE_DIR, "..", "..", "tools"))]
        for c in cand:
            if os.path.isfile(os.path.join(c, "runlog.py")):
                if c not in sys.path:
                    sys.path.insert(0, c)
                import runlog
                return runlog
    except Exception:
        pass
    return None


def _emit_runlog(src, cat, msg, level="info", detail=None, dur_ms=None):
    """v1.3.0：统一命令埋点 → tools/runlog.py（找不到/异常一律吞掉，绝不影响命令本身）。"""
    try:
        rl = _load_runlog()
        if rl is not None:
            return rl.emit(src, cat, msg, level=level, detail=detail, dur_ms=dur_ms)
    except Exception:
        pass
    return None


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    # P1-5：-h/--help 永远在本机打（转发给 vdesk 后只能看到 vdesk 的透传帮助，子命令/选项全看不到）
    if any(a in ("-h", "--help") for a in argv):
        try:
            build_parser().parse_args(argv)
        except SystemExit:
            pass
        return
    _fwd = _vdesk_forward(argv)
    if _fwd is not None:
        sys.exit(_fwd)
    args = build_parser().parse_args(argv)
    # P0-4 / P2-18：不许静默在 Console 会话里抢鼠标/焦点
    try:
        si = session_status()
    except Exception:
        si = None
    if si and si.get("downgraded"):
        sys.stderr.write(
            "⚠ [会话降级] 迷你世界在 Console 会话(session %s) 里跑，本命令也在 session %s 直接操作它 —— "
            "没走 vdesk 虚拟桌面，会抢鼠标/键盘/焦点。vdesk state.json=%s\n"
            % (",".join(str(x) for x in si["game_sessions"]) or "?", si["session"],
               ("session %s" % si["vdesk_session"]) if si["vdesk_session"] else "无(未启动)"))
        sys.stderr.flush()
        if _require_vdesk():
            print("[mwctl] 已启用「必须走 vdesk」（MWCE_REQUIRE_VDESK=1 或 config.local.json \"vdesk\": true）：拒绝在 Console 会话直接操作游戏（先修好 vdesk：vdesk.py status → start）")
            sys.exit(1)
    global _USER_CURSOR
    _USER_CURSOR = cursor_pos()      # v5：记下用户光标位置，命令收尾时还回去
    _set_auto_pos()
    # v1.3.0 命令埋点：每条 mwctl 命令 → runlog events（src=mwctl，dur_ms/退出码/参数摘要）
    _t0 = time.time()
    _sub = getattr(args, "cmd", None) or "?"
    _argv_s = " ".join(str(x) for x in argv)[:260]
    _rc = 0
    _err = ""
    try:
        r = args.fn(args)
        if isinstance(r, int) and r != 0:
            _rc = r
    except SystemExit as e:
        c = e.code
        if c is None:
            _rc = 0
        elif isinstance(c, int):
            _rc = c
        else:
            _rc = 1
            _err = str(c)[:300]
            raise
    except BaseException as e:
        if isinstance(e, KeyboardInterrupt):
            _rc = 130
        else:
            _rc = 1
        _err = "%s: %s" % (type(e).__name__, str(e)[:300])
        raise
    finally:
        # v5 鼠标礼让：光标还回用户位置；前台窗口还给用户（focus/launch 是用户明确要求切到游戏，不还）
        try:
            restore_user_env(keep_foreground=args.fn in (cmd_focus, cmd_launch, cmd_ensure_play))
        finally:
            _dur = int((time.time() - _t0) * 1000)
            _lvl = "info" if _rc == 0 else ("warn" if _rc in (2, 3, 4) else "error")
            _msg = "mwctl %s %s" % (_sub, ("→ 退出码 %s" % _rc) if _rc else "完成")
            if _err:
                _msg += "：" + _err
            _emit_runlog("mwctl", "cmd", _msg, level=_lvl,
                         detail={"argv": argv[:20], "rc": _rc, "err": _err or None}, dur_ms=_dur)
    return _rc


if __name__ == "__main__":
    sys.exit(main() or 0)