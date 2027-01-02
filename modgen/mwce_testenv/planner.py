"""测试环境规划器：EnvSpec + 原点 -> 局部坐标/玩家站位/对象摆放/建造与清场计划。

v0 只做纯计算（不碰游戏）；执行层拿 ``EnvPlan.build_ops`` / ``clear_ops`` 通过
World 通道落方块。规划器不猜方块 id：通过 BlockResolver 解析，失败直接报错。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from mwce_base import Coordinate

from .blocks import BlockDef, BlockResolver, DefaultBlockResolver, air_def
from .errors import TestEnvError
from .frame import LocalFrame
from .mobs import resolve_mob
from .spec import EnvSpec, ObjectSpec, PartSpec


@dataclass(frozen=True)
class BlockOp:
    op: str  # set | clear
    role: str  # floor | spawn_egg_pad | walls | ceiling | object | clear
    local: tuple[int, int, int]
    world: tuple[int, int, int]
    block: BlockDef
    object_name: str | None = None
    part_index: int | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "op": self.op,
            "role": self.role,
            "local": list(self.local),
            "world": list(self.world),
            "block": self.block.to_dict(),
        }
        if self.object_name is not None:
            out["object"] = self.object_name
        if self.part_index is not None:
            out["part_index"] = self.part_index
        return out


@dataclass
class PlacedPart:
    index: int
    offset: tuple[int, int, int]
    local: tuple[int, int, int]
    world: tuple[int, int, int]
    block: BlockDef

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "offset": list(self.offset),
            "local": list(self.local),
            "world": list(self.world),
            "block": self.block.to_dict(),
        }


@dataclass
class PlacedObject:
    name: str
    kind: str
    placement: str
    status: str  # placed_auto | placed_manual | pending_manual
    anchor_local: tuple[int, int, int] | None = None
    parts: list[PlacedPart] = field(default_factory=list)
    click_local: tuple[int, int, int] | None = None
    click_world: tuple[int, int, int] | None = None
    click_target: Any = "self"
    experimental: dict[str, Any] = field(default_factory=dict)

    def occupied_cells(self) -> set[tuple[int, int, int]]:
        return {p.local for p in self.parts}

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "kind": self.kind,
            "placement": self.placement,
            "status": self.status,
            "anchor_local": list(self.anchor_local) if self.anchor_local is not None else None,
            "parts": [p.to_dict() for p in self.parts],
            "click_target": self.click_target,
            "click_local": list(self.click_local) if self.click_local is not None else None,
            "click_world": list(self.click_world) if self.click_world is not None else None,
        }
        if self.experimental:
            out["experimental"] = dict(self.experimental)
        return out


@dataclass
class PlacedEntity:
    name: str
    mob_ref: Any
    mob_id: int
    mob_name: str
    count: int
    local: tuple[int, int, int]
    world: tuple[int, int, int]
    at_source: str  # declared | default_anchor | auto_fallback
    requested_at: Any = None
    confine_enabled: bool = False
    confine_block_ref: Any = None
    confine_block: BlockDef | None = None
    confine_top: bool = True
    cage_cells: list[dict[str, Any]] = field(default_factory=list)
    sealed: bool = False

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "mob": self.mob_ref,
            "mob_id": int(self.mob_id),
            "mob_name": self.mob_name,
            "count": int(self.count),
            "at_source": self.at_source,
            "requested_at": list(self.requested_at) if isinstance(self.requested_at, tuple) else self.requested_at,
            "local": list(self.local),
            "world": list(self.world),
            "confine": {
                "enabled": bool(self.confine_enabled),
                "block": (
                    {"ref": self.confine_block_ref, "resolved": self.confine_block.to_dict()}
                    if self.confine_block is not None else None
                ),
                "top": bool(self.confine_top),
                "sealed": bool(self.sealed),
                "cells": list(self.cage_cells),
                "placed_count": sum(1 for c in self.cage_cells if c.get("action") == "placed"),
                "reused_count": sum(1 for c in self.cage_cells if c.get("action") != "placed"),
            },
        }
        return out


@dataclass
class EnvPlan:
    spec: EnvSpec
    frame: LocalFrame
    floor_block: BlockDef
    walls_block: BlockDef | None
    ceiling_block: BlockDef | None
    objects: list[PlacedObject]
    entities: list[PlacedEntity]
    player_station: tuple[int, int, int]
    player_station_world: tuple[int, int, int]
    player_station_source: str
    player_look_at_local: tuple[int, int, int] | None
    player_look_at_world: tuple[int, int, int] | None
    player_pose: dict[str, Any]
    stations: dict[str, tuple[int, int, int]]
    stations_world: dict[str, list[int]]
    build_ops: list[BlockOp]
    clear_ops: list[BlockOp]
    state_plan: dict[str, Any]
    warnings: list[str]
    experimental: list[str]

    def summary(self) -> dict[str, Any]:
        by_role: dict[str, int] = {}
        for op in self.build_ops:
            by_role[op.role] = by_role.get(op.role, 0) + 1
        return {
            "name": self.spec.name,
            "inner": self.spec.inner.to_dict(),
            "outer_local": self.frame.outer_bounds_local(),
            "outer_world": self.frame.outer_bounds_world(),
            "build_ops": len(self.build_ops),
            "build_by_role": by_role,
            "clear_ops": len(self.clear_ops),
            "objects": [
                {"name": o.name, "placement": o.placement, "status": o.status,
                 "anchor_local": list(o.anchor_local) if o.anchor_local is not None else None,
                 "click_local": list(o.click_local) if o.click_local is not None else None}
                for o in self.objects
            ],
            "entities": [
                {"name": e.name, "mob_id": int(e.mob_id), "count": int(e.count),
                 "local": list(e.local), "world": list(e.world), "at_source": e.at_source,
                 "confine": bool(e.confine_enabled), "sealed": bool(e.sealed),
                 "cage_cells": len(e.cage_cells)}
                for e in self.entities
            ],
            "player_station": list(self.player_station),
            "player_station_world": list(self.player_station_world),
            "player_station_source": self.player_station_source,
            "warnings": list(self.warnings),
            "experimental": list(self.experimental),
        }

    def to_dict(self, *, include_ops: bool = True) -> dict[str, Any]:
        out: dict[str, Any] = {
            "summary": self.summary(),
            "origin": self.frame.origin.to_dict(),
            "frame": self.frame.to_dict(),
            "materials": {
                "floor": {"ref": self.spec.materials.floor, "resolved": self.floor_block.to_dict()},
                "walls": {"ref": self.spec.materials.walls, "resolved": self.walls_block.to_dict() if self.walls_block else None},
                "ceiling": {"ref": self.spec.materials.ceiling, "resolved": self.ceiling_block.to_dict() if self.ceiling_block else None},
            },
            "objects": [o.to_dict() for o in self.objects],
            "entities": [e.to_dict() for e in self.entities],
            "player": {
                "station_local": list(self.player_station),
                "station_world": list(self.player_station_world),
                "station_source": self.player_station_source,
                "look_at_local": list(self.player_look_at_local) if self.player_look_at_local is not None else None,
                "look_at_world": list(self.player_look_at_world) if self.player_look_at_world is not None else None,
                **self.player_pose,
            },
            "stations_local": {k: list(v) for k, v in self.stations.items()},
            "stations_world": self.stations_world,
            "state_plan": self.state_plan,
            "spec": self.spec.to_dict(),
        }
        if include_ops:
            out["build_ops"] = [op.to_dict() for op in self.build_ops]
            out["clear_ops"] = [op.to_dict() for op in self.clear_ops]
        return out


def _pt_tuple(pt: Any) -> tuple[int, int, int]:
    if isinstance(pt, Coordinate):
        return pt.int_tuple()
    if isinstance(pt, dict):
        try:
            vals = (pt["x"], pt["y"], pt["z"])
        except KeyError as exc:
            raise TestEnvError("invalid_param", f"坐标缺少字段: {exc.args[0]}") from exc
    elif isinstance(pt, (list, tuple)) and len(pt) == 3:
        vals = tuple(pt)
    else:
        raise TestEnvError("invalid_type", f"坐标必须是 [x,y,z] 或 {{x,y,z}}，收到 {pt!r}")
    out = []
    for v in vals:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise TestEnvError("invalid_type", f"坐标必须是数字，收到 {v!r}")
        if isinstance(v, float) and not v.is_integer():
            raise TestEnvError("invalid_param", f"局部格坐标必须是整数，收到 {v!r}")
        out.append(int(v))
    return tuple(out)  # type: ignore[return-value]


def _world_tuple(frame: LocalFrame, local: tuple[int, int, int]) -> tuple[int, int, int]:
    return frame.to_world(local).int_tuple()


def _station_bounds_reason(frame: LocalFrame, station: tuple[int, int, int]) -> str | None:
    x, y, z = station
    if not (0 <= x <= frame.inner.x - 1 and 0 <= z <= frame.inner.z - 1):
        return "水平坐标不在内部范围"
    if y < 1:
        return "y 必须 >= 1（y=0 是地板层）"
    if y + 1 > frame.inner.y:
        return f"上方需要至少两格空气（站立格 y 与 y+1 都要在 1..{frame.inner.y} 内）"
    return None


def _valid_station_reason(
    frame: LocalFrame,
    station: tuple[int, int, int],
    occupied: set[tuple[int, int, int]],
) -> str | None:
    basic = _station_bounds_reason(frame, station)
    if basic:
        return basic
    x, y, z = station
    body = {(x, y, z), (x, y + 1, z)}
    if body & occupied:
        return "身体两格被对象占用"
    feet = (x, y - 1, z)
    if y > 1 and feet not in occupied:
        return "脚下不是实心方块（y=1 有地板；更高处需要踩在对象方块上）"
    return None


def _candidate_stations(
    frame: LocalFrame,
    occupied: set[tuple[int, int, int]],
    *,
    limit: int = 20,
) -> list[tuple[int, int, int]]:
    out: list[tuple[int, int, int]] = []
    for y in range(1, frame.inner.y):
        for z in range(frame.inner.z):
            for x in range(frame.inner.x):
                if _valid_station_reason(frame, (x, y, z), occupied) is None:
                    out.append((x, y, z))
                    if len(out) >= limit:
                        return out
    return out


def _raise_invalid_station(
    frame: LocalFrame,
    occupied: set[tuple[int, int, int]],
    *,
    source: str,
    reason: str,
    requested: Any = None,
) -> None:
    cands = _candidate_stations(frame, occupied)
    raise TestEnvError(
        "invalid_station",
        f"玩家站位不合法（{source}）: {reason}",
        hint="从 candidates_local 里选一个合法格；规划器不会静默挪动玩家",
        detail={
            "source": source,
            "reason": reason,
            "requested": requested,
            "builtin_anchors": sorted(frame.anchors()),
            "candidates_local": [list(c) for c in cands],
            "candidates_world": [list(_world_tuple(frame, c)) for c in cands],
        },
    )


def _parse_near(value: Any) -> tuple[str, int] | None:
    if isinstance(value, str) and value.startswith("near:"):
        name = value.split(":", 1)[1].strip()
        if not name:
            raise TestEnvError("invalid_param", "near 站位缺少对象名", hint="near:对象名 或 {near:对象名, distance:1}")
        return name, 1
    if isinstance(value, dict) and "near" in value:
        unknown = set(value) - {"near", "distance"}
        if unknown:
            raise TestEnvError("unsupported_field", f"near 站位含未知字段: {sorted(unknown)}")
        name = value.get("near")
        if not isinstance(name, str) or not name.strip():
            raise TestEnvError("invalid_param", "near 站位缺少对象名")
        dist = value.get("distance", 1)
        if isinstance(dist, bool) or not isinstance(dist, int) or dist < 1:
            raise TestEnvError("invalid_param", f"near.distance 必须是 >=1 整数，收到 {dist!r}")
        return name.strip(), int(dist)
    return None


def _resolve_point_name(
    value: Any,
    frame: LocalFrame,
    custom_points: dict[str, tuple[int, int, int]],
) -> tuple[int, int, int]:
    if isinstance(value, str):
        if value in custom_points:
            return custom_points[value]
        if value in frame.anchors():
            return frame.anchor(value)
        _raise_invalid_station(
            frame, set(), source=f"unknown:{value}", reason=f"未知锚点/点名: {value!r}",
            requested=value,
        )
    return _pt_tuple(value)


def _resolve_station_spec(
    frame: LocalFrame,
    spec: EnvSpec,
    custom_points: dict[str, tuple[int, int, int]],
) -> tuple[str, tuple[int, int, int] | None, tuple[str, int] | None, Any]:
    """返回 (source, 固定 local 或 None, near 或 None, requested)。"""
    pos = spec.player.pos
    near = _parse_near(pos)
    if near is not None:
        if near[0] not in {o.name for o in spec.objects}:
            raise TestEnvError(
                "unknown_object",
                f"玩家相对站位引用了不存在的对象: {near[0]!r}",
                hint=f"可用对象: {', '.join(sorted(o.name for o in spec.objects)) or '(none)'}",
            )
        return f"near:{near[0]}", None, near, pos
    if isinstance(pos, str):
        if pos in custom_points:
            return f"point:{pos}", custom_points[pos], None, pos
        if pos in frame.anchors():
            return f"anchor:{pos}", frame.anchor(pos), None, pos
        _raise_invalid_station(
            frame, set(), source="anchor", reason=f"未知站位锚点/点名: {pos!r}", requested=pos,
        )
    return "local", _pt_tuple(pos), None, pos


def _resolve_click_target(
    frame: LocalFrame,
    anchor: tuple[int, int, int],
    placed_parts: list[PlacedPart],
    click_target: Any,
    object_name: str,
) -> tuple[int, int, int]:
    part_positions = [p.local for p in placed_parts]
    if click_target == "self":
        if len(placed_parts) == 1 or anchor in part_positions:
            return anchor
        return part_positions[0]
    if isinstance(click_target, int) and not isinstance(click_target, bool):
        if not (0 <= click_target < len(placed_parts)):
            raise TestEnvError(
                "invalid_click_target",
                f"对象 {object_name} 的 click_target 索引越界: {click_target}",
                hint=f"可用 part 索引: 0..{len(placed_parts) - 1}",
            )
        return placed_parts[click_target].local
    if isinstance(click_target, (list, tuple, dict)):
        pt = _pt_tuple(click_target)
        if not frame.in_outer(pt):
            raise TestEnvError("invalid_click_target", f"对象 {object_name} 的 click_target 超出外包盒: {pt}")
        return pt
    if isinstance(click_target, str):
        raise TestEnvError(
            "invalid_click_target",
            f"对象 {object_name} 的 click_target 只支持 'self'、part 索引或局部坐标，收到 {click_target!r}",
            hint="默认用 self；多块组合可写 part 索引（0/1/...）或局部坐标 [x,y,z]",
        )
    raise TestEnvError("invalid_click_target", f"对象 {object_name} 的 click_target 类型不支持: {click_target!r}")


def _place_parts_for_anchor(
    spec_obj: ObjectSpec,
    anchor: tuple[int, int, int],
    frame: LocalFrame,
    resolver: BlockResolver,
) -> list[PlacedPart]:
    parts: list[PlacedPart] = []
    for i, p in enumerate(spec_obj.parts):
        local = (anchor[0] + p.offset[0], anchor[1] + p.offset[1], anchor[2] + p.offset[2])
        if not frame.in_interior_air(local):
            raise TestEnvError(
                "outside_interior",
                f"对象 {spec_obj.name} 的 part {i} 落在内部空气区之外: local={local}",
                hint="内部空气区: x∈[0,inner.x-1], y∈[1,inner.y], z∈[0,inner.z-1]",
                detail={"object": spec_obj.name, "part": i, "local": list(local), "anchor": list(anchor)},
            )
        parts.append(PlacedPart(index=i, offset=p.offset, local=local, world=_world_tuple(frame, local), block=resolver.resolve(p.block)))
    return parts


def plan_env(
    spec_or_dict: EnvSpec | dict[str, Any],
    origin: Any,
    *,
    resolver: BlockResolver | None = None,
) -> EnvPlan:
    """生成测试环境计划；纯计算，不写世界。"""
    spec = spec_or_dict if isinstance(spec_or_dict, EnvSpec) else EnvSpec.from_dict(spec_or_dict)
    resolver = resolver or DefaultBlockResolver()

    # 1) 语义校验
    report = spec.validate(resolver)
    if not report.ok:
        first = report.errors[0] if report.errors else {}
        raise TestEnvError(
            "validation_failed",
            f"环境声明校验失败: {first.get('message') or '未知错误'}",
            hint=first.get("hint") or "修正 spec 后重试",
            detail=report.to_dict(),
        )

    # 2) v0 未实现的 experimental 字段：显式拒绝，不静默忽略
    blocking: list[str] = []
    for k in sorted(spec.experimental):
        blocking.append(f"spec.{k}")
    for k in sorted(spec.player.experimental):
        blocking.append(f"player.{k}")
    for o in spec.objects:
        for k in sorted(o.experimental):
            blocking.append(f"object:{o.name}.{k}")
        for i, p in enumerate(o.parts):
            for k in sorted(p.experimental):
                blocking.append(f"object:{o.name}.parts[{i}].{k}")
    if blocking:
        raise TestEnvError(
            "unsupported_feature",
            f"v0 规划器尚未实现这些 experimental 字段: {', '.join(blocking)}",
            hint="去掉这些字段；光照 fixed/auto、时间/天气/刷怪锁会进入 state_plan 由运行时执行",
            detail={"features": blocking},
        )

    # 3) 解析外壳材质与防护
    floor_def = resolver.resolve(spec.materials.floor)
    walls_def = resolver.resolve(spec.materials.walls) if spec.enclosure.walls else None
    ceiling_def = resolver.resolve(spec.materials.ceiling) if spec.enclosure.ceiling else None
    for role, ref, bdef in (
        ("floor", spec.materials.floor, floor_def),
        ("walls", spec.materials.walls, walls_def),
        ("ceiling", spec.materials.ceiling, ceiling_def),
    ):
        if bdef is None:
            continue
        if spec.protection.fire and not bdef.fireproof:
            raise TestEnvError(
                "material_not_fireproof",
                f"声明了防火但 {role} 材质 {ref!r} (id={bdef.id}) 不是防火方块",
                hint="改用 bedrock/基岩（需已确认 id）或去掉 protection.fire",
                detail={"part": role, "ref": ref, "block": bdef.to_dict()},
            )
        if spec.protection.blast and not bdef.blastproof:
            raise TestEnvError(
                "material_not_blastproof",
                f"声明了抗爆但 {role} 材质 {ref!r} (id={bdef.id}) 不是抗爆方块",
                hint="改用 bedrock/基岩（需已确认 id）或去掉 protection.blast",
                detail={"part": role, "ref": ref, "block": bdef.to_dict()},
            )

    origin_c = Coordinate.from_any(origin)
    if origin_c.space != "world":
        raise TestEnvError("invalid_param", f"origin 必须是 world 坐标，收到 space={origin_c.space!r}")
    origin_t = origin_c.int_tuple()
    frame = LocalFrame(Coordinate(*origin_t, space="world"), spec.inner)

    # 3.5) 生物蛋垫块：每个 spawn_egg 步骤可各自声明垫块，只替换地板其中一格
    egg_pad_entries: list[dict[str, Any]] = []
    for step_idx, step in enumerate(spec.effective_actions()):
        if step.type != "spawn_egg" or step.spawn_egg_pad is None:
            continue
        pad_spec = step.spawn_egg_pad
        prefix = "action" if spec.actions is None else f"actions[{step_idx}]"
        pad_def = resolver.resolve(pad_spec.block)
        pad_at = pad_spec.at
        if pad_at is not None:
            px, py, pz = pad_at
            if py != 0 or not (0 <= px < frame.inner.x and 0 <= pz < frame.inner.z):
                raise TestEnvError(
                    "invalid_param",
                    f"{prefix}.spawn_egg_pad.at 必须位于房间内部地板格: {list(pad_at)}",
                    hint=f"at=[x,0,z]，x∈[0,{frame.inner.x - 1}]，z∈[0,{frame.inner.z - 1}]；省略则用玩家站位脚下那格",
                    detail={"at": list(pad_at), "inner": spec.inner.to_dict()},
                )
        egg_pad_entries.append({
            "step_index": step_idx,
            "ref": pad_spec.block,
            "def": pad_def,
            "at": pad_at,
            "local": None,
        })

    # 4) 自定义站位点名
    custom_points: dict[str, tuple[int, int, int]] = {}
    for pname, raw in spec.player.points.items():
        custom_points[pname] = _pt_tuple(raw)

    # 5) 固定站位先解析并预占身体两格，避免自动对象抢占
    source, fixed_station, near_spec, requested = _resolve_station_spec(frame, spec, custom_points)
    reserved_body: set[tuple[int, int, int]] = set()
    player_station: tuple[int, int, int] | None = None
    if fixed_station is not None:
        # 这里只检查边界/高度并预占身体两格；脚下是否实心要等对象摆完后统一判定
        # （允许玩家站在对象方块顶面，例如 y>1 踩在已摆好的块上）。
        reason = _station_bounds_reason(frame, fixed_station)
        if reason:
            _raise_invalid_station(frame, set(), source=source, reason=reason, requested=requested)
        player_station = fixed_station
        reserved_body = {(fixed_station[0], fixed_station[1], fixed_station[2]), (fixed_station[0], fixed_station[1] + 1, fixed_station[2])}

    # 6) 摆放对象
    occupied: set[tuple[int, int, int]] = set()
    placed_objects: list[PlacedObject] = []
    object_names = [o.name for o in spec.objects]

    for obj in spec.objects:
        if obj.placement == "manual":
            if obj.anchor is None:
                placed_objects.append(
                    PlacedObject(
                        name=obj.name, kind=obj.kind, placement="manual", status="pending_manual",
                        anchor_local=None, parts=[], click_local=None, click_world=None,
                        click_target=obj.click_target, experimental=dict(obj.experimental),
                    )
                )
                continue
            anchor = obj.anchor
            try:
                parts = _place_parts_for_anchor(obj, anchor, frame, resolver)
            except TestEnvError as exc:
                raise TestEnvError(
                    "manual_object_invalid",
                    f"手动对象 {obj.name} 声明的位置不合法: {exc.message}",
                    hint=exc.hint,
                    detail=exc.detail,
                ) from exc
            cells = {p.local for p in parts}
            overlap = cells & (occupied | reserved_body)
            if overlap:
                raise TestEnvError(
                    "manual_object_overlap",
                    f"手动对象 {obj.name} 与已占用格重叠: {sorted(overlap)}",
                    hint="换一个 anchor，或把 placement 改成 auto",
                    detail={"object": obj.name, "overlap": [list(c) for c in sorted(overlap)]},
                )
            click_local = _resolve_click_target(frame, anchor, parts, obj.click_target, obj.name)
            occupied |= cells
            placed_objects.append(
                PlacedObject(
                    name=obj.name, kind=obj.kind, placement="manual", status="placed_manual",
                    anchor_local=anchor, parts=parts,
                    click_local=click_local, click_world=_world_tuple(frame, click_local),
                    click_target=obj.click_target, experimental=dict(obj.experimental),
                )
            )
            continue

        # auto
        anchor_candidates: list[tuple[int, int, int]]
        if obj.anchor is not None:
            anchor_candidates = [obj.anchor]
        else:
            anchor_candidates = [
                (x, y, z)
                for y in range(1, frame.inner.y + 1)
                for z in range(frame.inner.z)
                for x in range(frame.inner.x)
            ]
        chosen: tuple[int, int, int] | None = None
        chosen_parts: list[PlacedPart] = []
        last_reason = ""
        for anchor in anchor_candidates:
            try:
                parts = _place_parts_for_anchor(obj, anchor, frame, resolver)
            except TestEnvError as exc:
                last_reason = exc.message
                continue
            cells = {p.local for p in parts}
            if cells & occupied:
                last_reason = f"与已占用格重叠: {sorted(cells & occupied)}"
                continue
            if cells & reserved_body:
                last_reason = f"占用玩家站位预占格: {sorted(cells & reserved_body)}"
                continue
            chosen, chosen_parts = anchor, parts
            break
        if chosen is None:
            raise TestEnvError(
                "placement_failed",
                f"自动摆放对象 {obj.name} 找不到合法位置（{last_reason or '内部空气区不足'}）",
                hint="缩小对象、扩大 inner，或改为 placement=manual 自行摆放",
                detail={"object": obj.name, "kind": obj.kind, "inner": spec.inner.to_dict()},
            )
        cells = {p.local for p in chosen_parts}
        occupied |= cells
        click_local = _resolve_click_target(frame, chosen, chosen_parts, obj.click_target, obj.name)
        placed_objects.append(
            PlacedObject(
                name=obj.name, kind=obj.kind, placement="auto", status="placed_auto",
                anchor_local=chosen, parts=chosen_parts,
                click_local=click_local, click_world=_world_tuple(frame, click_local),
                click_target=obj.click_target, experimental=dict(obj.experimental),
            )
        )

    # 7) 相对对象站位（near: <obj>）
    if near_spec is not None:
        obj_name, dist = near_spec
        target_obj = next((o for o in placed_objects if o.name == obj_name), None)
        if target_obj is None:
            raise TestEnvError("unknown_object", f"找不到对象 {obj_name!r}")
        if not target_obj.parts:
            _raise_invalid_station(
                frame, occupied, source=source,
                reason=f"对象 {obj_name} 处于 pending_manual，尚未知道实际方块位置",
                requested=requested,
            )
        part_cells = [p.local for p in target_obj.parts]
        candidates: list[tuple[int, int, int]] = []
        for y in range(1, frame.inner.y):
            for z in range(frame.inner.z):
                for x in range(frame.inner.x):
                    cell = (x, y, z)
                    if _valid_station_reason(frame, cell, occupied) is not None:
                        continue
                    dmin = min(abs(x - px) + abs(y - py) + abs(z - pz) for px, py, pz in part_cells)
                    if dmin <= dist:
                        candidates.append(cell)
        if not candidates:
            _raise_invalid_station(
                frame, occupied, source=source,
                reason=f"对象 {obj_name} 周围 distance<={dist} 没有合法站位",
                requested=requested,
            )
        candidates.sort(key=lambda c: (
            min(abs(c[0] - px) + abs(c[1] - py) + abs(c[2] - pz) for px, py, pz in part_cells),
            c[1], c[2], c[0],
        ))
        player_station = candidates[0]
    assert player_station is not None
    px, py, pz = player_station
    reserved_body |= {(px, py, pz), (px, py + 1, pz)}

    # 7.5) 生物生成与可选限制笼（在对象/玩家站位之后，避免抢格）
    base_solid: set[tuple[int, int, int]] = set()
    for z in range(-1, frame.inner.z + 1):
        for x in range(-1, frame.inner.x + 1):
            base_solid.add((x, 0, z))  # 地板总是实心
    if spec.enclosure.walls and walls_def is not None:
        for y in range(1, frame.inner.y + 1):
            for z in range(-1, frame.inner.z + 1):
                for x in range(-1, frame.inner.x + 1):
                    if x in (-1, frame.inner.x) or z in (-1, frame.inner.z):
                        base_solid.add((x, y, z))
    if spec.enclosure.ceiling and ceiling_def is not None:
        ytop = frame.inner.y + 1
        for z in range(-1, frame.inner.z + 1):
            for x in range(-1, frame.inner.x + 1):
                base_solid.add((x, ytop, z))
    auto_object_cells = {
        p.local for o in placed_objects if o.placement == "auto" for p in o.parts
    }
    manual_object_cells = {
        p.local for o in placed_objects if o.placement != "auto" for p in o.parts
    }
    base_solid |= auto_object_cells

    def _solid_reason(loc: tuple[int, int, int]) -> str:
        if loc[1] == 0:
            return "floor"
        if loc in auto_object_cells:
            return "object"
        if spec.enclosure.ceiling and ceiling_def is not None and loc[1] == frame.inner.y + 1:
            return "ceiling"
        if spec.enclosure.walls and walls_def is not None and frame.is_perimeter(loc):
            return "wall"
        return "existing"

    placed_entities: list[PlacedEntity] = []
    entity_cells: set[tuple[int, int, int]] = set()
    placement_warnings: list[str] = []

    def _plan_entity_at(ent_spec: Any, cell: tuple[int, int, int]) -> tuple[dict[str, Any] | None, str]:
        x, y, z = cell
        if not frame.in_interior_air(cell):
            return None, f"生成格不在内部空气区: local={list(cell)}（内部空气区 x∈[0,{frame.inner.x - 1}], y∈[1,{frame.inner.y}], z∈[0,{frame.inner.z - 1}]）"
        if cell in base_solid or cell in occupied:
            return None, f"生成格被方块/对象占用: local={list(cell)}"
        if cell in reserved_body:
            return None, f"生成格与玩家站位身体重叠: local={list(cell)}"
        if cell in entity_cells:
            return None, f"生成格与其它生物/限制笼重叠: local={list(cell)}"
        cage_info: list[dict[str, Any]] = []
        cage_block: BlockDef | None = None
        sealed = True
        if ent_spec.confine.enabled:
            cage_block = resolver.resolve(ent_spec.confine.block)
            faces: list[tuple[tuple[int, int, int], str]] = [
                ((x + 1, y, z), "side:+x"),
                ((x - 1, y, z), "side:-x"),
                ((x, y, z + 1), "side:+z"),
                ((x, y, z - 1), "side:-z"),
                ((x, y - 1, z), "bottom"),
            ]
            if ent_spec.confine.top:
                # 生物脚在 y，身体占 y 与 y+1 两格：顶玻璃必须放在头顶之上 y+2，
                # 放 y+1 会占掉头部空间把生物挤死（真机实测嘟嘟鸟当场消失）。
                faces.append(((x, y + 2, z), "top"))
            else:
                sealed = False
            for loc, face in faces:
                if loc in reserved_body:
                    return None, f"限制笼 {face} 格与玩家身体重叠: local={list(loc)}"
                if loc in entity_cells:
                    return None, f"限制笼 {face} 格与其它生物/限制笼重叠: local={list(loc)}"
                if loc in manual_object_cells:
                    return None, f"限制笼 {face} 格与手动对象重叠: local={list(loc)}"
                if loc in base_solid or loc in occupied:
                    cage_info.append({
                        "local": list(loc), "world": list(_world_tuple(frame, loc)),
                        "face": face, "action": "reused", "reason": _solid_reason(loc),
                    })
                    continue
                if not frame.in_outer(loc):
                    return None, f"限制笼 {face} 格超出外包盒: local={list(loc)}"
                cage_info.append({
                    "local": list(loc), "world": list(_world_tuple(frame, loc)),
                    "face": face, "action": "placed", "reason": "air",
                })
        return {
            "cell": cell,
            "cage_cells": cage_info,
            "cage_block": cage_block,
            "sealed": sealed,
        }, ""

    def _commit_entity(
        ent_spec: Any,
        cell: tuple[int, int, int],
        at_source: str,
        at_requested: Any,
        planned: dict[str, Any],
    ) -> None:
        nonlocal entity_cells
        mob_def = resolve_mob(ent_spec.mob)
        entity_cells.add(cell)
        for c in planned["cage_cells"]:
            entity_cells.add((int(c["local"][0]), int(c["local"][1]), int(c["local"][2])))
        placed_entities.append(PlacedEntity(
            name=ent_spec.name,
            mob_ref=ent_spec.mob,
            mob_id=mob_def.id,
            mob_name=mob_def.name,
            count=ent_spec.count,
            local=cell,
            world=_world_tuple(frame, cell),
            at_source=at_source,
            requested_at=at_requested,
            confine_enabled=bool(ent_spec.confine.enabled),
            confine_block_ref=ent_spec.confine.block if ent_spec.confine.enabled else None,
            confine_block=planned["cage_block"],
            confine_top=bool(ent_spec.confine.top),
            cage_cells=list(planned["cage_cells"]),
            sealed=bool(planned["sealed"]),
        ))
        if ent_spec.confine.enabled and not planned["sealed"]:
            placement_warnings.append(f"生物 {ent_spec.name} 声明了 confine.top=false：顶部未封，限制笼不是完全封闭")
        if ent_spec.confine.enabled and ent_spec.count > 1:
            placement_warnings.append(f"生物 {ent_spec.name} count={ent_spec.count}：多个生物生成在同一格笼内")

    # 显式声明了生物且玩家用的是默认 center：先释放 center 预占，让生物的显式坐标优先；
    # 生物/限制笼摆完后再为玩家就近找合法站位（若 center 未被占用仍会回到 center）。
    relocate_default_player = source == "anchor:center" and any(e.at is not None for e in spec.entities)
    if relocate_default_player:
        reserved_body = set()

    for ent in spec.entities:
        if ent.at is not None:
            if isinstance(ent.at, str):
                if ent.at in custom_points:
                    cell = custom_points[ent.at]
                elif ent.at in frame.anchors():
                    cell = frame.anchor(ent.at)
                else:
                    raise TestEnvError(
                        "invalid_entity_at",
                        f"生物 {ent.name} 的 at 指向未知锚点/点名: {ent.at!r}",
                        hint=f"可用内置锚点: {', '.join(sorted(frame.anchors()))}；或先在 player.points 定义点名，或直接给局部坐标 [x,y,z]",
                        detail={"entity": ent.name, "at": ent.at},
                    )
                planned, reason = _plan_entity_at(ent, cell)
                if planned is None:
                    raise TestEnvError(
                        "entity_placement_failed",
                        f"生物 {ent.name} 无法在指定点 {ent.at!r}（local={list(cell)}）生成: {reason}",
                        hint="换一个内部空气格、关闭 confine，或给笼子留出空间",
                        detail={"entity": ent.name, "requested_at": ent.at, "local": list(cell), "reason": reason},
                    )
                _commit_entity(ent, cell, "declared", ent.at, planned)
                continue
            # 显式局部坐标（tuple）
            cell = tuple(ent.at)  # type: ignore[assignment]
            planned, reason = _plan_entity_at(ent, cell)
            if planned is None:
                raise TestEnvError(
                    "entity_placement_failed",
                    f"生物 {ent.name} 无法在指定坐标 local={list(cell)} 生成: {reason}",
                    hint="换一个内部空气格、关闭 confine，或给笼子留出空间",
                    detail={"entity": ent.name, "requested_at": list(cell), "reason": reason},
                )
            _commit_entity(ent, cell, "declared", ent.at, planned)
            continue

        # 未声明 at：预设点 center 优先；被占用则按内置锚点/内部格兜底
        candidate_list: list[tuple[tuple[int, int, int], str]] = []
        seen_c: set[tuple[int, int, int]] = set()
        for nm in ("center", "corner:x0_z0", "corner:x0_zmax", "corner:xmax_z0", "corner:xmax_zmax"):
            c = frame.anchor(nm)
            if c not in seen_c:
                seen_c.add(c)
                candidate_list.append((c, "default_anchor" if nm == "center" else "auto_fallback"))
        cx0, cz0 = frame.inner.x // 2, frame.inner.z // 2
        rest = [
            (x, y, z)
            for y in range(1, frame.inner.y + 1)
            for z in range(frame.inner.z)
            for x in range(frame.inner.x)
            if (x, y, z) not in seen_c
        ]
        rest.sort(key=lambda c: (abs(c[0] - cx0) + abs(c[2] - cz0), c[1], c[2], c[0]))
        candidate_list.extend((c, "auto_fallback") for c in rest)
        chosen_plan = None
        chosen_cell = None
        chosen_source = ""
        last_reason = ""
        for cand, src in candidate_list:
            planned, reason = _plan_entity_at(ent, cand)
            if planned is not None:
                chosen_plan, chosen_cell, chosen_source = planned, cand, src
                break
            last_reason = reason
        if chosen_plan is None or chosen_cell is None:
            raise TestEnvError(
                "entity_placement_failed",
                f"生物 {ent.name} 找不到自动生成位置（{last_reason or '内部空气区不足'}）",
                hint="扩大 inner、声明 at 坐标，或减少对象/其它生物",
                detail={"entity": ent.name, "inner": spec.inner.to_dict()},
            )
        if chosen_source == "auto_fallback":
            placement_warnings.append(
                f"生物 {ent.name} 未声明 at，预设点 center 不可用，已自动改在 local={list(chosen_cell)}（source=auto_fallback）"
            )
        _commit_entity(ent, chosen_cell, chosen_source, None, chosen_plan)

    if relocate_default_player:
        cx, cy, cz = frame.anchor("center")
        blocked = occupied | entity_cells
        candidates = [
            (x, y, z)
            for y in range(1, frame.inner.y)
            for z in range(frame.inner.z)
            for x in range(frame.inner.x)
            if _valid_station_reason(frame, (x, y, z), blocked) is None
        ]
        if not candidates:
            _raise_invalid_station(
                frame, blocked, source=source,
                reason="显式生物/限制笼占用后找不到玩家合法站位", requested=requested,
            )
        candidates.sort(key=lambda c: (abs(c[0] - cx) + abs(c[1] - cy) + abs(c[2] - cz), c[1], c[2], c[0]))
        player_station = candidates[0]
        if player_station != (cx, cy, cz):
            placement_warnings.append(
                f"玩家默认站位 center 被显式生物/限制笼避让占用，已自动改到 local={list(player_station)}"
            )
        px2, py2, pz2 = player_station
        reserved_body = {(px2, py2, pz2), (px2, py2 + 1, pz2)}

    # 8) 视线目标
    look_raw = spec.player.look_at
    look_local: tuple[int, int, int] | None = None
    if look_raw is not None:
        if isinstance(look_raw, str) and look_raw in object_names:
            obj = next(o for o in placed_objects if o.name == look_raw)
            if not obj.parts:
                raise TestEnvError(
                    "invalid_look_at",
                    f"look_at 指向 pending_manual 对象 {look_raw!r}，尚无实际位置",
                    hint="先给该对象 anchor，或改用局部坐标",
                )
            look_local = obj.click_local if obj.click_local is not None else obj.anchor_local
        elif isinstance(look_raw, str) and any(e.name == look_raw for e in placed_entities):
            ent_ref = next(e for e in placed_entities if e.name == look_raw)
            look_local = ent_ref.local
        elif isinstance(look_raw, str) and (look_raw in frame.anchors() or look_raw in custom_points):
            look_local = custom_points.get(look_raw) or frame.anchor(look_raw)
        else:
            look_local = _pt_tuple(look_raw)
            if not frame.in_outer(look_local):
                raise TestEnvError("invalid_look_at", f"look_at 超出外包盒: {look_local}", detail={"look_at": list(look_local)})

    # 9) 站位结果与候选
    final_station = player_station
    reason = _valid_station_reason(frame, final_station, occupied | entity_cells)
    if reason:
        _raise_invalid_station(frame, occupied | entity_cells, source=source, reason=reason, requested=requested)

    stations: dict[str, tuple[int, int, int]] = dict(frame.anchors())
    stations.update(custom_points)
    stations_world = {k: list(_world_tuple(frame, v)) for k, v in stations.items()}

    # 10) 外壳 + 自动对象方块操作
    build_ops: list[BlockOp] = []
    egg_pad_by_local: dict[tuple[int, int, int], dict[str, Any]] = {}
    for entry in egg_pad_entries:
        local = entry["at"] if entry["at"] is not None else (final_station[0], 0, final_station[2])
        entry["local"] = local
        prior = egg_pad_by_local.get(local)
        if prior is not None and prior["def"].id != entry["def"].id:
            raise TestEnvError(
                "conflict",
                f"多个 spawn_egg_pad 落在同一格 {list(local)} 但材质不同",
                hint="给不同 spawn_egg 步骤声明不同的 at，或统一成同一种垫块材质",
                detail={"local": list(local), "blocks": [prior["ref"], entry["ref"]]},
            )
        if prior is None:
            egg_pad_by_local[local] = entry
    egg_pad_by_step = {entry["step_index"]: entry for entry in egg_pad_entries}
    # 地板（若有生物蛋垫块，只替换对应格）
    for z in range(-1, frame.inner.z + 1):
        for x in range(-1, frame.inner.x + 1):
            local = (x, 0, z)
            pad_entry = egg_pad_by_local.get(local)
            if pad_entry is not None:
                build_ops.append(BlockOp("set", "spawn_egg_pad", local, _world_tuple(frame, local), pad_entry["def"]))
            else:
                build_ops.append(BlockOp("set", "floor", local, _world_tuple(frame, local), floor_def))
    # 封边
    if spec.enclosure.walls and walls_def is not None:
        seen: set[tuple[int, int, int]] = set()
        for y in range(1, frame.inner.y + 1):
            for z in range(-1, frame.inner.z + 1):
                for x in range(-1, frame.inner.x + 1):
                    if x in (-1, frame.inner.x) or z in (-1, frame.inner.z):
                        local = (x, y, z)
                        if local not in seen:
                            seen.add(local)
                            build_ops.append(BlockOp("set", "walls", local, _world_tuple(frame, local), walls_def))
    # 封顶
    if spec.enclosure.ceiling and ceiling_def is not None:
        y = frame.inner.y + 1
        for z in range(-1, frame.inner.z + 1):
            for x in range(-1, frame.inner.x + 1):
                local = (x, y, z)
                build_ops.append(BlockOp("set", "ceiling", local, _world_tuple(frame, local), ceiling_def))
    # 自动对象（手动对象不自动落块）
    for obj in placed_objects:
        if obj.placement != "auto":
            continue
        for p in obj.parts:
            build_ops.append(BlockOp("set", "object", p.local, p.world, p.block, obj.name, p.index))
    # 生物限制笼方块（复用既有墙/顶/地板/对象的格不重复写）
    for ent in placed_entities:
        if not ent.confine_enabled or ent.confine_block is None:
            continue
        for idx, c in enumerate(ent.cage_cells):
            if c.get("action") != "placed":
                continue
            local = (int(c["local"][0]), int(c["local"][1]), int(c["local"][2]))
            world = (int(c["world"][0]), int(c["world"][1]), int(c["world"][2]))
            build_ops.append(BlockOp("set", "entity_cage", local, world, ent.confine_block, ent.name, idx))

    # 11) 清场操作：整个外包盒逐格清成空气（平台/封边/封顶/内部残留/对象）
    clear_ops: list[BlockOp] = []
    for local in frame.iter_outer_cells():
        clear_ops.append(BlockOp("clear", "clear", local, _world_tuple(frame, local), air_def()))

    # 12) 状态计划（运行时动作再执行；光照/时间/天气/刷怪锁）
    light_mode = spec.lighting.mode
    light_level = spec.lighting.level
    if light_mode == "off":
        light_target = None
        light_plan: dict[str, Any] = {
            "mode": light_mode,
            "level": light_level,
            "status": "noop",
            "target_level": None,
            "note": "故意制造黑暗环境；不补光",
        }
    else:
        light_target = int(light_level) if light_level is not None else (12 if light_mode == "auto" else None)
        ox, oy, oz = int(frame.origin.x), int(frame.origin.y), int(frame.origin.z)
        light_plan = {
            "mode": light_mode,
            "level": light_level,
            "status": "planned",
            "target_level": light_target,
            "room_world": {
                "min": [ox, oy + 1, oz],
                "max": [ox + frame.inner.x - 1, oy + frame.inner.y, oz + frame.inner.z - 1],
            },
            "note": "房间实际亮度：World:GetLightByPos / SetLightByPos 已真机验证（0..15，点光源按距离衰减）；运行时逐格补光并延迟回读",
        }
    state_plan: dict[str, Any] = {
        "moblock": {"enabled": bool(spec.moblock), "status": "planned", "note": "默认开启锁刷怪；测刷怪时显式 false"},
        "lighting": light_plan,
        "time": {
            "hour": spec.time.hour,
            "freeze": spec.time.freeze,
            "status": "planned" if (spec.time.hour is not None or spec.time.freeze is not None) else "keep",
        },
        "weather": {
            "id": spec.weather,
            "status": "planned" if spec.weather is not None else "keep",
        },
    }

    # 13) 动作计划（兼容单 action / 多步 actions 流水线）
    step_plans: list[dict[str, Any]] = []
    for step_idx, step in enumerate(spec.effective_actions()):
        ap = step.to_dict()
        if step.type == "click":
            obj = next(o for o in placed_objects if o.name == step.target)
            ap.update({
                "status": "resolved" if obj.click_local is not None else "pending_manual",
                "click_local": list(obj.click_local) if obj.click_local is not None else None,
                "click_world": list(obj.click_world) if obj.click_world is not None else None,
                "object_status": obj.status,
            })
        elif step.type == "spawn_egg":
            pad_entry = egg_pad_by_step.get(step_idx)
            pad_info: dict[str, Any] | None = None
            pad_def = pad_entry["def"] if pad_entry is not None else None
            if pad_entry is not None:
                pad_world = _world_tuple(frame, pad_entry["local"])
                pad_info = {
                    "ref": pad_entry["ref"],
                    "block": pad_def.to_dict(),
                    "local": list(pad_entry["local"]),
                    "world": list(pad_world),
                    "at_source": "declared" if pad_entry["at"] is not None else "player_station_foot",
                    "replaces_floor": {"ref": spec.materials.floor, "block": floor_def.to_dict()},
                    "spawn_egg_placeable": bool(pad_def.spawn_egg_placeable),
                    "blastproof": bool(pad_def.blastproof),
                    "fireproof": bool(pad_def.fireproof),
                }
            effective_placeable = bool(floor_def.spawn_egg_placeable) or bool(
                pad_def is not None and pad_def.spawn_egg_placeable
            )
            if pad_entry is not None:
                spawn_target = pad_world
                spawn_target_source = "spawn_egg_pad"
            else:
                spawn_target = _world_tuple(frame, (final_station[0], final_station[1] - 1, final_station[2]))
                spawn_target_source = "player_station_foot"
            ap.update({
                "status": "planned",
                "floor_spawn_egg_placeable": effective_placeable,
                "base_floor_spawn_egg_placeable": bool(floor_def.spawn_egg_placeable),
                "spawn_egg_pad": pad_info,
                "spawn_egg_target_world": list(spawn_target),
                "spawn_egg_target_source": spawn_target_source,
            })
        elif step.type == "none":
            ap.update({"status": "noop"})
        elif step.type == "wait":
            ap.update({"status": "planned", "sleep": float(step.wait)})
        elif step.type == "expect_log":
            ap.update({"status": "planned", "patterns": list(step.expect_log)})
        elif step.type == "shot":
            ap.update({"status": "planned", "tag": step.shot})
        elif step.type == "ui_click":
            ap.update({"status": "planned", "selector": step.target})
        elif step.type == "use_item":
            ap.update({"status": "planned"})
        else:
            ap.update({"status": "planned"})
        step_plans.append(ap)
    if spec.actions is not None:
        action_plan: dict[str, Any] | None = None
        actions_plan: list[dict[str, Any]] | None = step_plans
    elif spec.action is not None:
        action_plan = step_plans[0]
        actions_plan = None
    else:
        action_plan = None
        actions_plan = None

    player_pose = {
        "yaw": spec.player.yaw,
        "pitch": spec.player.pitch,
        "input_mode": spec.player.input_mode,
        "stand": spec.player.stand,
        "look_at_local": list(look_local) if look_local is not None else None,
        "look_at_world": list(_world_tuple(frame, look_local)) if look_local is not None else None,
    }

    warnings = list(report.warnings) + list(placement_warnings)
    experimental = list(report.experimental)
    if spec.player.points:
        # 自定义点名也参与；确保在结果里可见
        pass

    plan = EnvPlan(
        spec=spec,
        frame=frame,
        floor_block=floor_def,
        walls_block=walls_def,
        ceiling_block=ceiling_def,
        objects=placed_objects,
        entities=placed_entities,
        player_station=final_station,
        player_station_world=_world_tuple(frame, final_station),
        player_station_source=source,
        player_look_at_local=look_local,
        player_look_at_world=_world_tuple(frame, look_local) if look_local is not None else None,
        player_pose=player_pose,
        stations=stations,
        stations_world=stations_world,
        build_ops=build_ops,
        clear_ops=clear_ops,
        state_plan=state_plan,
        warnings=warnings,
        experimental=experimental,
    )
    # 把动作计划挂到 state_plan；旧 action 保留单步结构，新 actions 用列表
    plan.state_plan["action"] = action_plan
    plan.state_plan["actions"] = actions_plan
    return plan


def clear_plan_for_origin(origin: Any, inner: Any, *, resolver: BlockResolver | None = None) -> list[BlockOp]:
    """只按外包盒生成清场操作（供已保存环境/异常补清场复用）。"""
    from .frame import InnerSize
    origin_c = Coordinate.from_any(origin)
    frame = LocalFrame(Coordinate(*origin_c.int_tuple(), space="world"), InnerSize.from_any(inner))
    return [BlockOp("clear", "clear", local, _world_tuple(frame, local), air_def()) for local in frame.iter_outer_cells()]
