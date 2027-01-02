# -*- coding: utf-8 -*-
"""测试环境 v0 核心离线单测：EnvSpec 解析/校验、局部坐标系、方块解析、站位/对象摆放、建造/清场计划。

    python tests/test_testenv_core.py -v
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MODGEN_DIR = ROOT / "modgen"
if str(MODGEN_DIR) not in sys.path:
    sys.path.insert(0, str(MODGEN_DIR))

from mwce_base import Coordinate  # noqa: E402
from mwce_testenv import (  # noqa: E402
    BlockDef,
    DefaultBlockResolver,
    EnvSpec,
    InnerSize,
    LocalFrame,
    TestEnvError,
    plan_env,
    clear_plan_for_origin,
    normalize_block_ref,
    glass_def,
    resolve_mob,
)


def _ok_plan(spec: dict, origin=(10, 150, 20), **kw):
    return plan_env(spec, list(origin), **kw)


class SpecParsingTests(unittest.TestCase):
    def test_minimal_defaults(self):
        spec = EnvSpec.from_dict({"inner": [3, 3, 3]})
        self.assertEqual(spec.name, "env")
        self.assertEqual(spec.inner.to_dict(), {"x": 3, "y": 3, "z": 3})
        self.assertTrue(spec.enclosure.walls)
        self.assertTrue(spec.enclosure.ceiling)
        self.assertEqual(spec.materials.to_dict(), {"floor": "stone", "walls": "stone", "ceiling": "stone"})
        self.assertTrue(spec.moblock)
        self.assertEqual(spec.lighting.mode, "auto")
        self.assertEqual(spec.player.pos, "center")
        self.assertEqual(spec.objects, [])
        rep = spec.validate()
        self.assertTrue(rep.ok)
        self.assertFalse(rep.warnings)
        self.assertNotIn("lighting.auto", rep.experimental)

    def test_inner_validation(self):
        with self.assertRaises(TestEnvError) as cm:
            EnvSpec.from_dict({})
        self.assertEqual(cm.exception.kind, "missing_field")
        for bad in ([0, 3, 3], [3, -1, 3], [3, 3, 65], [3, 3, 3.5], "3,3,3"):
            with self.assertRaises(TestEnvError):
                EnvSpec.from_dict({"inner": bad})
        with self.assertRaises(TestEnvError) as cm:
            EnvSpec.from_dict({"inner": {"x": 3, "y": 3, "z": 3, "w": 1}})
        self.assertEqual(cm.exception.kind, "unsupported_field")

    def test_block_refs_and_materials(self):
        self.assertEqual(normalize_block_ref("岩石"), "stone")
        self.assertEqual(normalize_block_ref("stone"), "stone")
        self.assertEqual(normalize_block_ref("基岩"), "bedrock")
        self.assertEqual(normalize_block_ref("Bedrock"), "bedrock")
        self.assertEqual(normalize_block_ref("104"), 104)
        self.assertEqual(normalize_block_ref("my:custom"), "my:custom")
        with self.assertRaises(TestEnvError):
            normalize_block_ref(True)
        spec = EnvSpec.from_dict({
            "inner": [3, 3, 3],
            "materials": {"floor": "stone", "walls": "基岩", "ceiling": 104},
        })
        self.assertEqual(spec.materials.to_dict(), {"floor": "stone", "walls": "bedrock", "ceiling": 104})
        spec_all = EnvSpec.from_dict({"inner": [3, 3, 3], "materials": "岩石"})
        self.assertEqual(spec_all.materials.to_dict(), {"floor": "stone", "walls": "stone", "ceiling": "stone"})

    def test_enclosure_aliases_and_conflict(self):
        spec = EnvSpec.from_dict({"inner": [3, 3, 3], "enclosure": {"walls": False, "ceiling": True}})
        self.assertFalse(spec.enclosure.walls)
        self.assertTrue(spec.enclosure.ceiling)
        spec2 = EnvSpec.from_dict({"inner": [2, 3, 2], "walls": False, "ceiling": False})
        self.assertFalse(spec2.enclosure.walls)
        self.assertFalse(spec2.enclosure.ceiling)
        with self.assertRaises(TestEnvError) as cm:
            EnvSpec.from_dict({"inner": [2, 3, 2], "enclosure": {"walls": True}, "walls": False})
        self.assertEqual(cm.exception.kind, "conflict")
        with self.assertRaises(TestEnvError):
            EnvSpec.from_dict({"inner": [2, 3, 2], "enclosure": {"door": True}})

    def test_player_and_time_weather_lighting_validation(self):
        spec = EnvSpec.from_dict({
            "inner": [3, 3, 3],
            "time": {"hour": 23, "freeze": True},
            "weather": 2,
            "lighting": {"mode": "fixed", "level": 12},
            "player": {"pos": "corner:xmax_zmax", "yaw": 90, "pitch": -10, "points": {"gate": [1, 1, 2]}},
        })
        self.assertEqual(spec.time.to_dict(), {"hour": 23, "freeze": True})
        self.assertEqual(spec.weather, 2)
        self.assertEqual(spec.lighting.to_dict(), {"mode": "fixed", "level": 12})
        self.assertEqual(spec.player.points["gate"], [1, 1, 2])
        for bad in (
            {"inner": [3, 3, 3], "time": {"hour": 24}},
            {"inner": [3, 3, 3], "weather": 7},
            {"inner": [3, 3, 3], "lighting": {"mode": "fixed"}},
            {"inner": [3, 3, 3], "lighting": {"mode": "fixed", "level": 16}},
            {"inner": [3, 3, 3], "player": {"pitch": 95}},
            {"inner": [3, 3, 3], "player": {"input_mode": "weird"}},
            {"inner": [3, 3, 3], "moblock": "yes"},
        ):
            with self.assertRaises(TestEnvError):
                EnvSpec.from_dict(bad)

    def test_unknown_fields_and_experimental(self):
        with self.assertRaises(TestEnvError) as cm:
            EnvSpec.from_dict({"inner": [3, 3, 3], "hello": 1})
        self.assertEqual(cm.exception.kind, "unsupported_field")
        spec = EnvSpec.from_dict({"inner": [3, 3, 3], "gravity": 0.5, "time_freeze": True})
        self.assertEqual(spec.experimental, {"gravity": 0.5, "time_freeze": True})
        rep = spec.validate()
        self.assertTrue(rep.ok)
        self.assertIn("spec.gravity", rep.experimental)
        self.assertTrue(any("gravity" in w for w in rep.warnings))

    def test_objects_and_action_validation(self):
        spec = EnvSpec.from_dict({
            "inner": [4, 3, 4],
            "objects": [
                {"name": "btn", "block": "stone"},
                {"name": "pair", "kind": "multiblock", "parts": [
                    {"offset": [0, 0, 0], "block": 104},
                    {"offset": [1, 0, 0], "block": 105},
                ]},
            ],
            "action": {"type": "click", "target": "pair", "expect_log": ["CLICKED"], "shot": "after"},
        })
        self.assertEqual(len(spec.objects), 2)
        self.assertEqual(spec.objects[1].kind, "multiblock")
        self.assertEqual(spec.action.target, "pair")
        with self.assertRaises(TestEnvError) as cm:
            EnvSpec.from_dict({
                "inner": [3, 3, 3],
                "objects": [{"name": "dup", "block": "stone"}, {"name": "dup", "block": "stone"}],
            })
        self.assertEqual(cm.exception.kind, "duplicate_name")
        with self.assertRaises(TestEnvError) as cm:
            EnvSpec.from_dict({"inner": [3, 3, 3], "objects": [{"name": "b", "kind": "block", "parts": [
                {"block": "stone"}, {"offset": [1, 0, 0], "block": "stone"}]}]})
        self.assertEqual(cm.exception.kind, "invalid_param")
        spec_bad_action = EnvSpec.from_dict({"inner": [3, 3, 3], "action": {"type": "click", "target": "missing"}})
        rep = spec_bad_action.validate()
        self.assertFalse(rep.ok)
        self.assertEqual(rep.errors[0]["kind"], "unknown_object")
        with self.assertRaises(TestEnvError) as cm:
            EnvSpec.from_dict({"inner": [3, 3, 3], "action": {"type": "dance"}})
        self.assertEqual(cm.exception.kind, "unsupported_action")
        rep = EnvSpec.from_dict({"inner": [3, 3, 3], "player": {"points": {"center": [1, 1, 1]}}}).validate()
        self.assertFalse(rep.ok)
        self.assertEqual(rep.errors[0]["kind"], "duplicate_name")

    def test_actions_pipeline_parsing_validation_and_errors(self):
        spec = EnvSpec.from_dict({
            "inner": [4, 3, 4],
            "objects": [{"name": "btn", "block": "stone"}],
            "actions": [
                {"type": "click", "target": "btn", "wait": 0.2},
                {"type": "wait", "wait": 0.5},
                {"type": "expect_log", "expect_log": ["OK"], "timeout": 2.5},
                {"type": "ui_click", "target": "text:打开"},
                {"type": "use_item", "item": 13400, "count": 2},
                {"type": "shot", "shot": "after"},
            ],
        })
        self.assertIsNone(spec.action)
        self.assertEqual(len(spec.actions), 6)
        self.assertEqual([a.type for a in spec.actions],
                         ["click", "wait", "expect_log", "ui_click", "use_item", "shot"])
        self.assertEqual(spec.actions[1].wait, 0.5)
        self.assertEqual(spec.actions[2].timeout, 2.5)
        self.assertEqual(spec.actions[4].item, 13400)
        self.assertTrue(spec.actions[4].verify)
        d = spec.to_dict()
        self.assertIn("actions", d)
        self.assertIsNone(d["action"])
        self.assertTrue(d["actions"][4]["verify"])
        self.assertEqual(len(EnvSpec.from_dict(d).actions), 6)
        self.assertTrue(spec.validate().ok)
        no_verify = EnvSpec.from_dict({
            "inner": [3, 3, 3],
            "action": {"type": "use_item", "item": 13400, "verify": False},
        })
        self.assertFalse(no_verify.action.verify)
        self.assertFalse(no_verify.to_dict()["action"]["verify"])
        self.assertTrue(no_verify.validate().ok)

        with self.assertRaises(TestEnvError) as cm:
            EnvSpec.from_dict({"inner": [3, 3, 3], "action": {"type": "wait"},
                               "actions": [{"type": "wait"}]})
        self.assertEqual(cm.exception.kind, "conflict")
        for bad, kind in (
            ({"inner": [3, 3, 3], "actions": []}, "invalid_param"),
            ({"inner": [3, 3, 3], "actions": "x"}, "invalid_type"),
            ({"inner": [3, 3, 3], "actions": [None]}, "invalid_type"),
            ({"inner": [3, 3, 3], "actions": [{"type": "ui_click"}]}, "missing_field"),
            ({"inner": [3, 3, 3], "actions": [{"type": "expect_log"}]}, "missing_field"),
            ({"inner": [3, 3, 3], "actions": [{"type": "shot"}]}, "missing_field"),
            ({"inner": [3, 3, 3], "actions": [{"type": "use_item", "item": True}]}, "invalid_type"),
            ({"inner": [3, 3, 3], "actions": [{"type": "use_item", "count": 0}]}, "invalid_param"),
            ({"inner": [3, 3, 3], "actions": [{"type": "use_item", "verify": "yes"}]}, "invalid_type"),
            ({"inner": [3, 3, 3], "actions": [{"type": "wait", "verify": False}]}, "invalid_param"),
            ({"inner": [3, 3, 3], "actions": [{"type": "wait", "item": 1}]}, "invalid_param"),
            ({"inner": [3, 3, 3], "actions": [{"type": "click", "target": "b", "confirm": True}]}, "invalid_param"),
            ({"inner": [3, 3, 3], "actions": [{"type": "dance"}]}, "unsupported_action"),
        ):
            with self.assertRaises(TestEnvError) as cm:
                EnvSpec.from_dict(bad)
            self.assertEqual(cm.exception.kind, kind, bad)

        bad_obj = EnvSpec.from_dict({
            "inner": [3, 3, 3],
            "actions": [{"type": "click", "target": "ghost"}],
        })
        rep = bad_obj.validate()
        self.assertFalse(rep.ok)
        self.assertEqual(rep.errors[0]["kind"], "unknown_object")
        self.assertEqual(rep.errors[0]["field"], "actions[0].target")
        bad_bedrock = EnvSpec.from_dict({
            "inner": [3, 3, 3],
            "materials": {"floor": "bedrock"},
            "actions": [{"type": "wait"}, {"type": "spawn_egg"}],
        })
        rep2 = bad_bedrock.validate()
        self.assertFalse(rep2.ok)
        self.assertTrue(any(e["kind"] == "bedrock_cannot_hold_spawn_egg" for e in rep2.errors))
        ok_bedrock = EnvSpec.from_dict({
            "inner": [3, 3, 3],
            "materials": {"floor": "bedrock", "walls": "bedrock", "ceiling": "bedrock"},
            "actions": [{"type": "spawn_egg", "spawn_egg_pad": "stone"}],
        })
        self.assertTrue(ok_bedrock.validate(DefaultBlockResolver(bedrock_id=9)).ok)

    def test_spawn_egg_bedrock_rule(self):
        spec = EnvSpec.from_dict({
            "inner": [3, 3, 3],
            "materials": {"floor": "bedrock"},
            "action": {"type": "spawn_egg"},
        })
        rep = spec.validate()
        self.assertFalse(rep.ok)
        self.assertTrue(any(e["kind"] == "bedrock_cannot_hold_spawn_egg" for e in rep.errors))
        # 有 resolver 且知道 bedrock id 也必须拒绝
        r = DefaultBlockResolver(bedrock_id=9)
        rep2 = spec.validate(r)
        self.assertFalse(rep2.ok)
        self.assertTrue(any(e["kind"] == "bedrock_cannot_hold_spawn_egg" for e in rep2.errors))
        # 岩石地板 + 放生物蛋可以
        ok_spec = EnvSpec.from_dict({"inner": [3, 3, 3], "action": {"type": "spawn_egg"}})
        self.assertTrue(ok_spec.validate(DefaultBlockResolver()).ok)

    def test_spawn_egg_pad_declaration(self):
        # 基岩外壳 + 垫块：只替换地板一格，允许放生物蛋
        base = {
            "inner": [3, 3, 3],
            "materials": {"floor": "bedrock", "walls": "bedrock", "ceiling": "bedrock"},
            "protection": {"blast": True, "fire": True},
            "action": {"type": "spawn_egg", "spawn_egg_pad": "stone"},
        }
        r = DefaultBlockResolver(bedrock_id=9)
        spec = EnvSpec.from_dict(base)
        rep = spec.validate(r)
        self.assertTrue(rep.ok, rep.errors)
        self.assertTrue(any("未在材质档案中标记为抗爆" in w for w in rep.warnings))
        # 显式 at 与 true/对象写法
        spec_at = EnvSpec.from_dict({
            "inner": [3, 3, 3],
            "action": {"type": "spawn_egg", "spawn_egg_pad": {"block": "stone", "at": [2, 0, 0]}},
        })
        self.assertEqual(spec_at.action.spawn_egg_pad.to_dict(), {"block": "stone", "at": [2, 0, 0]})
        self.assertTrue(spec_at.validate(DefaultBlockResolver()).ok)
        spec_true = EnvSpec.from_dict({"inner": [3, 3, 3], "action": {"type": "spawn_egg", "spawn_egg_pad": True}})
        self.assertEqual(spec_true.action.spawn_egg_pad.block, "stone")
        # 解析出的完整字典可往返
        self.assertEqual(EnvSpec.from_dict(spec_at.to_dict()).to_dict(), spec_at.to_dict())
        # 自定义“抗爆且可放生物蛋”的材质：无抗爆警告
        r.register_def("blast_egg_block", BlockDef(250, "blast_egg_block", spawn_egg_placeable=True, fireproof=True, blastproof=True))
        spec_bl = EnvSpec.from_dict({
            "inner": [3, 3, 3],
            "materials": {"floor": "bedrock", "walls": "bedrock", "ceiling": "bedrock"},
            "protection": {"blast": True},
            "action": {"type": "spawn_egg", "spawn_egg_pad": "blast_egg_block"},
        })
        rep_bl = spec_bl.validate(r)
        self.assertTrue(rep_bl.ok, rep_bl.errors)
        self.assertFalse(any("未在材质档案中标记为抗爆" in w for w in rep_bl.warnings))

    def test_spawn_egg_pad_rejects_bad_values(self):
        r = DefaultBlockResolver(bedrock_id=9)
        # 垫块本身是基岩 / 空气 / 不可放置方块 → 拒绝
        for bad in ("bedrock", "air", 0):
            spec = EnvSpec.from_dict({
                "inner": [3, 3, 3],
                "materials": {"floor": "bedrock"},
                "action": {"type": "spawn_egg", "spawn_egg_pad": bad},
            })
            rep = spec.validate(r)
            self.assertFalse(rep.ok)
            self.assertTrue(any(e["kind"] == "spawn_egg_pad_not_placeable" for e in rep.errors), rep.errors)
        # 非 spawn_egg 动作不能带垫块
        with self.assertRaises(TestEnvError) as cm:
            EnvSpec.from_dict({"inner": [3, 3, 3], "action": {"type": "none", "spawn_egg_pad": "stone"}})
        self.assertEqual(cm.exception.kind, "invalid_param")
        # at 必须在 y=0 地板层
        with self.assertRaises(TestEnvError) as cm:
            EnvSpec.from_dict({"inner": [3, 3, 3], "action": {"type": "spawn_egg", "spawn_egg_pad": {"block": "stone", "at": [1, 1, 1]}}})
        self.assertEqual(cm.exception.kind, "invalid_param")

    def test_to_dict_roundtrip(self):
        data = {
            "name": "roomA",
            "inner": {"x": 4, "y": 3, "z": 3},
            "enclosure": {"walls": True, "ceiling": False},
            "materials": {"floor": "stone", "walls": "stone", "ceiling": "stone"},
            "protection": {"fire": False, "blast": False},
            "lighting": {"mode": "off"},
            "moblock": False,
            "time": {"hour": 12, "freeze": None},
            "weather": 1,
            "player": {"pos": "center", "look_at": [1, 1, 2]},
            "objects": [{"name": "special_menu", "parts": [
                {"offset": [0, 0, 0], "block": "stone"},
                {"offset": [0, 0, 1], "block": 104},
            ], "click_target": 1}],
            "action": {"type": "click", "target": "special_menu", "wait": 0.5, "timeout": 3},
        }
        spec = EnvSpec.from_dict(data)
        again = EnvSpec.from_dict(spec.to_dict())
        self.assertEqual(again.to_dict(), spec.to_dict())
        json.dumps(spec.to_dict(), ensure_ascii=False)


class BlockResolverTests(unittest.TestCase):
    def test_default_resolver(self):
        r = DefaultBlockResolver()
        self.assertEqual(r.resolve("stone").id, 104)
        self.assertEqual(r.resolve("岩石").id, 104)
        self.assertEqual(r.resolve(104).id, 104)
        self.assertEqual(r.resolve("air").id, 0)
        self.assertTrue(r.resolve("stone").spawn_egg_placeable)
        with self.assertRaises(TestEnvError) as cm:
            r.resolve("bedrock")
        self.assertEqual(cm.exception.kind, "block_unresolved")
        with self.assertRaises(TestEnvError) as cm:
            r.resolve("some_unknown_prefab")
        self.assertEqual(cm.exception.kind, "block_unresolved")

    def test_bedrock_resolver_metadata(self):
        r = DefaultBlockResolver(bedrock_id=9)
        b = r.resolve("bedrock")
        self.assertEqual(b.id, 9)
        self.assertFalse(b.spawn_egg_placeable)
        self.assertTrue(b.fireproof)
        self.assertTrue(b.blastproof)
        self.assertEqual(r.resolve("基岩").id, 9)
        self.assertEqual(r.resolve(9).name, "bedrock")
        r.register_def("bedrock", BlockDef(9, "bedrock", spawn_egg_placeable=False, fireproof=True, blastproof=True))
        r.register_alias("stone_fire", 200, fireproof=True, blastproof=False)
        sf = r.resolve("stone_fire")
        self.assertEqual(sf.id, 200)
        self.assertTrue(sf.fireproof)
        self.assertFalse(sf.blastproof)


class FrameTests(unittest.TestCase):
    def test_frame_coordinates_and_bounds(self):
        frame = LocalFrame(Coordinate(100, 50, 200), InnerSize(3, 3, 4))
        self.assertEqual(frame.to_world([1, 2, 3]).to_dict(), {"x": 101.0, "y": 52.0, "z": 203.0, "space": "world"})
        self.assertEqual(frame.to_local([101, 52, 203]).to_dict(), {"x": 1.0, "y": 2.0, "z": 3.0, "space": "local"})
        self.assertTrue(frame.in_outer([-1, 0, -1]))
        self.assertTrue(frame.in_outer([3, 4, 4]))
        self.assertFalse(frame.in_outer([-2, 0, 0]))
        self.assertTrue(frame.in_interior_air([0, 1, 0]))
        self.assertTrue(frame.in_interior_air([2, 3, 3]))
        self.assertFalse(frame.in_interior_air([0, 4, 0]))
        self.assertFalse(frame.in_interior_air([0, 0, 0]))
        self.assertEqual(frame.outer_bounds_local(), {"min": [-1, 0, -1], "max": [3, 4, 4]})
        self.assertEqual(frame.outer_bounds_world(), {"min": [99, 50, 199], "max": [103, 54, 204]})
        cells = list(frame.iter_outer_cells())
        self.assertEqual(len(cells), 5 * 5 * 6)
        self.assertEqual(len(set(cells)), len(cells))
        anchors = frame.anchors()
        self.assertEqual(anchors["center"], (1, 1, 2))
        self.assertEqual(anchors["corner:xmax_zmax"], (2, 1, 3))
        self.assertEqual(frame.anchor("corner:x0_zmax"), (0, 1, 3))
        with self.assertRaises(TestEnvError) as cm:
            frame.anchor("nope")
        self.assertEqual(cm.exception.kind, "unknown_anchor")


class PlannerBasicTests(unittest.TestCase):
    def test_basic_room_plan(self):
        spec = {"inner": [3, 3, 3]}
        plan = _ok_plan(spec, origin=(10, 150, 20))
        by_role = {}
        for op in plan.build_ops:
            by_role[op.role] = by_role.get(op.role, 0) + 1
            self.assertEqual(op.op, "set")
            self.assertEqual(op.block.id, 104)
        self.assertEqual(by_role, {"floor": 25, "walls": 48, "ceiling": 25})
        self.assertEqual(len(plan.clear_ops), 5 * 5 * 5)
        self.assertTrue(all(op.op == "clear" and op.block.id == 0 for op in plan.clear_ops))
        # 清场操作覆盖整个外包盒
        self.assertEqual({op.local for op in plan.clear_ops}, {
            (x, y, z)
            for y in range(0, 5) for z in range(-1, 4) for x in range(-1, 4)
        })
        # 玩家默认中心站位
        self.assertEqual(plan.player_station, (1, 1, 1))
        self.assertEqual(plan.player_station_world, (11, 151, 21))
        self.assertEqual(plan.player_station_source, "anchor:center")
        self.assertEqual(plan.stations["corner:xmax_zmax"], (2, 1, 2))
        self.assertEqual(plan.stations_world["corner:xmax_zmax"], [12, 151, 22])
        # 状态计划
        self.assertTrue(plan.state_plan["moblock"]["enabled"])
        self.assertEqual(plan.state_plan["lighting"]["status"], "planned")
        self.assertEqual(plan.state_plan["lighting"]["target_level"], 12)
        self.assertEqual(plan.state_plan["lighting"]["room_world"], {"min": [10, 151, 20], "max": [12, 153, 22]})
        self.assertEqual(plan.state_plan["time"]["status"], "keep")
        self.assertEqual(plan.state_plan["weather"]["status"], "keep")
        d = plan.to_dict()
        json.dumps(d, ensure_ascii=False)
        self.assertEqual(d["summary"]["build_ops"], 98)
        self.assertEqual(d["summary"]["outer_local"], {"min": [-1, 0, -1], "max": [3, 4, 3]})

    def test_open_room_and_clear_plan(self):
        plan = _ok_plan({"inner": [2, 2, 2], "walls": False, "ceiling": False}, origin=(0, 0, 0))
        self.assertEqual(len(plan.build_ops), (2 + 2) * (2 + 2))
        self.assertTrue(all(op.role == "floor" for op in plan.build_ops))
        self.assertIsNone(plan.walls_block)
        self.assertIsNone(plan.ceiling_block)
        ops = clear_plan_for_origin([0, 0, 0], [2, 2, 2])
        self.assertEqual(len(ops), 4 * 4 * 4)
        self.assertEqual({op.local for op in ops}, {op.local for op in plan.clear_ops})

    def test_materials_override(self):
        # 封边/封顶分开材质
        plan = _ok_plan({
            "inner": [2, 3, 2],
            "materials": {"floor": "stone", "walls": 105, "ceiling": "stone"},
        })
        wall_ops = [op for op in plan.build_ops if op.role == "walls"]
        self.assertEqual({op.block.id for op in wall_ops}, {105})
        floor_ops = [op for op in plan.build_ops if op.role == "floor"]
        self.assertEqual({op.block.id for op in floor_ops}, {104})

    def test_protection_requires_fireproof_blastproof(self):
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [2, 2, 2], "protection": {"fire": True}})
        self.assertEqual(cm.exception.kind, "material_not_fireproof")
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [2, 2, 2], "protection": {"blast": True}})
        self.assertEqual(cm.exception.kind, "material_not_blastproof")
        # 用注入 bedrock id 的解析器，全基岩可以过防护
        plan = _ok_plan({
            "inner": [2, 3, 2],
            "materials": "bedrock",
            "protection": {"fire": True, "blast": True},
        }, resolver=DefaultBlockResolver(bedrock_id=9))
        self.assertEqual(plan.floor_block.id, 9)
        self.assertFalse(plan.floor_block.spawn_egg_placeable)
        self.assertTrue(plan.floor_block.fireproof and plan.floor_block.blastproof)

    def test_unresolved_block_and_experimental_blocking(self):
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [2, 2, 2], "materials": {"walls": "bedrock"}})
        self.assertEqual(cm.exception.kind, "block_unresolved")
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [2, 2, 2], "gravity": 0.2})
        self.assertEqual(cm.exception.kind, "unsupported_feature")
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [2, 2, 2], "objects": [{"name": "o", "block": "stone", "clearance": 2}]})
        self.assertEqual(cm.exception.kind, "unsupported_feature")
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [2, 2, 2], "objects": [{"name": "o", "parts": [{"block": "stone", "dir": 1}]}]})
        self.assertEqual(cm.exception.kind, "unsupported_feature")

    def test_validation_failure_blocks_plan(self):
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [2, 2, 2], "action": {"type": "click", "target": "ghost"}})
        self.assertEqual(cm.exception.kind, "validation_failed")
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [2, 2, 2], "materials": {"floor": "bedrock"}, "action": {"type": "spawn_egg"}})
        self.assertEqual(cm.exception.kind, "validation_failed")
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [2, 2, 2], "materials": {"floor": "bedrock"}, "action": {"type": "spawn_egg"}},
                     resolver=DefaultBlockResolver(bedrock_id=9))
        self.assertEqual(cm.exception.kind, "validation_failed")


class PlayerStationTests(unittest.TestCase):
    def test_anchor_and_local_and_custom_point(self):
        plan = _ok_plan({"inner": [4, 3, 4], "player": {"pos": "corner:x0_zmax"}})
        self.assertEqual(plan.player_station, (0, 1, 3))
        self.assertEqual(plan.player_station_source, "anchor:corner:x0_zmax")
        plan = _ok_plan({"inner": [4, 3, 4], "player": {"pos": [3, 1, 2]}})
        self.assertEqual(plan.player_station, (3, 1, 2))
        self.assertEqual(plan.player_station_source, "local")
        plan = _ok_plan({"inner": [4, 4, 4], "player": {"pos": "gate", "points": {"gate": [2, 1, 2]}}})
        self.assertEqual(plan.player_station, (2, 1, 2))
        self.assertEqual(plan.player_station_source, "point:gate")
        self.assertEqual(plan.stations["gate"], (2, 1, 2))

    def test_invalid_station_gives_candidates(self):
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [3, 3, 3], "player": {"pos": [9, 1, 9]}})
        err = cm.exception
        self.assertEqual(err.kind, "invalid_station")
        cands = err.detail["candidates_local"]
        self.assertTrue(cands)
        self.assertIn([0, 1, 0], cands)
        self.assertEqual(err.detail["candidates_world"][0], [10 + cands[0][0], 150 + cands[0][1], 20 + cands[0][2]])
        # 高度不够两格空气
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [2, 1, 2]})
        self.assertEqual(cm.exception.kind, "invalid_station")
        self.assertEqual(cm.exception.detail["candidates_local"], [])
        # 未知锚点也走 invalid_station 并给候选
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [2, 3, 2], "player": {"pos": "corner:bad"}})
        self.assertEqual(cm.exception.kind, "invalid_station")
        self.assertIn("builtin_anchors", cm.exception.detail)
        self.assertTrue(cm.exception.detail["candidates_local"])

    def test_stand_on_object_and_body_occupied(self):
        spec = {
            "inner": [3, 4, 3],
            "objects": [{"name": "pedestal", "placement": "manual", "block": "stone", "anchor": [1, 1, 1]}],
            "player": {"pos": [1, 2, 1]},
        }
        plan = _ok_plan(spec)
        self.assertEqual(plan.player_station, (1, 2, 1))
        # 脚下没东西的高处站位要报错并给候选
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [3, 4, 3], "player": {"pos": [1, 2, 1]}})
        self.assertEqual(cm.exception.kind, "invalid_station")
        self.assertIn("脚下不是实心", cm.exception.detail["reason"])
        # 和自动对象冲突：玩家中心被预占，自动对象不会占中心
        plan2 = _ok_plan({
            "inner": [3, 3, 3],
            "objects": [{"name": "btn", "block": "stone"}],
        })
        self.assertEqual(plan2.player_station, (1, 1, 1))
        self.assertNotEqual(plan2.objects[0].anchor_local, (1, 1, 1))
        # 小房间只够玩家，自动对象放不下
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({
                "inner": [1, 2, 1],
                "objects": [{"name": "btn", "block": "stone"}],
            })
        self.assertEqual(cm.exception.kind, "placement_failed")

    def test_near_object_station(self):
        spec = {
            "inner": [4, 3, 4],
            "objects": [{"name": "special_menu", "block": "stone"}],
            "player": {"pos": {"near": "special_menu", "distance": 1}},
        }
        plan = _ok_plan(spec)
        obj = plan.objects[0]
        self.assertEqual(plan.player_station_source, "near:special_menu")
        p, o = plan.player_station, obj.anchor_local
        self.assertLessEqual(abs(p[0] - o[0]) + abs(p[1] - o[1]) + abs(p[2] - o[2]), 1)
        self.assertNotEqual(p, o)
        # 字符串 near:name 也支持
        plan2 = _ok_plan({**spec, "player": {"pos": "near:special_menu"}})
        self.assertEqual(plan2.player_station_source, "near:special_menu")
        # 对象不存在
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({**spec, "player": {"pos": "near:nope"}})
        self.assertEqual(cm.exception.kind, "unknown_object")

    def test_look_at_resolution(self):
        plan = _ok_plan({
            "inner": [4, 3, 4],
            "objects": [{"name": "btn", "block": "stone"}],
            "player": {"pos": "center", "look_at": "btn"},
        })
        obj = plan.objects[0]
        self.assertEqual(plan.player_look_at_local, obj.click_local)
        self.assertEqual(plan.player_look_at_world, obj.click_world)
        plan2 = _ok_plan({"inner": [3, 3, 3], "player": {"pos": "center", "look_at": [2, 1, 0]}})
        self.assertEqual(plan2.player_look_at_local, (2, 1, 0))
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [3, 3, 3], "player": {"pos": "center", "look_at": [9, 1, 0]}})
        self.assertEqual(cm.exception.kind, "invalid_look_at")


class ObjectPlacementTests(unittest.TestCase):
    def test_single_block_auto_and_click_target(self):
        plan = _ok_plan({
            "inner": [3, 3, 3],
            "objects": [{"name": "btn", "block": "stone"}],
            "action": {"type": "click", "target": "btn"},
        })
        obj = plan.objects[0]
        self.assertEqual(obj.status, "placed_auto")
        self.assertEqual(obj.anchor_local, (0, 1, 0))  # 玩家中心 (1,1,1) 被预占，扫描先到 (0,1,0)
        self.assertEqual(obj.click_local, (0, 1, 0))
        self.assertEqual(obj.click_world, (10, 151, 20))
        self.assertEqual(plan.state_plan["action"]["status"], "resolved")
        self.assertEqual(plan.state_plan["action"]["click_local"], [0, 1, 0])
        obj_ops = [op for op in plan.build_ops if op.role == "object"]
        self.assertEqual(len(obj_ops), 1)
        self.assertEqual(obj_ops[0].object_name, "btn")
        self.assertEqual(obj_ops[0].block.id, 104)

    def test_multiblock_parts_and_click_target_index(self):
        plan = _ok_plan({
            "inner": [4, 3, 4],
            "objects": [{
                "name": "menu",
                "kind": "multiblock",
                "parts": [
                    {"offset": [0, 0, 0], "block": "stone"},
                    {"offset": [1, 0, 0], "block": 105},
                    {"offset": [0, 1, 0], "block": 106},
                ],
                "click_target": 1,
            }],
        })
        obj = plan.objects[0]
        self.assertEqual(len(obj.parts), 3)
        ax, ay, az = obj.anchor_local
        self.assertEqual(obj.parts[1].local, (ax + 1, ay, az))
        self.assertEqual(obj.click_local, obj.parts[1].local)
        self.assertNotIn((1, 1, 1), obj.occupied_cells())  # 避开玩家中心
        self.assertEqual([p.block.id for p in obj.parts], [104, 105, 106])
        # click_target 越界
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({
                "inner": [4, 3, 4],
                "objects": [{"name": "m", "parts": [{"block": "stone"}, {"offset": [1, 0, 0], "block": "stone"}], "click_target": 5}],
            })
        self.assertEqual(cm.exception.kind, "invalid_click_target")

    def test_manual_objects(self):
        plan = _ok_plan({
            "inner": [4, 3, 4],
            "objects": [
                {"name": "m1", "placement": "manual", "block": "stone", "anchor": [0, 1, 3]},
                {"name": "m2", "placement": "manual", "block": "stone"},
            ],
            "action": {"type": "click", "target": "m2"},
        })
        m1, m2 = plan.objects
        self.assertEqual(m1.status, "placed_manual")
        self.assertEqual(m1.anchor_local, (0, 1, 3))
        self.assertEqual(m2.status, "pending_manual")
        self.assertIsNone(m2.anchor_local)
        self.assertEqual(plan.state_plan["action"]["status"], "pending_manual")
        # 手动对象不进自动落块列表
        self.assertEqual([op for op in plan.build_ops if op.role == "object"], [])
        # pending manual 做 near 站位会报错并给候选
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({
                "inner": [4, 3, 4],
                "objects": [{"name": "m2", "placement": "manual", "block": "stone"}],
                "player": {"pos": "near:m2"},
            })
        self.assertEqual(cm.exception.kind, "invalid_station")
        # 手动对象重叠
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({
                "inner": [4, 3, 4],
                "objects": [
                    {"name": "a", "placement": "manual", "block": "stone", "anchor": [0, 1, 0]},
                    {"name": "b", "placement": "manual", "block": "stone", "anchor": [0, 1, 0]},
                ],
            })
        self.assertEqual(cm.exception.kind, "manual_object_overlap")
        # 手动对象抢玩家中心预占格
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({
                "inner": [3, 3, 3],
                "objects": [{"name": "a", "placement": "manual", "block": "stone", "anchor": [1, 1, 1]}],
            })
        self.assertEqual(cm.exception.kind, "manual_object_overlap")
        # 手动对象越界
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({
                "inner": [3, 3, 3],
                "objects": [{"name": "a", "placement": "manual", "block": "stone", "anchor": [3, 1, 0]}],
            })
        self.assertEqual(cm.exception.kind, "manual_object_invalid")

    def test_auto_placement_failure_reason(self):
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({
                "inner": [1, 2, 1],
                "objects": [{"name": "d", "block": "stone"}],
            })
        self.assertEqual(cm.exception.kind, "placement_failed")
        self.assertIn("d", cm.exception.message)
        # 明确给 anchor 但越界，同一对象不会被静默换位置
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({
                "inner": [3, 3, 3],
                "objects": [{"name": "o", "block": "stone", "anchor": [5, 1, 5]}],
            })
        self.assertEqual(cm.exception.kind, "placement_failed")

    def test_spawn_egg_action_plan(self):
        plan = _ok_plan({"inner": [3, 3, 3], "action": {"type": "spawn_egg"}})
        self.assertEqual(plan.state_plan["action"]["status"], "planned")
        self.assertTrue(plan.state_plan["action"]["floor_spawn_egg_placeable"])
        self.assertIsNone(plan.state_plan["action"]["spawn_egg_pad"])
        self.assertEqual(plan.state_plan["action"]["spawn_egg_target_source"], "player_station_foot")

    def test_spawn_egg_pad_replaces_one_floor_block(self):
        r = DefaultBlockResolver(bedrock_id=9)
        plan = _ok_plan({
            "inner": [3, 3, 3],
            "materials": {"floor": "bedrock", "walls": "bedrock", "ceiling": "bedrock"},
            "protection": {"blast": True, "fire": True},
            "action": {"type": "spawn_egg", "spawn_egg_pad": "stone"},
        }, resolver=r)
        pad_ops = [op for op in plan.build_ops if op.role == "spawn_egg_pad"]
        self.assertEqual(len(pad_ops), 1)
        self.assertEqual(pad_ops[0].local, (1, 0, 1))  # 默认玩家站位脚下
        self.assertEqual(pad_ops[0].block.id, 104)
        floor_ops = [op for op in plan.build_ops if op.role == "floor"]
        self.assertEqual(len(floor_ops), 24)  # 3x3 地板 25 格，替换 1 格
        self.assertTrue(all(op.block.id == 9 for op in floor_ops))
        ap = plan.state_plan["action"]
        self.assertTrue(ap["floor_spawn_egg_placeable"])
        self.assertFalse(ap["base_floor_spawn_egg_placeable"])
        self.assertEqual(ap["spawn_egg_pad"]["local"], [1, 0, 1])
        self.assertEqual(ap["spawn_egg_target_source"], "spawn_egg_pad")
        self.assertEqual(ap["spawn_egg_target_world"], ap["spawn_egg_pad"]["world"])
        self.assertEqual(ap["spawn_egg_pad"]["at_source"], "player_station_foot")
        self.assertEqual(ap["spawn_egg_pad"]["replaces_floor"]["ref"], "bedrock")
        self.assertTrue(ap["spawn_egg_pad"]["spawn_egg_placeable"])
        # 显式 at：替换指定地板格
        plan2 = _ok_plan({
            "inner": [3, 3, 3],
            "materials": {"floor": "bedrock"},
            "action": {"type": "spawn_egg", "spawn_egg_pad": {"block": "stone", "at": [2, 0, 0]}},
        }, resolver=r)
        pad_ops2 = [op for op in plan2.build_ops if op.role == "spawn_egg_pad"]
        self.assertEqual([op.local for op in pad_ops2], [(2, 0, 0)])
        self.assertEqual(plan2.state_plan["action"]["spawn_egg_pad"]["at_source"], "declared")
        # at 超出内部地板范围拒绝
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({
                "inner": [3, 3, 3],
                "materials": {"floor": "bedrock"},
                "action": {"type": "spawn_egg", "spawn_egg_pad": {"block": "stone", "at": [3, 0, 0]}},
            }, resolver=r)
        self.assertEqual(cm.exception.kind, "invalid_param")


    def test_actions_pipeline_plan_and_multiple_pads(self):
        r = DefaultBlockResolver(bedrock_id=9)
        plan = _ok_plan({
            "inner": [4, 3, 4],
            "materials": {"floor": "bedrock", "walls": "bedrock", "ceiling": "bedrock"},
            "protection": {"blast": True, "fire": True},
            "objects": [{"name": "btn", "block": "stone"}],
            "actions": [
                {"type": "wait", "wait": 0.3},
                {"type": "spawn_egg", "spawn_egg_pad": {"block": "stone", "at": [2, 0, 0]}},
                {"type": "click", "target": "btn"},
                {"type": "shot", "shot": "pipeline_end"},
            ],
        }, origin=(10, 150, 20), resolver=r)
        self.assertIsNone(plan.state_plan["action"])
        aps = plan.state_plan["actions"]
        self.assertEqual(len(aps), 4)
        self.assertEqual(aps[0]["status"], "planned")
        self.assertEqual(aps[0]["sleep"], 0.3)
        self.assertEqual(aps[1]["spawn_egg_target_source"], "spawn_egg_pad")
        self.assertEqual(aps[1]["spawn_egg_pad"]["local"], [2, 0, 0])
        self.assertEqual(aps[1]["spawn_egg_target_world"], [12, 150, 20])
        self.assertEqual(aps[2]["status"], "resolved")
        self.assertEqual(aps[2]["click_world"], list(plan.objects[0].click_world))
        self.assertEqual(aps[3]["tag"], "pipeline_end")
        pad_ops = [op for op in plan.build_ops if op.role == "spawn_egg_pad"]
        self.assertEqual([op.local for op in pad_ops], [(2, 0, 0)])
        # 两个 spawn_egg 垫块落在同一格但材质不同 → 冲突
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({
                "inner": [3, 3, 3],
                "materials": {"floor": "bedrock", "walls": "bedrock", "ceiling": "bedrock"},
                "actions": [
                    {"type": "spawn_egg", "spawn_egg_pad": {"block": "stone", "at": [1, 0, 1]}},
                    {"type": "spawn_egg", "spawn_egg_pad": {"block": 105, "at": [1, 0, 1]}},
                ],
            }, resolver=r)
        self.assertEqual(cm.exception.kind, "conflict")


class EntityAndMobTests(unittest.TestCase):
    def test_mob_aliases_and_errors(self):
        self.assertEqual(resolve_mob("鸡").id, 3400)
        self.assertEqual(resolve_mob("CHICKEN").id, 3400)
        self.assertEqual(resolve_mob("3400").id, 3400)
        self.assertEqual(resolve_mob(3416).id, 3416)
        self.assertEqual(resolve_mob("野人").id, 3101)
        for bad in ("不存在的怪", 0, -3, True, ""):
            with self.assertRaises(TestEnvError):
                resolve_mob(bad)
        with self.assertRaises(TestEnvError) as cm:
            resolve_mob("不存在的怪")
        self.assertEqual(cm.exception.kind, "mob_unresolved")

    def test_glass_alias_and_def(self):
        r = DefaultBlockResolver()
        self.assertEqual(r.resolve("glass").id, 632)
        self.assertEqual(r.resolve("透明玻璃块").id, 632)
        self.assertEqual(r.resolve("Glass_Block").id, 632)
        self.assertEqual(glass_def().id, 632)

    def test_entity_spec_parsing_and_to_dict(self):
        spec = EnvSpec.from_dict({
            "inner": [5, 4, 5],
            "entities": [
                {"name": "chick", "mob": "鸡", "confine": True},
                {"mob": 3416, "at": "corner:x0_z0", "count": 2, "confine": {"block": "透明玻璃", "top": False}},
            ],
        })
        self.assertEqual(len(spec.entities), 2)
        self.assertEqual(spec.entities[0].mob, "鸡")
        self.assertTrue(spec.entities[0].confine.enabled)
        self.assertEqual(spec.entities[0].confine.block, "glass")
        self.assertTrue(spec.entities[0].confine.top)
        self.assertEqual(spec.entities[1].name, "entity1")
        self.assertFalse(spec.entities[1].confine.top)
        self.assertEqual(spec.entities[1].confine.block, "glass")
        d = spec.to_dict()
        self.assertEqual(d["entities"][0]["mob"], "鸡")
        self.assertEqual(d["entities"][1]["count"], 2)
        # 旧 entity 实验字段仍被规划器拒绝
        with self.assertRaises(TestEnvError) as cm:
            _ok_plan({"inner": [3, 3, 3], "entity": {"mob": "鸡"}})
        self.assertEqual(cm.exception.kind, "unsupported_feature")

    def test_entity_spec_rejects_bad_values(self):
        bad_specs = [
            {"inner": [3, 3, 3], "entities": [{"mob": "不存在"}]},
            {"inner": [3, 3, 3], "entities": [{"mob": "鸡", "count": 0}]},
            {"inner": [3, 3, 3], "entities": [{"mob": "鸡", "count": 21}]},
            {"inner": [3, 3, 3], "entities": [{"mob": "鸡", "confine": "空气"}]},
            {"inner": [3, 3, 3], "entities": [{"mob": "鸡", "confine": 0}]},
            {"inner": [3, 3, 3], "entities": [{"mob": "鸡", "at": "ghost_point"}]},
            {"inner": [3, 3, 3], "entities": [{"name": "dup", "mob": "鸡"}, {"name": "dup", "mob": 3400}]},
        ]
        for raw in bad_specs:
            with self.assertRaises(TestEnvError):
                spec = EnvSpec.from_dict(raw)
                rep = spec.validate()
                if not rep.ok:
                    raise TestEnvError("validation_failed", rep.errors[0]["message"])

    def test_entity_auto_and_confine_plan(self):
        plan = _ok_plan({"inner": [3, 3, 3], "entities": [{"name": "chick", "mob": "鸡", "confine": True}]})
        ent = plan.entities[0]
        self.assertEqual(ent.mob_id, 3400)
        self.assertEqual(ent.at_source, "auto_fallback")
        self.assertEqual(ent.local, (0, 1, 0))
        self.assertEqual(ent.world, (10, 151, 20))
        self.assertTrue(ent.sealed)
        self.assertEqual(ent.confine_block.id, 632)
        self.assertEqual(len(ent.cage_cells), 6)
        top_cell = next(c for c in ent.cage_cells if c["face"] == "top")
        # 顶玻璃在头顶之上（y+2），不能占掉生物头部所在的 y+1 格
        self.assertEqual(top_cell["local"], [0, 3, 0])
        self.assertEqual(top_cell["world"], [10, 153, 20])
        self.assertFalse(any(c["local"] == [0, 2, 0] for c in ent.cage_cells))
        placed = [c for c in ent.cage_cells if c["action"] == "placed"]
        reused = [c for c in ent.cage_cells if c["action"] == "reused"]
        self.assertEqual(len(placed), 3)
        self.assertEqual(len(reused), 3)
        cage_ops = [op for op in plan.build_ops if op.role == "entity_cage"]
        self.assertEqual(len(cage_ops), 3)
        self.assertTrue(all(op.block.id == 632 for op in cage_ops))
        self.assertEqual(plan.player_station, (1, 1, 1))
        self.assertIn("entities", plan.to_dict(include_ops=False)["summary"])
        self.assertEqual(plan.to_dict(include_ops=False)["summary"]["entities"][0]["cage_cells"], 6)

    def test_explicit_center_entity_relocates_default_player(self):
        plan = _ok_plan({
            "inner": [4, 4, 4],
            "entities": [{"name": "panda", "mob": "熊猫", "at": "center", "confine": True}],
            "player": {"look_at": "panda"},
        })
        ent = plan.entities[0]
        self.assertEqual(ent.local, (2, 1, 2))
        self.assertEqual(ent.at_source, "declared")
        self.assertTrue(ent.sealed)
        self.assertNotEqual(plan.player_station, (2, 1, 2))
        self.assertEqual(plan.player_look_at_local, (2, 1, 2))
        self.assertTrue(any("被显式生物" in w for w in plan.warnings))

    def test_entity_confine_top_false_and_validation_errors(self):
        plan = _ok_plan({
            "inner": [4, 4, 4],
            "entities": [{"name": "p", "mob": 3400, "at": [0, 1, 0], "confine": {"block": "stone", "top": False}}],
        })
        ent = plan.entities[0]
        self.assertFalse(ent.sealed)
        self.assertEqual(ent.confine_block.id, 104)
        self.assertTrue(any("confine.top=false" in w for w in plan.warnings))
        self.assertFalse(any(c["face"] == "top" for c in ent.cage_cells))
        # 与玩家显式站位冲突/指定在墙上/未知锚点
        with self.assertRaises(TestEnvError) as cm2:
            _ok_plan({
                "inner": [3, 3, 3], "player": {"pos": [0, 1, 0]},
                "entities": [{"name": "a", "mob": "鸡", "at": [0, 1, 0]}],
            })
        self.assertEqual(cm2.exception.kind, "entity_placement_failed")
        with self.assertRaises(TestEnvError) as cm3:
            _ok_plan({"inner": [3, 3, 3], "entities": [{"name": "a", "mob": "鸡", "at": [-1, 1, 0]}]})
        self.assertEqual(cm3.exception.kind, "entity_placement_failed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
