"""测试环境声明（积木式 EnvSpec）：解析、规范化和语义校验。

只负责“声明 -> 规范化 -> 报告”，不做世界写入。真正摆放/建壳/清场在 planner.py。
未实现但设计里预留的字段会进入 ``experimental`` 并明确报 warning，
planner/build 会拒绝执行而不是静默忽略。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from .blocks import BlockResolver, normalize_block_ref
from .errors import TestEnvError
from .frame import InnerSize
from .mobs import normalize_mob_ref, resolve_mob


TOP_LEVEL_KEYS = {
    "name", "inner", "enclosure", "walls", "ceiling", "materials", "protection",
    "lighting", "moblock", "time", "weather", "player", "objects", "entities",
    "action", "actions", "cleanup", "experimental",
}
EXPERIMENTAL_TOP_KEYS = {
    "gravity", "time_freeze", "openings", "entity", "npc", "npcs",
    "gamerules", "daylight_cycle", "weather_freeze",
}
OBJECT_KEYS = {"name", "kind", "placement", "parts", "block", "anchor", "at", "click_target"}
OBJECT_EXPERIMENTAL_KEYS = {"clearance", "footprint", "entity", "npc", "health", "name_tag"}
PART_KEYS = {"offset", "block", "dir", "data", "state"}
PART_EXPERIMENTAL_KEYS = {"dir", "data", "state"}
PLAYER_KEYS = {"pos", "anchor", "look_at", "yaw", "pitch", "input_mode", "stand", "points", "stations"}
PLAYER_EXPERIMENTAL_KEYS = {"held_item", "hotbar_slot", "view_mode", "sneak", "fly"}
LIGHTING_KEYS = {"mode", "level"}
TIME_KEYS = {"hour", "freeze"}
PROTECTION_KEYS = {"fire", "blast"}
ENCLOSURE_KEYS = {"walls", "ceiling"}
MATERIAL_KEYS = {"floor", "walls", "ceiling"}
ACTION_KEYS = {"type", "target", "button", "wait", "timeout", "expect_log", "shot", "spawn_egg_pad", "item", "count", "confirm", "verify"}
ACTION_TYPES = ("click", "ui_click", "spawn_egg", "use_item", "wait", "expect_log", "shot", "none")
SPAWN_EGG_PAD_KEYS = {"block", "at"}
ENTITY_KEYS = {"name", "mob", "id", "mob_id", "count", "at", "anchor", "confine"}
CONFINE_KEYS = {"block", "top"}


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_keys(d: dict[str, Any], allowed: set[str], where: str) -> None:
    unknown = sorted(set(d) - allowed)
    if unknown:
        raise TestEnvError(
            "unsupported_field",
            f"{where} 含未知字段: {unknown}",
            hint=f"{where} 可用字段: {', '.join(sorted(allowed))}",
            detail={"field": where, "unknown": unknown},
        )


def _as_local_tuple(value: Any, *, where: str) -> tuple[int, int, int]:
    if isinstance(value, dict):
        try:
            x, y, z = value["x"], value["y"], value["z"]
        except KeyError as exc:
            raise TestEnvError("missing_field", f"{where} 缺少字段: {exc.args[0]}", hint="局部格坐标用 [x,y,z] 或 {x,y,z}") from exc
    elif isinstance(value, (list, tuple)) and len(value) == 3:
        x, y, z = value
    else:
        raise TestEnvError("invalid_type", f"{where} 必须是 [x,y,z] 或 {{x,y,z}}，收到 {value!r}")
    out = []
    for v in (x, y, z):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise TestEnvError("invalid_type", f"{where} 坐标必须是数字，收到 {v!r}")
        if isinstance(v, float) and not v.is_integer():
            raise TestEnvError("invalid_param", f"{where} 局部格坐标必须是整数格，收到 {v!r}", hint="浮点精确定位暂用 local_pos（experimental）")
        out.append(int(v))
    return tuple(out)  # type: ignore[return-value]


@dataclass
class EnclosureSpec:
    walls: bool = True
    ceiling: bool = True

    @classmethod
    def from_dict(cls, value: Any, *, top_walls: Any = None, top_ceiling: Any = None) -> "EnclosureSpec":
        walls, ceiling = True, True
        if value is not None:
            if isinstance(value, bool):
                walls = ceiling = value
            elif isinstance(value, dict):
                _check_keys(value, ENCLOSURE_KEYS, "enclosure")
                if "walls" in value:
                    if not isinstance(value["walls"], bool):
                        raise TestEnvError("invalid_type", "enclosure.walls 必须是布尔值")
                    walls = value["walls"]
                if "ceiling" in value:
                    if not isinstance(value["ceiling"], bool):
                        raise TestEnvError("invalid_type", "enclosure.ceiling 必须是布尔值")
                    ceiling = value["ceiling"]
            else:
                raise TestEnvError("invalid_type", "enclosure 必须是布尔值或 {walls,ceiling}")
        if top_walls is not None:
            if not isinstance(top_walls, bool):
                raise TestEnvError("invalid_type", "walls 必须是布尔值")
            if value is not None and isinstance(value, dict) and "walls" in value and value["walls"] != top_walls:
                raise TestEnvError("conflict", "walls 与 enclosure.walls 冲突", hint="只保留一处")
            walls = top_walls
        if top_ceiling is not None:
            if not isinstance(top_ceiling, bool):
                raise TestEnvError("invalid_type", "ceiling 必须是布尔值")
            if value is not None and isinstance(value, dict) and "ceiling" in value and value["ceiling"] != top_ceiling:
                raise TestEnvError("conflict", "ceiling 与 enclosure.ceiling 冲突", hint="只保留一处")
            ceiling = top_ceiling
        return cls(walls=walls, ceiling=ceiling)

    def to_dict(self) -> dict[str, bool]:
        return {"walls": bool(self.walls), "ceiling": bool(self.ceiling)}


@dataclass
class MaterialsSpec:
    floor: Any = "stone"
    walls: Any = "stone"
    ceiling: Any = "stone"

    @classmethod
    def from_any(cls, value: Any) -> "MaterialsSpec":
        if value is None:
            return cls()
        if isinstance(value, (str, int)) and not isinstance(value, bool):
            ref = normalize_block_ref(value)
            return cls(ref, ref, ref)
        if not isinstance(value, dict):
            raise TestEnvError("invalid_type", "materials 必须是方块引用或 {floor,walls,ceiling}")
        _check_keys(value, MATERIAL_KEYS, "materials")
        out = cls()
        for k in MATERIAL_KEYS:
            if k in value:
                setattr(out, k, normalize_block_ref(value[k]))
        return out

    def to_dict(self) -> dict[str, Any]:
        return {"floor": self.floor, "walls": self.walls, "ceiling": self.ceiling}


@dataclass
class ProtectionSpec:
    fire: bool = False
    blast: bool = False

    @classmethod
    def from_any(cls, value: Any) -> "ProtectionSpec":
        if value is None:
            return cls()
        if isinstance(value, bool):
            return cls(fire=value, blast=value)
        if not isinstance(value, dict):
            raise TestEnvError("invalid_type", "protection 必须是布尔值或 {fire,blast}")
        _check_keys(value, PROTECTION_KEYS, "protection")
        out = cls()
        for k in ("fire", "blast"):
            if k in value:
                if not isinstance(value[k], bool):
                    raise TestEnvError("invalid_type", f"protection.{k} 必须是布尔值")
                setattr(out, k, value[k])
        return out

    def to_dict(self) -> dict[str, bool]:
        return {"fire": bool(self.fire), "blast": bool(self.blast)}

    @property
    def any(self) -> bool:
        return self.fire or self.blast


@dataclass
class LightingSpec:
    mode: str = "auto"  # auto | fixed | off
    level: int | None = None

    @classmethod
    def from_any(cls, value: Any) -> "LightingSpec":
        if value is None:
            return cls()
        if isinstance(value, str):
            value = {"mode": value}
        if not isinstance(value, dict):
            raise TestEnvError("invalid_type", "lighting 必须是 mode 字符串或 {mode,level}")
        _check_keys(value, LIGHTING_KEYS, "lighting")
        mode = value.get("mode", "auto")
        if mode not in ("auto", "fixed", "off"):
            raise TestEnvError("invalid_param", f"lighting.mode 非法: {mode!r}", hint="auto | fixed | off")
        level = value.get("level")
        if level is not None:
            if not _is_int(level) or not (0 <= level <= 15):
                raise TestEnvError("invalid_param", f"lighting.level 必须是 0..15 整数，收到 {level!r}")
            level = int(level)
        if mode == "fixed" and level is None:
            raise TestEnvError("missing_field", "lighting.mode=fixed 时必须给 level", hint="level 范围 0..15")
        return cls(mode=mode, level=level)

    def to_dict(self) -> dict[str, Any]:
        return {"mode": self.mode, "level": self.level}

    @property
    def experimental(self) -> bool:
        # World:GetLightByPos / SetLightByPos 已真机验证（点光源 0..15，按距离衰减）
        return False


@dataclass
class TimeSpec:
    hour: int | None = None
    freeze: bool | None = None

    @classmethod
    def from_any(cls, value: Any) -> "TimeSpec":
        if value is None:
            return cls()
        if _is_int(value):
            value = {"hour": value}
        if not isinstance(value, dict):
            raise TestEnvError("invalid_type", "time 必须是小时整数或 {hour,freeze}")
        _check_keys(value, TIME_KEYS, "time")
        hour = value.get("hour")
        if hour is not None:
            if not _is_int(hour) or not (0 <= hour <= 23):
                raise TestEnvError("invalid_param", f"time.hour 必须是 0..23 整数，收到 {hour!r}")
            hour = int(hour)
        freeze = value.get("freeze")
        if freeze is not None and not isinstance(freeze, bool):
            raise TestEnvError("invalid_type", "time.freeze 必须是布尔值")
        return cls(hour=hour, freeze=freeze)

    def to_dict(self) -> dict[str, Any]:
        return {"hour": self.hour, "freeze": self.freeze}


@dataclass
class PlayerSpec:
    pos: Any = "center"
    look_at: Any = None
    yaw: float | None = None
    pitch: float | None = None
    input_mode: str = "crosshair"
    stand: bool = True
    points: dict[str, Any] = field(default_factory=dict)
    experimental: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_any(cls, value: Any) -> "PlayerSpec":
        if value is None:
            return cls()
        if not isinstance(value, dict):
            raise TestEnvError("invalid_type", "player 必须是对象")
        allowed = PLAYER_KEYS | PLAYER_EXPERIMENTAL_KEYS
        _check_keys(value, allowed, "player")
        pos = value.get("pos", "center")
        if "anchor" in value:
            if "pos" in value and value["pos"] != value["anchor"]:
                raise TestEnvError("conflict", "player.pos 与 player.anchor 冲突", hint="只保留一处")
            pos = value["anchor"]
        if pos is None:
            pos = "center"
        look_at = value.get("look_at")
        yaw = value.get("yaw")
        pitch = value.get("pitch")
        for nm, v in (("yaw", yaw), ("pitch", pitch)):
            if v is not None:
                if not _is_num(v) or not math.isfinite(float(v)):
                    raise TestEnvError("invalid_type", f"player.{nm} 必须是有限数字")
        if pitch is not None and not (-90 <= float(pitch) <= 90):
            raise TestEnvError("invalid_param", f"player.pitch 必须在 -90..90，收到 {pitch}")
        input_mode = value.get("input_mode", "crosshair")
        if input_mode not in ("crosshair", "cursor"):
            raise TestEnvError("invalid_param", f"player.input_mode 非法: {input_mode!r}", hint="crosshair | cursor")
        stand = value.get("stand", True)
        if not isinstance(stand, bool):
            raise TestEnvError("invalid_type", "player.stand 必须是布尔值")
        points: dict[str, Any] = {}
        if "points" in value and "stations" in value:
            raise TestEnvError("conflict", "player.points 与 player.stations 冲突", hint="只保留一处")
        raw_points = value.get("points", value.get("stations"))
        if raw_points is not None:
            if not isinstance(raw_points, dict):
                raise TestEnvError("invalid_type", "player.points 必须是 {名字: [x,y,z]} 对象")
            for k, v in raw_points.items():
                if not isinstance(k, str) or not k.strip():
                    raise TestEnvError("invalid_param", "player.points 的名字必须是非空字符串")
                points[k.strip()] = v
        exp = {k: value[k] for k in PLAYER_EXPERIMENTAL_KEYS if k in value}
        return cls(
            pos=pos,
            look_at=look_at,
            yaw=float(yaw) if yaw is not None else None,
            pitch=float(pitch) if pitch is not None else None,
            input_mode=input_mode,
            stand=stand,
            points=points,
            experimental=exp,
        )

    def to_dict(self) -> dict[str, Any]:
        out = {
            "pos": self.pos,
            "look_at": self.look_at,
            "yaw": self.yaw,
            "pitch": self.pitch,
            "input_mode": self.input_mode,
            "stand": self.stand,
        }
        if self.points:
            out["points"] = dict(self.points)
        if self.experimental:
            out["experimental"] = dict(self.experimental)
        return out


@dataclass
class PartSpec:
    offset: tuple[int, int, int] = (0, 0, 0)
    block: Any = "stone"
    experimental: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, value: Any, *, where: str) -> "PartSpec":
        if not isinstance(value, dict):
            raise TestEnvError("invalid_type", f"{where} 必须是对象")
        _check_keys(value, PART_KEYS | PART_EXPERIMENTAL_KEYS, where)
        if "block" not in value:
            raise TestEnvError("missing_field", f"{where} 缺少 block")
        offset = _as_local_tuple(value.get("offset", [0, 0, 0]), where=f"{where}.offset")
        block = normalize_block_ref(value["block"])
        exp = {k: value[k] for k in PART_EXPERIMENTAL_KEYS if k in value}
        return cls(offset=offset, block=block, experimental=exp)

    def to_dict(self) -> dict[str, Any]:
        out = {"offset": list(self.offset), "block": self.block}
        if self.experimental:
            out.update(self.experimental)
        return out


@dataclass
class ObjectSpec:
    name: str
    kind: str = "block"
    placement: str = "auto"
    parts: list[PartSpec] = field(default_factory=list)
    anchor: tuple[int, int, int] | None = None
    click_target: Any = "self"
    experimental: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, value: Any, *, index: int) -> "ObjectSpec":
        where = f"objects[{index}]"
        if not isinstance(value, dict):
            raise TestEnvError("invalid_type", f"{where} 必须是对象")
        _check_keys(value, OBJECT_KEYS | OBJECT_EXPERIMENTAL_KEYS, where)
        name = value.get("name")
        if not isinstance(name, str) or not name.strip():
            raise TestEnvError("missing_field", f"{where}.name 必填且为非空字符串")
        name = name.strip()
        if not re.fullmatch(r"[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_\-\u4e00-\u9fff]*", name):
            raise TestEnvError("invalid_param", f"{where}.name 含非法字符: {name!r}")
        raw_parts = value.get("parts")
        if "block" in value and raw_parts is not None:
            raise TestEnvError("conflict", f"{where} 不能同时给 block 与 parts", hint="单方块用 block，多块组合用 parts")
        if raw_parts is None:
            if "block" not in value:
                raise TestEnvError("missing_field", f"{where} 必须给 block 或 parts")
            parts = [PartSpec(offset=(0, 0, 0), block=normalize_block_ref(value["block"]))]
        else:
            if not isinstance(raw_parts, list) or not raw_parts:
                raise TestEnvError("invalid_param", f"{where}.parts 必须是非空数组")
            parts = [PartSpec.from_dict(p, where=f"{where}.parts[{i}]") for i, p in enumerate(raw_parts)]
        offsets = [p.offset for p in parts]
        if len(set(offsets)) != len(offsets):
            raise TestEnvError("duplicate_offset", f"{where}.parts 存在重复 offset", detail={"offsets": offsets})
        kind = value.get("kind")
        if kind is None:
            kind = "block" if len(parts) == 1 else "multiblock"
        if kind not in ("block", "multiblock"):
            raise TestEnvError("invalid_param", f"{where}.kind 非法: {kind!r}", hint="block | multiblock")
        if kind == "block" and len(parts) != 1:
            raise TestEnvError("invalid_param", f"{where}.kind=block 只能有 1 个 part", hint="多块组合请声明 kind=multiblock")
        placement = value.get("placement", "auto")
        if placement not in ("auto", "manual"):
            raise TestEnvError("invalid_param", f"{where}.placement 非法: {placement!r}", hint="auto | manual")
        raw_anchor = value.get("anchor", value.get("at"))
        if "anchor" in value and "at" in value and value["anchor"] != value["at"]:
            raise TestEnvError("conflict", f"{where}.anchor 与 {where}.at 冲突")
        anchor = _as_local_tuple(raw_anchor, where=f"{where}.anchor") if raw_anchor is not None else None
        click_target = value.get("click_target", "self")
        if not (click_target == "self" or _is_int(click_target) or isinstance(click_target, (str, list, tuple, dict))):
            raise TestEnvError("invalid_type", f"{where}.click_target 类型不支持")
        exp = {k: value[k] for k in OBJECT_EXPERIMENTAL_KEYS if k in value}
        return cls(name=name, kind=kind, placement=placement, parts=parts, anchor=anchor, click_target=click_target, experimental=exp)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "kind": self.kind,
            "placement": self.placement,
            "parts": [p.to_dict() for p in self.parts],
            "click_target": self.click_target,
        }
        if self.anchor is not None:
            out["anchor"] = list(self.anchor)
        if self.experimental:
            out["experimental"] = dict(self.experimental)
        return out


@dataclass
class SpawnEggPadSpec:
    """生物蛋垫块声明：只替换地板中的一格，让基岩防爆外壳也能有可放生物蛋的落点。"""

    block: Any = "stone"
    at: tuple[int, int, int] | None = None

    @classmethod
    def from_any(cls, value: Any, *, where: str = "action") -> "SpawnEggPadSpec | None":
        if value is None or value is False:
            return None
        if value is True:
            return cls(block="stone", at=None)
        if isinstance(value, (str, int)) and not isinstance(value, bool):
            return cls(block=normalize_block_ref(value), at=None)
        if not isinstance(value, dict):
            raise TestEnvError(
                "invalid_type",
                f"{where}.spawn_egg_pad 必须是 true / 方块引用 / {{block,at}}",
                hint='例如 "stone"、104 或 {"block":"stone","at":[1,0,1]}',
            )
        _check_keys(value, SPAWN_EGG_PAD_KEYS, f"{where}.spawn_egg_pad")
        block = normalize_block_ref(value.get("block", "stone"))
        at = None
        if value.get("at") is not None:
            at = _as_local_tuple(value["at"], where=f"{where}.spawn_egg_pad.at")
            if at[1] != 0:
                raise TestEnvError(
                    "invalid_param",
                    f"{where}.spawn_egg_pad.at 必须在地板层 y=0，收到 {list(at)}",
                    hint="at 是房间本地格坐标 [x,0,z]；省略时默认替换玩家站位脚下那格地板",
                )
        return cls(block=block, at=at)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"block": self.block}
        if self.at is not None:
            out["at"] = list(self.at)
        return out


@dataclass
class EnvActionSpec:
    """动作步骤声明。

    旧版 ``action`` 是单个步骤；新版 ``actions`` 是按顺序执行的多步流水线。
    步骤类型：click / ui_click / spawn_egg / use_item / wait / expect_log / shot / none。
    """

    type: str = "click"
    target: str | None = None
    button: str | None = None
    wait: float = 0.8
    timeout: float = 8.0
    expect_log: list[str] = field(default_factory=list)
    shot: str | None = None
    spawn_egg_pad: SpawnEggPadSpec | None = None
    item: Any = None
    count: int = 1
    confirm: bool = False
    verify: bool = True

    @classmethod
    def from_any(cls, value: Any, *, where: str = "action") -> "EnvActionSpec | None":
        if value is None:
            return None
        if not isinstance(value, dict):
            raise TestEnvError("invalid_type", f"{where} 必须是对象")
        _check_keys(value, ACTION_KEYS, where)
        typ = value.get("type", "click")
        if typ not in ACTION_TYPES:
            raise TestEnvError(
                "unsupported_action",
                f"{where}.type 暂不支持: {typ!r}",
                hint="支持: " + " | ".join(ACTION_TYPES),
            )
        target = value.get("target")
        if target is not None:
            if not isinstance(target, str) or not target.strip():
                raise TestEnvError("invalid_param", f"{where}.target 必须是非空字符串")
            target = target.strip()
        if typ in ("click", "ui_click") and not target:
            hint = "对象名（click）" if typ == "click" else "UI 选择器（name:xxx / text:xxx / cls:xxx / id:xxx / path:xxx，默认按节点名）"
            raise TestEnvError("missing_field", f"{where}.type={typ} 必须给 target（{hint}）")
        button = value.get("button")
        if button is not None and button not in ("left", "right"):
            raise TestEnvError("invalid_param", f"{where}.button 非法: {button!r}", hint="left | right")
        default_wait = 0.5 if typ == "wait" else 0.8
        wait = value.get("wait", default_wait)
        timeout = value.get("timeout", 8.0)
        if not _is_num(wait) or float(wait) < 0:
            raise TestEnvError("invalid_param", f"{where}.wait 必须是非负数字")
        if not _is_num(timeout) or float(timeout) <= 0:
            raise TestEnvError("invalid_param", f"{where}.timeout 必须是正数")
        expect_log = value.get("expect_log", [])
        if isinstance(expect_log, str):
            expect_log = [expect_log]
        if not isinstance(expect_log, list) or any(not isinstance(x, str) or not x.strip() for x in expect_log):
            raise TestEnvError("invalid_type", f"{where}.expect_log 必须是非空字符串数组")
        if typ == "expect_log" and not expect_log:
            raise TestEnvError("missing_field", f"{where}.type=expect_log 必须给 expect_log（字符串或字符串数组）")
        shot = value.get("shot")
        if shot is not None and (not isinstance(shot, str) or not shot.strip()):
            raise TestEnvError("invalid_type", f"{where}.shot 必须是非空字符串标签")
        if typ == "shot" and not shot:
            raise TestEnvError("missing_field", f"{where}.type=shot 必须给 shot（截图标签）")
        pad = SpawnEggPadSpec.from_any(value.get("spawn_egg_pad"), where=f"{where}.spawn_egg_pad")
        if pad is not None and typ != "spawn_egg":
            raise TestEnvError(
                "invalid_param",
                f"{where}.spawn_egg_pad 只能用于 spawn_egg",
                hint=f"把 {where}.type 设为 spawn_egg，或去掉 spawn_egg_pad",
            )
        item = value.get("item")
        if item is not None:
            if isinstance(item, bool) or not isinstance(item, (int, str)):
                raise TestEnvError("invalid_type", f"{where}.item 必须是物品 id 数字或名称字符串")
            if isinstance(item, str):
                item = item.strip()
                if not item:
                    raise TestEnvError("invalid_param", f"{where}.item 不能为空字符串")
            if typ != "use_item":
                raise TestEnvError("invalid_param", f"{where}.item 只能用于 use_item")
        count = value.get("count", 1)
        if not _is_int(count) or not (1 <= count <= 64):
            raise TestEnvError("invalid_param", f"{where}.count 必须是 1..64 整数，收到 {count!r}")
        if "count" in value and typ != "use_item":
            raise TestEnvError("invalid_param", f"{where}.count 只能用于 use_item")
        confirm = value.get("confirm", False)
        if not isinstance(confirm, bool):
            raise TestEnvError("invalid_type", f"{where}.confirm 必须是布尔值")
        if confirm and typ != "ui_click":
            raise TestEnvError("invalid_param", f"{where}.confirm 只能用于 ui_click")
        verify = value.get("verify", True)
        if not isinstance(verify, bool):
            raise TestEnvError("invalid_type", f"{where}.verify 必须是布尔值")
        if "verify" in value and typ != "use_item":
            raise TestEnvError("invalid_param", f"{where}.verify 只能用于 use_item")
        return cls(
            type=typ,
            target=target,
            button=button,
            wait=float(wait),
            timeout=float(timeout),
            expect_log=list(expect_log),
            shot=shot.strip() if isinstance(shot, str) else None,
            spawn_egg_pad=pad,
            item=item,
            count=int(count),
            confirm=bool(confirm),
            verify=bool(verify),
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "type": self.type,
            "target": self.target,
            "button": self.button,
            "wait": self.wait,
            "timeout": self.timeout,
            "expect_log": list(self.expect_log),
            "shot": self.shot,
        }
        if self.spawn_egg_pad is not None:
            out["spawn_egg_pad"] = self.spawn_egg_pad.to_dict()
        if self.item is not None:
            out["item"] = self.item
        if self.type == "use_item" or self.count != 1:
            out["count"] = self.count
        if self.confirm:
            out["confirm"] = True
        if self.type == "use_item":
            out["verify"] = self.verify
        return out


@dataclass
class EntityConfineSpec:
    """生物限制笼声明：默认玻璃，四周 4 格 + 头顶 1 格。"""

    enabled: bool = False
    block: Any = "glass"
    top: bool = True

    @classmethod
    def from_any(cls, value: Any) -> "EntityConfineSpec":
        if value is None or value is False:
            return cls(enabled=False)
        if value is True:
            return cls(enabled=True, block="glass", top=True)
        if isinstance(value, (str, int)) and not isinstance(value, bool):
            ref = normalize_block_ref(value)
            if ref in ("air", 0):
                raise TestEnvError("invalid_param", "confine 方块不能是空气", hint="默认用 glass（透明玻璃块），或其它实心方块引用")
            return cls(enabled=True, block=ref, top=True)
        if not isinstance(value, dict):
            raise TestEnvError(
                "invalid_type",
                "entity.confine 必须是布尔值、方块引用或 {block,top}",
                hint='例如 true（glass）、"glass"、104 或 {"block":"glass","top":true}',
            )
        _check_keys(value, CONFINE_KEYS, "entity.confine")
        block = normalize_block_ref(value.get("block", "glass"))
        if block in ("air", 0):
            raise TestEnvError("invalid_param", "confine.block 不能是空气", hint="默认用 glass（透明玻璃块）")
        top = value.get("top", True)
        if not isinstance(top, bool):
            raise TestEnvError("invalid_type", "entity.confine.top 必须是布尔值")
        return cls(enabled=True, block=block, top=top)

    def to_dict(self) -> dict[str, Any]:
        if not self.enabled:
            return {"enabled": False}
        return {"block": self.block, "top": bool(self.top)}


@dataclass
class EntitySpec:
    """指定生成的生物声明：mob 必填，at 省略时用预设点/自动候选，confine 可选玻璃笼。"""

    name: str
    mob: Any
    count: int = 1
    at: Any = None
    confine: EntityConfineSpec = field(default_factory=EntityConfineSpec)

    @classmethod
    def from_dict(cls, value: Any, *, index: int) -> "EntitySpec":
        where = f"entities[{index}]"
        if not isinstance(value, dict):
            raise TestEnvError("invalid_type", f"{where} 必须是对象")
        _check_keys(value, ENTITY_KEYS, where)
        raw_names = [value[k] for k in ("mob", "id", "mob_id") if k in value]
        if not raw_names:
            raise TestEnvError("missing_field", f"{where}.mob 必填", hint="用数字生物 id（如 3400）或生物名（如 chicken/鸡/野人）")
        if len(raw_names) > 1 and any(x != raw_names[0] for x in raw_names[1:]):
            raise TestEnvError("conflict", f"{where} 不能同时给多个 mob/id/mob_id 且值不一致", hint="只保留 mob 一处")
        mob = normalize_mob_ref(raw_names[0])
        resolve_mob(mob)  # 提前校验别名可解析，未知名字不猜 id
        name = value.get("name")
        if name is None:
            name = f"entity{index}"
        if not isinstance(name, str) or not name.strip():
            raise TestEnvError("invalid_param", f"{where}.name 必须是非空字符串")
        name = name.strip()
        if not re.fullmatch(r"[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_\-\u4e00-\u9fff]*", name):
            raise TestEnvError("invalid_param", f"{where}.name 含非法字符: {name!r}")
        count = value.get("count", 1)
        if not _is_int(count) or not (1 <= count <= 20):
            raise TestEnvError("invalid_param", f"{where}.count 必须是 1..20 整数，收到 {count!r}")
        if "at" in value and "anchor" in value and value["at"] != value["anchor"]:
            raise TestEnvError("conflict", f"{where}.at 与 {where}.anchor 冲突", hint="只保留一处")
        raw_at = value.get("at", value.get("anchor"))
        at: Any = None
        if raw_at is not None:
            if isinstance(raw_at, str):
                s = raw_at.strip()
                if not s:
                    raise TestEnvError("invalid_param", f"{where}.at 不能为空字符串")
                at = s
            else:
                at = _as_local_tuple(raw_at, where=f"{where}.at")
        confine = EntityConfineSpec.from_any(value.get("confine"))
        return cls(name=name, mob=mob, count=int(count), at=at, confine=confine)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name, "mob": self.mob, "count": int(self.count)}
        if self.at is not None:
            out["at"] = list(self.at) if isinstance(self.at, tuple) else self.at
        if self.confine.enabled:
            out["confine"] = self.confine.to_dict()
        return out


@dataclass
class ValidationReport:
    ok: bool = True
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    experimental: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": bool(self.ok),
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "experimental": list(self.experimental),
        }


@dataclass
class EnvSpec:
    name: str = "env"
    inner: InnerSize = field(default_factory=lambda: InnerSize(1, 3, 1))
    enclosure: EnclosureSpec = field(default_factory=EnclosureSpec)
    materials: MaterialsSpec = field(default_factory=MaterialsSpec)
    protection: ProtectionSpec = field(default_factory=ProtectionSpec)
    lighting: LightingSpec = field(default_factory=LightingSpec)
    moblock: bool = True
    time: TimeSpec = field(default_factory=TimeSpec)
    weather: int | None = None
    player: PlayerSpec = field(default_factory=PlayerSpec)
    objects: list[ObjectSpec] = field(default_factory=list)
    entities: list[EntitySpec] = field(default_factory=list)
    action: EnvActionSpec | None = None
    actions: list[EnvActionSpec] | None = None
    cleanup: str = "all"  # all | keep
    experimental: dict[str, Any] = field(default_factory=dict)

    def effective_actions(self) -> list[EnvActionSpec]:
        if self.actions is not None:
            return list(self.actions)
        if self.action is not None:
            return [self.action]
        return []

    @classmethod
    def from_dict(cls, data: Any) -> "EnvSpec":
        if not isinstance(data, dict):
            raise TestEnvError("invalid_type", "环境声明必须是 JSON 对象")
        allowed = TOP_LEVEL_KEYS | EXPERIMENTAL_TOP_KEYS
        _check_keys(data, allowed, "spec")
        name = data.get("name", "env")
        if not isinstance(name, str) or not name.strip():
            raise TestEnvError("invalid_param", "name 必须是非空字符串")
        name = name.strip()
        if not re.fullmatch(r"[A-Za-z0-9_\-\u4e00-\u9fff]+", name) or len(name) > 48:
            raise TestEnvError("invalid_param", f"name 含非法字符或过长: {name!r}", hint="只允许字母数字下划线连字符中文，<=48 字符")
        if "inner" not in data:
            raise TestEnvError("missing_field", "inner 必填", hint="声明内部净空 inner: {x,y,z}；x/z 是地板格数，y 是空气层数")
        inner = InnerSize.from_any(data["inner"])
        enclosure = EnclosureSpec.from_dict(data.get("enclosure"), top_walls=data.get("walls"), top_ceiling=data.get("ceiling"))
        materials = MaterialsSpec.from_any(data.get("materials"))
        protection = ProtectionSpec.from_any(data.get("protection"))
        lighting = LightingSpec.from_any(data.get("lighting"))
        moblock = data.get("moblock", True)
        if not isinstance(moblock, bool):
            raise TestEnvError("invalid_type", "moblock 必须是布尔值", hint="默认 true 锁定刷怪；测刷怪时显式 false")
        time_spec = TimeSpec.from_any(data.get("time"))
        weather = data.get("weather")
        if weather is not None:
            if not _is_int(weather) or not (1 <= weather <= 6):
                raise TestEnvError("invalid_param", f"weather 必须是 1..6 整数，收到 {weather!r}", hint="1=默认晴；其它值沿用现有天气组语义")
            weather = int(weather)
        player = PlayerSpec.from_any(data.get("player"))
        raw_objects = data.get("objects", [])
        if raw_objects is None:
            raw_objects = []
        if not isinstance(raw_objects, list):
            raise TestEnvError("invalid_type", "objects 必须是数组")
        objects = [ObjectSpec.from_dict(o, index=i) for i, o in enumerate(raw_objects)]
        names = [o.name for o in objects]
        if len(set(names)) != len(names):
            dup = sorted({n for n in names if names.count(n) > 1})
            raise TestEnvError("duplicate_name", f"objects 名字重复: {dup}", detail={"names": dup})
        raw_entities = data.get("entities", [])
        if raw_entities is None:
            raw_entities = []
        if not isinstance(raw_entities, list):
            raise TestEnvError("invalid_type", "entities 必须是数组")
        entities = [EntitySpec.from_dict(e, index=i) for i, e in enumerate(raw_entities)]
        enames = [e.name for e in entities]
        if len(set(enames)) != len(enames):
            dup = sorted({n for n in enames if enames.count(n) > 1})
            raise TestEnvError("duplicate_name", f"entities 名字重复: {dup}", detail={"names": dup})
        overlap_names = sorted(set(names) & set(enames))
        if overlap_names:
            raise TestEnvError(
                "duplicate_name",
                f"entities 与 objects 名字重复: {overlap_names}",
                hint="生物名与对象名不要重名，避免引用歧义",
                detail={"names": overlap_names},
            )
        raw_action = data.get("action")
        raw_actions = data.get("actions")
        action: EnvActionSpec | None = None
        actions: list[EnvActionSpec] | None = None
        if raw_action is not None and raw_actions is not None:
            raise TestEnvError(
                "conflict",
                "action 与 actions 只能二选一",
                hint="单步用 action；多步流水线用 actions:[{...},{...}]",
            )
        if raw_actions is not None:
            if not isinstance(raw_actions, list):
                raise TestEnvError("invalid_type", "actions 必须是数组")
            if not (1 <= len(raw_actions) <= 64):
                raise TestEnvError("invalid_param", f"actions 长度必须在 1..64，收到 {len(raw_actions)}")
            actions = []
            for i, item in enumerate(raw_actions):
                if not isinstance(item, dict):
                    raise TestEnvError("invalid_type", f"actions[{i}] 必须是对象")
                step = EnvActionSpec.from_any(item, where=f"actions[{i}]")
                assert step is not None
                actions.append(step)
        else:
            action = EnvActionSpec.from_any(raw_action, where="action")
        cleanup = data.get("cleanup", "all")
        if cleanup not in ("all", "keep"):
            raise TestEnvError("invalid_param", f"cleanup 非法: {cleanup!r}", hint="all（默认结束时清空外包盒）| keep（保留并登记快照）")
        exp: dict[str, Any] = {}
        raw_exp = data.get("experimental")
        if raw_exp is not None:
            if not isinstance(raw_exp, dict):
                raise TestEnvError("invalid_type", "experimental 必须是对象")
            exp.update(raw_exp)
        for k in EXPERIMENTAL_TOP_KEYS:
            if k in data:
                exp[k] = data[k]
        return cls(
            name=name,
            inner=inner,
            enclosure=enclosure,
            materials=materials,
            protection=protection,
            lighting=lighting,
            moblock=moblock,
            time=time_spec,
            weather=weather,
            player=player,
            objects=objects,
            entities=entities,
            action=action,
            actions=actions,
            cleanup=cleanup,
            experimental=exp,
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "inner": self.inner.to_dict(),
            "enclosure": self.enclosure.to_dict(),
            "materials": self.materials.to_dict(),
            "protection": self.protection.to_dict(),
            "lighting": self.lighting.to_dict(),
            "moblock": self.moblock,
            "time": self.time.to_dict(),
            "weather": self.weather,
            "player": self.player.to_dict(),
            "objects": [o.to_dict() for o in self.objects],
            "entities": [e.to_dict() for e in self.entities],
            "action": self.action.to_dict() if self.action else None,
            "cleanup": self.cleanup,
        }
        if self.actions is not None:
            out["actions"] = [a.to_dict() for a in self.actions]
        if self.experimental:
            out["experimental"] = dict(self.experimental)
        return out

    def experimental_features(self) -> list[str]:
        feats: list[str] = []
        for k in sorted(self.experimental):
            feats.append(f"spec.{k}")
        if self.player.experimental:
            for k in sorted(self.player.experimental):
                feats.append(f"player.{k}")
        for o in self.objects:
            for k in sorted(o.experimental):
                feats.append(f"object:{o.name}.{k}")
            for i, p in enumerate(o.parts):
                for k in sorted(p.experimental):
                    feats.append(f"object:{o.name}.parts[{i}].{k}")
        return feats

    def validate(self, resolver: BlockResolver | None = None) -> ValidationReport:
        rep = ValidationReport()
        # 对象名 / 动作目标（兼容单 action 与 actions 流水线）
        obj_names = {o.name: o for o in self.objects}
        step_entries: list[tuple[str, EnvActionSpec]] = []
        if self.actions is not None:
            step_entries = [(f"actions[{i}]", a) for i, a in enumerate(self.actions)]
        elif self.action is not None:
            step_entries = [("action", self.action)]
        for prefix, step in step_entries:
            if step.type == "click":
                if step.target not in obj_names:
                    rep.errors.append({
                        "kind": "unknown_object",
                        "field": f"{prefix}.target",
                        "message": f"{prefix}.target 指向不存在的对象: {step.target!r}",
                        "hint": f"可用对象: {', '.join(sorted(obj_names)) or '(none)'}",
                    })
        # 自定义站位点名不能覆盖内置锚点
        builtin = {"center", "corner:x0_z0", "corner:x0_zmax", "corner:xmax_z0", "corner:xmax_zmax"}
        for pn in self.player.points:
            if pn in builtin:
                rep.errors.append({
                    "kind": "duplicate_name",
                    "field": "player.points",
                    "message": f"自定义站位点名与内置锚点重名: {pn}",
                    "hint": "换一个名字；内置锚点 center/corner:* 不可覆盖",
                })
        # 生物声明：mob 已提前解析；at 点名必须存在（内置锚点或 player.points）
        valid_at_names = builtin | set(self.player.points)
        for i, ent in enumerate(self.entities):
            if isinstance(ent.at, str) and ent.at not in valid_at_names:
                rep.errors.append({
                    "kind": "unknown_entity_at",
                    "field": f"entities[{i}].at",
                    "message": f"生物 {ent.name} 的 at 指向未知锚点/点名: {ent.at!r}",
                    "hint": f"可用内置锚点: {', '.join(sorted(builtin))}；或先在 player.points 定义点名，或直接给局部坐标 [x,y,z]",
                })
            if ent.confine.enabled and resolver is not None:
                try:
                    cdef = resolver.resolve(ent.confine.block)
                except TestEnvError as exc:
                    rep.errors.append({
                        "kind": exc.kind,
                        "field": f"entities[{i}].confine.block",
                        "message": exc.message,
                        "hint": exc.hint,
                    })
                else:
                    if cdef.id == 0:
                        rep.errors.append({
                            "kind": "invalid_param",
                            "field": f"entities[{i}].confine.block",
                            "message": "confine.block 不能解析为空气",
                            "hint": "默认用 glass（透明玻璃块，id=632）",
                        })
            if ent.confine.enabled and ent.count > 1:
                rep.warnings.append(f"生物 {ent.name} count={ent.count} 且启用限制笼：多个生物会生成在同一格笼内，拥挤时可能挤动")
            if ent.at is None:
                rep.warnings.append(
                    f"生物 {ent.name} 未声明 at：默认优先用预设点 center；若被玩家/对象占用会自动选最近可用格并记录 at_source"
                )
        # 基岩不能放生物蛋；可用 <step>.spawn_egg_pad 只替换地板其中一格
        spawn_steps = [(prefix, step) for prefix, step in step_entries if step.type == "spawn_egg"]
        if spawn_steps:
            floor_ref = self.materials.floor
            is_bedrock = floor_ref == "bedrock"
            floor_def = None
            if resolver is not None:
                try:
                    floor_def = resolver.resolve(floor_ref)
                    is_bedrock = is_bedrock or floor_def.id == 0 or not floor_def.spawn_egg_placeable
                except TestEnvError as exc:
                    rep.errors.append({
                        "kind": exc.kind,
                        "field": "materials.floor",
                        "message": exc.message,
                        "hint": exc.hint,
                    })
            bedrock_without_pad = None
            for prefix, action_spec in spawn_steps:
                pad_spec = action_spec.spawn_egg_pad
                if pad_spec is not None:
                    pad_ref = pad_spec.block
                    pad_def = None
                    pad_field = f"{prefix}.spawn_egg_pad"
                    if pad_ref == "bedrock" or pad_ref == "air" or pad_ref == 0:
                        rep.errors.append({
                            "kind": "spawn_egg_pad_not_placeable",
                            "field": pad_field,
                            "message": f"生物蛋垫块材质 {pad_ref!r} 不能放置生物蛋",
                            "hint": "换成 stone 或其它可放生物蛋的方块（基岩默认视为不可放生物蛋）",
                        })
                    elif resolver is not None:
                        try:
                            pad_def = resolver.resolve(pad_ref)
                        except TestEnvError as exc:
                            rep.errors.append({
                                "kind": exc.kind,
                                "field": pad_field,
                                "message": exc.message,
                                "hint": exc.hint,
                            })
                        else:
                            if pad_def.id == 0 or not pad_def.spawn_egg_placeable:
                                rep.errors.append({
                                    "kind": "spawn_egg_pad_not_placeable",
                                    "field": pad_field,
                                    "message": f"生物蛋垫块材质 {pad_ref!r} (id={pad_def.id}) 不能放置生物蛋",
                                    "hint": "换成 stone 或其它可放生物蛋的方块（基岩默认视为不可放生物蛋）",
                                })
                            elif self.protection.blast and not pad_def.blastproof:
                                rep.warnings.append(
                                    f"{pad_field} 材质 {pad_ref!r} 未在材质档案中标记为抗爆；"
                                    "如垫块也需抗爆，请改用同时满足抗爆且可放生物蛋的材质"
                                )
                elif is_bedrock and bedrock_without_pad is None:
                    bedrock_without_pad = prefix
            if bedrock_without_pad is not None:
                rep.errors.append({
                    "kind": "bedrock_cannot_hold_spawn_egg",
                    "field": "materials.floor",
                    "message": "测试动作涉及放置生物蛋，但地板材质是基岩（基岩上默认不能放生物蛋）",
                    "hint": f"声明 {bedrock_without_pad}.spawn_egg_pad（如 \"stone\"）只把地板其中一格替换成可放生物蛋的方块，"
                            "其余外壳仍保持基岩防爆；或把 materials.floor 改为 stone",
                })
        # 未实现字段提示
        feats = self.experimental_features()
        rep.experimental = feats
        if self.experimental:
            rep.warnings.append(f"声明了 experimental 字段但 v0 尚未实现: {', '.join(sorted(self.experimental))}")
        if self.player.experimental:
            rep.warnings.append(f"声明了 player experimental 字段但 v0 尚未实现: {', '.join(sorted(self.player.experimental))}")
        for o in self.objects:
            if o.experimental:
                rep.warnings.append(f"对象 {o.name} 声明了 experimental 字段: {', '.join(sorted(o.experimental))}")
            if any(p.experimental for p in o.parts):
                rep.warnings.append(f"对象 {o.name} 的 parts 声明了 experimental 字段（dir/data/state），v0 尚未实现")
        if self.moblock is False:
            rep.warnings.append("moblock=false：显式关闭刷怪锁；密闭房间是否刷怪还取决于亮度/空间规则")
        rep.ok = not rep.errors
        return rep

    def to_validation_dict(self, resolver: BlockResolver | None = None) -> dict[str, Any]:
        return self.validate(resolver).to_dict()
