#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""runlog.py — MWCE 运行档案（Run Archive）＋「卡在哪」唯一查询入口。

一轮 = 一次 `vdesk.py start` → `vdesk.py stop`。每轮一个目录，全部长期保留、不自动清理：

    %LOCALAPPDATA%\\MWCE\\logs\\rounds\\
      index.tsv                  # 每轮一行：round_id start end status events note
      current.txt                # 当前进行中的 round_id（跨进程共享）
      <round_id>\\
        round.json               # manifest：start/end/status/close_reason/phase/events/seq/meta/mwce_ver
        events.jsonl             # 唯一事实源（每行一条 JSON，追加写）
        run.log                  # 给人看的中文流水账（实时追加）
        timeline.html            # 可视化时间线（关轮/按需生成）
        shots\\                  # 关键节点截图（可选）

事件字段：ts / round / seq / src / cat / level / msg / detail / dur_ms
  src  : vdesk / mwrc / game / mwctl / modgen / ai / viewer / user
  level: info / warn / error / phase

用法（Python API）：
    import runlog
    runlog.new_round({"session_id": 10})          # vdesk.py start 成功后
    runlog.set_phase("waiting_bridge")
    runlog.emit("mwrc", "inject", "InjectorAPC exit 0", detail={"pid": 123})
    runlog.heartbeat()
    runlog.close_round("closed", "normal")
    print(runlog.format_status(runlog.status_info()))

命令行（PowerShell / 子会话也可调）：
    python tools/runlog.py emit --src mwrc --cat inject --msg "..." --level info
    python tools/runlog.py new-round --meta '{"session_id": 10}'
    python tools/runlog.py set-phase waiting_bridge
    python tools/runlog.py heartbeat
    python tools/runlog.py status [--json]
    python tools/runlog.py close-round --status closed --reason normal
    python tools/runlog.py tail [-n 20]

环境变量：
    MWCE_RUNLOG_ROOT   覆盖 rounds 根目录（测试/便携用）
    MWCE_ROUND_ID      强制指定当前 round（默认读 rounds\\current.txt）

设计要点：
  · 纯标准库，Windows / Linux 都能跑（Linux 单测用）；
  · 多进程并发写同一 events.jsonl：短文件锁（msvcrt / fcntl）+ 单次追加写；
  · 读端容错坏行；任何异常都吞掉，绝不拖垮调用方主流程。
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import time

MWCE_VER = "1.14.1"
_WARN_AFTER = 30.0   # 秒：超过 → warn
_STUCK_AFTER = 60.0  # 秒：超过 → stuck


# --------------------------------------------------------------------------- 路径
def rounds_root() -> str:
    env = (os.environ.get("MWCE_RUNLOG_ROOT") or "").strip()
    if env:
        return os.path.abspath(env)
    la = (os.environ.get("LOCALAPPDATA") or "").strip()
    if la:
        return os.path.join(la, "MWCE", "logs", "rounds")
    return os.path.join(os.path.expanduser("~"), ".mwce", "logs", "rounds")


def _round_dir(rid: str) -> str:
    return os.path.join(rounds_root(), rid)


def _current_file() -> str:
    return os.path.join(rounds_root(), "current.txt")


def _lock_file() -> str:
    return os.path.join(rounds_root(), ".runlog.lock")


def user_hint_file() -> str:
    """监视窗「已手动处理」写的单行最新提示（%TEMP%\\mwce_vdesk\\user_hint.txt）。"""
    return os.path.join(os.environ.get("TEMP") or os.environ.get("TMP") or os.path.expanduser("~"),
                        "mwce_vdesk", "user_hint.txt")


# --------------------------------------------------------------------------- 基础工具
def _iso(dt=None) -> str:
    dt = dt or datetime.datetime.now().astimezone()
    return dt.isoformat(timespec="milliseconds")


def _parse_ts(s: str):
    try:
        return datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def _age_since(ts_str: str, now=None):
    dt = _parse_ts(ts_str)
    if dt is None:
        return None
    now = now or datetime.datetime.now().astimezone()
    try:
        if dt.tzinfo is None:
            dt = dt.astimezone()
        return max(0.0, (now - dt).total_seconds())
    except Exception:
        return None


def _read_json(path: str):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def _write_json_atomic(path: str, obj):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=str)
        f.write("\n")
    os.replace(tmp, path)


def _append_line(path: str, line: str):
    """O_APPEND 单次写（并发安全由锁 + 追加模式共同保证）。"""
    data = line.encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


class _Lock:
    """跨进程短文件锁：Windows msvcrt.locking / POSIX fcntl.flock。不可重入。"""

    def __init__(self, path: str = None):
        self.path = path or _lock_file()
        self._f = None

    def __enter__(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self._f = open(self.path, "a+b")
            self._f.seek(0)
            if os.name == "nt":
                import msvcrt
                if os.path.getsize(self.path) == 0:
                    self._f.write(b"0")
                    self._f.flush()
                self._f.seek(0)
                for i in range(400):
                    try:
                        msvcrt.locking(self._f.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        time.sleep(0.01)
                else:
                    self._f.seek(0)
                    msvcrt.locking(self._f.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(self._f.fileno(), fcntl.LOCK_EX)
        except Exception:
            pass  # 锁失败也继续（最坏情况：丢一条日志，不影响主流程）
        return self

    def __exit__(self, *exc):
        try:
            if self._f is not None:
                if os.name == "nt":
                    import msvcrt
                    try:
                        self._f.seek(0)
                        msvcrt.locking(self._f.fileno(), msvcrt.LK_UNLCK, 1)
                    except Exception:
                        pass
                else:
                    import fcntl
                    try:
                        fcntl.flock(self._f.fileno(), fcntl.LOCK_UN)
                    except Exception:
                        pass
                self._f.close()
        except Exception:
            pass
        return False


# --------------------------------------------------------------------------- 轮次
def _auto_round_id() -> str:
    base = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    root = rounds_root()
    rid = base
    n = 2
    while os.path.exists(os.path.join(root, rid)):
        rid = "%s-%d" % (base, n)
        n += 1
    return rid


def current_round_id():
    """当前轮次：环境变量 MWCE_ROUND_ID > rounds/current.txt；不存在返回 None。"""
    env = (os.environ.get("MWCE_ROUND_ID") or "").strip()
    cand = env
    if not cand:
        try:
            with open(_current_file(), "r", encoding="utf-8") as f:
                cand = f.read().strip()
        except Exception:
            cand = ""
    if not cand:
        return None
    if not os.path.isdir(_round_dir(cand)):
        return None
    return cand


def latest_round_id():
    root = rounds_root()
    try:
        names = [n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n)) and not n.startswith(".")]
    except Exception:
        return None
    if not names:
        return None
    names.sort()
    return names[-1]


def _set_current(rid):
    root = rounds_root()
    os.makedirs(root, exist_ok=True)
    path = _current_file()
    if rid is None:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    tmp = path + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(rid + "\n")
    os.replace(tmp, path)


def rebuild_index():
    """扫 rounds 下所有 <id>/round.json → 重写 index.tsv。"""
    root = rounds_root()
    os.makedirs(root, exist_ok=True)
    rows = ["round_id\tstart\tend\tstatus\tevents\tnote"]
    try:
        names = sorted(n for n in os.listdir(root)
                       if os.path.isdir(os.path.join(root, n)) and not n.startswith("."))
    except Exception:
        names = []
    for rid in names:
        info = _read_json(os.path.join(root, rid, "round.json"))
        if not info:
            continue
        note = info.get("close_reason") or (info.get("meta") or {}).get("note") or ""
        rows.append("\t".join([
            str(info.get("round") or rid),
            str(info.get("start") or ""),
            str(info.get("end") or ""),
            str(info.get("status") or ""),
            str(info.get("events") or 0),
            str(note).replace("\t", " ").replace("\n", " "),
        ]))
    path = os.path.join(root, "index.tsv")
    tmp = path + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(rows) + "\n")
    os.replace(tmp, path)
    return path


def _archive_and_clear_user_hint(old_rid=None, new_rid=None):
    """v1.8.0：新一轮开始时把上一轮的 user_hint.txt 归档到上一轮目录并清掉临时文件，避免跨轮残留。"""
    hf = user_hint_file()
    try:
        if not os.path.exists(hf):
            return None
        with open(hf, "r", encoding="utf-8", errors="replace") as f:
            txt = f.read().strip()
        archived = None
        if old_rid and old_rid != new_rid:
            rd = _round_dir(old_rid)
            if os.path.isdir(rd):
                archived = os.path.join(rd, "user_hint.last.txt")
                try:
                    with open(archived, "w", encoding="utf-8", newline="\n") as f:
                        f.write(txt + "\n")
                except Exception:
                    archived = None
        try:
            os.remove(hf)
        except Exception:
            try:
                with open(hf, "w", encoding="utf-8", newline="\n") as f:
                    f.write("")
            except Exception:
                pass
        return archived
    except Exception:
        return None


def new_round(meta=None, round_id=None):
    """vdesk start 成功后调用：建目录 + round.json + 轮次开始事件。返回 round_id（失败返回 None）。"""
    try:
        root = rounds_root()
        os.makedirs(root, exist_ok=True)
        try:
            old_rid = current_round_id()
        except Exception:
            old_rid = None
        rid = str(round_id or _auto_round_id())
        rd = os.path.join(root, rid)
        os.makedirs(os.path.join(rd, "shots"), exist_ok=True)
        # v1.8.0：上一轮的 user_hint.txt 归档到上一轮目录并清理，防止新一轮 info/status 显示旧提示
        archived_hint = _archive_and_clear_user_hint(old_rid, rid)
        info = {
            "round": rid,
            "start": _iso(),
            "end": None,
            "status": "running",
            "close_reason": None,
            "phase": "starting",
            "phase_ts": None,
            "seq": 0,
            "events": 0,
            "mwce_ver": MWCE_VER,
            "meta": meta if isinstance(meta, dict) else {},
            "archived_prev_user_hint": archived_hint,
        }
        with _Lock():
            _write_json_atomic(os.path.join(rd, "round.json"), info)
            _set_current(rid)
            rebuild_index()
        emit("vdesk", "round", "轮次开始（%s）" % rid, level="phase",
             detail={"round": rid, "meta": info["meta"]}, round_id=rid)
        return rid
    except Exception:
        return None


def close_round(status="closed", reason="normal", round_id=None, note=None):
    """轮次结束：写 round_end 事件、更新 round.json / index.tsv、生成 timeline.html。"""
    try:
        rid = round_id or current_round_id()
        if not rid:
            return None
        rd = _round_dir(rid)
        if not os.path.isdir(rd):
            return None
        try:
            emit("vdesk", "round", "轮次结束（status=%s, reason=%s）" % (status, reason), level="phase",
                 detail={"status": status, "reason": reason}, round_id=rid)
        except Exception:
            pass
        info = _read_json(os.path.join(rd, "round.json")) or {"round": rid}
        info["end"] = _iso()
        info["status"] = str(status)
        info["close_reason"] = str(reason)
        if note:
            info["note"] = str(note)
        with _Lock():
            _write_json_atomic(os.path.join(rd, "round.json"), info)
            try:
                cur = current_round_id()
            except Exception:
                cur = None
            if cur == rid or cur is None:
                # 只在 current.txt 指向自己（或已失效）时清除
                # 注意：必须先关闭读句柄再删文件——Windows 上删仍打开的文件会 PermissionError（1.3.0 实测踩到）
                cur_txt = ""
                try:
                    with open(_current_file(), "r", encoding="utf-8") as f:
                        cur_txt = f.read().strip()
                except Exception:
                    cur_txt = ""
                if cur_txt == rid:
                    try:
                        _set_current(None)
                    except Exception:
                        pass
            rebuild_index()
        try:
            render_timeline(rid)
        except Exception:
            pass
        return info
    except Exception:
        return None


# --------------------------------------------------------------------------- 事件
def emit(src, cat, msg, level="info", detail=None, dur_ms=None, round_id=None):
    """追加一条事件（+ run.log）。返回记录 dict；无当前轮次/任何错都返回 {}，绝不抛异常。"""
    try:
        rid = round_id or current_round_id()
        if not rid:
            return {}
        rd = _round_dir(rid)
        if not os.path.isdir(rd):
            return {}
        rec = {
            "ts": _iso(),
            "round": rid,
            "seq": 0,
            "src": str(src),
            "cat": str(cat),
            "level": str(level),
            "msg": str(msg),
            "detail": detail,
            "dur_ms": dur_ms,
        }
        with _Lock():
            info = _read_json(os.path.join(rd, "round.json")) or {"round": rid}
            seq = int(info.get("seq") or 0) + 1
            rec["seq"] = seq
            try:
                line = json.dumps(rec, ensure_ascii=False, default=str) + "\n"
            except Exception:
                rec["detail"] = str(detail)[:2000]
                line = json.dumps(rec, ensure_ascii=False, default=str) + "\n"
            _append_line(os.path.join(rd, "events.jsonl"), line)
            hms = rec["ts"][11:19]
            extra = ""
            if dur_ms is not None:
                try:
                    extra = "  (%dms)" % int(dur_ms)
                except Exception:
                    pass
            _append_line(os.path.join(rd, "run.log"), "%s [%s] %s%s\n" % (hms, rec["src"], rec["msg"], extra))
            info["seq"] = seq
            info["events"] = int(info.get("events") or 0) + 1
            if cat == "phase":
                ph = None
                if isinstance(detail, dict):
                    ph = detail.get("phase")
                if not ph:
                    ph = str(msg)
                info["phase"] = ph
                info["phase_ts"] = rec["ts"]
            _write_json_atomic(os.path.join(rd, "round.json"), info)
        return rec
    except Exception:
        return {}


def set_phase(phase, msg=None, src="vdesk", detail=None):
    """切换当前阶段（cat=phase, level=phase）。"""
    d = {"phase": phase}
    if isinstance(detail, dict):
        d.update(detail)
    return emit(src, "phase", msg or phase, level="phase", detail=d)


def heartbeat(phase=None, src="vdesk"):
    """轮次心跳（watchdog 每 5s 调一次）。"""
    return emit(src, "heartbeat", "heartbeat", level="info", detail={"phase": phase})


def add_user_hint(text):
    """记录「已手动处理」：写 events（src=user cat=hint）+ user_hint.txt 单行最新提示。"""
    text = (text or "").strip() or "已手动处理"
    try:
        os.makedirs(os.path.dirname(user_hint_file()), exist_ok=True)
        with open(user_hint_file(), "w", encoding="utf-8", newline="\n") as f:
            f.write(text.replace("\n", " ") + "\n")
    except Exception:
        pass
    return emit("user", "hint", text, level="info", detail={"text": text})


# --------------------------------------------------------------------------- 读取 / 状态
def read_events(round_id, limit=None, tail_bytes=512 * 1024):
    """读 events.jsonl（容错坏行）；limit 给定时只返回最后 limit 条。"""
    path = os.path.join(_round_dir(round_id), "events.jsonl")
    out = []
    try:
        size = os.path.getsize(path)
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            if size > tail_bytes:
                f.seek(size - tail_bytes)
                f.readline()  # 丢弃半行
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    obj = json.loads(ln)
                    if isinstance(obj, dict):
                        out.append(obj)
                except Exception:
                    continue
    except Exception:
        pass
    if limit is not None and len(out) > limit:
        out = out[-int(limit):]
    return out


def status_info(round_id=None):
    """返回 dict：当前轮次 / 阶段 / 持续秒 / 最后事件 / 最近事件 / 判定 / user_hint。"""
    now = datetime.datetime.now().astimezone()
    rid = round_id or current_round_id()
    info = {
        "round": rid, "running": False, "status": None, "close_reason": None,
        "phase": None, "phase_age_s": None, "last_event_age_s": None,
        "last_event": None, "recent": [], "judge": "none", "judge_text": "无进行中的轮次",
        "user_hint": None, "events": 0, "start": None, "end": None,
        "hint_round_id": None, "hint_ts": None, "hint_current": False,
        "hint_source": None, "hint_stale_ignored": False,
        "heartbeat": None, "heartbeat_age_s": None,
    }
    if not rid:
        return info
    rd = _round_dir(rid)
    rj = _read_json(os.path.join(rd, "round.json")) or {}
    info["status"] = rj.get("status")
    info["close_reason"] = rj.get("close_reason")
    info["start"] = rj.get("start")
    info["end"] = rj.get("end")
    info["events"] = rj.get("events")
    running = (str(rj.get("status") or "") == "running")
    info["running"] = running

    last_any = None
    last_phase = None
    last_hint = None
    last_hb = None
    recent = []
    all_tail = read_events(rid, limit=200)
    for e in all_tail:
        if e.get("cat") == "heartbeat":
            # v1.3.0：心跳只证明 watchdog/agent 还活着，不算「有新事件」——绝不掩盖真正的卡点
            last_hb = e
            continue
        last_any = e
        recent.append(e)
        if e.get("cat") == "phase" or e.get("level") == "phase":
            last_phase = e
            info["phase"] = (e.get("detail") or {}).get("phase") if isinstance(e.get("detail"), dict) else None
            if not info["phase"]:
                info["phase"] = e.get("msg")
        if e.get("src") == "user" and e.get("cat") == "hint":
            er = e.get("round")
            if not er or str(er) == str(rid):
                last_hint = e
    if info["phase"] is None:
        info["phase"] = rj.get("phase")
    if last_hint is not None:
        info["user_hint"] = last_hint.get("msg")
        info["hint_round_id"] = last_hint.get("round") or rid
        info["hint_ts"] = last_hint.get("ts")
        info["hint_source"] = "event"
        info["hint_current"] = True
    else:
        # 兜底：仅当 user_hint.txt 的 mtime 不早于当前轮次开始时间才认（防止跨轮残留）
        hf = user_hint_file()
        try:
            if os.path.exists(hf):
                mt = os.path.getmtime(hf)
                start_dt = _parse_ts(rj.get("start") or "")
                start_ts = start_dt.timestamp() if start_dt is not None else None
                if start_ts is not None and mt >= start_ts - 1.0:
                    with open(hf, "r", encoding="utf-8", errors="replace") as f:
                        txt = f.read().strip()
                    if txt:
                        info["user_hint"] = txt
                        info["hint_round_id"] = rid
                        info["hint_ts"] = datetime.datetime.fromtimestamp(mt).astimezone().isoformat(timespec="seconds")
                        info["hint_source"] = "file_mtime"
                        info["hint_current"] = True
                else:
                    info["hint_stale_ignored"] = True
        except Exception:
            pass
    info["recent"] = recent[-5:]
    if last_hb:
        info["heartbeat"] = last_hb
        info["heartbeat_age_s"] = _age_since(last_hb.get("ts"), now)
    if last_any:
        info["last_event"] = last_any
        info["last_event_age_s"] = _age_since(last_any.get("ts"), now)
    if last_phase:
        info["phase_age_s"] = _age_since(last_phase.get("ts"), now)
    elif rj.get("phase_ts"):
        info["phase_age_s"] = _age_since(rj.get("phase_ts"), now)

    # v1.3.0 真机补：监视窗发现 agent 不在（子会话断开/被杀）会在轮次目录写 agent_dead 标记，
    # status 立刻判「卡住」并指出卡点，不用干等 30s/60s 阈值。
    agent_dead = None
    try:
        dm = os.path.join(rd, "agent_dead")
        if os.path.exists(dm):
            with open(dm, "r", encoding="utf-8") as f:
                agent_dead = f.read().strip() or "agent 不在"
    except Exception:
        agent_dead = None
    info["agent_dead"] = agent_dead

    if not running:
        info["judge"] = "closed"
        info["judge_text"] = "轮次已结束（status=%s, reason=%s）" % (rj.get("status") or "?", rj.get("close_reason") or "-")
    else:
        age = info["last_event_age_s"]
        if age is None:
            age = _age_since(rj.get("start"), now) or 0.0
        hb = info.get("heartbeat_age_s")
        hbt = ("；心跳 %.0fs 前" % hb) if hb is not None else "；无心跳"
        if agent_dead:
            tail = ""
            # 若最后一条就是监视窗写的 vdesk/agent 告警（它本身已含卡点摘要）就不再重复贴一遍
            if last_any and not (last_any.get("src") == "vdesk" and last_any.get("cat") == "agent"):
                tail = "；最后事件 %.0fs 前 [%s/%s] %s" % (
                    info.get("last_event_age_s") or 0.0, last_any.get("src"), last_any.get("cat"), last_any.get("msg"))
            info["judge"] = "stuck"
            info["judge_text"] = "卡住：agent 不在（子会话可能已断开/被杀；%s）%s" % (agent_dead, tail)
        elif age > _STUCK_AFTER:
            info["judge"] = "stuck"
            info["judge_text"] = "卡住：已 %.0fs 没有任何事件（>%.0fs 阈值%s）— 看下面最后一条事件停在哪" % (age, _STUCK_AFTER, hbt)
        elif age > _WARN_AFTER:
            info["judge"] = "warn"
            info["judge_text"] = "注意：已 %.0fs 没有新事件（>%.0fs%s）" % (age, _WARN_AFTER, hbt)
        else:
            info["judge"] = "ok"
            info["judge_text"] = "正常（最后事件 %.1fs 前%s）" % (age, hbt)
    return info


def format_status(info=None):
    """中文多行状态（runlog.py status 的默认输出）。"""
    info = info or status_info()
    if not info.get("round"):
        return "轮次: （无进行中的轮次）\n提示: vdesk.py start 成功后会创建本轮运行档案。"
    L = []
    L.append("轮次: %s  状态: %s  close_reason: %s" % (info["round"], info.get("status") or "-", info.get("close_reason") or "-"))
    if info.get("start"):
        L.append("开始: %s%s" % (info.get("start"), ("  结束: %s" % info["end"]) if info.get("end") else ""))
    pa = info.get("phase_age_s")
    L.append("阶段: %s%s" % (info.get("phase") or "-", ("（已持续 %.1fs）" % pa) if pa is not None else ""))
    le = info.get("last_event")
    if le:
        L.append("最后事件: %.1fs 前  [%s/%s] %s" % (
            info.get("last_event_age_s") or 0.0, le.get("src"), le.get("cat"), le.get("msg")))
    hb = info.get("heartbeat_age_s")
    if hb is not None:
        L.append("心跳: %.1fs 前（watchdog/agent 存活）" % hb)
    L.append("判定: [%s] %s" % (info.get("judge"), info.get("judge_text")))
    rec = info.get("recent") or []
    if rec:
        L.append("最近事件:")
        for e in rec:
            hms = str(e.get("ts") or "")[11:19]
            d = ""
            if e.get("dur_ms") is not None:
                d = " (%sms)" % e.get("dur_ms")
            L.append("  %s [%s/%s][%s] %s%s" % (hms, e.get("src"), e.get("cat"), e.get("level"), e.get("msg"), d))
    if info.get("user_hint"):
        L.append("user_hint (round=%s, ts=%s): %s" % (
            info.get("hint_round_id") or info.get("round") or "-",
            info.get("hint_ts") or "-", info["user_hint"]))
    return "\n".join(L)


# --------------------------------------------------------------------------- 时间线
def _esc(s):
    return (str(s if s is not None else "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def render_timeline(round_id=None, out_path=None):
    """生成 <round>/timeline.html（自包含静态页）。"""
    rid = round_id or current_round_id() or latest_round_id()
    if not rid:
        return None
    rd = _round_dir(rid)
    rj = _read_json(os.path.join(rd, "round.json")) or {}
    evs = read_events(rid)
    if out_path is None:
        out_path = os.path.join(rd, "timeline.html")
    colors = {"info": "#3b6ea5", "warn": "#b26a00", "error": "#b3261e", "phase": "#386a20"}
    rows = []
    for e in evs:
        if e.get("cat") == "heartbeat":
            continue      # 心跳不进制时间线（否则 5s 一条刷屏）
        lv = str(e.get("level") or "info")
        col = colors.get(lv, "#555")
        hms = str(e.get("ts") or "")[11:23]
        dur = "" if e.get("dur_ms") is None else ("%sms" % e.get("dur_ms"))
        detail = ""
        if e.get("detail") is not None:
            try:
                detail = json.dumps(e["detail"], ensure_ascii=False)[:500]
            except Exception:
                detail = str(e.get("detail"))[:500]
        rows.append(
            "<tr><td class=ts>%s</td><td class=seq>%s</td><td><span class=src>%s</span>/%s</td>"
            "<td style='color:%s' class=lv>%s</td><td>%s<div class=detail>%s</div></td><td class=dur>%s</td></tr>"
            % (_esc(hms), _esc(e.get("seq")), _esc(e.get("src")), _esc(e.get("cat")), col, _esc(lv),
               _esc(e.get("msg")), _esc(detail), _esc(dur)))
    html_doc = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>MWCE 运行回放 %(rid)s</title>
<style>
body{margin:0;background:#f6f9f3;color:#1a1c18;font:14px/1.5 "Microsoft YaHei",system-ui,sans-serif}
header{padding:16px 24px;background:#386a20;color:#fff}
header h1{margin:0;font-size:18px} header .sub{opacity:.85;font-size:12px;margin-top:4px}
table{border-collapse:collapse;width:calc(100%% - 48px);margin:16px 24px;background:#fff}
th,td{padding:6px 8px;border-bottom:1px solid #e4e8de;vertical-align:top;text-align:left}
th{background:#eaf0e4;font-weight:600}
td.ts{white-space:nowrap;font-family:Consolas,monospace;font-size:12px}
td.seq{color:#888;text-align:right;width:36px}
td.dur{white-space:nowrap;color:#555;font-size:12px}
.detail{color:#777;font-size:11px;word-break:break-all;max-width:720px}
.lv{font-weight:600;white-space:nowrap}
</style></head><body>
<header><h1>MWCE 运行回放 · %(rid)s</h1>
<div class="sub">%(start)s → %(end)s · 状态 %(status)s · 事件 %(events)s 条</div></header>
<table><thead><tr><th>时间</th><th>#</th><th>来源/类</th><th>级别</th><th>内容</th><th>耗时</th></tr></thead>
<tbody>
%(rows)s
</tbody></table></body></html>
""" % {
        "rid": _esc(rid),
        "start": _esc(rj.get("start") or ""),
        "end": _esc(rj.get("end") or "（进行中）"),
        "status": _esc(rj.get("status") or ""),
        "events": _esc(len(evs)),
        "rows": "\n".join(rows) if rows else "<tr><td colspan=6>（没有事件）</td></tr>",
    }
    tmp = out_path + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(html_doc)
    os.replace(tmp, out_path)
    return out_path


# --------------------------------------------------------------------------- CLI
def _parse_detail(s):
    if s is None or s == "":
        return None
    s = str(s)
    s = s.strip()
    if not s:
        return None
    try:
        return json.loads(s)
    except Exception:
        pass
    d = {}
    for part in s.replace(",", ";").split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            k, v = part.split("=", 1)
            d[k.strip()] = v.strip()
        else:
            d[part] = True
    return d or None


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(prog="runlog.py", description="MWCE 运行档案（run archive）")
    sub = ap.add_subparsers(dest="c", required=True)

    s = sub.add_parser("new-round", help="开启新一轮运行档案")
    s.add_argument("--id", default=None, help="指定 round_id（默认 YYYYMMDD-HHMMSS）")
    s.add_argument("--meta", default="", help="JSON 元信息，如 '{\"session_id\": 10}'")
    s.add_argument("--note", default="", help="备注")

    s = sub.add_parser("emit", help="追加一条事件")
    s.add_argument("--src", required=True)
    s.add_argument("--cat", required=True)
    s.add_argument("--msg", required=True)
    s.add_argument("--level", default="info", choices=["info", "warn", "error", "phase"])
    s.add_argument("--detail", default=None, help="JSON 或 k=v;k2=v2")
    s.add_argument("--dur-ms", type=int, default=None)
    s.add_argument("--round", default=None)

    s = sub.add_parser("set-phase", help="切换当前阶段")
    s.add_argument("phase")
    s.add_argument("--msg", default=None)
    s.add_argument("--src", default="vdesk")

    s = sub.add_parser("heartbeat", help="写心跳")
    s.add_argument("phase", nargs="?", default=None)

    s = sub.add_parser("close-round", help="结束当前轮次")
    s.add_argument("--status", default="closed", choices=["closed", "aborted", "failed"])
    s.add_argument("--reason", default="normal")
    s.add_argument("--note", default=None)
    s.add_argument("--round", default=None)

    s = sub.add_parser("status", help="当前轮次状态 + 卡点判定")
    s.add_argument("--json", action="store_true")
    s.add_argument("--round", default=None)

    s = sub.add_parser("render", help="生成 timeline.html")
    s.add_argument("--round", default=None)

    sub.add_parser("rebuild-index", help="重写 index.tsv")

    s = sub.add_parser("tail", help="打印最近事件")
    s.add_argument("-n", type=int, default=20)
    s.add_argument("--round", default=None)

    s = sub.add_parser("hint", help="写一条 user_hint（等同监视窗的「已手动处理」）")
    s.add_argument("text")

    a = ap.parse_args(argv)
    if a.c == "new-round":
        meta = {}
        if a.meta:
            try:
                meta = json.loads(a.meta)
            except Exception as e:
                print("--meta 不是合法 JSON:", e)
                return 2
        if a.note:
            meta["note"] = a.note
        rid = new_round(meta, a.id)
        if not rid:
            print("建轮次失败")
            return 1
        print("round:", rid, "dir:", _round_dir(rid))
        return 0
    if a.c == "emit":
        rec = emit(a.src, a.cat, a.msg, level=a.level, detail=_parse_detail(a.detail), dur_ms=a.dur_ms, round_id=a.round)
        if not rec:
            print("（未写入：没有进行中的轮次？）")
            return 1
        print("ok seq=%s" % rec.get("seq"))
        return 0
    if a.c == "set-phase":
        rec = set_phase(a.phase, a.msg, src=a.src)
        print("phase=%s%s" % (a.phase, "" if rec else "（未写入）"))
        return 0 if rec else 1
    if a.c == "heartbeat":
        rec = heartbeat(a.phase)
        return 0 if rec else 1
    if a.c == "close-round":
        info = close_round(a.status, a.reason, round_id=a.round, note=a.note)
        if not info:
            print("（没有可关闭的轮次）")
            return 1
        print("closed:", info.get("round"), info.get("status"), info.get("close_reason"))
        return 0
    if a.c == "status":
        info = status_info(a.round)
        if a.json:
            print(json.dumps(info, ensure_ascii=False, indent=2, default=str))
        else:
            print(format_status(info))
        return 0
    if a.c == "render":
        p = render_timeline(a.round)
        print(p or "（没有轮次）")
        return 0 if p else 1
    if a.c == "rebuild-index":
        print(rebuild_index())
        return 0
    if a.c == "tail":
        rid = a.round or current_round_id() or latest_round_id()
        if not rid:
            print("（没有轮次）")
            return 1
        for e in read_events(rid, limit=a.n):
            hms = str(e.get("ts") or "")[11:19]
            print("%s #%s [%s/%s][%s] %s" % (hms, e.get("seq"), e.get("src"), e.get("cat"), e.get("level"), e.get("msg")))
        return 0
    if a.c == "hint":
        text = a.text
        if text == "-":      # 从 stdin 读（监视窗/中文引号多时避免命令行转义问题）
            try:
                text = sys.stdin.read().strip()
            except Exception:
                text = ""
        add_user_hint(text)
        print("hint written")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
