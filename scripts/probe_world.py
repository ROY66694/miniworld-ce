#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""probe_world.py — 探测《迷你世界》PC 的「存档长什么样」（为「直接生成一份完整存档」摸底）

回答三个问题（只读，不改任何文件）：
  Q1 存档目录结构：%APPDATA%\\miniworddata110\\data\\worlds\\<world>\\ 里有哪些文件？magic 是 SQLite / ZIP / JSON / 二进制？
  Q2 世界注册表在哪：游戏怎么知道「有哪些世界」？（json / sqlite / mmkv / 扫描目录）
  Q3 脚本组件：.script 加密标志位 / desc.json / 明文草稿

用法（Windows PowerShell）:
  python probe_world.py                 # 全都探一遍
  python probe_world.py tree            # 只看目录树 + magic
  python probe_world.py sqlite          # 所有 SQLite 文件的表结构
  python probe_world.py registry        # 找世界列表/注册表 + 搜世界 id 的引用
  python probe_world.py scripts         # 脚本组件目录 + .script 格式
  python probe_world.py ugc             # UGC 3.0 工程 data\\w<id>\\ugc 结构 + 小 json 内容
  python probe_world.py wdesc           # 世界身份校验：wdesc.fb 内 8 字节 ID 是否=目录名 / wdesc.ex 凭证类别 / 下一个可用世界ID
  python probe_world.py snapshot        # 记一份 data 快照（%TEMP%\\mw_snapshot.json）
  python probe_world.py diff            # 游戏里做完动作后对比：哪些文件新增/变化 → 找注册表/云同步落点
  python probe_world.py --data-dir "D:\\path\\to\\miniworddata110\\data"
"""
import argparse
import json
import os
import pathlib
import re
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

APPDATA = os.environ.get("APPDATA", "")
DEFAULT_ROOT = os.path.join(APPDATA, "miniworddata110", "data") if APPDATA else ""
MAX_TREE_LINES = 70


def magic(path, n=16):
    try:
        with open(path, "rb") as f:
            b = f.read(n)
    except OSError:
        return "?"
    if b.startswith(b"SQLite format 3\x00"):
        return "SQLite"
    if b.startswith(b"PK\x03\x04"):
        return "ZIP"
    if b.startswith(b"\x1f\x8b"):
        return "gzip"
    if b.startswith(b"BZh"):
        return "bzip2"
    if b.startswith(b"\x28\xb5\x2f\xfd"):
        return "zstd"
    s = b.lstrip()
    if s[:1] in (b"{", b"["):
        return "JSON?"
    if b.startswith(b"\x89PNG"):
        return "PNG"
    return "hex:" + b[:8].hex()


def list_dirs(root):
    try:
        return sorted([d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))])
    except OSError:
        return []


def walk_stats(d):
    """返回 (文件数, 总字节)。"""
    n = 0
    tot = 0
    for dp, _dn, fns in os.walk(d):
        for fn in fns:
            try:
                tot += os.path.getsize(os.path.join(dp, fn))
                n += 1
            except OSError:
                pass
    return n, tot


def print_tree(d, title=None, style="top"):
    if title:
        print("== %s ==" % title)
    if not os.path.isdir(d):
        print("(目录不存在: %s)" % d)
        return
    n, tot = walk_stats(d)
    print("目录: %s   文件 %d 个   共 %.1f MB" % (d, n, tot / 1048576.0))
    files = []
    for dp, dns, fns in os.walk(d):
        rel = os.path.relpath(dp, d)
        if rel.count(os.sep) > 3:
            dns[:] = []
            continue
        for fn in fns:
            p = os.path.join(dp, fn)
            try:
                sz = os.path.getsize(p)
            except OSError:
                continue
            files.append((os.path.join(rel, fn) if rel != "." else fn, sz, p))
    files.sort(key=lambda t: -t[1])
    for rel, sz, p in files[:MAX_TREE_LINES]:
        print("  %9d  %-7s %s" % (sz, magic(p), rel))
    if len(files) > MAX_TREE_LINES:
        print("  …… 还有 %d 个文件未列出（按大小降序只显示前 %d）" % (len(files) - MAX_TREE_LINES, MAX_TREE_LINES))


def all_files(root, max_size=200 * 1024 * 1024):
    for dp, _dn, fns in os.walk(root):
        for fn in fns:
            p = os.path.join(dp, fn)
            try:
                if os.path.getsize(p) <= max_size:
                    yield p
            except OSError:
                pass


def find_sqlite(root):
    out = []
    for p in all_files(root):
        try:
            with open(p, "rb") as f:
                if f.read(16) == b"SQLite format 3\x00":
                    out.append(p)
        except OSError:
            pass
    return out


def dump_sqlite(path, brief=False):
    import sqlite3
    ok = False
    for suffix in ("?mode=ro", "?mode=ro&immutable=1"):
        try:
            uri = pathlib.Path(path).as_uri() + suffix
            con = sqlite3.connect(uri, uri=True, timeout=2)
            cur = con.cursor()
            cur.execute("select name, sql from sqlite_master where type in ('table','view') order by name")
            rows = cur.fetchall()
            print("  [sqlite] %s  (%d 表)" % (path, len(rows)))
            for name, sql in rows[:40]:
                try:
                    n = cur.execute('select count(*) from "%s"' % name.replace('"', '""')).fetchone()[0]
                except Exception:
                    n = "?"
                print("    - %-28s rows=%-6s %s" % (name, n, (sql or "").replace("\n", " ")[:110]))
                if not brief and n not in ("?", 0):
                    try:
                        cols = [d[0] for d in cur.execute('select * from "%s" limit 1' % name.replace('"', '""')).description]
                        print("        cols: %s" % cols)
                        if n <= 8:
                            for r in cur.execute('select * from "%s" limit 8' % name.replace('"', '""')).fetchall():
                                print("        row: %s" % (str(r)[:220],))
                    except Exception:
                        pass
            con.close()
            ok = True
            break
        except Exception as e:  # noqa
            last = e
    if not ok:
        print("  [sqlite] %s 打不开: %s" % (path, last))


def cmd_tree(root):
    print_tree(root, "data 根目录")
    worlds = os.path.join(root, "worlds")
    wl = list_dirs(worlds)
    print("\n== worlds/ 世界存档（%d 个）==" % len(wl))
    for w in wl:
        d = os.path.join(worlds, w)
        n, tot = walk_stats(d)
        print("- %s   文件 %d  %.1f MB" % (w, n, tot / 1048576.0))
        subs = list_dirs(d)
        if subs:
            print("    子目录: %s" % ", ".join(subs[:20]))
        f0 = [f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))]
        for f in sorted(f0)[:25]:
            p = os.path.join(d, f)
            print("      %9d  %-7s %s" % (os.path.getsize(p), magic(p), f))
    # 开发工程（和世界同 id 的 data\w<id>\）
    wdev = [d for d in list_dirs(root) if d.startswith("w") and d != "worlds" and not os.path.exists(os.path.join(worlds, d))]
    for w in wdev:
        d = os.path.join(root, w)
        print()
        print_tree(d, "开发工程 data\\%s" % w)
        ugc = os.path.join(d, "ugc")
        if os.path.isdir(ugc):
            print("  ugc 下: %s" % ", ".join(os.listdir(ugc)[:30]))


def cmd_sqlite(root):
    print("== SQLite 文件（%s 全盘找 magic=SQLite）==" % root)
    hits = find_sqlite(root)
    if not hits:
        print("(没找到 SQLite；存档可能是私有二进制/JSON)")
        return
    for p in hits[:20]:
        dump_sqlite(p)


def cmd_registry(root):
    print("== 世界注册表候选（data 顶层 + miniworddata110 顶层，名字像 world/list/index/local/save 的文件）==")
    root_data = os.path.dirname(root.rstrip("\\/"))
    cands = []
    pat = re.compile(r"(world|map|save|list|index|record|local|recent|history)", re.I)
    for base, depth in ((root, 1), (root_data, 1)):
        if not os.path.isdir(base):
            continue
        for name in os.listdir(base):
            p = os.path.join(base, name)
            if os.path.isfile(p) and pat.search(name):
                cands.append(p)
    for p in cands:
        sz = os.path.getsize(p)
        print("- %s  (%d B, %s)" % (p, sz, magic(p)))
        try:
            with open(p, "rb") as f:
                head = f.read(400)
            if head[:1] in (b"{", b"["):
                print("    json head:", head[:300].decode("utf-8", "replace").replace("\n", " "))
            elif head[:16] == b"SQLite format 3\x00":
                dump_sqlite(p, brief=True)
            else:
                print("    head:", head[:60])
        except OSError as e:
            print("    read err:", e)
    # 搜世界 id / 世界名的引用
    worlds = os.path.join(root, "worlds")
    wl = list_dirs(worlds)
    print("\n== 在 data 顶层与 miniworddata110 顶层里搜「世界 id」被谁引用（最多 3 个世界）==")
    needles = []
    for w in wl[:3]:
        core = w[1:] if w[:1] in ("w", "W") else w
        needles.append(core)
    for base in (root, root_data, os.path.join(root_data, "mmkv") if os.path.isdir(os.path.join(root_data, "mmkv")) else None):
        if not base or not os.path.isdir(base):
            continue
        for name in os.listdir(base):
            p = os.path.join(base, name)
            if not os.path.isfile(p):
                continue
            try:
                if os.path.getsize(p) > 40 * 1024 * 1024:
                    continue
                with open(p, "rb") as f:
                    data = f.read()
            except OSError:
                continue
            for nd in needles:
                for enc in ("utf-8", "utf-16-le"):
                    i = data.find(nd.encode(enc))
                    if i >= 0:
                        ctx = data[max(0, i - 50): i + len(nd) + 50].decode(enc, "replace").replace("\n", " ")
                        print("- 引用命中 [%s] %s  (世界 %s)" % (enc, p, nd))
                        print("    …%s…" % ctx)
                        break
    print("\n(若没有任何引用 → 游戏可能是直接扫描 worlds 目录；若有 sqlite/json/mmkv 命中 → 那就是世界列表)")


def cmd_scripts(root):
    print("== 脚本组件目录 & .script 格式 ==")
    found_dir = None
    for dp, dns, fns in os.walk(root):
        if os.path.basename(dp).lower() == "scripts":
            found_dir = dp
            print("脚本目录: %s" % dp)
            for f in sorted(os.listdir(dp)):
                p = os.path.join(dp, f)
                if os.path.isdir(p):
                    print("  [dir] %s" % f)
                    for f2 in sorted(os.listdir(p))[:20]:
                        p2 = os.path.join(p, f2)
                        print("      %10d %s" % (os.path.getsize(p2), f2))
                else:
                    print("  [file] %-50s %d B  %s" % (f, os.path.getsize(p), magic(p)))
            break
    if not found_dir:
        print("没找到 scripts 目录")
        return
    import zipfile
    for f in sorted(os.listdir(found_dir)):
        p = os.path.join(found_dir, f)
        if os.path.isfile(p) and f.lower().endswith(".script"):
            with open(p, "rb") as fh:
                head = fh.read(16)
            print("\n- .script: %s  (%d B)" % (f, os.path.getsize(p)))
            print("    head: %s  %r" % (head.hex(), head))
            print("    is_zipfile: %s" % zipfile.is_zipfile(p))
            try:
                z = zipfile.ZipFile(p)
                for zi in z.infolist():
                    enc = bool(zi.flag_bits & 0x1)
                    print("    entry %-40r size=%-8d %s" % (zi.filename, zi.file_size, "ENCRYPTED(flag=1)" if enc else "plain"))
                    if not enc:
                        try:
                            print("        head: %r" % z.read(zi.filename)[:120])
                        except Exception as e:  # noqa
                            print("        read err:", e)
                # 试空密码
                for zi in z.infolist():
                    if zi.flag_bits & 0x1:
                        try:
                            d = z.read(zi.filename, pwd=b"")
                            print("        (空密码能读!) %r" % d[:80])
                        except Exception as e:  # noqa
                            print("        空密码读失败: %s: %s" % (type(e).__name__, e))
            except Exception as e:  # noqa
                print("    zip err: %s: %s" % (type(e).__name__, e))


# ---------------- UGC 3.0 工程结构（用户路线：造本地工程 → 进游戏云同步 → 调试 → 发布） ----------------
def _tiny_text(p, n=500):
    try:
        with open(p, "rb") as f:
            return f.read(n).decode("utf-8", "replace").replace("\r", " ").replace("\n", " ")
    except OSError:
        return ""


def cmd_ugc(root, needle=None):
    print("== UGC 3.0 开发工程 data\\w*\\ugc 结构 ==")
    projs = []
    for d in list_dirs(root):
        if d == "worlds":
            continue
        p = os.path.join(root, d)
        if os.path.isdir(os.path.join(p, "ugc")):
            projs.append((d, p))
    if not projs:
        print("没找到带 ugc\\ 的工程目录（%s\\w*\\ugc）" % root)
        return
    for d, p in projs[:4]:
        ugc = os.path.join(p, "ugc")
        n, tot = walk_stats(p)
        print("\n### 工程 data\\%s   (%d 文件, %.1f MB)" % (d, n, tot / 1048576.0))
        # 工程根
        f0 = []
        for fn in sorted(os.listdir(p)):
            fp = os.path.join(p, fn)
            if os.path.isfile(fp):
                f0.append((fn, os.path.getsize(fp)))
        print("  根文件: %s" % (", ".join("%s(%dB,%s)" % (fn, sz, magic(os.path.join(p, fn))) for fn, sz in f0[:25]) or "(无)"))
        for fn, sz in f0:
            fp = os.path.join(p, fn)
            m = magic(fp)
            if sz < 20000 and (m in ("JSON?", "SQLite") or fn.lower().endswith((".json", ".cfg", ".ini", ".txt"))):
                if m == "SQLite":
                    dump_sqlite(fp, brief=True)
                else:
                    print("    [%s] %s" % (fn, _tiny_text(fp, 400)))
        # ugc 一级/二级
        print("  ugc\\ 结构:")
        for name in sorted(os.listdir(ugc)):
            sp = os.path.join(ugc, name)
            if os.path.isdir(sp):
                n1, t1 = walk_stats(sp)
                print("    [dir] %-18s %4d files %8.1f KB" % (name, n1, t1 / 1024.0))
                for sub in sorted(os.listdir(sp))[:14]:
                    ssp = os.path.join(sp, sub)
                    if os.path.isdir(ssp):
                        n2, t2 = walk_stats(ssp)
                        print("          %-26s %3d files %8.1f KB" % (sub + "/", n2, t2 / 1024.0))
                    else:
                        print("          %-26s %8d B %s" % (sub, os.path.getsize(ssp), magic(ssp)))
            else:
                print("    [file] %-18s %8d B %s" % (name, os.path.getsize(sp), magic(sp)))
        # 小文本文件（找 name/id 字段最有用）
        small = []
        for dp, _dn, fns in os.walk(ugc):
            for fn in fns:
                fp = os.path.join(dp, fn)
                try:
                    if os.path.getsize(fp) <= 3000 and fn.lower().endswith((".json", ".cfg", ".ini", ".txt", ".xml", ".manifest", ".desc")):
                        small.append(fp)
                except OSError:
                    pass
        print("  小 json/cfg/txt 文件（最多 25 个，看 name/id 字段在哪）:")
        for fp in small[:25]:
            print("    %s: %s" % (os.path.relpath(fp, p), _tiny_text(fp, 260)))
        # sqlite
        for sq in find_sqlite(p)[:6]:
            dump_sqlite(sq, brief=True)
        # 世界 id / 指定字符串 在该工程里被谁引用
        id_core = d[1:] if d[:1] in ("w", "W") else d
        searches = [("工程id", id_core)]
        if needle:
            searches.append(("指定串", needle))
        for label, nd in searches:
            hits = 0
            for dp, _dn, fns in os.walk(p):
                for fn in fns:
                    fp = os.path.join(dp, fn)
                    try:
                        if os.path.getsize(fp) > 30 * 1024 * 1024:
                            continue
                        data = open(fp, "rb").read()
                    except OSError:
                        continue
                    for enc in ("utf-8", "utf-16-le"):
                        i = data.find(nd.encode(enc))
                        if i >= 0:
                            ctx = data[max(0, i - 60): i + len(nd) + 60].decode(enc, "replace").replace("\n", " ")
                            print("  [%s 引用 命中 %s] %s" % (label, enc, os.path.relpath(fp, p)))
                            print("      …%s…" % ctx)
                            hits += 1
                            break
            if not hits:
                print("  [%s] 在工程文件里没找到引用" % label)


# ---------------- 世界身份校验（来自《海贼王生存》迁移研究：世界ID = 高32计数器 + 低32账号UIN；wdesc.fb[00]=8字节ID；wdesc.ex=加密凭证 76B工坊下载 / 372~536B本地自建） ----------------
def _b64_info(text):
    import base64
    t = "".join(text.split())
    if not t:
        return None, None
    try:
        raw = base64.b64decode(t + "=" * (-len(t) % 4))
        return len(raw), raw[:8].hex()
    except Exception:
        return None, None


def _ex_class(n):
    if n is None:
        return "-"
    if n == 76:
        return "76B 工坊下载版凭证(只读)"
    if n in (372, 400, 496, 536):
        return "%dB 本地自建版凭证(可编辑)" % n
    return "%dB ?" % n


def cmd_wdesc(root):
    print("== 世界身份校验（wdesc.fb 的 8 字节世界ID / wdesc.ex 凭证长度）==")
    cands = []
    for base in (root, os.path.join(root, "worlds")):
        if not os.path.isdir(base):
            continue
        for d in list_dirs(base):
            if re.match(r"^[wW]\d+$", d):
                cands.append((base, d))
    if not cands:
        print("没找到 w<数字> 目录（%s 与 %s\\worlds）" % (root, root))
        return
    rows = []
    for base, d in cands:
        p = os.path.join(base, d)
        loc = ("data\\" + d) if base == root else ("data\\worlds\\" + d)
        wid = int(d[1:])
        if wid >= 1 << 64:
            continue
        fb = os.path.join(p, "wdesc.fb")
        ex = os.path.join(p, "wdesc.ex")
        r = {"loc": loc, "wid": wid, "high": wid >> 32, "low": wid & 0xFFFFFFFF,
             "fb": os.path.getsize(fb) if os.path.isfile(fb) else -1,
             "match": "", "exn": None, "uinoff": []}
        if os.path.isfile(fb):
            try:
                data = open(fb, "rb").read()
            except OSError:
                data = b""
            le = wid.to_bytes(8, "little")
            be = wid.to_bytes(8, "big")
            i = data.find(le)
            j = data.find(be)
            if i >= 0:
                r["match"] = "✓LE@%d" % i
            elif j >= 0:
                r["match"] = "✓BE@%d" % j
            else:
                r["match"] = "✗目录名≠fb内ID"
            u4 = r["low"].to_bytes(4, "little")
            st = 0
            while len(r["uinoff"]) < 4:
                k = data.find(u4, st)
                if k < 0:
                    break
                r["uinoff"].append(k)
                st = k + 1
        if os.path.isfile(ex):
            try:
                txt = open(ex, "r", encoding="ascii", errors="ignore").read()
                r["exn"], _ = _b64_info(txt)
            except OSError:
                pass
        rows.append(r)
    print("%-30s %-19s %-8s %-6s %-32s %s" % ("目录", "世界ID 高32_低32", "fb大小", "ex长", "ex类别", "ID校验 / 低32(UIN)出现偏移"))
    for r in rows:
        print("%-30s %08X_%08X %-8s %-6s %-32s %s  uin@%s" % (
            r["loc"], r["high"], r["low"], r["fb"], r["exn"] if r["exn"] is not None else "-",
            _ex_class(r["exn"]), r["match"], r["uinoff"][:4]))
    byid = {}
    for r in rows:
        byid.setdefault(r["wid"], []).append(r["loc"])
    for k, v in byid.items():
        if len(v) > 1:
            print("!! 世界ID撞车: %d → %s（两目录同ID，游戏里只会出现一个）" % (k, ", ".join(v)))
    from collections import Counter
    low = Counter(r["low"] for r in rows).most_common(1)[0][0]
    mx = max(r["high"] for r in rows)
    nxt = ((mx + 1) << 32) | low
    print("\n推断：当前账号 UIN（低32位）= %d (0x%08X)，已用最高计数器 = 0x%X" % (low, low, mx))
    print("下一个可用世界ID: %d" % nxt)
    print("  目录名: w%d   （data\\ 下或 data\\worlds\\ 下）" % nxt)
    print("  wdesc.fb 内 8 字节 ID 也必须等于它（小端 LE: %s），并需配一份本地自建版 wdesc.ex（372~536B 那个模板）" % nxt.to_bytes(8, "little").hex(" "))
    print("只改目录名不改 wdesc.fb[00] → 游戏直接忽略该目录；两目录同 ID → 只显示一个。")


# ---------------- 快照 / 对比（看游戏某个动作改了哪些文件） ----------------
def _snap_path():
    return os.path.join(os.environ.get("TEMP") or os.environ.get("TMP") or ".", "mw_snapshot.json")


def _take_snap(root):
    snap = {}
    for dp, _dn, fns in os.walk(root):
        for fn in fns:
            p = os.path.join(dp, fn)
            try:
                st = os.stat(p)
            except OSError:
                continue
            snap[os.path.relpath(p, root)] = [st.st_size, st.st_mtime_ns]
    top = os.path.dirname(root.rstrip("\\/"))
    try:
        for name in os.listdir(top):
            p = os.path.join(top, name)
            if os.path.isfile(p):
                st = os.stat(p)
                snap["@top/" + name] = [st.st_size, st.st_mtime_ns]
    except OSError:
        pass
    return snap


def cmd_snapshot(root, out=None):
    out = out or _snap_path()
    snap = _take_snap(root)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(snap, f)
    print("快照完成: %d 个文件 → %s" % (len(snap), out))
    print("现在去游戏里做一个动作（改世界名 / 新建世界 / 保存脚本 / 云同步 / 发布…），回来再跑: python probe_world.py diff")


def cmd_diff(root, snap_file=None):
    snap_file = snap_file or _snap_path()
    if not os.path.isfile(snap_file):
        print("没有快照文件 %s —— 先跑: python probe_world.py snapshot" % snap_file)
        return
    old = json.load(open(snap_file, encoding="utf-8"))
    cur = _take_snap(root)
    added = sorted(k for k in cur if k not in old)
    removed = sorted(k for k in old if k not in cur)
    changed = sorted(k for k in cur if k in old and (cur[k][0] != old[k][0] or cur[k][1] != old[k][1]))
    print("== diff: 新增 %d / 变化 %d / 消失 %d ==" % (len(added), len(changed), len(removed)))
    def show(tag, keys, lim):
        for k in keys[:lim]:
            if k in cur:
                sz, mt = cur[k]
                ts = time.strftime("%H:%M:%S", time.localtime(mt / 1e9))
                oldsz = old.get(k, ["-", 0])[0]
                print("  [%s] %-6s %s  (%s B → %s B, %s)" % (tag, "", k, oldsz, sz, ts))
            else:
                print("  [%s] %s" % (tag, k))
        if len(keys) > lim:
            print("  … 还有 %d 个 %s" % (len(keys) - lim, tag))
    show("新增", added, 80)
    show("变化", changed, 80)
    show("消失", removed, 30)
    print("\n解读：改世界名/新建世界时命中的 json/sqlite/cfg → 世界注册表/名字字段；")
    print("      保存脚本时命中的 .script / *_temp → 脚本写入点；云同步时命中的缓存/上传队列文件 → 同步机制落点。")
    print("(再看一遍就更新快照: python probe_world.py snapshot)")


def main(argv=None):
    ap = argparse.ArgumentParser(description="探测迷你世界存档结构（只读）")
    ap.add_argument("what", nargs="?", default="all",
                    choices=["all", "tree", "sqlite", "registry", "scripts", "ugc", "wdesc", "snapshot", "diff"])
    ap.add_argument("--data-dir", default=DEFAULT_ROOT, help=r"默认 %%APPDATA%%\miniworddata110\data")
    ap.add_argument("--name", default=None, help="ugc: 额外在这个工程里搜的字符串（如世界显示名）")
    ap.add_argument("--snap", default=None, help="snapshot/diff 的快照文件（默认 %%TEMP%%\\mw_snapshot.json）")
    args = ap.parse_args(argv)
    if os.name != "nt":
        print("这个脚本要在 Windows 上跑（当前不是 Windows）。")
        return 1
    root = args.data_dir
    if not os.path.isdir(root):
        print("data 目录不存在: %s" % root)
        return 2
    print("data 目录: %s\n" % root)
    if args.what in ("all", "tree"):
        cmd_tree(root)
        print()
    if args.what in ("all", "wdesc"):
        cmd_wdesc(root)
        print()
    if args.what in ("all", "registry"):
        cmd_registry(root)
        print()
    if args.what in ("all", "sqlite"):
        cmd_sqlite(root)
        print()
    if args.what in ("all", "scripts"):
        cmd_scripts(root)
        print()
    if args.what in ("all", "ugc"):
        cmd_ugc(root, args.name)
        print()
    if args.what == "snapshot":
        cmd_snapshot(root, args.snap)
    if args.what == "diff":
        cmd_diff(root, args.snap)
    return 0


if __name__ == "__main__":
    sys.exit(main())