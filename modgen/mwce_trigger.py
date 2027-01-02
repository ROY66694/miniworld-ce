# -*- coding: utf-8 -*-
"""触发器编写底座：本地积木目录、查询、spec 校验、在线目录刷新。

本模块只做纯数据与校验，不直接连游戏；在线刷新由 modgen.py 传入 Bridge。
目录文件：trigger_blocks.json（随 modgen 包分发，离线可用）。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

SCHEMA_CATALOG = "mwce.trigger_catalog.v1"
SCHEMA_SPEC = "mwce.trigger.spec.v1"
CATALOG_FILE = Path(__file__).resolve().with_name("trigger_blocks.json")

CATEGORY_BY_INDEX = {1: "event", 2: "condition", 3: "action", 4: "value"}
CATEGORY_CN = {"event": "事件", "condition": "条件", "action": "动作", "value": "取值"}
CATEGORY_ALIASES = {
    "event": "event", "events": "event", "事件": "event",
    "condition": "condition", "conditions": "condition", "条件": "condition",
    "action": "action", "actions": "action", "动作": "action",
    "value": "value", "values": "value", "取值": "value",
}


class TriggerCatalogError(RuntimeError):
    """目录缺失或损坏。"""


class TriggerSpecError(RuntimeError):
    """spec 文件无法读取/解析。"""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.message = message


def load_catalog(path=None, required=True):
    """读取目录；返回 dict。required=False 时缺失/损坏返回 None。"""
    p = Path(path) if path else CATALOG_FILE
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        if not required:
            return None
        raise TriggerCatalogError(
            "触发器积木目录不存在：%s（先在有游戏的编辑器里运行 `modgen trigger refresh`）" % p
        )
    except Exception as exc:
        if not required:
            return None
        raise TriggerCatalogError("触发器积木目录损坏：%s: %s" % (p, exc))
    if not isinstance(data, dict) or not isinstance(data.get("blocks"), dict):
        if not required:
            return None
        raise TriggerCatalogError("触发器积木目录格式不对：%s（缺少 blocks）" % p)
    return data


def save_catalog(catalog, path=None):
    p = Path(path) if path else CATALOG_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)
    return p


def normalize_category(value):
    if value is None or value == "":
        return None
    key = str(value).strip().lower()
    key = CATEGORY_ALIASES.get(key, CATEGORY_ALIASES.get(str(value).strip(), None))
    if not key:
        raise ValueError("未知积木类型：%s（可用 event/condition/action/value）" % value)
    return key


def catalog_stats(catalog):
    blocks = (catalog or {}).get("blocks") or {}
    counts = {"event": 0, "condition": 0, "action": 0, "value": 0}
    for block in blocks.values():
        cat = block.get("category")
        if cat in counts:
            counts[cat] += 1
    return {"blocks": len(blocks), "categories": counts}


def _block_templates(block):
    return [m.get("msg", "") for m in (block.get("messages") or []) if isinstance(m, dict)]


def _block_paramids(block):
    seen = []
    for m in block.get("messages") or []:
        for arg in m.get("args") or []:
            pid = arg.get("paramid")
            if pid is not None and pid not in seen:
                seen.append(pid)
    return seen


def summarize_block(block):
    return {
        "id": block.get("id"),
        "name": block.get("name"),
        "category": block.get("category"),
        "category_cn": CATEGORY_CN.get(block.get("category"), ""),
        "type": block.get("type"),
        "block_type": block.get("block_type"),
        "template": " / ".join(_block_templates(block)),
        "paramids": _block_paramids(block),
        "param_count": len(_block_paramids(block)),
        "function": block.get("function") or None,
    }


def detail_block(block):
    return {
        "id": block.get("id"),
        "name": block.get("name"),
        "category": block.get("category"),
        "category_cn": CATEGORY_CN.get(block.get("category"), ""),
        "type": block.get("type"),
        "block_type": block.get("block_type"),
        "config_type": block.get("config_type") or None,
        "function": block.get("function") or None,
        "messages": [
            {
                "index": i,
                "template": m.get("msg", ""),
                "args": [dict(a) for a in (m.get("args") or []) if isinstance(a, dict)],
            }
            for i, m in enumerate(block.get("messages") or [], 1)
            if isinstance(m, dict)
        ],
    }


def list_blocks(catalog, category=None, search=None, limit=50):
    cat = normalize_category(category) if category else None
    kw = (search or "").strip().lower()
    matched = []
    for raw in (catalog.get("blocks") or {}).values():
        if not isinstance(raw, dict):
            continue
        if cat and raw.get("category") != cat:
            continue
        if kw:
            hay = " ".join(
                [str(raw.get("id", "")), str(raw.get("name", ""))]
                + _block_templates(raw)
                + [str(raw.get("function") or "")]
            ).lower()
            if kw not in hay:
                continue
        matched.append(raw)
    order = {"event": 0, "condition": 1, "action": 2, "value": 3}
    matched.sort(key=lambda b: (order.get(b.get("category"), 9), int(b.get("id") or 0)))
    total = len(matched)
    lim = 50 if limit is None else int(limit)
    if lim < 0:
        lim = 0
    rows = matched if lim == 0 else matched[:lim]
    return {
        "total": total,
        "count": len(rows),
        "truncated": len(rows) < total,
        "filters": {"category": cat, "search": search or None, "limit": lim},
        "blocks": [summarize_block(b) for b in rows],
    }


def find_block(catalog, block_id):
    key = str(block_id).strip()
    blocks = catalog.get("blocks") or {}
    block = blocks.get(key)
    if block is None:
        try:
            key = str(int(key))
            block = blocks.get(key)
        except Exception:
            pass
    return block


def get_block_detail(catalog, block_id):
    block = find_block(catalog, block_id)
    if not block:
        return None
    return detail_block(block)


def read_spec_file(path):
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise TriggerSpecError("file_not_found", "spec 文件不存在：%s" % path)
    except Exception as exc:
        raise TriggerSpecError("file_read_failed", "spec 文件读取失败：%s: %s" % (path, exc))
    try:
        return json.loads(text)
    except Exception as exc:
        raise TriggerSpecError("invalid_json", "spec JSON 解析失败：%s: %s" % (path, exc))


def _coerce_id(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        s = value.strip()
        if s.isdigit():
            return int(s)
    return None


def _is_scalar(v):
    return isinstance(v, (str, int, float, bool)) and not isinstance(v, complex)


def _arg_defs(block):
    """paramid -> [argdef...]（同一积木里可能出现重复 paramid）。"""
    out = {}
    for mi, m in enumerate(block.get("messages") or []):
        for ai, arg in enumerate(m.get("args") or []):
            pid = arg.get("paramid")
            if pid is None:
                continue
            out.setdefault(str(pid), []).append({"arg": arg, "message_index": mi, "arg_index": ai})
    return out


def _paramid_keys(argdefs):
    out = []
    for k in argdefs:
        out.append(int(k) if k.lstrip("-").isdigit() else k)
    out.sort(key=lambda x: (0, x) if isinstance(x, int) else (1, str(x)))
    return out


def _check_args(block, args, path, errors, warnings):
    if args is None:
        args = {}
    if not isinstance(args, dict):
        errors.append({
            "code": "args_not_object", "path": path + ".args",
            "message": "args 必须是对象（键=参数 paramid，值=参数值）",
            "hint": "例如 {\"3114\": 1, \"3115\": \"hello\"}",
        })
        return {}
    argdefs = _arg_defs(block)
    known = _paramid_keys(argdefs)
    if not args and argdefs:
        warnings.append({
            "code": "args_empty", "path": path + ".args",
            "message": "该积木有 %d 个参数，但未提供 args；将按积木默认值生成" % len(argdefs),
            "known_paramids": known,
        })
    normalized = {}
    for raw_k, value in args.items():
        k = str(raw_k).strip()
        if not k.lstrip("-").isdigit():
            errors.append({
                "code": "invalid_paramid", "path": "%s.args.%s" % (path, raw_k),
                "message": "参数键必须是数字 paramid，收到 %r" % (raw_k,),
                "known_paramids": known,
            })
            continue
        k = str(int(k))
        if k not in argdefs:
            errors.append({
                "code": "unknown_arg", "path": "%s.args.%s" % (path, k),
                "message": "积木 %s「%s」没有参数 %s" % (block.get("id"), block.get("name"), k),
                "known_paramids": known,
                "templates": _block_templates(block),
            })
            continue
        if not _is_scalar(value):
            errors.append({
                "code": "invalid_arg_value", "path": "%s.args.%s" % (path, k),
                "message": "参数 %s 的值必须是字符串/数字/布尔，不能是 %s" % (k, type(value).__name__),
            })
            continue
        defs = argdefs[k]
        if len(defs) > 1:
            warnings.append({
                "code": "duplicate_paramid",
                "path": "%s.args.%s" % (path, k),
                "message": "该积木模板中 paramid=%s 出现 %d 次，同一个值会同时写入这些位置" % (k, len(defs)),
            })
        first = defs[0]["arg"]
        # 只做温和的类型提醒，不阻断构建：游戏里部分输入框允许数字/字符串互转。
        checktype = first.get("checktype")
        if checktype == "String" and not isinstance(value, str):
            warnings.append({
                "code": "arg_type_hint", "path": "%s.args.%s" % (path, k),
                "message": "参数 %s 的 checktype=String，建议传入字符串，当前为 %s" % (k, type(value).__name__),
            })
        elif first.get("valuetype") == 2 and isinstance(value, bool):
            warnings.append({
                "code": "arg_type_hint", "path": "%s.args.%s" % (path, k),
                "message": "参数 %s 看起来是数值参数，当前传了布尔值" % k,
            })
        normalized[k] = value
    return normalized


def validate_spec(spec, catalog):
    """离线校验触发器 spec（当前支持单事件 + 线性动作链）。"""
    errors = []
    warnings = []
    result = {
        "ok": False, "valid": False, "schema": SCHEMA_SPEC,
        "errors": errors, "warnings": warnings,
        "summary": {"event": None, "action_count": 0, "actions": []},
        "normalized": {"event": None, "actions": []},
    }
    if not isinstance(spec, dict):
        errors.append({"code": "spec_not_object", "path": "$", "message": "spec 顶层必须是 JSON 对象"})
        return result

    blocks = catalog.get("blocks") or {}

    def resolve(raw_id, path, expected_cat):
        bid = _coerce_id(raw_id)
        if bid is None:
            errors.append({
                "code": "invalid_block_id", "path": path,
                "message": "积木 id 必须是数字（如 60300001），收到 %r" % (raw_id,),
            })
            return None
        block = blocks.get(str(bid))
        if block is None:
            errors.append({
                "code": "unknown_block", "path": path,
                "message": "积木目录里没有 id=%s" % bid,
                "hint": "用 `modgen trigger blocks --search 关键词` 查可用积木 id",
            })
            return None
        if block.get("category") != expected_cat:
            errors.append({
                "code": "wrong_category", "path": path,
                "message": "积木 %s「%s」是%s，这里需要%s" % (
                    bid, block.get("name"), CATEGORY_CN.get(block.get("category"), block.get("category")),
                    CATEGORY_CN.get(expected_cat, expected_cat),
                ),
                "hint": "事件放 event；动作放 actions[]（当前版本暂不支持条件/取值积木）",
            })
            return None
        return block

    # event
    event = spec.get("event")
    if event is None:
        errors.append({"code": "event_required", "path": "event", "message": "缺少 event（单个事件对象）"})
    elif not isinstance(event, dict):
        errors.append({"code": "event_not_object", "path": "event", "message": "event 必须是对象，如 {\"id\":1020001,\"args\":{}}"})
    else:
        block = resolve(event.get("id"), "event.id", "event")
        if block is not None:
            normalized_args = _check_args(block, event.get("args"), "event", errors, warnings)
            result["normalized"]["event"] = {"id": block.get("id"), "args": normalized_args}
            result["summary"]["event"] = {
                "id": block.get("id"), "name": block.get("name"),
                "template": " / ".join(_block_templates(block)),
            }

    # actions
    actions = spec.get("actions", [])
    if actions is None:
        actions = []
    if not isinstance(actions, list):
        errors.append({"code": "actions_not_list", "path": "actions", "message": "actions 必须是数组（每个元素是一个动作对象）"})
        actions = []
    if not actions:
        warnings.append({"code": "no_actions", "path": "actions", "message": "actions 为空：只会生成事件块，没有任何动作"})
    for i, item in enumerate(actions):
        path = "actions[%d]" % i
        if not isinstance(item, dict):
            errors.append({"code": "action_not_object", "path": path, "message": "每个 action 必须是对象，如 {\"id\":60300001,\"args\":{}}"})
            continue
        block = resolve(item.get("id"), path + ".id", "action")
        if block is None:
            continue
        normalized_args = _check_args(block, item.get("args"), path, errors, warnings)
        result["normalized"]["actions"].append({"id": block.get("id"), "args": normalized_args})
        result["summary"]["actions"].append({
            "index": i, "id": block.get("id"), "name": block.get("name"),
            "template": " / ".join(_block_templates(block)),
        })

    # expect
    expects = spec.get("expect")
    if expects is not None:
        if not isinstance(expects, list) or any(not isinstance(x, str) for x in expects):
            errors.append({"code": "expect_not_string_list", "path": "expect", "message": "expect 必须是字符串数组，如 [\"modgen_hello\"]"})
        else:
            for i, x in enumerate(expects):
                if x == "":
                    warnings.append({"code": "empty_expect", "path": "expect[%d]" % i, "message": "expect 含空字符串，匹配会恒真"})

    result["summary"]["action_count"] = len(result["normalized"]["actions"])
    result["ok"] = not errors
    result["valid"] = not errors
    return result


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


# --------------------------------------------------------------------------- #
# 在线目录刷新（由 modgen.py 调用；依赖 Bridge.lua）
# --------------------------------------------------------------------------- #

LUA_TRIGGER_BLOCK_INDEX = r'''
local dm = GetInst("VisualCodeDataManager")
if not dm then return "ERR\tno VisualCodeDataManager" end
local tl = dm.blockToolList
if type(tl) ~= "table" or #tl < 4 then return "ERR\tblockToolList 未加载（先在编辑器打开一次触发器编辑器）" end
local rows = {}
for ci = 1, 4 do
  local cat = tl[ci]
  for _, g in pairs((cat and cat.blocklist) or {}) do
    if type(g) == "table" then
      for _, b in ipairs(g) do
        if type(b) == "table" and b.ID ~= nil then
          rows[#rows + 1] = table.concat({
            tostring(ci), tostring(b.ID), tostring(b.cfgName or b.name or ""),
            tostring(b.type or ""), tostring(b.blockType or ""),
          }, "\t")
        end
      end
    end
  end
end
return table.concat(rows, "\n")
'''

LUA_TRIGGER_DUMP_DEFS = r'''
local ids = __IDS__
local dm = GetInst("VisualCodeDataManager")
local function esc(s)
  s = tostring(s)
  s = s:gsub('\\', '\\\\'):gsub('"', '\\"'):gsub('\n', '\\n'):gsub('\r', '\\r'):gsub('\t', '\\t')
  return '"' .. s .. '"'
end
local function val(v)
  local t = type(v)
  if t == "number" then
    if v == math.floor(v) then return string.format("%d", v) end
    return tostring(v)
  elseif t == "boolean" then return tostring(v)
  elseif t == "string" then return esc(v)
  elseif t == "nil" then return "null"
  end
  return esc(tostring(v))
end
local function argJson(a)
  local p = {}
  local keys = {"paramid", "type", "valuetype", "enumid", "check", "checktype", "input", "leftorright"}
  for _, k in ipairs(keys) do
    if a[k] ~= nil then p[#p + 1] = esc(k) .. ":" .. val(a[k]) end
  end
  return "{" .. table.concat(p, ",") .. "}"
end
local out = {}
for _, rawid in ipairs(ids) do
  local id = tonumber(rawid) or rawid
  local ok, def = pcall(function() return dm:GetBlockDef(id) end)
  if not ok or type(def) ~= "table" then
    out[#out + 1] = '{"id":' .. val(id) .. ',"error":' .. esc(ok and "no def" or tostring(def)) .. '}'
  else
    local ms = {}
    for _, m in ipairs(def.messages or {}) do
      local as = {}
      for _, a in ipairs(m.args or {}) do as[#as + 1] = argJson(a) end
      ms[#ms + 1] = '{"msg":' .. esc(m.msg or "") .. ',"args":[' .. table.concat(as, ",") .. ']}'
    end
    local parts = {
      '"id":' .. val(def.ID or id),
      '"name":' .. esc(def.cfgName or def.name or def.BlockName or ""),
      '"type":' .. esc(def.name or ""),
      '"block_type":' .. val(def.blockType),
      '"config_type":' .. esc(def.type or ""),
      '"messages":[' .. table.concat(ms, ",") .. ']',
    }
    local fn = def.actionName or def.eventName
    if fn and fn ~= "" then parts[#parts + 1] = '"function":' .. esc(fn) end
    out[#out + 1] = "{" .. table.concat(parts, ",") .. "}"
  end
end
return table.concat(out, "\n")
'''


async def refresh_catalog_from_game(bridge, path=None, chunk_size=120, progress=None):
    """在线读取游戏内积木定义并写本地目录。返回刷新统计。"""
    idx_txt = (await bridge.lua(LUA_TRIGGER_BLOCK_INDEX) or "").strip()
    if not idx_txt or idx_txt.startswith("ERR\t"):
        raise TriggerCatalogError(idx_txt.replace("ERR\t", "") or "读取积木索引失败")
    entries = []
    seen = set()
    for line in idx_txt.splitlines():
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        try:
            ci = int(parts[0])
            bid = int(parts[1])
        except Exception:
            continue
        cat = CATEGORY_BY_INDEX.get(ci)
        if not cat or bid in seen:
            continue
        seen.add(bid)
        entries.append({
            "id": bid, "category": cat, "index_name": parts[2],
            "index_type": parts[3], "index_block_type": parts[4],
        })
    if not entries:
        raise TriggerCatalogError("游戏内积木索引为空，无法刷新目录")
    blocks = {}
    errors = []
    step = max(20, int(chunk_size or 120))
    for start in range(0, len(entries), step):
        chunk = entries[start:start + step]
        lua_ids = "{" + ",".join(str(e["id"]) for e in chunk) + "}"
        txt = (await bridge.lua(LUA_TRIGGER_DUMP_DEFS.replace("__IDS__", lua_ids)) or "").strip()
        got = 0
        for line in txt.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception as exc:
                errors.append({"id": None, "error": "bad json line: %s" % exc})
                continue
            bid = obj.get("id")
            if obj.get("error") or bid is None:
                errors.append({"id": bid, "error": obj.get("error") or "missing id"})
                continue
            meta = next((e for e in chunk if str(e["id"]) == str(bid)), {})
            block = {
                "id": int(bid) if str(bid).isdigit() else bid,
                "name": obj.get("name") or meta.get("index_name") or "",
                "category": meta.get("category") or "unknown",
                "type": obj.get("type") or meta.get("index_type") or "",
                "block_type": obj.get("block_type"),
                "config_type": obj.get("config_type") or "",
                "messages": obj.get("messages") or [],
            }
            if obj.get("function"):
                block["function"] = obj["function"]
            blocks[str(block["id"])] = block
            got += 1
        missing = [e["id"] for e in chunk if str(e["id"]) not in blocks]
        for mid in missing:
            errors.append({"id": mid, "error": "missing from definition dump"})
        if progress:
            progress(min(start + len(chunk), len(entries)), len(entries), got)
    if not blocks:
        raise TriggerCatalogError("没有读到任何积木定义")
    counts = {"event": 0, "condition": 0, "action": 0, "value": 0}
    for b in blocks.values():
        if b["category"] in counts:
            counts[b["category"]] += 1
    catalog = {
        "schema": SCHEMA_CATALOG,
        "source": "in-game VisualCodeDataManager blockToolList + GetBlockDef",
        "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "categories": counts,
        "blocks": blocks,
    }
    out_path = save_catalog(catalog, path=path)
    return {
        "ok": len(errors) == 0,
        "path": str(out_path),
        "blocks": len(blocks),
        "categories": counts,
        "errors": errors,
        "captured_at": catalog["captured_at"],
    }
