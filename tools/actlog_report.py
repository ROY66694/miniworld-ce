#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""actlog_report.py — 把 modgen/logs/actions.jsonl 渲染成一个可离线打开的 HTML 时间线。

用法（任意 python，纯标准库）:
  python tools/actlog_report.py                    # → modgen/logs/timeline.html
  python tools/actlog_report.py --last 200         # 只取最近 200 条
  python tools/actlog_report.py --refresh 5        # 页面每 5 秒自动刷新（边跑边看）
  python tools/actlog_report.py --out D:\\tl.html  # 自定义输出路径
  python tools/actlog_report.py --open             # 生成后顺手用默认浏览器打开
"""
import argparse
import html
import json
import os
import time
import webbrowser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_LOG = os.path.join(ROOT, "modgen", "logs", "actions.jsonl")
DEFAULT_OUT = os.path.join(ROOT, "modgen", "logs", "timeline.html")

PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI 操作时间线 · modgen</title>
__REFRESH__
<style>
  :root{
    --bg:#0f1115; --panel:#161a21; --panel2:#1c222c; --line:#232a35;
    --text:#d8dee9; --dim:#7c8698; --ok:#4ade80; --fail:#f87171; --tool:#7dd3fc; --cmd:#fbbf24;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 "Microsoft YaHei UI","PingFang SC",system-ui,sans-serif}
  header{position:sticky;top:0;z-index:5;background:rgba(15,17,21,.94);border-bottom:1px solid var(--line);padding:14px 22px}
  h1{margin:0 0 8px;font-size:17px;font-weight:600;color:#e5ecf6}
  h1 small{font-weight:400;color:var(--dim);font-size:12px;margin-left:8px}
  .chips{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
  .chip{background:var(--panel2);border:1px solid var(--line);border-radius:999px;padding:3px 12px;font-size:12px;color:var(--dim)}
  .chip b{color:var(--text);font-weight:600}
  .chip.ok b{color:var(--ok)} .chip.fail b{color:var(--fail)}
  input#q{margin-left:auto;background:var(--panel2);border:1px solid var(--line);color:var(--text);border-radius:8px;
          padding:6px 12px;font-size:13px;width:260px;outline:none}
  input#q:focus{border-color:#3b82f6}
  main{max-width:1080px;margin:0 auto;padding:18px 22px 60px}
  .day{margin:26px 0 8px;color:var(--dim);font-size:12px;letter-spacing:.08em;text-transform:uppercase;display:flex;align-items:center;gap:12px}
  .day::after{content:"";flex:1;height:1px;background:var(--line)}
  .card{position:relative;background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:10px 14px 10px 20px;margin:8px 0}
  .card::before{content:"";position:absolute;left:0;top:0;bottom:0;width:4px;border-radius:10px 0 0 10px;background:#475569}
  .card.ok::before{background:var(--ok)} .card.fail::before{background:var(--fail)}
  .row1{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
  .t{font-family:Consolas,Menlo,monospace;color:var(--dim);font-size:12.5px}
  .badge{font-family:Consolas,Menlo,monospace;font-size:11px;font-weight:700;padding:1px 7px;border-radius:5px;letter-spacing:.04em}
  .badge.ok{background:rgba(74,222,128,.14);color:var(--ok)}
  .badge.fail{background:rgba(248,113,113,.14);color:var(--fail)}
  .badge.none{background:rgba(124,134,152,.14);color:var(--dim)}
  .tool{color:var(--tool);font-weight:600}
  .cmd{color:var(--cmd);font-family:Consolas,Menlo,monospace;font-size:12.5px}
  .ms{margin-left:auto;color:var(--dim);font-size:12px;font-family:Consolas,Menlo,monospace}
  .sum{margin-top:4px;color:#e5ecf6;word-break:break-word}
  details{margin-top:6px}
  details summary{cursor:pointer;color:var(--dim);font-size:12px;user-select:none}
  details summary:hover{color:var(--text)}
  pre{background:#0b0d11;border:1px solid var(--line);border-radius:8px;padding:10px 12px;font-size:12px;
      font-family:Consolas,Menlo,monospace;white-space:pre-wrap;word-break:break-all;color:#b9c3d4;max-height:360px;overflow:auto;margin:8px 0 2px}
  .kv{color:var(--dim);font-size:12px;margin:2px 0 0}
  .empty{color:var(--dim);text-align:center;padding:60px 0}
  footer{color:var(--dim);font-size:12px;text-align:center;padding:26px 0 10px}
</style>
</head>
<body>
<header>
  <h1>AI 操作时间线 <small>modgen / tools · actions.jsonl</small></h1>
  <div class="chips">
    <span class="chip">条目 <b>__TOTAL__</b></span>
    <span class="chip ok">OK <b>__OKS__</b></span>
    <span class="chip fail">FAIL <b>__FAILS__</b></span>
    <span class="chip">总耗时 <b>__MS__</b></span>
    <span class="chip">范围 <b>__RANGE__</b></span>
    <input id="q" placeholder="过滤：工具 / 子命令 / 摘要 / 参数…">
  </div>
</header>
<main id="list">
__CARDS__
</main>
<footer>生成于 __NOW__ · 数据源 __SRC__ · 共 __TOTAL__ 条（按时间正序）</footer>
<script>
(function(){
  var q = document.getElementById('q');
  if(!q) return;
  q.addEventListener('input', function(){
    var kw = q.value.trim().toLowerCase();
    var cards = document.querySelectorAll('.card');
    var shown = 0;
    cards.forEach(function(c){
      var hit = !kw || c.dataset.k.toLowerCase().indexOf(kw) >= 0;
      c.style.display = hit ? '' : 'none';
      if(hit) shown++;
    });
    document.querySelectorAll('.day').forEach(function(d){ d.style.display = kw ? 'none' : ''; });
    var s = document.getElementById('hit');
    if(!s){ s = document.createElement('span'); s.id='hit'; s.className='chip'; q.parentNode.insertBefore(s, q); }
    s.textContent = kw ? ('命中 ' + shown) : '';
    s.style.display = kw ? '' : 'none';
  });
})();
</script>
</body>
</html>
"""

ENTRY_CARD = r"""<div class="card __CLS__" data-k="__KEY__">
  <div class="row1">
    <span class="t">__TIME__</span>
    <span class="badge __BCLS__">__BADGE__</span>
    <span class="tool">__TOOL__</span>
    <span class="cmd">__CMD__</span>
    <span class="ms">__MS__</span>
  </div>
  <div class="sum">__SUMMARY__</div>
  __DETAILS__
</div>
"""


def _esc(s):
    return html.escape("" if s is None else str(s), quote=True)


def _fmt_ms(ms):
    if ms is None:
        return ""
    try:
        ms = float(ms)
    except Exception:
        return str(ms)
    if ms < 1000:
        return "%dms" % int(ms)
    if ms < 60000:
        return "%.1fs" % (ms / 1000.0)
    return "%dm%02ds" % (int(ms // 60000), int((ms % 60000) // 1000))


def _pretty(s):
    """尽量把 JSON 串 pretty 一下。"""
    try:
        return json.dumps(json.loads(s), ensure_ascii=False, indent=2)
    except Exception:
        return s


def load_entries(log_path):
    out = []
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except Exception:
                    pass
    except FileNotFoundError:
        pass
    return out


def render(entries, src, now_str):
    total = len(entries)
    oks = sum(1 for e in entries if e.get("ok") is True)
    fails = sum(1 for e in entries if e.get("ok") is False)
    tot_ms = sum(int(e.get("ms") or 0) for e in entries)
    rng = ""
    if total:
        rng = "%s → %s" % (str(entries[0].get("time", ""))[5:16], str(entries[-1].get("time", ""))[5:16])

    cards = []
    last_day = None
    for e in entries:
        tm = str(e.get("time") or "")
        day = tm[:10]
        if day and day != last_day:
            cards.append('<div class="day">%s</div>' % _esc(day))
            last_day = day
        ok = e.get("ok")
        cls = bcls = "none"
        badge = "····"
        if ok is True:
            cls = bcls = "ok"
            badge = "OK"
        elif ok is False:
            cls = bcls = "fail"
            badge = "FAIL"
        detail_parts = []
        argv = e.get("argv") or []
        if argv:
            detail_parts.append("argv:\n" + _pretty(json.dumps(argv, ensure_ascii=False)))
        if e.get("detail"):
            d = e["detail"]
            detail_parts.append("detail:\n" + _pretty(d if isinstance(d, str) else json.dumps(d, ensure_ascii=False)))
        details = ""
        if detail_parts:
            details = ("<details><summary>参数 / 详情</summary><pre>%s</pre></details>"
                       % _esc("\n\n".join(detail_parts)))
        key = " ".join([str(e.get("tool", "")), str(e.get("cmd", "")), str(e.get("summary", "")),
                        " ".join(str(a) for a in argv), str(e.get("detail", ""))[:600]]).lower()
        card = (ENTRY_CARD
                .replace("__CLS__", cls)
                .replace("__BCLS__", bcls)
                .replace("__BADGE__", badge)
                .replace("__TIME__", _esc(tm[11:] if len(tm) >= 19 else tm))
                .replace("__TOOL__", _esc(e.get("tool") or ""))
                .replace("__CMD__", _esc(e.get("cmd") or ""))
                .replace("__MS__", _esc(_fmt_ms(e.get("ms"))))
                .replace("__SUMMARY__", _esc(e.get("summary") or ""))
                .replace("__DETAILS__", details)
                .replace("__KEY__", _esc(key)))
        cards.append(card)

    if not cards:
        cards.append('<div class="empty">还没有任何记录 —— 运行 modgen / tools 脚本后会自动出现。</div>')

    return (PAGE
            .replace("__TOTAL__", str(total))
            .replace("__OKS__", str(oks))
            .replace("__FAILS__", str(fails))
            .replace("__MS__", _esc(_fmt_ms(tot_ms) or "0ms"))
            .replace("__RANGE__", _esc(rng or "-"))
            .replace("__CARDS__", "\n".join(cards))
            .replace("__NOW__", _esc(now_str))
            .replace("__SRC__", _esc(src)))


def main():
    ap = argparse.ArgumentParser(description="生成 AI 操作时间线 HTML")
    ap.add_argument("--log", default=DEFAULT_LOG, help="actions.jsonl 路径")
    ap.add_argument("--out", default=DEFAULT_OUT, help="输出 HTML 路径")
    ap.add_argument("--last", type=int, default=500, help="只取最近 N 条（默认 500）")
    ap.add_argument("--refresh", type=int, default=0, help="每 N 秒自动刷新页面（0=不刷新）")
    ap.add_argument("--open", action="store_true", help="生成后用默认浏览器打开")
    a = ap.parse_args()

    entries = load_entries(a.log)
    if a.last and a.last > 0:
        entries = entries[-a.last:]
    page = render(entries, a.log, time.strftime("%Y-%m-%d %H:%M:%S"))
    if a.refresh and a.refresh > 0:
        page = page.replace("__REFRESH__", '<meta http-equiv="refresh" content="%d">' % a.refresh)
    else:
        page = page.replace("__REFRESH__", "")
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(page)
    print("timeline: %s (%d 条, %d KB)" % (a.out, len(entries), max(1, len(page.encode("utf-8")) // 1024)))
    if a.open:
        try:
            webbrowser.open("file:///" + os.path.abspath(a.out).replace("\\", "/"))
        except Exception as e:
            print("open failed:", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())