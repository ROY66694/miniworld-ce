"""mwce_testenv 内置预设（随包分发，不写入用户 presets.json）。

每个内置预设都是稀疏模板记录，与 ``EnvStore.save_preset`` 生成的记录同构：
``spec`` 只放已保存字段，其余顶层字段在 ``unspecified`` 中；实例化时按
“调用参数 > 预设已保存字段 > 系统默认”解析。同名用户预设优先于内置预设。
"""
from __future__ import annotations

import copy
from typing import Any

from .store import PRESET_FIELDS
from .version import PRESET_SCHEMA


def _record(name: str, title: str, description: str, spec: dict[str, Any]) -> dict[str, Any]:
    saved = [f for f in PRESET_FIELDS if f in spec]
    unknown = sorted(set(spec) - set(PRESET_FIELDS))
    if unknown:
        raise ValueError(f"builtin preset {name} has unknown spec fields: {unknown}")
    return {
        "schema": PRESET_SCHEMA,
        "name": name,
        "title": title,
        "description": description,
        "revision": 1,
        "source": "builtin",
        "saved_fields": saved,
        "unspecified": [f for f in PRESET_FIELDS if f not in saved],
        "spec": copy.deepcopy(spec),
    }


_ROOM_BASE: dict[str, Any] = {
    "inner": [5, 4, 5],
    "enclosure": {"walls": True, "ceiling": True},
    "materials": {"floor": "stone", "walls": "stone", "ceiling": "stone"},
    "lighting": {"mode": "auto"},
    "moblock": True,
    "cleanup": "all",
}


def _room(**overrides: Any) -> dict[str, Any]:
    out = copy.deepcopy(_ROOM_BASE)
    out.update(overrides)
    return out


BUILTIN_PRESETS: dict[str, dict[str, Any]] = {
    "empty_room": _record(
        "empty_room",
        "空房间",
        "5×4×5 石头封边封顶房间，自动补光到 12 并锁刷怪；不生成对象/生物/动作，适合冒烟与自定义起点。",
        _room(),
    ),
    "click_block": _record(
        "click_block",
        "点击方块测试",
        "3×3×3 石头房间，自动摆放一个命名目标方块 target_block，并通过 action.click 自动点击它。",
        _room(
            inner=[3, 3, 3],
            objects=[{"name": "target_block", "block": "stone"}],
            action={"type": "click", "target": "target_block"},
        ),
    ),
    "mob_cage": _record(
        "mob_cage",
        "围笼生物测试",
        "5×4×5 石头房间，中心生成 1 只鸡并用默认透明玻璃限制笼围住；玩家站在角落看向鸡。",
        _room(
            entities=[{"name": "chick", "mob": "鸡", "count": 1, "at": [2, 1, 2], "confine": True}],
            player={"pos": [0, 1, 0], "look_at": "chick"},
        ),
    ),
    "action_pipeline": _record(
        "action_pipeline",
        "动作流水线演示",
        "3×3×3 石头房间，自动摆放 target_block，并按 wait → click → wait → shot 顺序跑多步 actions[] 流水线。",
        _room(
            inner=[3, 3, 3],
            objects=[{"name": "target_block", "block": "stone"}],
            actions=[
                {"type": "wait", "wait": 0.3},
                {"type": "click", "target": "target_block"},
                {"type": "wait", "wait": 0.2},
                {"type": "shot", "shot": "action_pipeline"},
            ],
        ),
    ),
}


def builtin_presets() -> dict[str, dict[str, Any]]:
    """返回内置预设的深拷贝字典（name -> record），可直接传给 EnvStore.include_builtin。"""
    return copy.deepcopy(BUILTIN_PRESETS)


def builtin_preset_names() -> list[str]:
    return sorted(BUILTIN_PRESETS)
