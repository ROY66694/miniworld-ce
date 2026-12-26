#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""probe_direct.py — 探测《迷你世界》PC 版的「更直接」控制通道（在 Windows 上跑，只读探测为主）

背景：mwctl 目前靠「截图 + OCR + 真光标点击」。更直接、像调试器一样的通道有下面这几条，
先探明哪些真的存在：

  1) CEF 远程调试（CDP）—— 脚本编辑器是 CEF(Chromium)。若 --remote-debugging-port 生效，
     就能用 JS 直控编辑器 DOM：读代码 / 设代码 / 调按钮，全不用 OCR、不用鼠标。
     → 子命令: ports  /  relaunch 9222
  2) CEF 无障碍（UIA）—— 加 --force-renderer-accessibility 后，Windows UI Automation 能拿到
     按钮/文本的 Name 并 Invoke()，也不用动鼠标（结构化 UI 树替代 OCR）。
     → 子命令: uia
  3) print 日志落盘 —— 若日志写文件，读日志不用 OCR、100% 准。
     → 子命令: logs
  4) 世界数据明文副本 / .script 格式 —— 能直改磁盘就不用「导入→保存」对话框。
     → 子命令: marker MWCTL-V3-OK  /  script
  5) 进程命令行参数 —— 看启动器到底给游戏传了什么（能否直达某个世界编辑模式）。
     → 子命令: cmdline
  6) Lua 沙箱能力 —— 见 scripts/examples/probe_env.lua（用 跑脚本 跑一遍，看 io/os/debug 在不在）。

用法（PowerShell）：
  python probe_direct.py all
  python probe_direct.py cmdline | ports | logs | uia | script
  python probe_direct.py marker MWCTL-V3-OK
  python probe_direct.py relaunch 9222
"""
import argparse
import os
import subprocess
import sys
import time
import urllib.request
import zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

APPDATA = os.environ.get("APPDATA", "")
USERPROFILE = os.environ.get("USERPROFILE", "")
DATA_DIR = os.path.join(APPDATA, "miniworddata110") if APPDATA else ""
GAME_IMAGE = "minigameapp.exe"


def is_win():
    return os.name == "nt"


def ps(cmd, timeout=45):
    """跑一段 PowerShell（UTF-8 输出），返回 (stdout, stderr)。"""
    full = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + cmd
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", full],
                           capture_output=True, timeout=timeout, creationflags=0x08000000)
        return (r.stdout.decode("utf-8", "replace").strip(),
                r.stderr.decode("utf-8", "replace").strip())
    except Exception as e:  # noqa
        return "", str(e)


def game_pid():
    out, _err = ps("(Get-Process %s -ErrorAction SilentlyContinue | Select-Object -First 1).Id" % GAME_IMAGE[:-4])
    out = out.strip()
    return int(out) if out.isdigit() else None


# ---------------- 1) 命令行 ----------------
def probe_cmdline():
    print("== [cmdline] 启动器 / 游戏进程命令行 ==")
    out, err = ps(r"Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'minigameapp|MicroMiniNew|miniworld|CreateBlocks' } | ForEach-Object { '{0} | {1} | {2} | {3}' -f $_.ProcessId, $_.Name, $_.ExecutablePath, $_.CommandLine }")
    print(out or "(没找到相关进程；游戏没开？)")
    if err:
        print("  ps stderr:", err[:300])


# ---------------- 2) 端口 / CDP ----------------
def listening_ports(pid):
    ports = set()
    out, _err = ps("Get-NetTCPConnection -OwningProcess %d -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $_.LocalPort }" % pid)
    for ln in out.splitlines():
        ln = ln.strip()
        if ln.isdigit():
            ports.add(int(ln))
    if not ports:
        try:
            r = subprocess.run(["netstat", "-ano"], capture_output=True, timeout=25)
            for ln in r.stdout.decode("utf-8", "replace").splitlines():
                parts = ln.split()
                if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[3].upper() == "LISTENING" and parts[4] == str(pid):
                    p = parts[1].rsplit(":", 1)[-1]
                    if p.isdigit():
                        ports.add(int(p))
        except Exception:
            pass
    return sorted(ports)


def _http_json(url, timeout=0.8):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            raw = r.read(200000).decode("utf-8", "replace")
            return raw
    except Exception:
        return None


def probe_ports():
    print("== [ports] 游戏进程监听端口 + CDP 探测 ==")
    pid = game_pid()
    if not pid:
        print("游戏没在运行（先开游戏，再跑本命令）")
        return
    ports = listening_ports(pid)
    print("pid=%d 监听端口: %s" % (pid, ports if ports else "(无)"))
    cdp_found = False
    for p in ports:
        ver = _http_json("http://127.0.0.1:%d/json/version" % p)
        if ver is not None:
            print("  端口 %d /json/version 有响应:" % p)
            print("   ", ver[:300].replace("\n", " "))
            if "webSocketDebuggerUrl" in ver or "Browser" in ver:
                cdp_found = True
        targets = _http_json("http://127.0.0.1:%d/json" % p)
        if targets is not None:
            print("  端口 %d /json targets:" % p)
            print("   ", targets[:500].replace("\n", " "))
            if "webSocketDebuggerUrl" in targets:
                cdp_found = True
    # 常见调试端口兜底探测（哪怕不在 pid 监听列表里）
    for p in (9222, 9223, 9229, 8315):
        if p in ports:
            continue
        ver = _http_json("http://127.0.0.1:%d/json/version" % p, timeout=0.4)
        if ver is not None:
            print("  端口 %d 也有 CDP 响应（可能是别的 Chromium 程序）: %s" % (p, ver[:120].replace("\n", " ")))
    if cdp_found:
        print(">>> ✅ CDP 可用！可以写 cdp 客户端直控脚本编辑器（读代码/设代码/点按钮）")
    else:
        print(">>> ❌ 没发现 CDP。试: python probe_direct.py relaunch 9222 （带 --remote-debugging-port 重启后再看 ports）")
        print("    如果 relaunch 后还没有：说明游戏的 CEF 没透传开关，改走 uia（--force-renderer-accessibility）")


# ---------------- 3) 最近修改的文件（日志是否落盘） ----------------
def probe_logs(minutes=3):
    print("== [logs] 最近 %d 分钟被改过的文件（%s 与 LocalLow）==" % (minutes, DATA_DIR))
    cmd = (r"$cut = (Get-Date).AddMinutes(-%d); "
           r"$roots = @($env:APPDATA + '\miniworddata110', $env:USERPROFILE + '\AppData\LocalLow'); "
           r"foreach ($r in $roots) { if (Test-Path $r) { Get-ChildItem $r -Recurse -File -ErrorAction SilentlyContinue | "
           r"Where-Object { $_.LastWriteTime -gt $cut } | Sort-Object LastWriteTime -Descending | Select-Object -First 50 | "
           r"ForEach-Object { '{0}`t{1}`t{2}' -f $_.LastWriteTime.ToString('HH:mm:ss'), $_.Length, $_.FullName } } }") % minutes
    out, err = ps(cmd, timeout=60)
    print(out or "(没有最近改动的文件 —— 先 试玩 让脚本 print 一条，再马上跑本命令)")
    if err:
        print("  ps stderr:", err[:300])
    print(r"提示：顺便找找名字带 log 的文件：Get-ChildItem $env:APPDATA\miniworddata110 -Recurse -File -Include *log*,*.txt | Select FullName,Length,LastWriteTime")


# ---------------- 4) 明文副本搜索 ----------------
def probe_marker(marker):
    print("== [marker] 在 %s 里搜 %r（UTF-8 与 UTF-16LE 都搜）==" % (DATA_DIR, marker))
    if not marker:
        print("用法: python probe_direct.py marker <脚本里的唯一字符串，如 MWCTL-V3-OK>")
        return
    if not os.path.isdir(DATA_DIR):
        print("目录不存在:", DATA_DIR)
        return
    nd8 = marker.encode("utf-8")
    nd16 = marker.encode("utf-16-le")
    hits = []
    scanned = 0
    skipped_big = 0
    for dp, _dns, fns in os.walk(DATA_DIR):
        for fn in fns:
            p = os.path.join(dp, fn)
            try:
                sz = os.path.getsize(p)
                if sz > 100 * 1024 * 1024:
                    skipped_big += 1
                    continue
                with open(p, "rb") as f:
                    data = f.read()
            except OSError:
                continue
            scanned += 1
            for nd, enc in ((nd8, "utf-8"), (nd16, "utf-16-le")):
                i = data.find(nd)
                if i >= 0:
                    ctx = data[max(0, i - 40): i + len(nd) + 40].decode(enc, "replace").replace("\r", " ").replace("\n", " ")
                    hits.append((p, i, enc, ctx))
                    break
    print("扫了 %d 个文件（跳过 >100MB 的 %d 个），命中 %d 处:" % (scanned, skipped_big, len(hits)))
    for p, off, enc, ctx in hits[:40]:
        print("  [%s] %s @%d" % (enc, p, off))
        print("      …%s…" % ctx)
    if not hits:
        print("  （没搜到明文副本）")


# ---------------- 5) .script 格式 ----------------
def probe_script():
    print("== [script] .script 文件格式检查 ==")
    if not os.path.isdir(DATA_DIR):
        print("目录不存在:", DATA_DIR)
        return
    found = []
    for dp, _dns, fns in os.walk(DATA_DIR):
        for fn in fns:
            if fn.lower().endswith(".script"):
                found.append(os.path.join(dp, fn))
    print("找到 %d 个 .script（最多看前 8 个）" % len(found))
    for p in found[:8]:
        try:
            size = os.path.getsize(p)
            with open(p, "rb") as f:
                head = f.read(24)
            print("- %s  (%d B)" % (p, size))
            print("    head hex: %s  ascii: %r" % (head[:16].hex(), head))
            print("    is_zipfile: %s" % zipfile.is_zipfile(p))
            try:
                z = zipfile.ZipFile(p)
                for zi in z.infolist():
                    enc = bool(zi.flag_bits & 0x1)
                    print("    entry: %r  size=%d  %s" % (zi.filename, zi.file_size, "ENCRYPTED" if enc else "plain"))
                    if not enc:
                        try:
                            print("      head: %r" % z.read(zi.filename)[:100])
                        except Exception as e:  # noqa
                            print("      read err:", e)
                # 试无密码读（有些「加密」只是标志位）
                for zi in z.infolist():
                    if zi.flag_bits & 0x1:
                        try:
                            d = z.read(zi.filename, pwd=b"")
                            print("      (no-password read OK! head: %r)" % d[:60])
                        except Exception as e:  # noqa
                            print("      no-password read failed: %s: %s" % (type(e).__name__, e))
            except Exception as e:  # noqa
                print("    zip open err: %s: %s" % (type(e).__name__, e))
        except OSError as e:
            print("- %s read err %s" % (p, e))


# ---------------- 6) UIA 树 ----------------
_UIA_PS = r"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$targetPid = __PID__
$cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ProcessIdProperty, $targetPid)
$root = [System.Windows.Automation.AutomationElement]::RootElement.FindFirst([System.Windows.Automation.TreeScope]::Children, $cond)
if ($root -eq $null) { "no top-level window for pid $targetPid"; exit }
$script:cnt = 0
function Walk([System.Windows.Automation.AutomationElement]$el, [int]$depth) {
  if ($depth -gt 8 -or $script:cnt -ge 160) { return }
  $script:cnt++
  $name = $el.Current.Name; $ct = $el.Current.ControlType.ProgrammaticName
  $aid = $el.Current.AutomationId; $cls = $el.Current.ClassName
  $inv = ""
  try {
    $p = $null
    if ($el.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$p)) { $inv = " [Invoke]" }
  } catch {}
  ("  " * $depth) + $ct + " name=[" + $name + "] id=[" + $aid + "] cls=[" + $cls + "]" + $inv
  $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
  $c = $walker.GetFirstChild($el)
  while ($c -ne $null) { Walk $c ($depth + 1); $c = $walker.GetNextSibling($c) }
}
Walk $root 0
"(nodes=" + $script:cnt + ")"
"""


def probe_uia():
    print("== [uia] CEF 窗口 UI Automation 树（结构化 UI 代替 OCR / 不碰鼠标 Invoke） ==")
    pid = game_pid()
    if not pid:
        print("游戏没在运行")
        return
    out, err = ps(_UIA_PS.replace("__PID__", str(pid)), timeout=90)
    print(out or "(空输出)")
    if err:
        print("  ps stderr:", err[:400])
    print("提示：如果树里只有窗口没有按钮/文本 → 先 `python probe_direct.py relaunch 9222` 带 --force-renderer-accessibility 重启再看；")
    print("      或在编辑器里手点一下让 CEF 渲染后再看；如果出现 name=[保存]/[文件] 等 → UIA 这条路通了")


# ---------------- 7) 带调试开关重启 ----------------
def relaunch(port=9222):
    print("== [relaunch] 关掉游戏 → 带调试开关重启（port=%d）==" % port)
    pid = game_pid()
    exe = None
    if pid:
        out, _ = ps("(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').ExecutablePath" % pid)
        lines = [l.strip() for l in out.splitlines() if l.strip()]
        exe = lines[-1] if lines else None
        cmd, _ = ps("(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % pid)
        print("原命令行: %s" % (cmd[:500] or "(空)"))
        print("可执行文件: %s" % exe)
        ps("Stop-Process -Id %d -Force" % pid)
        time.sleep(3)
    else:
        out, _ = ps(r"(Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'minigameapp.exe' } | Select-Object -First 1).ExecutablePath")
        exe = out.strip() or None
    if not exe or not os.path.isfile(exe):
        print("找不到 minigameapp.exe 路径 —— 请先手动启动游戏（进到主菜单），再重跑: python probe_direct.py relaunch %d" % port)
        return
    args = [exe,
            "--remote-debugging-port=%d" % port,
            "--remote-allow-origins=*",
            "--force-renderer-accessibility"]
    print("新命令行: " + " ".join(args))
    try:
        subprocess.Popen(args, cwd=os.path.dirname(exe))
    except Exception as e:  # noqa
        print("启动失败:", e)
        return
    ok = False
    for _ in range(50):
        time.sleep(1)
        if game_pid():
            ok = True
            print("游戏进程已出现 pid=%s" % game_pid())
            break
    if not ok:
        print(">>> 45s 内没等到游戏进程。可能必须经由启动器启动 → 试: MicroMiniNew.exe --remote-debugging-port=%d --force-renderer-accessibility" % port)
        return
    print("等 10 秒让它把窗口/CEF 建好…")
    time.sleep(10)
    probe_ports()
    print("再做一次 cmdline 看开关有没有传进实际进程：")
    probe_cmdline()


def main(argv=None):
    ap = argparse.ArgumentParser(description="探测迷你世界 PC 的「更直接」控制通道（Windows）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("all", help="全都跑一遍（只读探测）")
    sub.add_parser("cmdline", help="看启动器/游戏进程命令行")
    sub.add_parser("ports", help="游戏监听端口 + CDP 远程调试探测")
    s = sub.add_parser("logs", help="最近 N 分钟被改过的文件（print 日志是否落盘）")
    s.add_argument("--minutes", type=int, default=3)
    s = sub.add_parser("marker", help="在世界数据目录搜字符串（找明文副本）")
    s.add_argument("text")
    sub.add_parser("script", help="检查 .script 文件格式（zip/加密）")
    sub.add_parser("uia", help="转储 CEF 窗口的 UI Automation 树")
    s = sub.add_parser("relaunch", help="关游戏并带 --remote-debugging-port 等开关重启")
    s.add_argument("port", nargs="?", type=int, default=9222)
    args = ap.parse_args(argv)

    if not is_win():
        print("这个脚本要在 Windows 上跑（当前不是 Windows）。")
        return 1
    if args.cmd == "all":
        probe_cmdline()
        print()
        probe_ports()
        print()
        probe_logs(3)
        print()
        probe_script()
        print()
        probe_uia()
    elif args.cmd == "cmdline":
        probe_cmdline()
    elif args.cmd == "ports":
        probe_ports()
    elif args.cmd == "logs":
        probe_logs(args.minutes)
    elif args.cmd == "marker":
        probe_marker(args.text)
    elif args.cmd == "script":
        probe_script()
    elif args.cmd == "uia":
        probe_uia()
    elif args.cmd == "relaunch":
        relaunch(args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())