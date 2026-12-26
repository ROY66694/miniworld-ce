# -*- coding: utf-8 -*-
"""actlog.py — 「AI 干了什么」操作日志（modgen / tools 所有脚本共用）。

每次工具脚本运行 → 往 modgen/logs/actions.jsonl 追加一行 JSON。
人看的三个入口：
  1. 终端  ：交互终端里自动往 stderr 打一行摘要（sys.stderr.isatty() 才打；
             管道/重定向时静默 —— 不会弄脏 stdout 给 AI 的 JSON）
  2. 悬浮窗：powershell -ExecutionPolicy Bypass -File tools\\actlog_viewer.ps1
             （置顶小窗，实时刷新，不抢焦点）
  3. 时间线：modgen venv python tools\\actlog_report.py → modgen/logs/timeline.html

环境变量：
  ACTLOG_OFF=1       完全不记
  ACTLOG_CONSOLE=1   强制终端打印摘要（即使不是 tty）；=0 强制不打
  ACTLOG_FILE=...    改日志文件路径（测试用）
"""
import datetime
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(ROOT, "modgen", "logs")
LOG_FILE = os.path.join(LOG_DIR, "actions.jsonl")


def _clip(s, n):
    s = "" if s is None else str(s)
    s = s.replace("\r", " ").replace("\n", " ")
    return s if len(s) <= n else s[: max(1, n - 1)] + "…"


def log(tool, argv=None, summary="", ok=None, ms=None, cmd="", detail=None):
    """追加一条操作记录；返回该记录 dict。任何异常都被吞掉，绝不影响主流程。"""
    if os.environ.get("ACTLOG_OFF") == "1":
        return {}
    entry = {
        "ts": round(time.time(), 1),
        "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "tool": tool,
        "cmd": cmd,
        "argv": [_clip(a, 300) for a in (argv or [])][:40],
        "summary": _clip(summary, 400),
        "ok": ok,
        "ms": int(ms) if ms is not None else None,
    }
    if detail is not None:
        try:
            ds = json.dumps(detail, ensure_ascii=False, default=str)
        except Exception:
            ds = str(detail)
        entry["detail"] = ds[:4000]
    try:
        path = os.environ.get("ACTLOG_FILE") or LOG_FILE
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass
    _console(entry)
    return entry


def _console(entry):
    try:
        flag = os.environ.get("ACTLOG_CONSOLE", "")
        if flag == "0":
            return
        if not (flag == "1" or sys.stderr.isatty()):
            return
        hhmmss = entry.get("time", "")[11:]
        ok = entry.get("ok")
        mark = ""
        if ok is True:
            mark = "[OK] "
        elif ok is False:
            mark = "[FAIL] "
        head = entry.get("tool", "")
        if entry.get("cmd"):
            head = "%s %s" % (head, entry.get("cmd"))
        body = entry.get("summary") or " ".join(entry.get("argv") or [])[:120]
        ms = entry.get("ms")
        tail = ""
        if ms is not None:
            tail = "  (%s)" % ("%dms" % ms if ms < 1000 else "%.1fs" % (ms / 1000.0))
        sys.stderr.write("[%s] %s%s  %s%s\n" % (hhmmss, mark, head, body, tail))
        sys.stderr.flush()
    except Exception:
        pass


def tail(n=50, path=None):
    """读最近 n 条记录（供查看器/汇报用）。"""
    path = path or os.environ.get("ACTLOG_FILE") or LOG_FILE
    out = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        for ln in lines[-n:]:
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln))
            except Exception:
                pass
    except Exception:
        pass
    return out