# -*- coding: utf-8 -*-
"""MWCE 1.9.0 声明式测试工位（env presets）。

AI 只描述「要什么环境」（预设名 + 少量参数，例如 click_block + block=400003 + ui=<uiid>），
本模块读取 `tools/env_presets/*.json`，把预设展开成具体步骤（高空平台、目标方块、站位、
可选时间/天气/刷怪锁/预开 UI、TEST_PARAMS 覆盖），再由 modgen workbench up/run/down 执行。

纯 Python 标准库，不依赖游戏/mwrc，方便单测与离线 plan。
"""
from __future__ import annotations

import glob
import json
import math
import os
import re

PRESET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "env_presets")
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
_NUM_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


class PresetError(ValueError):
    """预设不存在 / 参数非法。"""


def _load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def list_presets():
    """列出全部预设（按 name 排序），返回完整 dict 列表。"""
    out = []
    for p in sorted(glob.glob(os.path.join(PRESET_DIR, "*.json"))):
        try:
            d = _load_json(p)
        except Exception:
            continue
        if isinstance(d, dict) and d.get("name"):
            out.append(d)
    return out


def get_preset(name):
    name = str(name or "").strip()
    if not _NAME_RE.match(name):
        raise PresetError("非法预设名：%r（只允许小写字母/数字/下划线）" % name)
    p = os.path.join(PRESET_DIR, name + ".json")
    if not os.path.isfile(p):
        names = [x.get("name") for x in list_presets()]
        raise PresetError("未知预设：%s（可用：%s）" % (name, ", ".join(names)))
    d = _load_json(p)
    if d.get("name") != name:
        raise PresetError("预设文件 %s 的 name 字段与文件名不一致" % p)
    return d


def parse_param_pairs(pairs):
    """['block=400003','ui=xxx'] -> {'block':'400003','ui':'xxx'}；格式错误抛 PresetError。"""
    out = {}
    for item in pairs or []:
        s = str(item)
        if "=" not in s:
            raise PresetError("参数格式应为 key=value：%r" % item)
        k, v = s.split("=", 1)
        k = k.strip()
        if not k:
            raise PresetError("参数名不能为空：%r" % item)
        out[k] = v
    return out


def parse_test_params(pairs):
    """TEST_PARAMS 覆盖项：['need=1','chance=100'] -> {'need':'1','chance':'100'}。
    与预设参数分开：它不进环境预设，只用于条件降级并在报告里列出「本次放宽了哪些参数」。"""
    return parse_param_pairs(pairs)


def _coerce(spec, key, value):
    t = spec.get("type", "str")
    if t == "int":
        if isinstance(value, bool):
            raise PresetError("参数 %s 需要整数，收到布尔值" % key)
        try:
            v = int(str(value).strip())
        except Exception:
            raise PresetError("参数 %s 需要整数，收到 %r" % (key, value))
        if spec.get("min") is not None and v < int(spec["min"]):
            raise PresetError("参数 %s=%d 小于最小值 %s" % (key, v, spec["min"]))
        if spec.get("max") is not None and v > int(spec["max"]):
            raise PresetError("参数 %s=%d 大于最大值 %s" % (key, v, spec["max"]))
        if spec.get("odd") and v % 2 == 0:
            raise PresetError("参数 %s=%d 必须是奇数（平台边长为奇数，避免实际尺寸向上取整）" % (key, v))
        return v
    if t == "optional_int":
        if value is None or str(value).strip() in ("", "null", "none", "None"):
            return None
        return _coerce({"type": "int", "min": spec.get("min"), "max": spec.get("max"),
                        "odd": spec.get("odd")}, key, value)
    if t == "bool":
        if isinstance(value, bool):
            return value
        s = str(value).strip().lower()
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off"):
            return False
        raise PresetError("参数 %s 需要布尔值（true/false），收到 %r" % (key, value))
    # str
    v = "" if value is None else str(value)
    choices = spec.get("choices")
    if choices and v not in choices:
        raise PresetError("参数 %s=%r 不在允许值 %s 内" % (key, v, choices))
    return v


def resolve_preset(name, overrides=None):
    """合并默认参数并校验。返回 (preset_dict, resolved_params)。"""
    preset = get_preset(name)
    specs = preset.get("params") or {}
    ov = dict(overrides or {})
    unknown = [k for k in ov if k not in specs]
    if unknown:
        raise PresetError("预设 %s 不认识参数：%s（可用：%s）" % (
            name, ", ".join(sorted(unknown)), ", ".join(sorted(specs))))
    resolved = {}
    for k, spec in specs.items():
        raw = ov[k] if k in ov else spec.get("default")
        resolved[k] = _coerce(spec, k, raw)
    return preset, resolved


def build_plan(preset, params, center=None, test_params=None):
    """把预设展开成工具执行计划。

    center: [cx, top, cz]（由 workbench up 的 ping 基线算得）；dry-run 不知坐标时传 None，
            计划里的坐标用 '<cx>/<top-1>/<cz+2>' 这类占位符标注。
    返回 {"steps": [{op, cmd, args, note}], "layout": {...}, "relaxed_params": [...]}。
    """
    name = preset.get("name")
    kind = preset.get("kind", "sky")
    size = int(params.get("size", 7))
    alt = int(params.get("alt", 150))
    ground = str(params.get("ground", "auto"))
    if center:
        cx, top, cz = int(center[0]), int(center[1]), int(center[2])
        dyn = lambda off: [cx + int(off[0]), top + int(off[1]), cz + int(off[2])]
        center_out = [cx, top, cz]
    else:
        cx, top, cz = "<cx>", "<top>", "<cz>"
        dyn = lambda off: ["<%s%+d>" % ("cx", int(off[0])),
                           "<%s%+d>" % ("top", int(off[1])),
                           "<%s%+d>" % ("cz", int(off[2]))]
        center_out = None

    steps = []
    steps.append({"op": "sky", "cmd": "sky", "args": [str(size), str(alt), ground],
                  "note": "造 %d×%d 高空平台（y=%d）并传送到平台中心" % (size, size, alt)})

    target_offset = preset.get("target_offset")
    target = None
    if target_offset is not None and kind != "sky":
        target = dyn(target_offset)
        block = params.get("block")
        steps.append({"op": "place", "cmd": "place",
                      "args": [str(block), str(target[0]), str(target[1]), str(target[2])],
                      "note": "放目标方块 id=%s 于 %s" % (block, target)})
        if params.get("fill") is not None and int(params.get("fill") or 0) > 0:
            # 可选：把目标周围 fill 个同类方块（给多块/数量测试用）
            n = int(params["fill"])
            for i in range(1, n + 1):
                off = [int(target_offset[0]) + i, int(target_offset[1]), int(target_offset[2])]
                p = dyn(off)
                steps.append({"op": "place", "cmd": "place",
                              "args": [str(block), str(p[0]), str(p[1]), str(p[2])],
                              "note": "附加目标方块 #%d 于 %s" % (i, p)})

    # 先锁刷怪再改时间/天气：否则设成夜晚后、锁刷怪前会有几秒刷怪窗口（真机 1.9.1 实测蝙蝠可能把玩家打死）
    if params.get("moblock"):
        steps.append({"op": "moblock", "cmd": "moblock", "args": ["on"],
                      "note": "锁刷怪（所有群组权重清零；放在改时间/天气前，避免夜间刷怪窗口）"})
    if params.get("time") is not None:
        steps.append({"op": "time", "cmd": "time", "args": [str(params["time"])],
                      "note": "设时间 %s 点" % params["time"]})
    if params.get("weather") is not None:
        steps.append({"op": "weather", "cmd": "weather", "args": [str(params["weather"])],
                      "note": "设当前群组天气 %s" % params["weather"]})

    ui = str(params.get("ui") or "").strip()
    if ui:
        steps.append({"op": "ui_open", "cmd": None, "args": [ui],
                      "note": "预打开 UI 工程 %s" % ui})

    tp = None
    stand_off = preset.get("stand_offset") or [0, 0, 0]
    if any(int(x) != 0 for x in stand_off):
        tp = dyn(stand_off)
        steps.append({"op": "tp", "cmd": "tp", "args": [str(tp[0]), str(tp[1]), str(tp[2])],
                      "note": "站到预设站位 %s" % tp})

    relaxed = []
    for k, v in (test_params or {}).items():
        # op=test_param 由 workbench 走 `mwp` 协议下发到被测脚本的 test_params.lua（不是 mwtest 的 param 表）
        steps.append({"op": "test_param", "cmd": "mwp", "args": ["set", str(k), str(v)],
                      "note": "TEST_PARAMS 覆盖 %s=%s（mwp 下发 + [TEST] RSP 回执确认）" % (k, v)})
        relaxed.append({"key": str(k), "value": str(v), "note": "测试覆盖（放宽），正式默认值不改"})

    layout = {
        "preset": name,
        "kind": kind,
        "size": size,
        "alt": alt,
        "ground": ground,
        "center": center_out,
        "top": top if center else "<alt>",
        "target": target,
        "stand": list(tp) if tp is not None else center_out,
        "block": params.get("block"),
        "fill": params.get("fill", 0),
        "ui": ui or None,
        "time": params.get("time"),
        "weather": params.get("weather"),
        "moblock": bool(params.get("moblock")),
    }
    return {"steps": steps, "layout": layout, "relaxed_params": relaxed}


def plan_preview(preset, params, test_params=None):
    """给 dry-run 用：不连游戏，坐标用占位符表示。"""
    return build_plan(preset, params, center=None, test_params=test_params)


def default_view(preset):
    return {
        "name": preset.get("name"),
        "title": preset.get("title") or preset.get("name"),
        "description": preset.get("description") or "",
        "kind": preset.get("kind", "sky"),
        "params": preset.get("params") or {},
        "suggested_expect_log": preset.get("suggested_expect_log") or [],
        "target_offset": preset.get("target_offset"),
        "stand_offset": preset.get("stand_offset"),
    }
