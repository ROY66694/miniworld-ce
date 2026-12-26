#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""actlog_report.py — 把 modgen/logs/actions.jsonl 渲染成一个可离线打开的 HTML 时间线。

用法（任意 python，纯标准库）:
  python tools/actlog_report.py                    # → modgen/logs/timeline.html
  python tools/actlog_report.py --last 200         # 只取最近 200 条
  python tools/actlog_report.py --refresh 5        # 页面每 5 秒自动刷新（边跑边看）
  python tools/actlog_report.py --out D:\\tl.html  # 自定义输出路径
  python tools/actlog_report.py --open             # 生成后顺手用默认浏览器打开

页面右上角可切 日志详细度（精简 / 标准 / 详细）+ 勾「只看失败」，选择存在浏览器 localStorage。
记录里有 zh 字段（中文标题/要点/原因/建议/日志摘录）就优先显示中文；旧记录回退显示 summary。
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
  .bar{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-top:9px}
  .seg{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden;background:var(--panel2)}
  .seg button{border:0;background:transparent;color:var(--dim);font:inherit;font-size:12.5px;padding:4px 14px;cursor:pointer}
  .seg button + button{border-left:1px solid var(--line)}
  .seg button:hover{color:var(--text)}
  .seg button.on{background:#2b3a55;color:#e5ecf6;font-weight:600}
  .ck{display:inline-flex;align-items:center;gap:6px;font-size:12.5px;color:var(--dim);cursor:pointer;user-select:none}
  .ck input{accent-color:#ef4444;cursor:pointer}
  .lvtip{color:var(--dim);font-size:12px;margin-left:auto}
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
  .cat{font-size:11.5px;padding:1px 8px;border-radius:5px;background:rgba(125,211,252,.10);color:#9ecbe8;border:1px solid rgba(125,211,252,.18)}
  .tool{color:var(--tool);font-weight:600}
  .cmd{color:var(--cmd);font-family:Consolas,Menlo,monospace;font-size:12.5px}
  .ms{margin-left:auto;color:var(--dim);font-size:12px;font-family:Consolas,Menlo,monospace}
  .title{margin-top:4px;color:#eef3fa;word-break:break-word;font-size:14.5px}
  .why,.hint{margin-top:5px;font-size:13px;word-break:break-word}
  .why b,.hint b{display:inline-block;font-weight:600;font-size:11.5px;padding:0 6px;border-radius:4px;margin-right:6px}
  .why{color:#fecaca} .why b{background:rgba(248,113,113,.16);color:#fca5a5}
  .hint{color:#bbf7d0} .hint b{background:rgba(74,222,128,.14);color:#86efac}
  ul.bullets{margin:6px 0 0;padding-left:18px;color:#c7d0de;font-size:13px}
  ul.bullets li{margin:2px 0;word-break:break-word}
  ul.bullets li::marker{color:var(--dim)}
  .logs{margin-top:6px;background:#0b0d11;border:1px dashed var(--line);border-radius:8px;padding:6px 10px;font-size:12px;
        font-family:Consolas,Menlo,monospace;color:#9fb0c8;white-space:pre-wrap;word-break:break-all;max-height:130px;overflow:auto}
  .logs b{display:block;color:var(--dim);font-weight:400;font-family:"Microsoft YaHei UI",sans-serif;font-size:11px;margin-bottom:2px}
  details{margin-top:6px}
  details summary{cursor:pointer;color:var(--dim);font-size:12px;user-select:none}
  details summary:hover{color:var(--text)}
  pre{background:#0b0d11;border:1px solid var(--line);border-radius:8px;padding:10px 12px;font-size:12px;
      font-family:Consolas,Menlo,monospace;white-space:pre-wrap;word-break:break-all;color:#b9c3d4;max-height:360px;overflow:auto;margin:8px 0 2px}
  .kv{color:var(--dim);font-size:12px;margin:2px 0 0}
  .empty{color:var(--dim);text-align:center;padding:60px 0}
  footer{color:var(--dim);font-size:12px;text-align:center;padding:26px 0 10px}
  /* —— 详细度三档：精简 / 标准 / 详细 —— */
  body[data-level="min"] .lvl-std{display:none}
  body[data-level="min"] .lvl-detail{display:none}
  body[data-level="std"] .lvl-detail{display:none}
  body[data-level="std"] li.b-more{display:none}
</style>
</head>
<body data-level="std">
<header>
  <h1>AI 操作时间线 <small>modgen / tools · actions.jsonl</small></h1>
  <div class="chips">
    <span class="chip">条目 <b>__TOTAL__</b></span>
    <span class="chip ok">OK <b>__OKS__</b></span>
    <span class="chip fail">FAIL <b>__FAILS__</b></span>
    <span class="chip">总耗时 <b>__MS__</b></span>
    <span class="chip">范围 <b>__RANGE__</b></span>
    <input id="q" placeholder="过滤：工具 / 子命令 / 中文摘要 / 参数…">
  </div>
  <div class="bar">
    <span class="seg" role="group" aria-label="日志详细度">
      <button type="button" data-lv="min" title="只显示一行中文标题">精简</button>
      <button type="button" data-lv="std" class="on" title="一行标题 + 要点 + 失败原因/建议">标准</button>
      <button type="button" data-lv="detail" title="全部要点 + 脚本日志摘录 + 参数与原始详情">详细</button>
    </span>
    <label class="ck"><input type="checkbox" id="onlyfail"> 只看失败</label>
    <span class="lvtip">详细度选择会记住（浏览器本地保存）</span>
  </div>
</header>
<main id="list">
__CARDS__
</main>
<footer>生成于 __NOW__ · 数据源 __SRC__ · 共 __TOTAL__ 条（按时间正序）</footer>
<script>
(function(){
  var KEY = 'mwce_actlog_ui';
  var st = {lv: 'std', fail: false};
  try {
    var s = JSON.parse(localStorage.getItem(KEY) || '{}');
    if (s && (s.lv === 'min' || s.lv === 'std' || s.lv === 'detail')) st.lv = s.lv;
    if (s && s.fail) st.fail = true;
  } catch (e) {}
  function save(){ try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) {} }
  var q = document.getElementById('q');
  var of = document.getElementById('onlyfail');
  var btns = document.querySelectorAll('.seg button[data-lv]');
  function apply(){
    document.body.dataset.level = st.lv;
    btns.forEach(function(b){ b.classList.toggle('on', b.dataset.lv === st.lv); });
    if (of) of.checked = st.fail;
    var kw = (q && q.value.trim().toLowerCase()) || '';
    var cards = document.querySelectorAll('.card');
    var shown = 0;
    cards.forEach(function(c){
      var hit = (!kw || c.dataset.k.indexOf(kw) >= 0) && (!st.fail || c.classList.contains('fail'));
      c.style.display = hit ? '' : 'none';
      if (hit) shown++;
    });
    var filtering = !!kw || st.fail;
    document.querySelectorAll('.day').forEach(function(d){ d.style.display = filtering ? 'none' : ''; });
    var s = document.getElementById('hit');
    if (filtering) {
      if (!s) {
        s = document.createElement('span'); s.id = 'hit'; s.className = 'chip';
        var host = (q && q.parentNode) || document.querySelector('.chips');
        host.insertBefore(s, q || null);
      }
      s.textContent = '显示 ' + shown + ' 条'; s.style.display = '';
    } else if (s) { s.style.display = 'none'; }
  }
  btns.forEach(function(b){ b.addEventListener('click', function(){ st.lv = b.dataset.lv; save(); apply(); }); });
  if (of) of.addEventListener('change', function(){ st.fail = of.checked; save(); apply(); });
  if (q) q.addEventListener('input', apply);
  apply();
})();
</script>
</body>
</html>
"""

ENTRY_CARD = r"""<div class="card __CLS__" data-k="__KEY__">
  <div class="row1">
    <span class="t">__TIME__</span>
    <span class="badge __BCLS__">__BADGE__</span>
    __CAT__
    <span class="tool">__TOOL__</span>
    <span class="cmd">__CMD__</span>
    <span class="ms">__MS__</span>
  </div>
  <div class="title">__TITLE__</div>
  __WHY__
  __BULLETS__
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


def _zh_of(e):
    z = e.get("zh")
    return z if isinstance(z, dict) else {}


def _why_html(z):
    parts = []
    if z.get("why"):
        parts.append('<div class="why"><b>原因</b>%s</div>' % _esc(z.get("why")))
    if z.get("hint"):
        parts.append('<div class="hint"><b>建议</b>%s</div>' % _esc(z.get("hint")))
    return "".join(parts)


def _bullets_html(z):
    bs = [b for b in (z.get("bullets") or []) if str(b).strip()]
    if not bs:
        return ""
    lis = []
    for i, b in enumerate(bs[:10]):
        cls = ' class="b-more"' if i >= 3 else ""
        lis.append("<li%s>%s</li>" % (cls, _esc(b)))
    return '<ul class="bullets lvl-std">%s</ul>' % "".join(lis)


def _logs_html(z):
    lg = [x for x in (z.get("logs") or []) if str(x).strip()]
    if not lg:
        return ""
    body = "\n".join(str(x) for x in lg[:3])
    return '<div class="logs lvl-detail"><b>脚本 / 游戏日志摘录（最多 3 条，详细档可见）</b>%s</div>' % _esc(body)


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
        z = _zh_of(e)
        cat_html = ('<span class="cat">%s</span>' % _esc(z.get("cat"))) if z.get("cat") else ""
        title = z.get("title") or e.get("summary") or ""
        detail_parts = []
        argv = e.get("argv") or []
        if argv:
            detail_parts.append("argv:\n" + _pretty(json.dumps(argv, ensure_ascii=False)))
        if e.get("detail"):
            d = e["detail"]
            detail_parts.append("detail:\n" + _pretty(d if isinstance(d, str) else json.dumps(d, ensure_ascii=False)))
        details = _logs_html(z)
        if detail_parts:
            details += ("<details class=\"lvl-detail\"><summary>参数 / 原始详情（详细档可见）</summary><pre>%s</pre></details>"
                        % _esc("\n\n".join(detail_parts)))
        key = " ".join([str(e.get("tool", "")), str(e.get("cmd", "")), str(e.get("summary", "")),
                        " ".join(str(a) for a in argv), str(e.get("detail", ""))[:600],
                        str(z.get("title", "")), " ".join(str(b) for b in (z.get("bullets") or [])),
                        str(z.get("why", ""))]).lower()
        card = (ENTRY_CARD
                .replace("__CLS__", cls)
                .replace("__BCLS__", bcls)
                .replace("__BADGE__", badge)
                .replace("__CAT__", cat_html)
                .replace("__TIME__", _esc(tm[11:] if len(tm) >= 19 else tm))
                .replace("__TOOL__", _esc(e.get("tool") or ""))
                .replace("__CMD__", _esc(e.get("cmd") or ""))
                .replace("__MS__", _esc(_fmt_ms(e.get("ms"))))
                .replace("__TITLE__", _esc(title))
                .replace("__WHY__", _why_html(z))
                .replace("__BULLETS__", _bullets_html(z))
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
    ap = argparse.ArgumentParser(description="生成 AI 操作时间线 HTML（三档详细度 + 只看失败）")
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