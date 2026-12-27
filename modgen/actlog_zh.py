# -*- coding: utf-8 -*-
"""actlog_zh.py — 把操作日志翻译成「人话」：中文标题 + 要点 + 失败原因 / 建议。

actlog.log(..., zh={...}) 存进 actions.jsonl 的 zh 字段（都可选）：
  {"title":   一句中文标题（悬浮窗/终端直接显示这句）
   "cat":     类别（脚本 / UI / 贴图 / 方块/道具 / 触发器 / 世界 / 模组包 / 查看 / 调试）
   "bullets": [中文要点…]（标准档显示前几条，详细档全显示）
   "why":     失败原因（人话）
   "hint":    下一步建议
   "logs":    [脚本 / 游戏日志摘录 ≤3 条]}

给 modgen.py 用：zh_for_modgen(args, out) / zh_for_exception(args, exc) / step_zh(s)
给 tools/*.py 用：zh_make(...) / err_zh(text)
"""
import json
import os
import re

# --------------------------------------------------------------------------- #
# 基础小工具
# --------------------------------------------------------------------------- #
def _s(v, n=160):
    s = "" if v is None else str(v)
    s = " ".join(s.replace("\r", " ").replace("\n", " ").split())
    return s if len(s) <= n else s[: max(1, n - 1)] + "…"


def _yn(v):
    return "是" if v else "否"


def _bn(p):
    if not p:
        return ""
    return os.path.basename(str(p).rstrip("\\/").replace("\\", "/"))


def _kb(n):
    try:
        n = float(n)
    except Exception:
        return str(n)
    if n < 1024:
        return "%d B" % int(n)
    if n < 1024 * 1024:
        return "%.1f KB" % (n / 1024.0)
    return "%.1f MB" % (n / 1024.0 / 1024.0)


def zh_make(title, cat="", bullets=None, why="", hint="", logs=None):
    """拼一个 zh 结构（空字段自动省略）。"""
    z = {"title": _s(title, 100)}
    if cat:
        z["cat"] = _s(cat, 12)
    bl = []
    for x in (bullets or []):
        x = _s(x, 160)
        if x and not x.rstrip().endswith(("：", ":")):
            bl.append(x)
    if bl:
        z["bullets"] = bl
    if why:
        z["why"] = _s(why, 200)
    if hint:
        z["hint"] = _s(hint, 200)
    lg = []
    for x in (logs or []):
        x = _s(x, 140)
        if x:
            lg.append(x)
    if lg:
        z["logs"] = lg[:3]
    return z


# --------------------------------------------------------------------------- #
# 英文报错 → 中文原因 + 建议
# --------------------------------------------------------------------------- #
ERR_RULES = [
    ("No game client connected",
     "游戏没连上 mwrc（没注入，或游戏重启过）",
     "重跑 mwrc\\start.ps1 注入一次，再重试"),
    ("native bridge attach previously timed out",
     "minidive 原生桥接上次 attach 超时（桥接挂了）",
     "重启游戏 / 客户端再试；world 类命令放进虚拟桌面(vdesk)里跑更稳"),
    ("bridge attach",
     "minidive 原生桥接 attach 失败",
     "重启游戏 / 客户端再试"),
    ("All connection attempts failed",
     "连不上 mwrc 的 MCP 端口（11460）",
     "先跑 mwrc\\start.ps1 把 mwrc 服务端开起来"),
    ("Connection refused",
     "连不上 mwrc 的 MCP 端口（11460）",
     "先跑 mwrc\\start.ps1 把 mwrc 服务端开起来"),
    ("ConnectError",
     "连不上 mwrc 的 MCP 端口（11460）",
     "先跑 mwrc\\start.ps1 把 mwrc 服务端开起来"),
    ("component not found",
     "找不到这个组件（名字对不上）",
     "先 modgen list 看现有组件的名字（displayName）"),
    ("not in editor",
     "游戏不在编辑模式",
     "先退出试玩回到编辑模式，再重跑"),
    ("no trigger component",
     "世界里没有触发器组件",
     "先把触发器组件建好 / 确认名字"),
    ("runModel click failed",
     "点不到「试玩」按钮（runModel）",
     "看游戏是不是不在编辑器界面，或弹窗挡住了"),
    ("INVALID_PARAMS",
     "MCP 工具参数不对（INVALID_PARAMS）",
     "对照工具 schema 检查参数名 / 必填项"),
    ("JSONDecodeError",
     "JSON 参数写错了",
     "检查引号、逗号、括号；PowerShell 里内层引号要转义"),
    ("Expecting property name",
     "JSON 参数写错了",
     "检查引号、逗号、括号；PowerShell 里内层引号要转义"),
    ("TimeoutError",
     "等太久超时了",
     "看游戏是不是卡住 / 弹了窗挡住；必要时先 modgen state 看一眼"),
    ("timed out",
     "等太久超时了",
     "看游戏是不是卡住 / 弹了窗挡住；必要时先 modgen state 看一眼"),
    ("timeout",
     "等太久超时了",
     "看游戏是不是卡住 / 弹了窗挡住；必要时先 modgen state 看一眼"),
    ("ModuleNotFoundError",
     "缺 Python 模块",
     "换对应的 venv python 跑，或先 pip install 缺的包"),
    ("Access is denied",
     "系统拒绝访问",
     "用管理员权限跑"),
    ("PermissionError",
     "权限不够",
     "用管理员权限跑，或看文件是不是被占用"),
    ("FileNotFoundError",
     "文件不存在",
     "检查路径 / 文件名是否写错"),
    ("No such file",
     "文件不存在",
     "检查路径 / 文件名是否写错"),
]


def err_zh(text):
    """英文报错 → (中文原因, 建议)。没命中就把原文裁短直接当原因（中文报错原样用）。"""
    t = _s(text, 800)
    low = t.lower()
    for k, why, hint in ERR_RULES:
        if k.lower() in low:
            return why, hint
    return _s(t, 110), ""


# --------------------------------------------------------------------------- #
# 英文步骤（steps）→ 中文
# --------------------------------------------------------------------------- #
def step_zh(s):
    """把 modgen 的 steps 里一句英文翻成中文；不认识的保留原文。"""
    t = _s(s, 200)
    if not t:
        return ""
    if t.startswith("CheckCmpCode"):
        return "语法检查：不通过" if "FAIL" in t else "语法检查：通过"
    if t.startswith("static_check -> FAIL"):
        return "Python 静态检查没通过（%s）" % t.split("(", 1)[-1].rstrip(")")
    m = re.match(r"mwctl fixwin ->\s*(.*)", t)
    if m:
        return "窗口归位（恢复 1296x759）：%s" % _s(m.group(1), 60)
    m = re.match(r"mwctl cursor release ->\s*(.*)", t)
    if m:
        return "释放光标（切到光标态）：%s" % _s(m.group(1), 50)
    m = re.match(r"open-ui (\S+) ->\s*(.*)", t)
    if m:
        return "打开 UI %s：%s" % (m.group(1), _s(m.group(2), 50))
    m = re.match(r"send-chat '(.*)' ->\s*(.*)", t)
    if m:
        return "发聊天消息「%s」：%s" % (m.group(1), _s(m.group(2), 40))
    m = re.match(r"updated code via component_code save \((.+)\)", t)
    if m:
        return "更新已有组件的代码（组件 %s）" % m.group(1)
    m = re.match(r"re-attach uiid -> attached=(\w+) saved=(\w+)", t)
    if m:
        return "重新挂到世界节点：挂上=%s 已保存=%s" % ("是" if m.group(1) == "True" else "否",
                                            "是" if m.group(2) == "True" else "否")
    m = re.match(r"re-attach failed \(keep going\):\s*(.*)", t)
    if m:
        return "重新挂载失败（不影响试玩，继续）：%s" % _s(m.group(1), 80)
    m = re.match(r"created component (\S+)", t)
    if m:
        return "新建组件（组件 ID %s）" % m.group(1)
    m = re.match(r"attach uiid -> attached=(\w+) saved=(\w+)", t)
    if m:
        return "挂到世界节点：挂上=%s 已保存=%s" % ("是" if m.group(1) == "True" else "否",
                                        "是" if m.group(2) == "True" else "否")
    m = re.match(r"clear log failed \(ignored\):\s*(.*)", t)
    if m:
        return "清日志缓存失败（忽略）：%s" % _s(m.group(1), 80)
    m = re.match(r"click runModel ->\s*(.*)", t)
    if m:
        return ("点了「试玩」按钮（runModel），命中路径 %s" % m.group(1)) if m.group(1).strip() else "点「试玩」按钮（runModel）没找到"
    m = re.match(r"retry click runModel ->\s*(.*)", t)
    if m:
        return "再点一次「试玩」按钮（重试）"
    m = re.match(r"clicked m2_btn_editMap", t)
    if m:
        return "点了「编辑地图」按钮"
    m = re.match(r"clicked m2_EditorBackBtn", t)
    if m:
        return "点了「返回编辑器」按钮"
    m = re.match(r"clicked (\S+)", t)
    if m:
        return "点了界面按钮 %s" % m.group(1)
    m = re.match(r"closed already-open screen:\s*(.*)", t)
    if m:
        return "关掉之前开着的界面"
    if t == "opened VisualCode":
        return "打开触发器积木编辑界面"
    if t == "built + saved":
        return "拼好触发器积木并保存"
    if t.startswith("flush:"):
        return "关→重开→再保存（刷掉编译缓存）"
    return t


def _step_item_zh(st):
    """prefab 的 steps 是 dict（{step, ok, ...}），单独翻。"""
    if not isinstance(st, dict):
        return step_zh(st)
    n = st.get("step") or ""
    ok = "成功" if st.get("ok") else "失败"
    if n == "create_prefab":
        return "调 MCP 新建 prefab（模板 #%s）：%s" % (st.get("template_id"), ok)
    if n == "array_op set_member":
        return "给模型设材质：%s" % ok
    if n == "node_component set ItemEdit":
        return "写道具属性（%s）：%s" % (_s(",".join(st.get("props") or []), 60), ok)
    if n == "prefab_session save":
        bs = ("（%s）" % _kb(st.get("bytes"))) if st.get("bytes") is not None else ""
        return "保存 prefab 到磁盘%s：%s" % (bs, ok)
    if n == "get_prefab_tree verify":
        return "回读 prefab 树校验：%s%s" % (ok, ("（%s）" % _s(st.get("error"), 70)) if st.get("error") else "")
    return "%s：%s" % (n, ok)


# --------------------------------------------------------------------------- #
# 通用键名 → 中文（兜底用）
# --------------------------------------------------------------------------- #
KEY_ZH = {
    "ok": "结果", "name": "名字", "uuid": "UUID", "uiid": "ID", "count": "数量",
    "total": "总数", "path": "路径", "width": "宽", "height": "高", "via": "方式",
    "saved": "已保存", "verified": "已回读校验", "error": "错误", "message": "消息",
    "kind": "类型", "template": "模板", "nodecount": "节点数", "prefab_uuid": "prefab ID",
    "materials": "材质", "png": "贴图", "size": "大小", "bytes": "字节数",
    "mod_file": "mod 文件", "mod_size": "mod 大小", "res_list": "资源列表",
    "prefabs": "包含 prefab", "placed": "放成功", "tries": "尝试次数", "dim": "维度",
    "position": "位置", "player": "玩家坐标", "journal_dir": "改动日志目录",
    "world_token": "世界标识", "elapsed": "耗时(s)", "note": "备注", "lib": "模组库",
    "blocks": "方块", "targets": "目标格数", "removed": "已删除", "prefix": "名字前缀",
    "limit": "上限", "icon": "图标", "item_kind": "道具类型", "material": "材质",
    "source": "来源", "output": "输出", "rc": "退出码", "stdout": "标准输出",
    "stderr": "错误输出", "result": "结果", "action": "动作", "node_id": "节点",
    "new_node_id": "新节点", "renamed": "改名后", "applied": "已应用",
    "owid": "世界 ID", "game_mode": "游戏模式", "world_name": "世界名",
}


def _val_zh(v):
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (dict, list)):
        return _s(json.dumps(v, ensure_ascii=False, default=str), 90)
    return _s(v, 90)


def _kv_bullets(out, skip=(), maxn=5):
    """兜底：把 out 里的顶层标量字段翻成「键：值」要点。"""
    bs = []
    for k, v in (out or {}).items():
        if k in skip or v is None or v == "":
            continue
        if isinstance(v, (dict, list)):
            if k in ("materials", "res_list", "prefabs", "removed") and v:
                bs.append("%s：%s" % (KEY_ZH.get(k, k), _s("、".join(_val_zh(x) for x in v[:5]), 100)))
            continue
        bs.append("%s：%s" % (KEY_ZH.get(k, k), _val_zh(v)))
        if len(bs) >= maxn:
            break
    return bs


# --------------------------------------------------------------------------- #
# modgen 命令
# --------------------------------------------------------------------------- #
CAT_BY_CMD = {
    "state": "查看", "list": "查看", "shot": "查看", "check": "脚本",
    "run": "脚本", "closed-loop": "脚本", "heal": "脚本", "delete": "脚本",
    "attach": "脚本", "cleanup": "脚本", "trigger": "触发器", "blueprint": "蓝图",
    "prefab": "方块/道具", "texture": "贴图", "modpack": "模组包",
    "world": "世界", "ui": "UI", "ui-script": "UI",
}

ACTION_BY_CMD = {
    "state": "看当前状态", "list": "列脚本组件", "check": "脚本语法检查", "shot": "截屏",
    "run": "试玩脚本", "closed-loop": "试玩脚本（带期望检查）", "heal": "自修脚本",
    "delete": "删脚本组件", "attach": "挂脚本组件", "cleanup": "批量清理组件",
    "trigger": "触发器验证", "blueprint": "官方蓝图操作", "prefab": "prefab（方块/道具）操作",
    "texture": "贴图→方块", "modpack": "模组包操作", "world": "世界方块操作",
    "ui": "UI 工程操作", "ui-script": "UI 界面脚本读写",
}

PHASE_ZH = {
    "syntax": "脚本语法 / 静态检查没通过",
    "static": "Python 静态检查没通过（专抓 Script:xxx 这类静默陷阱）",
    "runtime": "脚本运行时报错",
    "no_output": "试玩里没等到这个组件的任何日志（OnStart 可能没跑）",
    "not_in_editor": "回不到编辑模式",
    "create_failed": "创建组件失败",
    "ui": "找不到「试玩」按钮（runModel）",
    "playtest_not_started": "点了试玩但 30 秒内没进到试玩里",
    "other_component_error": "其他脚本组件（如界面脚本）有报错",
}

ITEM_KIND_ZH = {
    "mess": "杂物", "tool": "工具", "bow": "弓", "projectile_item": "投掷物",
    "food": "食物", "equipment": "装备", "gun": "枪械",
}


def _sub_of(args):
    c = getattr(args, "cmd", "") or ""
    if c == "ui":
        return getattr(args, "ui_cmd", None) or ""
    if c == "ui-script":
        return "ui-script"
    if c == "world":
        return getattr(args, "world_cmd", None) or ""
    if c == "modpack":
        return getattr(args, "mp_cmd", None) or ""
    if c == "blueprint":
        return getattr(args, "bp_cmd", None) or ""
    if c == "prefab":
        return getattr(args, "action", None) or ""
    if c == "texture":
        return getattr(args, "tex_cmd", None) or ""
    return ""


def _comp_kinds(comps):
    comps = comps or []
    n_trig = sum(1 for c in comps if isinstance(c, dict) and c.get("kind") == "trigger")
    n_script = len(comps) - n_trig
    return "共 %d 个（脚本 %d · 触发器 %d）" % (len(comps), n_script, n_trig)


def _comp_names(comps, maxn=5):
    names = []
    for c in (comps or []):
        if isinstance(c, dict) and c.get("display_name"):
            names.append(c["display_name"])
        elif isinstance(c, str) and c:
            names.append(c)
    s = "、".join(names[:maxn])
    if len(names) > maxn:
        s += " 等 %d 个" % len(names)
    return s


def _logs_tail(msgs, maxn=3):
    out = []
    for m in (msgs or [])[-maxn:]:
        m = _s(m, 140)
        if m:
            out.append(m)
    return out


def zh_for_modgen(args, out):
    """把一次 modgen 命令的结果翻成中文 zh 结构。"""
    c = getattr(args, "cmd", "") or ""
    sub = _sub_of(args)
    cat = CAT_BY_CMD.get(c, "其他")
    action = ACTION_BY_CMD.get(c, c or "操作")
    if not isinstance(out, dict):
        return zh_make("输出：%s" % _s(out, 70), cat)

    if c in ("run", "closed-loop"):
        return _zh_run(args, out, cat)
    if c == "heal":
        return _zh_heal(args, out, cat)
    if c == "trigger":
        return _zh_trigger(args, out, cat)
    if c == "blueprint" and sub == "place":
        return _zh_blueprint(args, out, sub, cat)
    if c == "world" and sub in ("box", "get", "set", "fill", "restore"):
        # world 的失败常常只带 ok=False + 现场字段，交给专门分支说清楚
        if not (out.get("ok") is False and (out.get("error") or out.get("message"))):
            return _zh_world(args, out, sub, cat)

    # ---- 通用失败分支 ----
    if out.get("ok") is False or (out.get("error") and out.get("ok") is None):
        err = out.get("error") or out.get("message") or out.get("raw") or ""
        if isinstance(err, (dict, list)):
            err = json.dumps(err, ensure_ascii=False, default=str)
        why, hint = err_zh(str(err))
        if not str(err).strip():
            why = "命令返回了失败，但没给原因"
        act = ("UI %s" % (sub or "操作")) if c in ("ui", "ui-script") else action
        title = "%s失败：%s" % (act, why)
        bs = []
        if out.get("stage"):
            bs.append("卡在哪一步：%s" % out.get("stage"))
        if err:
            bs.append("原始报错：%s" % _s(err, 120))
        if sub:
            bs.append("子命令：%s %s" % (c, sub))
        return zh_make(title, cat, bs, why=why, hint=hint)

    if c == "state":
        ed = bool(out.get("editor"))
        comps = out.get("components") or []
        title = "看当前状态：%s，世界组件 %d 个" % ("在编辑器里" if ed else "不在编辑器（可能在试玩）", out.get("count") or len(comps))
        bs = [
            "世界状态：" + ("在编辑模式（可以改脚本 / 搭 UI）" if ed else "不在编辑模式（可能在试玩，或还没进世界）"),
            "组件：" + _comp_kinds(comps),
        ]
        nm = _comp_names(comps)
        if nm:
            bs.append("组件名单：" + nm)
        return zh_make(title, cat, bs)

    if c == "list":
        comps = out.get("components") or []
        title = "列脚本组件：%s" % _comp_kinds(comps)
        bs = []
        nm = _comp_names(comps, 8)
        if nm:
            bs.append("组件名单：" + nm)
        return zh_make(title, cat, bs)

    if c == "check":
        script = _bn(getattr(args, "script", "") or "")
        return zh_make("脚本语法检查：通过（%s）" % script, cat,
                       ["脚本文件：%s" % script, "结论：语法没问题，可以试玩"])

    if c == "shot":
        w, h = out.get("width"), out.get("height")
        _via = {"snapshot": "画面快照", "capture": "截图"}.get(str(out.get("via") or ""), out.get("via") or "画面快照")
        return zh_make("截屏 → %s（%sx%s）" % (_bn(out.get("path")) or "已保存", w, h), cat,
                       ["保存位置：%s" % _s(out.get("path"), 110), "方式：%s" % _via])

    if c == "delete":
        rem = out.get("remaining")
        bs = ["组件 ID：%s" % (out.get("uiid") or ""), "删完还剩组件：%s" % (len(rem) if isinstance(rem, list) else "?")]
        if out.get("delete_asset_error"):
            bs.append("资源文件没删干净：%s" % _s(out.get("delete_asset_error"), 90))
        return zh_make("删脚本组件 %s → 已删" % _s(out.get("uiid"), 30), cat, bs)

    if c == "attach":
        at = out.get("attach") or {}
        bs = ["组件 ID：%s" % (out.get("uiid") or "")]
        if isinstance(at, dict) and at:
            bs.append("挂载结果：" + "，".join("%s=%s" % (k, _val_zh(v)) for k, v in list(at.items())[:4]))
        return zh_make("把组件 %s 挂到世界节点 → 成功" % _s(out.get("uiid"), 30), cat, bs)

    if c == "cleanup":
        rem = out.get("removed") or []
        left = out.get("remaining") or []
        bs = ["按名字前缀「%s」找组件" % (getattr(args, "prefix", "") or ""),
              "删掉了 %d 个：%s" % (len(rem), _s(_comp_names(rem), 90) or "无"),
              "删完还剩 %d 个：%s" % (len(left), _s(_comp_names(left), 60) or "无")]
        return zh_make("批量清理组件（前缀 %s）：删了 %d 个，剩 %d 个" % (getattr(args, "prefix", "") or "", len(rem), len(left)), cat, bs)

    if c == "ui":
        return _zh_ui(args, out, sub, cat)
    if c == "ui-script":
        return _zh_ui(args, out, "ui-script", cat)
    if c == "prefab":
        return _zh_prefab(args, out, sub, cat)
    if c == "texture":
        return _zh_texture(args, out, cat)
    if c == "modpack":
        return _zh_modpack(args, out, sub, cat)
    if c == "blueprint":
        return _zh_blueprint(args, out, sub, cat)
    if c == "world":
        return _zh_world(args, out, sub, cat)

    # 兜底
    bs = _kv_bullets(out)
    return zh_make("%s %s" % (action, _s(sub, 30)), cat, bs)


# --------------------------------------------------------------------------- #
# run / heal / trigger
# --------------------------------------------------------------------------- #
def _zh_run(args, out, cat):
    script = _bn(getattr(args, "script", "") or "") or "脚本"
    name = out.get("display_name") or out.get("name") or getattr(args, "name", "") or "?"
    created = out.get("created")
    diag = out.get("diagnosis") or {}
    logs = out.get("log_messages") or []
    expects = out.get("expects") or []
    steps = out.get("steps") or []
    ok = bool(out.get("ok"))
    phase = diag.get("phase") if isinstance(diag, dict) else ""
    phase_zh = PHASE_ZH.get(phase, phase or "")

    if ok:
        title = "试玩脚本 %s → 通过" % name
    elif out.get("need_fix"):
        title = "试玩脚本 %s → 需要修复%s" % (name, ("（%s）" % phase_zh) if phase_zh else "")
    else:
        title = "试玩脚本 %s → 未通过%s" % (name, ("（%s）" % phase_zh) if phase_zh else "")

    bs = ["脚本文件：%s" % script,
          "组件：%s（%s）" % (name, "新建" if created else ("更新已有组件" if created is False else "未知"))]
    if out.get("uiid"):
        bs.append("组件 ID：%s" % out.get("uiid"))
    if out.get("entered_playtest") is not None:
        bs.append("试玩：" + ("进入成功" if out.get("entered_playtest") else "没进去（点了试玩没反应）"))
    joined = "\n".join(str(x) for x in logs)
    if expects:
        hit = [x for x in expects if str(x) in joined]
        if len(hit) == len(expects):
            bs.append("期望日志：%d 条全部命中" % len(expects))
        else:
            miss = [x for x in expects if str(x) not in joined]
            bs.append("期望日志：命中 %d/%d，还缺：%s" % (len(hit), len(expects), _s("、".join(str(x) for x in miss[:3]), 80)))
    elif logs:
        bs.append("脚本日志：抓到 %d 条" % len(logs))
    oe = out.get("other_component_errors") or []
    if oe:
        cn = []
        for x in oe[:4]:
            if isinstance(x, dict) and x.get("cmp_name") and x.get("cmp_name") not in cn:
                cn.append(x.get("cmp_name"))
        bs.append("其他组件报错：%d 条%s" % (len(oe), ("（来自：%s）" % "、".join(str(z) for z in cn[:3])) if cn else ""))
    if not logs and out.get("recent_logs"):
        rl = [str(x.get("message")) for x in out.get("recent_logs")[:3] if isinstance(x, dict)]
        if rl:
            bs.append("最后日志摘录：" + _s(" | ".join(rl), 110))
    if out.get("back_to_editor") is not None:
        bs.append("试玩完回编辑器：" + ("成功" if out.get("back_to_editor") else "没回去"))
    if out.get("duration_s") is not None:
        bs.append("脚本耗时：%.2fs" % float(out.get("duration_s")))
    s_zh = [x for x in (_step_item_zh(s) for s in steps) if x]
    if s_zh:
        bs.append("过程：" + " → ".join(s_zh[:8]))

    why = hint = ""
    if not ok and isinstance(diag, dict):
        why = phase_zh or "没通过"
        if diag.get("message"):
            why = "%s：%s" % (why, _s(diag.get("message"), 90))
        hs = diag.get("hints") or []
        if hs:
            hint = _s("；".join(str(h).rstrip("；;") for h in hs[:3]), 150)
    return zh_make(title, cat, bs, why=why, hint=hint, logs=_logs_tail(logs))


def _zh_heal(args, out, cat):
    script = _bn(getattr(args, "script", "") or "") or "脚本"
    name = getattr(args, "name", "") or out.get("display_name") or "?"
    rounds = out.get("rounds")
    ok = bool(out.get("ok"))
    err = out.get("error") or ""
    diag = out.get("diagnosis") or {}
    if ok:
        title = "自修脚本 %s → 通过（第 %s 轮修好）" % (name, rounds)
    elif out.get("need_fix"):
        title = "自修脚本 %s → 需要人工/AI 修（跑了 %s 轮）" % (name, rounds)
    else:
        why0, _h = err_zh(str(err)) if err else ("", "")
        title = "自修脚本 %s → 未通过（跑了 %s 轮）%s" % (name, rounds, ("：" + why0) if why0 else "")
    bs = ["脚本文件：%s" % script, "组件：%s" % name]
    if rounds is not None:
        bs.append("跑了 %s 轮（上限 %s）" % (rounds, getattr(args, "rounds", "?")))
    if isinstance(diag, dict) and diag.get("phase"):
        bs.append("最后卡在：%s" % PHASE_ZH.get(diag.get("phase"), diag.get("phase")))
    if out.get("request"):
        bs.append("修复请求已写到：%s（交给修脚本的 AI / 程序）" % _bn(out.get("request")))
    if out.get("workdir"):
        bs.append("工作目录：%s" % _bn(out.get("workdir")))
    if out.get("final_code"):
        bs.append("最终脚本副本：%s" % _bn(out.get("final_code")))
    why = hint = ""
    if not ok:
        if err:
            why, hint = err_zh(str(err))
        elif isinstance(diag, dict):
            why = PHASE_ZH.get(diag.get("phase"), "没通过")
            if diag.get("message"):
                why = "%s：%s" % (why, _s(diag.get("message"), 90))
            hs = diag.get("hints") or []
            if hs:
                hint = _s("；".join(str(h) for h in hs[:2]), 140)
    return zh_make(title, cat, bs, why=why, hint=hint)


def _zh_trigger(args, out, cat):
    spec = _bn(getattr(args, "spec", "") or "") or "spec"
    ok = bool(out.get("ok"))
    steps = out.get("steps") or []
    expects = out.get("expects") or []
    missing = out.get("expects_missing") or []
    bs = ["规格文件：%s" % spec]
    if out.get("uiid"):
        bs.append("触发器组件：%s" % out.get("uiid"))
    if out.get("entered_playtest") is not None:
        bs.append("试玩：" + ("进入成功" if out.get("entered_playtest") else "没进去"))
    if out.get("log_count") is not None:
        bs.append("抓到日志：%s 条" % out.get("log_count"))
    if expects:
        if missing:
            bs.append("期望日志：命中 %d/%d，还缺：%s" % (len(expects) - len(missing), len(expects),
                                                    _s("、".join(str(x) for x in missing[:3]), 80)))
        else:
            bs.append("期望日志：%d 条全部命中" % len(expects))
    s_zh = [x for x in (_step_item_zh(s) for s in steps) if x]
    if s_zh:
        bs.append("过程：" + " → ".join(s_zh[:8]))
    title = "触发器验证（%s）→ %s" % (spec, "通过" if ok else "未通过")
    why = hint = ""
    if not ok:
        err = out.get("error") or ""
        if err:
            why, hint = err_zh(str(err))
        elif missing:
            why = "试玩日志里缺了期望内容：%s" % _s("、".join(str(x) for x in missing[:3]), 90)
            hint = "看触发器积木有没有串对 / 触发事件有没有真的发生"
        elif out.get("log_count") == 0:
            why = "试玩期间一条日志都没抓到"
            hint = "确认触发器里加了打印或触发了对应事件"
    return zh_make(title, cat, bs, why=why, hint=hint, logs=_logs_tail(out.get("log_texts")))


# --------------------------------------------------------------------------- #
# UI
# --------------------------------------------------------------------------- #
def _uiid(args, out):
    return out.get("uiid") or getattr(args, "uiid", "") or ""


def _zh_ui(args, out, sub, cat):
    uiid = _uiid(args, out)
    node = getattr(args, "node", "") or ""
    if sub in ("templates",):
        its = out.get("templates") or []
        names = []
        for t in its[:6]:
            names.append(t.get("name") or t.get("id") if isinstance(t, dict) else str(t))
        return zh_make("看内置 UI 模板：%d 套" % len(its), cat, [("模板：" + "、".join(str(x) for x in names))] if names else [])
    if sub == "types":
        its = out.get("ui_types") or []
        return zh_make("看 UI 元素类型：%d 种" % len(its), cat, [("类型：" + "、".join(str(x) for x in its[:8]))] if its else [])

    if sub == "list":
        projs = out.get("projects") or []
        bs = ["UI 编辑器开着：%s" % _yn(out.get("editor_open")), "工程总数：%s" % out.get("total")]
        names = []
        for p in projs[:6]:
            if isinstance(p, dict):
                names.append(str(p.get("name") or p.get("uiid") or p.get("uuid") or "?"))
            else:
                names.append(str(p))
        if names:
            bs.append("工程：" + _s("、".join(names), 100))
        return zh_make("列 UI 工程：共 %s 个" % out.get("total"), cat, bs)

    if sub == "create":
        name = out.get("name") or getattr(args, "name", "") or ""
        tpl = out.get("template") or ""
        nc = out.get("node_count")
        title = "新建 UI 工程「%s」→ 成功%s" % (name, ("（模板 %s，%s 个节点）" % (tpl, nc)) if tpl else (("（%s 个节点）" % nc) if nc else ""))
        bs = ["工程 ID：%s" % uiid, "名字：%s" % name]
        if tpl:
            bs.append("用的模板：%s" % tpl)
        if nc:
            bs.append("初始节点数：%s" % nc)
        bs.append("建完打开 UI 编辑器：%s（保持打开=%s）" % (_yn(out.get("opened_editor")), _yn(out.get("kept_open"))))
        return zh_make(title, cat, bs)

    if sub == "tree":
        return zh_make("看 UI 工程结构：%s 共 %s 个节点" % (uiid, out.get("nodecount")), cat,
                       ["工程 ID：%s" % uiid, "节点数：%s" % out.get("nodecount"),
                        ("备注：%s" % _s(out.get("note"), 90)) if out.get("note") else ""])

    if sub == "add":
        r = out.get("result") or {}
        typ = getattr(args, "type", "") or ""
        nm = getattr(args, "name", "") or ""
        parent = getattr(args, "parent", "") or getattr(args, "to", "") or ""
        title = "给 UI 加一个 %s 节点 → 现在 %s 个节点" % (typ or "新", r.get("nodecount"))
        bs = ["工程 ID：%s" % uiid, "节点类型：%s" % (typ or "?"), "操作后节点数：%s" % r.get("nodecount")]
        if nm:
            bs.append("节点名字：%s" % nm)
        if parent:
            bs.append("挂在父节点下：%s" % parent)
        nid = r.get("node_id") or r.get("new_node_id") or r.get("id")
        if nid:
            bs.append("新节点 ID：%s" % nid)
        return zh_make(title, cat, bs)

    if sub == "set":
        r = out.get("result") or {}
        props = ""
        try:
            props = ",".join(list((json.loads(getattr(args, "props", "") or "{}") or {}).keys())[:6])
        except Exception:
            props = _s(getattr(args, "props", ""), 40)
        title = "改 UI 节点 %s 的布局/属性 → 现在 %s 个节点" % (node, r.get("nodecount"))
        bs = ["工程 ID：%s" % uiid, "节点：%s" % node, "改了哪些属性：%s" % (props or "?"),
              "操作后节点数：%s" % r.get("nodecount")]
        return zh_make(title, cat, bs)

    if sub == "setcomp":
        r = out.get("result") or {}
        prop = getattr(args, "property", "") or ""
        val = getattr(args, "value", None)
        title = "改 UI 节点 %s 的组件属性 %s=%s → 现在 %s 个节点" % (node, prop or "?", _s(val, 20), r.get("nodecount"))
        bs = ["工程 ID：%s" % uiid, "节点：%s" % node, "属性：%s = %s" % (prop or "?", _s(val, 40)),
              "操作后节点数：%s" % r.get("nodecount")]
        return zh_make(title, cat, bs)

    if sub == "move":
        r = out.get("result") or {}
        to = getattr(args, "to", "") or ""
        return zh_make("把 UI 节点 %s 挪到 %s 下面 → 现在 %s 个节点" % (node, to, r.get("nodecount")), cat,
                       ["工程 ID：%s" % uiid, "移动节点：%s" % node, "新父节点：%s" % to,
                        "操作后节点数：%s" % r.get("nodecount")])

    if sub == "get":
        r = out.get("result")
        return zh_make("看 UI 节点属性：%s" % node, cat,
                       ["工程 ID：%s" % uiid, "节点：%s" % node,
                        "读到的属性：%s" % _s(json.dumps(r, ensure_ascii=False, default=str), 120)])

    if sub == "save":
        saved = out.get("saved")
        return zh_make("保存 UI 工程 %s → %s" % (uiid, "已写入磁盘" if saved else "没保存成功"), cat,
                       ["工程 ID：%s" % uiid, "已保存：%s" % _yn(saved), ("保存方式：%s" % out.get("via")) if out.get("via") else ""],
                       why="" if saved else "游戏回了「没保存」", hint="" if saved else "看 UI 编辑器是不是开着 / 工程是否被占用")

    if sub == "open":
        oe = out.get("opened_editor")
        return zh_make("打开 UI 编辑器（工程 %s）→ %s" % (uiid, "已打开" if oe else "没打开"), cat,
                       ["工程 ID：%s" % uiid, "编辑器已打开：%s" % _yn(oe)],
                       why="" if oe else "游戏没答应打开编辑器", hint="" if oe else "确认游戏在编辑模式、且没被别的界面挡住")

    if sub == "close":
        closed, saved = out.get("closed"), out.get("saved")
        return zh_make("关闭 UI 工程 %s → %s" % (uiid, "已关闭" if closed else "没关掉"), cat,
                       ["工程 ID：%s" % uiid, "界面已关：%s" % _yn(closed), "关之前顺手保存：%s" % _yn(saved)])

    if sub == "delete":
        return zh_make("删掉 UI 工程 %s → 已删" % uiid, cat, ["工程 ID：%s" % uiid])

    if sub == "del-node":
        r = out.get("result") or {}
        rem = r.get("removed")
        return zh_make("删掉 UI 节点 %s → %s" % (node, "删掉了" if rem else "没删掉"), cat,
                       ["工程 ID：%s" % uiid, "节点：%s" % node, "删除结果：%s" % _yn(rem)],
                       why="" if rem else "游戏回了 removed=false", hint="" if rem else "确认节点 ID 对，且不是根节点")

    if sub == "dup":
        nnid = out.get("new_node_id")
        bs = ["工程 ID：%s" % uiid, "源节点：%s" % node, "新节点：%s" % nnid]
        if out.get("renamed"):
            bs.append("新节点改名：%s" % out.get("renamed"))
        bs.append("已保存：%s · 重新打开校验：%s" % (_yn(out.get("saved")), _yn(out.get("reopened"))))
        if out.get("paste_note"):
            bs.append("备注：%s" % _s(out.get("paste_note"), 80))
        return zh_make("复制 UI 节点 %s → 新节点 %s" % (node, nnid), cat, bs)

    if sub == "anchor":
        ap = out.get("applied")
        return zh_make("设 UI 节点 %s 的锚点 → 已应用" % node, cat,
                       ["工程 ID：%s" % uiid, "节点：%s" % node, "应用结果：%s" % _s(ap, 110)])

    if sub == "opt":
        before = out.get("before") or {}
        after = out.get("after") or {}
        changed = out.get("changed") or {}
        if changed:
            ch = "；".join("%s：%s → %s" % (k, v[0], v[1]) for k, v in list(changed.items())[:6])
        else:
            ch = "值没变（" + _s("，".join("%s=%s" % (k, v) for k, v in list(after.items())[:6]), 90) + "）"
        return zh_make("改 UI 工程开关 → %s" % ("改了 %d 项" % len(changed) if changed else "前后一样"),
                       cat, ["工程 ID：%s" % uiid, "改前 → 改后：%s" % ch, "已保存：%s" % _yn(out.get("saved")),
                             "生效时机：重进试玩或重新 OpenUIView 这个 UI 才生效"])

    if sub == "getopt":
        opts = out.get("options") or {}
        return zh_make("读 UI 工程开关：%d 项" % len(opts), cat,
                       ["工程 ID：%s" % uiid,
                        "开关：" + _s("；".join("%s=%s" % (k, v) for k, v in list(opts.items())[:8]), 110)])

    if sub == "test-open":
        o = out.get("open") or {}
        return zh_make("试玩中直接打开 UI %s → %s" % (uiid, "成功" if o.get("ok") else "失败"), cat,
                       ["工程 ID：%s" % uiid,
                        "返回：%s" % _s(o.get("detail") or out.get("error") or "", 100),
                        "提示：脚本 OpenUIView 开的 UI 要先 mwctl cursor release 才点得到按钮"])

    if sub == "ui-script":
        uss = out.get("ui_script_cmd") or getattr(args, "ui_script_cmd", None) or "get"
        cid = out.get("component_id") or ""
        dn = out.get("display_name") or ""
        si = out.get("static_issues") or []
        if uss == "get":
            bs = ["组件：%s（%s）" % (dn or "?", cid), "匹配方式：%s" % (out.get("matched_by") or "?"),
                  "大小：%s 行 / %s" % (out.get("lines"), _kb(out.get("bytes")))]
            if out.get("file"):
                bs.append("已写到：%s" % _s(out.get("file"), 110))
            if si:
                bs.append("静态检查：%d 条提示" % len(si))
            return zh_make("读界面脚本 %s → %s 行" % (dn or cid, out.get("lines")), cat, bs)
        ok = out.get("ok") is not False
        bs = ["组件：%s（%s）" % (dn or "?", cid), "文件：%s" % _s(out.get("file"), 110),
              "大小：%s" % _kb(out.get("bytes"))]
        if out.get("saved") is not None:
            bs.append("已保存：%s" % _yn(out.get("saved")))
        if si:
            bs.append("静态检查：%d 条（%s）" % (len(si), _s(si[0].get("message"), 80)))
        return zh_make("写界面脚本 %s → %s" % (dn or cid, "成功" if ok else "没写成"), cat, bs,
                       why="" if ok else _s(out.get("error"), 110),
                       hint="" if ok else "看 static_issues 里的 hint；改完再写一次")

    if sub == "img-list":
        rows = out.get("images") or []
        names = []
        for x in rows[:5]:
            names.append(x.get("name") if isinstance(x, dict) else str(x))
        return zh_make("看地图图片库：%d 张" % (out.get("count") or len(rows)), cat,
                       [("图片：" + "、".join(str(n) for n in names))] if names else [])

    if sub == "img-import":
        src = _bn(out.get("source") or getattr(args, "png", "") or "")
        w, h = out.get("width"), out.get("height")
        bs = ["图片文件：%s%s" % (src, ("（%sx%s）" % (w, h)) if w and h else ""),
              "资源 resId：%s" % out.get("resId"), "贴图 ID：%s" % out.get("id")]
        if out.get("size") is not None:
            bs.append("大小：%s" % _kb(out.get("size")))
        if out.get("node"):
            bs.append("顺手挂到节点：%s（已保存=%s）" % (out.get("node"), _yn(out.get("saved"))))
        return zh_make("把图片 %s 导入成 UI 贴图 → 成功" % src, cat, bs)

    if sub == "images":
        return zh_make("看 UI 图片素材列表", cat, _kv_bullets(out.get("result") or out, skip=("result",), maxn=3))

    # 其它 ui 子命令：兜底
    bs = _kv_bullets(out, skip=("result", "ok", "action"), maxn=4)
    return zh_make("UI %s（%s）" % (sub or "操作", _s(uiid, 26)), cat, bs)


# --------------------------------------------------------------------------- #
# prefab / texture / modpack / blueprint / world
# --------------------------------------------------------------------------- #
def _zh_prefab(args, out, act, cat):
    if act == "list":
        ps = out.get("prefabs") or []
        bs = []
        for p in ps[:5]:
            if isinstance(p, dict):
                nm = p.get("name") or "?"
                ct = p.get("classType") or ""
                nc = p.get("nodecount")
                bs.append("%s%s%s" % (nm, ("（%s）" % ct) if ct not in ("", None) else "",
                                      ("，%s 节点" % nc) if nc not in ("", None) else ""))
        if len(ps) > 5:
            bs.append("……还有 %d 个" % (len(ps) - 5))
        return zh_make("列 prefab（方块/道具）：共 %s 个" % (out.get("total") if out.get("total") is not None else len(ps)), cat, bs)

    if act == "materials":
        ms = out.get("materials") or []
        bs = []
        for m in ms[:5]:
            if isinstance(m, dict):
                bs.append("%s → %s" % (m.get("name") or m.get("label") or "?", m.get("material") or m.get("id") or m.get("key") or ""))
            else:
                bs.append(str(m))
        return zh_make("看可用的图片材质：%d 个" % (out.get("total") or len(ms)), cat, bs)

    if act == "create":
        name = out.get("name") or getattr(args, "name", "") or ""
        kind = out.get("kind") or ""
        uuid = out.get("uuid") or ""
        if kind == "item":
            ik = out.get("item_kind") or ""
            title = "建道具「%s」（%s）→ %s" % (name, ITEM_KIND_ZH.get(ik, ik or "道具"), "成功" if out.get("ok") else "失败")
        else:
            title = "建方块「%s」→ %s" % (name, "成功" if out.get("ok") else "失败")
        bs = ["名字：%s" % name, "UUID：%s" % uuid]
        if kind == "item":
            ik = out.get("item_kind") or ""
            bs.append("类型：道具（%s）" % ITEM_KIND_ZH.get(ik, ik or "?"))
            if out.get("icon"):
                bs.append("图标：%s" % out.get("icon"))
            if out.get("props"):
                bs.append("写进去的属性：%s" % _s("、".join(str(x) for x in out.get("props")[:8]), 80))
        else:
            bs.append("类型：方块%s" % (("（模型 %s）" % out.get("material")) if out.get("material") else ""))
        bs.append("保存到磁盘：%s · 回读校验：%s" % (_yn(out.get("saved")), _yn(out.get("verified"))))
        if out.get("elapsed") is not None:
            bs.append("耗时：%.1fs" % float(out.get("elapsed")))
        s_zh = [x for x in (_step_item_zh(s) for s in (out.get("steps") or [])) if x]
        if s_zh:
            bs.append("过程：" + " → ".join(s_zh[:6]))
        why = hint = ""
        if not out.get("ok"):
            st = [s for s in (out.get("steps") or []) if isinstance(s, dict) and not s.get("ok")]
            msg = (st[-1].get("error") if st else "") or out.get("error") or "建 prefab 没成功"
            why, hint = err_zh(str(msg))
        return zh_make(title, cat, bs, why=why, hint=hint)

    if act == "tree":
        return zh_make("看 prefab 结构：%s" % _s(str(getattr(args, "uuid", "") or out.get("uuid") or ""), 40), cat,
                       ["UUID：%s" % (out.get("uuid") or getattr(args, "uuid", "")),
                        "节点：%s" % _s(json.dumps((out.get("tree") or {}).get("root") or out.get("tree") or {}, ensure_ascii=False, default=str), 90)])

    bs = _kv_bullets(out, skip=("ok",), maxn=4)
    return zh_make("prefab %s" % (act or "操作"), cat, bs)


def _zh_texture(args, out, cat):
    png = _bn(getattr(args, "png", "") or out.get("png") or "") or "贴图"
    ok = out.get("ok") is not False
    title = "把贴图 %s 做成方块 prefab → %s" % (png, "成功" if ok else "失败")
    bs = ["贴图文件：%s" % png]
    if out.get("name"):
        bs.append("prefab 名字：%s" % out.get("name"))
    if out.get("prefab_uuid") or out.get("uuid"):
        bs.append("prefab UUID：%s" % (out.get("prefab_uuid") or out.get("uuid")))
    if out.get("materials"):
        mats = out.get("materials")
        ms = "、".join(_val_zh(x) for x in mats) if isinstance(mats, list) else _val_zh(mats)
        bs.append("用到的材质：%s" % _s(ms, 90))
    bs.extend(_kv_bullets(out, skip=("ok", "png", "name", "uuid", "prefab_uuid", "materials", "steps", "tree", "result"), maxn=4))
    why = hint = ""
    if not ok:
        why, hint = err_zh(str(out.get("error") or "贴图导入没成功"))
    return zh_make(title, cat, bs, why=why, hint=hint)


def _zh_modpack(args, out, sub, cat):
    if sub == "create":
        res = out.get("res_list") or []
        bs = ["名字：%s" % out.get("name"), "UUID：%s" % out.get("uuid"),
              "包内资源 %d 项：%s" % (len(res), _s("、".join(_val_zh(x) for x in res[:4]), 100) or "无")]
        if out.get("prefabs"):
            bs.append("包含 prefab：%s" % _s("、".join(_val_zh(x) for x in out.get("prefabs")[:3]), 80))
        bs.append("mod 文件：%s（%s）" % (_bn(out.get("mod_file")) or "?", _kb(out.get("mod_size")) if out.get("mod_size") is not None else "大小未知"))
        return zh_make("创建模组包「%s」→ 成功" % out.get("name"), cat, bs)

    if sub == "list":
        mods = out.get("mods") or []
        bs = ["模组库：%s" % out.get("lib")]
        names = []
        for m in mods[:6]:
            names.append(str(m.get("name") or m.get("uuid") or "?") if isinstance(m, dict) else str(m))
        if names:
            bs.append("模组：" + _s("、".join(names), 100))
        return zh_make("看模组库（%s）：%s 个模组包" % (out.get("lib"), out.get("count")), cat, bs)

    if sub == "show":
        res = out.get("res_list") or []
        return zh_make("看模组包 %s：含 %d 项资源" % (_s(out.get("uuid"), 36), len(res)), cat,
                       ["UUID：%s" % out.get("uuid"), "资源：" + (_s("、".join(_val_zh(x) for x in res[:4]), 100) or "（空）")])

    if sub == "delete":
        bs = ["UUID：%s" % out.get("uuid"),
              "从模组列表移除：%s · 磁盘文件删掉：%s" % (_yn(out.get("list_deleted")), _yn(out.get("disk_removed")))]
        if out.get("mod_size_before") is not None:
            bs.append("删除前 mod 大小：%s" % _kb(out.get("mod_size_before")))
        if out.get("disk_left"):
            bs.append("磁盘上还剩：%s" % _s(out.get("disk_left"), 80))
        return zh_make("删模组包 %s → 已删" % _s(out.get("uuid"), 36), cat, bs)

    return zh_make("模组包 %s" % (sub or "操作"), cat, _kv_bullets(out, skip=("ok",), maxn=4))


def _zh_blueprint(args, out, sub, cat):
    if sub == "list":
        bps = out.get("blueprints") or []
        kw = (getattr(args, "filter", "") or "").strip()
        bs = []
        names = [str(x.get("name") or x.get("key") or "?") for x in bps[:6] if isinstance(x, dict)]
        if names:
            bs.append("蓝图：" + _s("、".join(names), 100))
        return zh_make("看官方蓝图库%s：%s 个" % (("（筛选「%s」）" % kw) if kw else "", out.get("count") or len(bps)), cat, bs)
    name = out.get("name") or getattr(args, "name", "") or getattr(args, "key", "") or "?"
    placed = out.get("placed")
    pos = out.get("position") or {}
    pos_s = "(%s, %s, %s)" % (pos.get("x", getattr(args, "x", "?")), pos.get("y", getattr(args, "y", "?")), pos.get("z", getattr(args, "z", "?")))
    bs = ["蓝图：%s" % name, "位置：%s" % pos_s]
    if out.get("tries") is not None:
        bs.append("尝试次数：%s" % out.get("tries"))
    if out.get("key"):
        bs.append("key：%s" % out.get("key"))
    why = hint = ""
    if not placed:
        if out.get("error"):
            why, hint = err_zh(str(out.get("error")))
        else:
            why = "蓝图没放成（placed=false），试了 %s 次" % out.get("tries", "?")
            hint = "确认蓝图名对、坐标在已加载区块里，且当前是编辑模式"
    return zh_make("把官方蓝图「%s」放到 %s → %s" % (name, pos_s, "成功" if placed else "没放成"), cat, bs, why=why, hint=hint)


def _zh_world(args, out, sub, cat):
    if sub == "info":
        pl = out.get("player")
        bs = ["玩家坐标：%s" % _val_zh(pl)]
        wi = out.get("world_info")
        if isinstance(wi, dict):
            for k in ("owid", "game_mode", "mode", "name", "world_name"):
                if wi.get(k) not in (None, ""):
                    bs.append("%s：%s" % (KEY_ZH.get(k, k), _val_zh(wi.get(k))))
            if wi.get("_text") or wi.get("text"):
                bs.append("世界信息：%s" % _s(wi.get("_text") or wi.get("text"), 100))
        return zh_make("看世界信息：玩家在 %s" % _val_zh(pl), cat, bs)

    if sub == "get":
        bks = out.get("blocks") or []
        bs = ["读了 %d 格" % len(bks)]
        for b in bks[:3]:
            if isinstance(b, dict):
                bs.append("(%s,%s,%s) → %s" % (b.get("x"), b.get("y"), b.get("z"), b.get("block") or b.get("id") or b.get("name") or "?"))
            elif isinstance(b, list) and len(b) >= 4:
                bs.append("(%s,%s,%s) → %s" % (b[0], b[1], b[2], b[3]))
        return zh_make("读世界方块：%d 格" % len(bks), cat, bs)

    if sub == "set":
        coords = getattr(args, "coords", []) or []
        ok = out.get("ok") is not False
        bs = ["坐标：%s" % " ".join(str(x) for x in coords[:4])]
        bs.extend(_kv_bullets(out, skip=("ok",), maxn=4))
        return zh_make("改世界方块 @ %s → %s" % (" ".join(str(x) for x in coords[:3]), "成功" if ok else "失败"), cat, bs,
                       why="" if ok else "游戏回了 ok=false（没改成）",
                       hint="" if ok else "看坐标是否在已加载区块里 / 方块 id 对不对")

    if sub == "fill":
        ok = out.get("ok") is not False
        return zh_make("区域填方块：目标 %s 格 → 回读校验通过 %s 格" % (out.get("targets"), out.get("verified")), cat,
                       _kv_bullets(out, skip=("ok", "targets", "verified"), maxn=4),
                       why="" if ok else "回读只对上了 %s/%s 格" % (out.get("verified"), out.get("targets")),
                       hint="" if ok else "看区域是不是超出已加载范围 / 被保护区域挡了")

    if sub == "restore":
        rs = out.get("results") or []
        return zh_make("回滚世界改动：%d 个操作" % len(rs), cat, _kv_bullets(out, skip=("ok", "results"), maxn=3))

    if sub == "box":
        bs = _kv_bullets(out, skip=("ok", "blocks"), maxn=5)
        return zh_make("扫区域方块分布", cat, bs)

    if sub == "aim":
        tgt = out.get("target") or []
        tstr = "(%s)" % ",".join(str(v) for v in tgt[:3])
        ok = out.get("ok") is True
        aimp = out.get("aim_pos")
        bs = ["目标方块：%s" % tstr,
              "准星现在对着：%s%s" % (_val_zh(aimp) if aimp else "（空）",
                                  (" 方块id=%s" % out.get("aim_block_id")) if out.get("aim_block_id") else ""),
              "转了 %s 轮；yaw=%s pitch=%s；误差 yaw=%s° pitch=%s°；增益 %s°/px" % (
                  out.get("rounds"), out.get("yaw"), out.get("pitch"), out.get("err_yaw"),
                  out.get("err_pitch"), out.get("deg_per_px"))]
        if out.get("dry_run"):
            bs.append("dry-run：只读状态+试算，没动鼠标")
        title = "瞄准方块 %s → %s" % (tstr, ("已命中" if ok else ("试算" if out.get("dry_run") else "没命中")))
        return zh_make(title, cat, bs, why="" if ok else (out.get("error") or ""),
                       hint="" if ok else (out.get("hint") or ""))

    if sub == "click-block":
        tgt = out.get("target") or []
        tstr = "(%s)" % ",".join(str(v) for v in tgt[:3])
        ok = out.get("ok") is True
        aim = out.get("aim") or {}
        bs = ["目标方块：%s；按钮：%s" % (tstr, out.get("button") or "left"),
              "瞄准：%s（命中=%s，转了 %s 轮）" % ("命中" if aim.get("ok") else "没命中", aim.get("hit"), aim.get("rounds")),
              "点击屏幕中心 %s → %s" % (out.get("click_design"), "已点" if out.get("clicked") else "没点上")]
        if out.get("matched_logs"):
            bs.append("日志断言通过：%s" % "；".join(m.get("sample", "")[:60] for m in out["matched_logs"][:3]))
        if out.get("missing_logs"):
            bs.append("日志里没找到：%s" % " | ".join(out["missing_logs"]))
        if out.get("dry_run"):
            bs.append("dry-run：只瞄准没点")
        title = "点方块 %s → %s" % (tstr, ("成功" if ok else ("dry-run" if out.get("dry_run") else "失败")))
        return zh_make(title, cat, bs, why="" if ok else (out.get("error") or ""),
                       hint="" if ok else (out.get("hint") or ""))

    return zh_make("世界操作 %s" % (sub or ""), cat, _kv_bullets(out, skip=("ok",), maxn=4))


# --------------------------------------------------------------------------- #
# 异常（未捕获抛出来的）
# --------------------------------------------------------------------------- #
def _leaf_msgs(exc, depth=0):
    """ExceptionGroup / 包装异常 → 拆到最里面那层的消息列表。"""
    out = []
    try:
        subs = getattr(exc, "exceptions", None)
        if subs and depth < 4:
            for s in subs:
                out.extend(_leaf_msgs(s, depth + 1))
            if out:
                return out
    except Exception:
        pass
    m = getattr(exc, "message", None) or ""
    try:
        out.append(("%s: %s" % (type(exc).__name__, m or str(exc))).strip())
    except Exception:
        out.append(str(exc))
    return out


def zh_for_exception(args, exc):
    c = getattr(args, "cmd", "") or ""
    cat = CAT_BY_CMD.get(c, "其他")
    action = ACTION_BY_CMD.get(c, c or "modgen")
    leaves = _leaf_msgs(exc) or [str(exc)]
    raw = " | ".join(str(x) for x in leaves)
    why, hint = err_zh(raw)
    sub = _sub_of(args)
    act = ("UI %s" % (sub or "操作")) if c in ("ui", "ui-script") else action
    title = "%s失败：%s" % (act, why)
    bs = ["原始报错：%s" % _s(leaves[0] if leaves else raw, 130)]
    if len(leaves) > 1:
        bs.append("内层原因：%s" % _s(leaves[-1], 110))
    return zh_make(title, cat, bs, why=why, hint=hint)