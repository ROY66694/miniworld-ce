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


def _clean_zh(z):
    """把 zh 结构（中文标题/要点/原因/建议/日志摘录）裁好；非法则返回 None。"""
    if not isinstance(z, dict):
        return None
    out = {}
    t = _clip(z.get("title") or "", 100).strip()
    if t:
        out["title"] = t
    c = _clip(z.get("cat") or "", 12).strip()
    if c:
        out["cat"] = c
    bs = []
    for b in (z.get("bullets") or []):
        b = _clip(b, 160).strip()
        if b:
            bs.append(b)
    if bs:
        out["bullets"] = bs[:10]
    for k, n in (("why", 200), ("hint", 200)):
        v = _clip(z.get(k) or "", n).strip()
        if v:
            out[k] = v
    lg = []
    for x in (z.get("logs") or []):
        x = _clip(x, 140).strip()
        if x:
            lg.append(x)
    if lg:
        out["logs"] = lg[:3]
    return out or None


def _runlog_emit(tool, entry):
    """v1.3.0：actlog 双写进运行档案 events.jsonl（src=ai）——「AI 干了什么」进本轮时间线。"""
    try:
        tdir = os.path.join(ROOT, "tools")
        if tdir not in sys.path:
            sys.path.insert(0, tdir)
        import runlog  # noqa
        zh = entry.get("zh") if isinstance(entry.get("zh"), dict) else None
        title = (zh or {}).get("title") or entry.get("summary") or ""
        head = entry.get("tool") or ""
        if entry.get("cmd"):
            head = "%s %s" % (head, entry.get("cmd"))
        msg = ("%s：%s" % (head, title)) if title else head
        ok = entry.get("ok")
        lvl = "info" if ok is not False else "error"
        detail = {"tool": entry.get("tool"), "cmd": entry.get("cmd"), "argv": (entry.get("argv") or [])[:20],
                  "ok": ok}
        runlog.emit("ai", "act", msg[:400], level=lvl, detail=detail, dur_ms=entry.get("ms"))
    except Exception:
        pass


def log(tool, argv=None, summary="", ok=None, ms=None, cmd="", detail=None, zh=None):
    """追加一条操作记录；返回该记录 dict。任何异常都被吞掉，绝不影响主流程。

    zh：中文人话结构（actlog_zh.zh_make 生成），形如
        {"title": 一句中文标题, "cat": 类别, "bullets": [要点…],
         "why": 失败原因, "hint": 建议, "logs": [日志摘录 ≤3 条]}
        旧记录没有这个字段 → 查看器回退显示 summary。
    """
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
    try:
        zc = _clean_zh(zh)
        if zc:
            entry["zh"] = zc
    except Exception:
        pass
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
    _runlog_emit(tool, entry)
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
        zt = (entry.get("zh") or {}).get("title") if isinstance(entry.get("zh"), dict) else ""
        body = zt or entry.get("summary") or " ".join(entry.get("argv") or [])[:120]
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