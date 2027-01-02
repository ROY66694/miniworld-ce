# -*- coding: utf-8 -*-
"""测试环境运行时离线单测：EnvRuntime new/end/delete/use + CLI 接入（假 World/Backend）。

    python tests/test_testenv_runtime.py -v
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MODGEN_DIR = ROOT / "modgen"
if str(MODGEN_DIR) not in sys.path:
    sys.path.insert(0, str(MODGEN_DIR))

from mwce_base import Coordinate  # noqa: E402
from mwce_testenv import EnvRuntime, EnvSpec, EnvStore, TestEnvError, allocate_origin  # noqa: E402
from mwce_testenv.cli import cmd_env  # noqa: E402


BASE_SPEC = {
    "name": "roomA",
    "inner": [3, 3, 3],
    "materials": {"floor": "stone", "walls": "stone", "ceiling": "stone"},
    "player": {"pos": "center"},
}


def _key(coord) -> tuple[int, int, int]:
    if isinstance(coord, Coordinate):
        return coord.int_tuple()
    if isinstance(coord, (list, tuple)):
        return (int(coord[0]), int(coord[1]), int(coord[2]))
    return (int(coord.x), int(coord.y), int(coord.z))


class FakeWorld:
    def __init__(self, *, fail_on_write_n=None, fail_positions=None):
        self.blocks: dict[tuple[int, int, int], dict] = {}
        self.writes: list[tuple[tuple[int, int, int], int]] = []
        self.reads = 0
        self.write_count = 0
        self.fail_on_write_n = fail_on_write_n
        self.fail_positions = set(tuple(p) for p in (fail_positions or []))

    async def read_block(self, coord):
        self.reads += 1
        pos = _key(coord)
        cur = self.blocks.get(pos)
        return dict(cur) if cur is not None else {"id": 0, "data": 0}

    async def write_block(self, coord, block_id, data=0, verify=True):
        pos = _key(coord)
        self.write_count += 1
        if self.fail_on_write_n is not None and self.write_count == self.fail_on_write_n:
            raise RuntimeError("fake write failure at n")
        if pos in self.fail_positions:
            raise RuntimeError(f"fake write failure at {pos}")
        before = self.blocks.get(pos, {"id": 0, "data": 0})
        after = {"id": int(block_id), "data": int(data)}
        self.blocks[pos] = after
        self.writes.append((pos, int(block_id)))
        return {"pos": list(pos), "written": True, "before": dict(before), "after": dict(after), "verified": True}


class BatchFakeWorld(FakeWorld):
    """带批量 read_blocks/write_blocks 的假世界，用于覆盖批量路径。"""

    def __init__(self, *, fail_on_write_n=None, fail_positions=None):
        super().__init__(fail_on_write_n=fail_on_write_n, fail_positions=fail_positions)
        self.batch_read_calls = 0
        self.batch_write_calls = 0

    async def read_blocks(self, coords):
        self.batch_read_calls += 1
        out = []
        for coord in coords:
            pos = _key(coord)
            cur = self.blocks.get(pos, {"id": 0, "data": 0})
            out.append({"ok": True, "id": int(cur.get("id", 0)), "data": int(cur.get("data", 0) or 0)})
        return out

    async def write_blocks(self, items, *, verify=True, stop_on_error=True):
        self.batch_write_calls += 1
        out = []
        for coord, block_id, data in items:
            pos = _key(coord)
            before = self.blocks.get(pos, {"id": 0, "data": 0})
            self.write_count += 1
            if (
                (self.fail_on_write_n is not None and self.write_count == self.fail_on_write_n)
                or pos in self.fail_positions
            ):
                out.append({
                    "ok": False, "pos": list(pos), "before": dict(before), "after": None,
                    "verified": None, "stage": "write", "error": "fake batch write failure",
                })
                if stop_on_error:
                    break
                continue
            after = {"id": int(block_id), "data": int(data)}
            self.blocks[pos] = after
            self.writes.append((pos, int(block_id)))
            out.append({
                "ok": True, "pos": list(pos), "before": dict(before), "after": dict(after),
                "verified": True, "stage": "",
            })
        return out


class FakeBackend:
    def __init__(self, *, player_pos=(100, 70, 200), fail_teleport=False, fail_state=False, world_id="w1",
                 fail_spawn=False, fail_despawn=False):
        self.player_pos = list(player_pos)
        self.world_id = world_id
        self.fail_teleport = fail_teleport
        self.fail_state = fail_state
        self.fail_spawn = fail_spawn
        self.fail_despawn = fail_despawn
        self.calls: list[tuple] = []
        self.state_applied: list[dict] = []
        self.restored: list[tuple] = []
        self.poses: list[dict] = []
        self.spawn_seq = 9000
        self.despawned: list[int] = []
        self.creatures: dict[int, list[float]] = {}
        self.extra_creatures: dict[int, list[float]] = {}
        self.fail_area_scan = False

    async def read_player_pos(self):
        return list(self.player_pos)

    async def world_identity(self):
        return {"ok": True, "world_id": self.world_id, "warnings": []}

    async def teleport_player(self, pos):
        self.calls.append(("teleport", list(pos)))
        if self.fail_teleport:
            return {"ok": False, "detail": "fake teleport blocked", "requested": list(pos)}
        self.player_pos = list(pos)
        return {"ok": True, "requested": list(pos), "actual": list(pos), "readback": True}

    async def capture_baseline(self, context):
        self.calls.append(("capture_baseline", context))
        return {
            "available": True,
            "player_pos": list(self.player_pos),
            "world_id": self.world_id,
            "time": {"hour": 8},
            "weather": {"group": 1, "id": 2},
            "moblock": {"backed_up": True},
            "time_speed": {"restore_to": 1, "captured": False},
            "lighting": {"captured": False},
            "ui": {},
            "test_params": {},
            "warnings": [],
        }

    async def apply_state(self, state_plan, spec):
        self.calls.append(("apply_state", state_plan))
        if self.fail_state:
            raise TestEnvError("state_apply_failed", "fake state fail")
        self.state_applied.append(state_plan)
        return {"status": "applied", "items": {"time.hour": {"status": "applied"}}, "warnings": []}

    async def restore_baseline(self, baseline, context=None):
        self.calls.append(("restore_baseline", baseline, context))
        self.restored.append((baseline, context))
        return {"status": "applied", "items": {}, "warnings": []}

    async def apply_player_pose(self, pose_context):
        self.calls.append(("apply_player_pose", pose_context))
        self.poses.append(pose_context)
        return {"status": "applied", "items": {}, "warnings": []}

    async def spawn_creature(self, pos, mob_id, count=1):
        self.calls.append(("spawn_creature", list(pos), int(mob_id), int(count)))
        if self.fail_spawn:
            raise TestEnvError("entity_spawn_failed", "fake spawn fail", detail={"stage": "spawn"})
        ids = []
        positions = []
        for i in range(int(count)):
            self.spawn_seq += 1
            ids.append(self.spawn_seq)
            pos_i = [float(pos[0]) + i * 0.5, float(pos[1]), float(pos[2])]
            positions.append(pos_i)
            self.creatures[self.spawn_seq] = list(pos_i)
        return {"ok": True, "objids": ids, "positions": positions, "alive": [True] * len(ids), "raw": "OK"}

    async def despawn_creatures(self, objids):
        ids = [int(x) for x in objids]
        self.calls.append(("despawn_creatures", list(ids)))
        if not self.fail_despawn:
            self.despawned.extend(ids)
            for i in ids:
                self.creatures.pop(i, None)
                self.extra_creatures.pop(i, None)
        return {
            "ok": not self.fail_despawn,
            "items": [{"objid": i, "status": "failed" if self.fail_despawn else "despawned"} for i in ids],
            "warnings": ["fake despawn failed"] if self.fail_despawn else [],
        }

    async def list_creatures_in_area(self, outer_world):
        self.calls.append(("list_creatures_in_area", outer_world))
        if self.fail_area_scan:
            raise TestEnvError("area_creature_query_failed", "fake area scan failed")
        box = outer_world or {}
        mn = box.get("min") or [0, 0, 0]
        mx = box.get("max") or [0, 0, 0]
        pool = dict(self.creatures)
        pool.update(self.extra_creatures)
        ids = []
        for oid, pos in pool.items():
            if all(float(mn[i]) <= float(pos[i]) <= float(mx[i]) for i in range(3)):
                if oid not in ids:
                    ids.append(oid)
        return {"ok": True, "objids": ids, "raw": "OK|" + ",".join(str(i) for i in ids)}

    async def creature_status(self, objids):
        ids = [int(x) for x in objids]
        self.calls.append(("creature_status", list(ids)))
        pool = set(self.creatures) | set(self.extra_creatures)
        items = [{"objid": i, "alive": i in pool, "status": "alive" if i in pool else "absent"} for i in ids]
        return {
            "ok": True, "items": items,
            "alive_ids": [i for i in ids if i in pool],
            "absent_ids": [i for i in ids if i not in pool],
            "warnings": [],
        }


class RuntimeTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = EnvStore(self.tmp.name)
        self.world = FakeWorld()
        self.backend = FakeBackend()
        self.runtime = EnvRuntime(world=self.world, backend=self.backend, store=self.store, world_id="w1")

    def tearDown(self):
        self.tmp.cleanup()

    def _new(self, spec=None, origin=None, **kw):
        return asyncio.run(self.runtime.new(spec or BASE_SPEC, origin or [10, 150, 20], **kw))


class NewTests(RuntimeTestBase):
    def test_new_builds_places_player_and_persists(self):
        res = self._new()
        rec = res["instance"]
        self.assertEqual(rec["id"], "roomA@v1")
        self.assertEqual(rec["state"], "active")
        self.assertEqual(rec["runtime"]["phase"], "active")
        self.assertEqual(rec["runtime"]["build"]["written"], rec["summary"]["build_ops"])
        # 地板/封边/封顶真的写入假世界，平台中心是岩石 104
        self.assertEqual(self.world.blocks[(11, 150, 21)], {"id": 104, "data": 0})
        self.assertEqual(self.world.blocks[(10, 150, 20)], {"id": 104, "data": 0})
        # 外包盒外保持空气；外包盒角上已写入封边方块
        self.assertEqual(self.world.blocks.get((8, 150, 18), {"id": 0})["id"], 0)
        self.assertEqual(self.world.blocks[(9, 150, 19)]["id"], 104)
        # 玩家被传送到计划站位，原位置记在 baseline
        self.assertEqual(self.backend.player_pos, [11, 151, 21])
        self.assertEqual(self.backend.poses[-1]["player"]["station_world"], [11, 151, 21])
        self.assertEqual(rec["baseline"]["player_pos"], [100, 70, 200])
        self.assertIn("moblock", self.backend.state_applied[0])
        # 备份玩家原位置发生在写入方块/传送之前
        call_names = [c[0] for c in self.backend.calls]
        self.assertEqual(call_names[0], "capture_baseline")
        self.assertIn("apply_state", call_names)
        self.assertIn("teleport", call_names)
        # 重启存储仍存在
        self.assertEqual(EnvStore(self.tmp.name).get_instance("roomA@v1")["state"], "active")

    def test_new_auto_allocates_non_overlapping(self):
        r1 = asyncio.run(self.runtime.new({"name": "roomA", "inner": [3, 3, 3]}, origin=None))
        o1 = r1["origin"]
        # 默认 origin 跟着玩家走，而不是绝对原点 (0, alt, 0)
        self.assertEqual(o1, [124, 150, 200])
        asyncio.run(self.runtime.end("roomA@v1", keep=True))
        r2 = asyncio.run(self.runtime.new({"name": "roomB", "inner": [3, 3, 3]}, origin=None))
        o2 = r2["origin"]
        self.assertNotEqual(o1[:1] + o1[2:], o2[:1] + o2[2:])
        rec1 = self.store.get_instance("roomA@v1")
        rec2 = self.store.get_instance("roomB@v1")
        b1min, b1max = rec1["outer_world"]["min"], rec1["outer_world"]["max"]
        b2min, b2max = rec2["outer_world"]["min"], rec2["outer_world"]["max"]
        overlap = not (
            b1max[0] < b2min[0] or b2max[0] < b1min[0]
            or b1max[2] < b2min[2] or b2max[2] < b1min[2]
        )
        self.assertFalse(overlap)
        # allocate_origin 同样避开已有记录
        o3 = allocate_origin(self.store, [3, 3, 3], world_id="w1")
        self.assertNotIn(o3, [tuple(o1), tuple(o2)])
        # 不同自己 world_id 的记录不参与避让（可回到同一起点）
        o_other = allocate_origin(self.store, [3, 3, 3], world_id="w-other")
        self.assertEqual(o_other, (0, 150, 0))

    def test_new_rejects_non_empty_area_before_writing(self):
        # origin=[10,150,20] 的外包盒最小角是 (9,150,19)；预检第一格就撞到已有方块
        self.world.blocks[(9, 150, 19)] = {"id": 104, "data": 0}
        with self.assertRaises(TestEnvError) as cm:
            self._new()
        self.assertEqual(cm.exception.kind, "area_not_empty")
        self.assertEqual(self.world.writes, [])
        self.assertEqual(self.store.list_instances(), [])

    def test_new_dry_run_does_not_touch_world_or_store(self):
        rt = EnvRuntime(world=None, backend=None, store=self.store)
        res = asyncio.run(rt.new(BASE_SPEC, origin=[10, 150, 20], dry_run=True))
        self.assertTrue(res["dry_run"])
        self.assertIsNone(res["instance"])
        self.assertEqual(res["plan"]["player"]["station_world"], [11, 151, 21])
        self.assertEqual(self.store.list_instances(), [])
        self.assertEqual(asyncio.run(rt.new(BASE_SPEC, dry_run=True))["origin"], [0, 150, 0])

    def test_new_rejects_when_active_exists(self):
        self._new()
        writes_before = len(self.world.writes)
        with self.assertRaises(TestEnvError) as cm:
            self._new({"name": "roomB", "inner": [3, 3, 3]}, origin=[30, 150, 20])
        self.assertEqual(cm.exception.kind, "active_env_exists")
        self.assertEqual(len(self.store.list_instances()), 1)
        self.assertEqual(len(self.world.writes), writes_before)

    def test_new_requires_player_pos_baseline(self):
        async def no_pos(ctx):
            return {"available": False, "player_pos": None, "warnings": ["ugc unavailable"]}
        self.backend.capture_baseline = no_pos
        with self.assertRaises(TestEnvError) as cm:
            self._new()
        self.assertEqual(cm.exception.kind, "player_pos_unavailable")
        self.assertEqual(self.world.writes, [])
        self.assertEqual(self.store.list_instances(), [])

    def test_new_named_targets_objects(self):
        spec = {
            "name": "multi",
            "inner": [4, 4, 4],
            "materials": {"floor": "stone", "walls": "stone", "ceiling": "stone"},
            "objects": [{"name": "special_menu", "parts": [
                {"offset": [0, 1, 0], "block": "stone"},
                {"offset": [0, 1, 1], "block": 104},
            ], "click_target": 1}],
            "action": {"type": "click", "target": "special_menu"},
        }
        res = self._new(spec, origin=[10, 150, 20])
        plan = res["plan"]
        self.assertEqual(plan["objects"][0]["name"], "special_menu")
        self.assertEqual(plan["objects"][0]["status"], "placed_auto")
        # 对象方块的 click_world 已写入假世界
        click_world = plan["objects"][0]["click_world"]
        self.assertEqual(self.world.blocks[tuple(click_world)]["id"], 104)
        # 对象两格都已写入（offset y=1 落在内部空气第 2 层）
        for part in plan["objects"][0]["parts"]:
            self.assertEqual(self.world.blocks[tuple(part["world"])]["id"], 104)

    def test_build_failure_rolls_back_and_removes_record(self):
        world = FakeWorld(fail_on_write_n=5)
        rt = EnvRuntime(world=world, backend=self.backend, store=self.store)
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(rt.new(BASE_SPEC, origin=[10, 150, 20]))
        self.assertEqual(cm.exception.kind, "build_failed")
        rb = cm.exception.detail["rollback"]
        self.assertTrue(rb["ok"])
        self.assertEqual(rb["restored"], 4)
        self.assertEqual(self.store.list_instances(), [])
        self.assertEqual(len(world.writes), 8)  # 4 次建 + 4 次回滚；第 5 次写抛错未产生写入记录
        # 外包盒内全部回到空气
        for y in range(150, 155):
            for z in range(19, 24):
                for x in range(9, 14):
                    self.assertEqual(world.blocks.get((x, y, z), {"id": 0})["id"], 0)
        logs = self.store.list_cleanup()
        self.assertEqual(logs[-1]["mode"], "new_build_failed")
        self.assertTrue(logs[-1]["cleared"])
        self.assertEqual(logs[-1]["instance"], "roomA@v1")

    def test_teleport_failure_aborts_cleans_and_removes_record(self):
        self.backend.fail_teleport = True
        with self.assertRaises(TestEnvError) as cm:
            self._new()
        self.assertEqual(cm.exception.kind, "teleport_failed")
        abort = cm.exception.detail["abort"]
        self.assertTrue(abort["cleaned"])
        self.assertTrue(abort["record_deleted"])
        self.assertEqual(self.store.list_instances(), [])
        self.assertEqual(len(self.backend.restored), 1)
        for y in range(150, 155):
            for z in range(19, 24):
                for x in range(9, 14):
                    self.assertEqual(self.world.blocks.get((x, y, z), {"id": 0})["id"], 0)
        self.assertEqual(self.store.list_cleanup()[-1]["mode"], "new_rollback")

    def test_state_failure_aborts_cleans_and_removes_record(self):
        self.backend.fail_state = True
        with self.assertRaises(TestEnvError) as cm:
            self._new()
        self.assertEqual(cm.exception.kind, "state_apply_failed")
        self.assertTrue(cm.exception.detail["abort"]["cleaned"])
        self.assertEqual(self.store.list_instances(), [])
        self.assertEqual(self.store.list_cleanup()[-1]["cleared"], True)


class BatchWorldTests(RuntimeTestBase):
    def setUp(self):
        super().setUp()
        self.world = BatchFakeWorld()
        self.runtime = EnvRuntime(world=self.world, backend=self.backend, store=self.store, world_id="w1")

    def test_batch_world_new_use_end_uses_single_lua_style_calls(self):
        res = self._new()
        self.assertEqual(res["instance"]["runtime"]["build"]["written"], res["instance"]["summary"]["build_ops"])
        self.assertEqual(self.world.batch_read_calls, 1)  # 空区预检一次批量读
        self.assertEqual(self.world.batch_write_calls, 1)  # 建环境一次批量写
        asyncio.run(self.runtime.end("roomA@v1", keep=True))
        floor = (11, 150, 21)
        self.world.blocks[floor] = {"id": 0, "data": 0}
        before_batch_reads = self.world.batch_read_calls
        use_res = asyncio.run(self.runtime.use("roomA@v1"))
        self.assertEqual(use_res["repair"]["repaired_count"], 1)
        self.assertEqual(self.world.blocks[floor], {"id": 104, "data": 0})
        self.assertEqual(self.world.batch_read_calls, before_batch_reads + 1)
        # 默认 end 清场：批量读 + 批量写，外包盒全部回空气
        end_res = asyncio.run(self.runtime.end("roomA@v1"))
        self.assertEqual(end_res["status"], "ended")
        self.assertTrue(end_res["cleanup"]["verified"])
        non_air = [p for p, b in self.world.blocks.items() if int(b.get("id", 0) or 0) != 0]
        self.assertEqual(non_air, [])

    def test_batch_world_build_failure_rolls_back_with_batch(self):
        world = BatchFakeWorld(fail_on_write_n=5)
        store = EnvStore(tempfile.mkdtemp(dir=self.tmp.name))
        rt = EnvRuntime(world=world, backend=self.backend, store=store, world_id="w1")
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(rt.new(BASE_SPEC, origin=[10, 150, 20]))
        self.assertEqual(cm.exception.kind, "build_failed")
        rb = cm.exception.detail["rollback"]
        self.assertTrue(rb["ok"])
        self.assertEqual(rb["restored"], 4)
        self.assertEqual(store.list_instances(), [])
        self.assertEqual(len(world.writes), 8)  # 4 次建 + 4 次回滚
        non_air = [p for p, b in world.blocks.items() if int(b.get("id", 0) or 0) != 0]
        self.assertEqual(non_air, [])

    def test_batch_world_cleanup_incomplete_reports_and_continues(self):
        self._new()
        floor = (11, 150, 21)
        self.world.fail_positions.add(floor)
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(self.runtime.end("roomA@v1"))
        self.assertEqual(cm.exception.kind, "cleanup_incomplete")
        self.assertEqual(cm.exception.detail["residual_count"], 1)
        self.assertEqual(cm.exception.detail["residual"][0]["pos"], list(floor))
        # 其余方块已被批量清掉，只剩失败格保留
        non_air = [p for p, b in self.world.blocks.items() if int(b.get("id", 0) or 0) != 0]
        self.assertEqual(non_air, [floor])


class EndDeleteTests(RuntimeTestBase):
    def test_end_clears_and_returns_player(self):
        self._new()
        res = asyncio.run(self.runtime.end("roomA@v1"))
        self.assertEqual(res["status"], "ended")
        self.assertTrue(res["cleared"])
        self.assertEqual(self.backend.player_pos, [100, 70, 200])
        self.assertEqual(len(self.backend.restored), 1)
        self.assertEqual(self.store.list_instances(), [])
        for y in range(150, 155):
            for z in range(19, 24):
                for x in range(9, 14):
                    self.assertEqual(self.world.blocks.get((x, y, z), {"id": 0})["id"], 0)
        self.assertEqual(self.store.list_cleanup()[-1]["cleared"], True)
        # 重复 end 幂等：按 id 查清理日志
        again = asyncio.run(self.runtime.end("roomA@v1"))
        self.assertEqual(again["status"], "already_ended")
        self.assertTrue(again["already_ended"])
        # 无 active 时省略 ref 也返回 already_ended
        none_res = asyncio.run(self.runtime.end())
        self.assertEqual(none_res["status"], "already_ended")
        # 未知引用报 not_found
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(self.runtime.end("ghost"))
        self.assertEqual(cm.exception.kind, "not_found")

    def test_end_keep_freezes_and_use_reactivates_repairs(self):
        self._new()
        floor_pos = (11, 150, 21)
        self.assertEqual(self.world.blocks[floor_pos]["id"], 104)
        res = asyncio.run(self.runtime.end("roomA@v1", keep=True))
        self.assertEqual(res["status"], "kept")
        self.assertTrue(res["kept"])
        self.assertFalse(res["cleared"])
        rec = self.store.get_instance("roomA@v1")
        self.assertEqual(rec["state"], "kept")
        self.assertTrue(rec["immutable"])
        self.assertEqual(self.backend.player_pos, [100, 70, 200])
        self.assertEqual(self.world.blocks[floor_pos]["id"], 104)
        self.assertEqual(self.store.list_cleanup()[-1]["kept"], True)
        # 再次 keep end 对 kept 是幂等 already_ended
        again = asyncio.run(self.runtime.end("roomA@v1"))
        self.assertEqual(again["status"], "already_ended")
        self.assertTrue(again["already_ended"])
        # 破坏地板后 use：原地补修方块、传送回保存站位、重放状态
        self.world.blocks[floor_pos] = {"id": 0, "data": 0}
        tele_before = len([c for c in self.backend.calls if c[0] == "teleport"])
        use_res = asyncio.run(self.runtime.use("roomA"))
        self.assertEqual(use_res["status"], "activated")
        self.assertFalse(use_res["already_active"])
        self.assertEqual(self.world.blocks[floor_pos]["id"], 104)
        self.assertGreaterEqual(use_res["repair"]["repaired_count"], 1)
        self.assertEqual(self.backend.player_pos, [11, 151, 21])
        self.assertEqual(len([c for c in self.backend.calls if c[0] == "teleport"]), tele_before + 1)
        self.assertEqual(len(self.backend.state_applied), 2)
        rec2 = self.store.get_instance("roomA@v1")
        self.assertEqual(rec2["state"], "active")
        self.assertFalse(rec2["immutable"])
        self.assertEqual(rec2["runtime"]["last_use"]["from_state"], "kept")
        self.assertEqual(use_res["named_targets"], {})
        self.assertEqual(use_res["stations_world"]["center"], [11, 151, 21])
        # 已经 active 再次 use：幂等
        again2 = asyncio.run(self.runtime.use("roomA@v1"))
        self.assertEqual(again2["status"], "already_active")
        self.assertTrue(again2["already_active"])

    def test_spec_cleanup_keep_survives_end_without_keep_flag(self):
        self._new({"name": "roomKeep", "inner": [3, 3, 3], "cleanup": "keep"})
        res = asyncio.run(self.runtime.end("roomKeep@v1"))
        self.assertEqual(res["status"], "kept")
        self.assertEqual(self.store.get_instance("roomKeep@v1")["state"], "kept")
        self.assertEqual(self.store.get_instance("roomKeep@v1")["cleanup_policy"], "keep")

    def test_delete_active_and_kept(self):
        self._new({"name": "activeOne", "inner": [3, 3, 3]}, origin=[10, 150, 20])
        # 建 A 后保留，再建 B active；删除 B（active）
        asyncio.run(self.runtime.end("activeOne@v1", keep=True))
        self._new({"name": "activeTwo", "inner": [3, 3, 3]}, origin=[30, 150, 20])
        self.assertEqual(self.backend.player_pos, [31, 151, 21])
        res_b = asyncio.run(self.runtime.delete("activeTwo@v1"))
        self.assertTrue(res_b["deleted"])
        self.assertTrue(res_b["cleared"])
        self.assertEqual(self.backend.player_pos, [100, 70, 200])
        self.assertEqual(self.store.get_instance("activeTwo@v1"), None)
        # 删 kept A：不动玩家位置、不改全局状态
        tele_count = len([c for c in self.backend.calls if c[0] == "teleport"])
        restore_count = len(self.backend.restored)
        self.backend.player_pos = [77, 88, 99]
        res_a = asyncio.run(self.runtime.delete("activeOne@v1"))
        self.assertTrue(res_a["deleted"])
        self.assertTrue(res_a["cleared"])
        self.assertEqual(self.backend.player_pos, [77, 88, 99])
        self.assertEqual(len([c for c in self.backend.calls if c[0] == "teleport"]), tele_count)
        self.assertEqual(len(self.backend.restored), restore_count)
        self.assertEqual(self.store.list_instances(), [])
        # 再删一次返回 already_deleted
        again = asyncio.run(self.runtime.delete("activeOne@v1"))
        self.assertEqual(again["status"], "already_deleted")
        self.assertTrue(again["already_deleted"])
        self.assertFalse(again["deleted"])

    def test_cleanup_incomplete_keeps_record_and_retry_works(self):
        self._new()
        floor_pos = (11, 150, 21)
        self.world.fail_positions.add(floor_pos)
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(self.runtime.end("roomA@v1"))
        self.assertEqual(cm.exception.kind, "cleanup_incomplete")
        self.assertEqual(cm.exception.detail["residual_count"], 1)
        self.assertEqual(cm.exception.detail["residual"][0]["pos"], list(floor_pos))
        rec = self.store.get_instance("roomA@v1")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["state"], "active")
        self.assertEqual(self.backend.player_pos, [100, 70, 200])
        self.assertEqual(self.store.list_cleanup()[-1]["cleared"], False)
        # 解除故障后重试 end 成功
        self.world.fail_positions.discard(floor_pos)
        res = asyncio.run(self.runtime.end("roomA@v1"))
        self.assertEqual(res["status"], "ended")
        self.assertTrue(res["cleared"])
        self.assertEqual(self.store.get_instance("roomA@v1"), None)
        self.assertEqual(self.world.blocks[floor_pos]["id"], 0)

    def test_restore_player_failure_keeps_active_uncleared(self):
        self._new()
        self.backend.fail_teleport = True
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(self.runtime.end("roomA@v1"))
        self.assertEqual(cm.exception.kind, "restore_player_failed")
        rec = self.store.get_instance("roomA@v1")
        self.assertEqual(rec["state"], "active")
        self.assertEqual(len(self.backend.restored), 0)
        self.assertEqual(self.world.blocks[(11, 150, 21)]["id"], 104)
        # 恢复后重试 end 成功
        self.backend.fail_teleport = False
        res = asyncio.run(self.runtime.end("roomA@v1"))
        self.assertEqual(res["status"], "ended")


class UseTests(RuntimeTestBase):
    def test_world_mismatch_blocks_use_and_keeps_snapshot(self):
        self._new()
        asyncio.run(self.runtime.end("roomA@v1", keep=True))
        self.backend.world_id = "w2"
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(self.runtime.use("roomA@v1"))
        self.assertEqual(cm.exception.kind, "world_mismatch")
        rec = self.store.get_instance("roomA@v1")
        self.assertEqual(rec["state"], "kept")
        self.assertTrue(rec["immutable"])
        self.assertEqual(self.store.active_instances(), [])

    def test_use_blocked_when_other_active(self):
        self._new({"name": "roomA", "inner": [3, 3, 3]}, origin=[10, 150, 20])
        asyncio.run(self.runtime.end("roomA@v1", keep=True))
        self._new({"name": "roomB", "inner": [3, 3, 3]}, origin=[30, 150, 20])
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(self.runtime.use("roomA@v1"))
        self.assertEqual(cm.exception.kind, "active_env_exists")
        self.assertEqual(self.store.get_instance("roomA@v1")["state"], "kept")
        self.assertEqual(self.store.get_instance("roomB@v1")["state"], "active")

    def test_repair_failure_rolls_back_kept_state(self):
        self._new()
        asyncio.run(self.runtime.end("roomA@v1", keep=True))
        floor_pos = (11, 150, 21)
        self.world.blocks[floor_pos] = {"id": 0, "data": 0}
        self.world.fail_positions.add(floor_pos)
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(self.runtime.use("roomA@v1"))
        self.assertEqual(cm.exception.kind, "repair_failed")
        rec = self.store.get_instance("roomA@v1")
        self.assertEqual(rec["state"], "kept")
        self.assertTrue(rec["immutable"])
        self.assertEqual(self.store.active_instances(), [])

    def test_manual_object_pending_warning(self):
        spec = {
            "name": "manualObj",
            "inner": [4, 4, 4],
            "objects": [{"name": "pair", "placement": "manual", "parts": [
                {"offset": [0, 1, 0], "block": "stone"},
                {"offset": [0, 1, 1], "block": 104},
            ]}],
        }
        self._new(spec)
        rec = self.store.get_instance("manualObj@v1")
        self.assertEqual(rec["objects"][0]["status"], "pending_manual")
        use_res = asyncio.run(self.runtime.use("manualObj@v1"))
        self.assertEqual(use_res["status"], "already_active")
        self.assertTrue(any("pending_manual" in w for w in use_res["warnings"]))
        self.assertEqual(use_res["named_targets"]["pair"]["status"], "pending_manual")


    def test_new_spawns_entity_and_cage_then_end_despawns(self):
        spec = {"name": "mobRoom", "inner": [3, 3, 3], "entities": [{"name": "chick", "mob": "鸡", "confine": True}]}
        res = self._new(spec)
        rec = res["instance"]
        ent_plan = res["plan"]["entities"][0]
        self.assertEqual(ent_plan["mob_id"], 3400)
        self.assertEqual(ent_plan["at_source"], "auto_fallback")
        self.assertEqual(ent_plan["confine"]["block"]["resolved"]["id"], 632)
        self.assertTrue(ent_plan["confine"]["sealed"])
        # 生物格本身保持空气，笼子已放置格写入透明玻璃块 632
        ew = tuple(ent_plan["world"])
        self.assertEqual(self.world.blocks.get(ew, {"id": 0})["id"], 0)
        placed_cells = [c for c in ent_plan["confine"]["cells"] if c["action"] == "placed"]
        self.assertEqual(len(placed_cells), 3)
        for c in placed_cells:
            self.assertEqual(self.world.blocks[tuple(c["world"])]["id"], 632)
        # runtime 记录生成的 objid，backend 收到生成调用
        self.assertEqual(rec["runtime"]["entities"]["status"], "applied")
        self.assertEqual(rec["runtime"]["entities"]["spawned_objids"], [9001])
        spawn_calls = [c for c in self.backend.calls if c[0] == "spawn_creature"]
        # 生成坐标取方块中心，避免围笼/贴墙时碰撞体积压进相邻方块
        self.assertEqual(spawn_calls, [("spawn_creature", [10.5, 151, 20.5], 3400, 1)])
        # end 清场时先移除生物
        end = asyncio.run(self.runtime.end("mobRoom@v1"))
        self.assertFalse(end["kept"])
        self.assertEqual(end["entity_cleanup"]["status"], "applied")
        self.assertEqual(self.backend.despawned, [9001])
        self.assertEqual(self.world.blocks.get(ew, {"id": 0})["id"], 0)
        self.assertEqual(self.store.list_instances(), [])

    def test_explicit_center_entity_relocates_default_player(self):
        spec = {
            "name": "centerMob", "inner": [4, 4, 4],
            "entities": [{"name": "panda", "mob": "熊猫", "at": "center", "confine": True}],
        }
        res = self._new(spec)
        plan = res["plan"]
        self.assertEqual(plan["entities"][0]["at_source"], "declared")
        self.assertEqual(plan["entities"][0]["local"], [2, 1, 2])
        self.assertEqual(plan["entities"][0]["world"], [12, 151, 22])
        self.assertNotEqual(plan["player"]["station_local"], [2, 1, 2])
        self.assertTrue(any("被显式生物" in w for w in plan["summary"]["warnings"]))
        self.assertEqual(self.backend.player_pos, plan["player"]["station_world"])
        asyncio.run(self.runtime.end("centerMob@v1"))
        self.assertEqual(self.backend.despawned, [9001])

    def test_spawn_failure_rolls_back_blocks_and_record(self):
        self.backend.fail_spawn = True
        spec = {"name": "mobFail", "inner": [3, 3, 3], "entities": [{"name": "chick", "mob": 3400, "confine": True}]}
        with self.assertRaises(TestEnvError) as cm:
            self._new(spec)
        exc = cm.exception
        self.assertEqual(exc.kind, "entity_spawn_failed")
        self.assertIn("abort", exc.detail)
        self.assertEqual(self.store.list_instances(), [])
        self.assertEqual(self.backend.despawned, [])
        # 已写入的方块被回滚
        self.assertTrue(self.world.blocks)
        self.assertTrue(all(v["id"] == 0 for v in self.world.blocks.values()))

    def test_end_despawn_failure_keeps_active_for_retry(self):
        spec = {"name": "mobRetry", "inner": [3, 3, 3], "entities": [{"name": "chick", "mob": 3400}]}
        self._new(spec)
        self.backend.fail_despawn = True
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(self.runtime.end("mobRetry@v1"))
        self.assertEqual(cm.exception.kind, "entity_cleanup_failed")
        rec = self.store.get_instance("mobRetry@v1")
        self.assertEqual(rec["state"], "active")
        self.assertEqual(rec["runtime"]["entities"]["cleanup"]["status"], "failed")
        self.assertTrue(any(v["id"] == 104 for v in self.world.blocks.values()))
        self.backend.fail_despawn = False
        end = asyncio.run(self.runtime.end("mobRetry@v1"))
        self.assertEqual(end["entity_cleanup"]["status"], "applied")
        self.assertEqual(self.backend.despawned, [9001])
        self.assertEqual(self.store.list_instances(), [])

    def test_delete_kept_snapshot_despawns_entity(self):
        spec = {"name": "mobKeep", "inner": [3, 3, 3], "entities": [{"name": "chick", "mob": 3400}]}
        self._new(spec)
        asyncio.run(self.runtime.end("mobKeep@v1", keep=True))
        self.assertEqual(self.backend.despawned, [])
        self.assertEqual(self.store.get_instance("mobKeep@v1")["state"], "kept")
        res = asyncio.run(self.runtime.delete("mobKeep@v1"))
        self.assertEqual(res["entity_cleanup"]["status"], "applied")
        self.assertEqual(self.backend.despawned, [9001])
        self.assertEqual(self.store.list_instances(), [])

    def test_use_rebuilds_missing_declared_entity_after_keep(self):
        spec = {"name": "mobUse", "inner": [3, 3, 3], "entities": [{"name": "chick", "mob": 3400, "confine": True}]}
        res = self._new(spec, origin=[10, 150, 20])
        ent_plan = res["plan"]["entities"][0]
        asyncio.run(self.runtime.end("mobUse@v1", keep=True))
        self.assertEqual(self.backend.creatures, {9001: [10.5, 151.0, 20.5]})
        # 模拟快照期间生物丢失/被移除
        self.backend.creatures.pop(9001)
        use_res = asyncio.run(self.runtime.use("mobUse@v1"))
        self.assertEqual(use_res["status"], "activated")
        self.assertEqual(use_res["entities"]["status"], "rebuilt")
        self.assertEqual(use_res["entities"]["rebuilt"], 1)
        self.assertEqual(use_res["entities"]["rebuilt_items"][0]["new_objids"], [9002])
        self.assertEqual(use_res["entities"]["rebuilt_items"][0]["spawn_pos"], [10.5, 151, 20.5])
        spawn_calls = [c for c in self.backend.calls if c[0] == "spawn_creature"]
        self.assertEqual(spawn_calls[-1], ("spawn_creature", [10.5, 151, 20.5], 3400, 1))
        rec = self.store.get_instance("mobUse@v1")
        self.assertEqual(rec["state"], "active")
        self.assertEqual(rec["runtime"]["entities"]["spawned_objids"], [9002])
        self.assertEqual(rec["runtime"]["entities"]["last_sync"]["status"], "rebuilt")
        self.assertIn(9002, self.backend.creatures)
        # 重新激活后正常结束，只清理当前存活的 objid
        end = asyncio.run(self.runtime.end("mobUse@v1"))
        self.assertEqual(end["entity_cleanup"]["status"], "applied")
        self.assertEqual(self.backend.despawned, [9002])
        self.assertEqual(self.backend.creatures, {})

    def test_use_keeps_alive_declared_entity_without_duplicate_spawn(self):
        spec = {"name": "mobUseAlive", "inner": [3, 3, 3], "entities": [{"name": "chick", "mob": 3400}]}
        self._new(spec, origin=[10, 150, 20])
        asyncio.run(self.runtime.end("mobUseAlive@v1", keep=True))
        spawn_before = len([c for c in self.backend.calls if c[0] == "spawn_creature"])
        use_res = asyncio.run(self.runtime.use("mobUseAlive@v1"))
        self.assertEqual(use_res["entities"]["status"], "verified")
        self.assertEqual(use_res["entities"]["rebuilt"], 0)
        self.assertEqual(len([c for c in self.backend.calls if c[0] == "spawn_creature"]), spawn_before)
        rec = self.store.get_instance("mobUseAlive@v1")
        self.assertEqual(rec["runtime"]["entities"]["spawned_objids"], [9001])
        self.assertEqual(rec["runtime"]["entities"]["items"][0]["objids"], [9001])
        end = asyncio.run(self.runtime.end("mobUseAlive@v1"))
        self.assertEqual(self.backend.despawned, [9001])
        self.assertEqual(end["entity_cleanup"]["status"], "applied")

    def test_use_on_active_env_also_rebuilds_missing_entity(self):
        spec = {"name": "mobActiveUse", "inner": [3, 3, 3], "entities": [{"name": "chick", "mob": 3400}]}
        res = self._new(spec, origin=[10, 150, 20])
        ent_world = res["plan"]["entities"][0]["world"]
        self.backend.creatures.pop(9001)
        use_res = asyncio.run(self.runtime.use("mobActiveUse@v1"))
        self.assertEqual(use_res["status"], "already_active")
        self.assertTrue(use_res["already_active"])
        self.assertEqual(use_res["entities"]["status"], "rebuilt")
        self.assertEqual(use_res["entities"]["rebuilt_items"][0]["world"], ent_world)
        self.assertEqual(use_res["entities"]["rebuilt_items"][0]["spawn_pos"], [10.5, 151, 20.5])
        self.assertEqual(self.store.get_instance("mobActiveUse@v1")["runtime"]["entities"]["spawned_objids"], [9002])

    def test_use_entity_rebuild_failure_rolls_back_kept_snapshot(self):
        spec = {"name": "mobUseFail", "inner": [3, 3, 3], "entities": [{"name": "chick", "mob": 3400}]}
        self._new(spec, origin=[10, 150, 20])
        asyncio.run(self.runtime.end("mobUseFail@v1", keep=True))
        self.backend.creatures.pop(9001)
        self.backend.fail_spawn = True
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(self.runtime.use("mobUseFail@v1"))
        self.assertEqual(cm.exception.kind, "use_entity_rebuild_failed")
        rec = self.store.get_instance("mobUseFail@v1")
        self.assertEqual(rec["state"], "kept")
        self.assertTrue(rec["immutable"])
        self.assertEqual(self.store.active_instances(), [])
        self.assertEqual(self.backend.creatures, {})

    def test_delete_kept_snapshot_sweeps_untracked_area_creature(self):
        # 环境没有声明 entities，但外包盒里出现一只未登记生物（模拟漏跟踪/手动放置）
        self._new({"name": "sweepKeep", "inner": [3, 3, 3]}, origin=[10, 150, 20])
        asyncio.run(self.runtime.end("sweepKeep@v1", keep=True))
        self.backend.extra_creatures[7777] = [11, 151, 21]
        res = asyncio.run(self.runtime.delete("sweepKeep@v1"))
        self.assertEqual(res["entity_cleanup"]["status"], "applied")
        self.assertEqual(res["entity_cleanup"]["discovered_objids"], [7777])
        self.assertIn(7777, self.backend.despawned)
        self.assertNotIn(7777, self.backend.extra_creatures)
        self.assertEqual(self.store.list_instances(), [])

    def test_end_sweeps_untracked_area_creature_before_clearing_blocks(self):
        self._new({"name": "sweepEnd", "inner": [3, 3, 3]}, origin=[10, 150, 20])
        self.backend.extra_creatures[7778] = [11, 151, 21]
        res = asyncio.run(self.runtime.end("sweepEnd@v1"))
        self.assertEqual(res["status"], "ended")
        self.assertEqual(res["entity_cleanup"]["status"], "applied")
        self.assertEqual(res["entity_cleanup"]["discovered_objids"], [7778])
        self.assertEqual(self.backend.despawned, [7778])
        self.assertTrue(all(v.get("id", 0) == 0 for v in self.world.blocks.values()))

    def test_delete_kept_untracked_creature_failure_keeps_blocks(self):
        self._new({"name": "sweepFail", "inner": [3, 3, 3]}, origin=[10, 150, 20])
        asyncio.run(self.runtime.end("sweepFail@v1", keep=True))
        self.backend.extra_creatures[7779] = [11, 151, 21]
        self.backend.fail_despawn = True
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(self.runtime.delete("sweepFail@v1"))
        self.assertEqual(cm.exception.kind, "entity_cleanup_failed")
        rec = self.store.get_instance("sweepFail@v1")
        self.assertEqual(rec["state"], "kept")
        # 关键：生物未清掉时不能先拆平台，否则它会从高空掉下来
        self.assertTrue(any(v.get("id") == 104 for v in self.world.blocks.values()))
        self.assertIn(7779, self.backend.extra_creatures)
        # 游戏恢复后重试 delete 成功清理生物与方块
        self.backend.fail_despawn = False
        res = asyncio.run(self.runtime.delete("sweepFail@v1"))
        self.assertEqual(res["status"], "deleted")
        self.assertEqual(res["entity_cleanup"]["status"], "applied")
        self.assertEqual(self.backend.despawned, [7779])
        self.assertTrue(all(v.get("id", 0) == 0 for v in self.world.blocks.values()))


class ActionExecutionTests(RuntimeTestBase):
    def setUp(self):
        super().setUp()
        self.ctxs = []
        self.response = {"ok": True, "clicked": True}
        self.calls = 0

        async def executor(ctx):
            self.calls += 1
            self.ctxs.append(ctx)
            return dict(self.response)

        self.executor = executor
        self.runtime = EnvRuntime(
            world=self.world, backend=self.backend, store=self.store,
            world_id="w1", action_executor=self.executor,
        )

    def test_click_action_executes_after_env_ready(self):
        spec = {
            "name": "actRoom", "inner": [4, 4, 4],
            "materials": {"floor": "stone", "walls": "stone", "ceiling": "stone"},
            "objects": [{"name": "special_menu", "parts": [
                {"offset": [0, 1, 0], "block": "stone"},
                {"offset": [0, 1, 1], "block": 104},
            ], "click_target": 1}],
            "action": {"type": "click", "target": "special_menu", "wait": 0.5,
                       "expect_log": ["menu opened"], "shot": "after_click"},
        }
        res = self._new(spec, origin=[10, 150, 20])
        self.assertTrue(res["action"]["executed"])
        self.assertTrue(res["action"]["ok"])
        self.assertEqual(self.calls, 1)
        ctx = self.ctxs[0]
        self.assertEqual(ctx["instance_id"], "actRoom@v1")
        self.assertEqual(ctx["action"]["status"], "resolved")
        self.assertEqual(ctx["action"]["click_world"], res["instance"]["objects"][0]["click_world"])
        self.assertEqual(ctx["action"]["wait"], 0.5)
        self.assertEqual(ctx["action"]["expect_log"], ["menu opened"])
        self.assertEqual(ctx["action"]["shot"], "after_click")
        rec = self.store.get_instance("actRoom@v1")
        self.assertEqual(rec["state"], "active")
        self.assertEqual(rec["runtime"]["action"]["clicked"], True)

    def test_spawn_egg_action_target_uses_pad_world(self):
        from mwce_testenv.blocks import DefaultBlockResolver
        self.runtime = EnvRuntime(
            world=self.world, backend=self.backend, store=self.store, world_id="w1",
            resolver=DefaultBlockResolver(bedrock_id=9), action_executor=self.executor,
        )
        spec = {
            "name": "eggRoom", "inner": [3, 3, 3],
            "materials": {"floor": "bedrock", "walls": "stone", "ceiling": "stone"},
            "action": {"type": "spawn_egg", "spawn_egg_pad": "stone"},
        }
        res = self._new(spec, origin=[10, 150, 20])
        ctx = self.ctxs[0]
        self.assertEqual(ctx["action"]["spawn_egg_target_source"], "spawn_egg_pad")
        self.assertEqual(ctx["action"]["spawn_egg_target_world"], [11, 150, 21])
        self.assertTrue(res["action"]["executed"])

    def test_spawn_egg_action_target_defaults_to_station_foot(self):
        spec = {"name": "eggFoot", "inner": [3, 3, 3], "action": {"type": "spawn_egg"}}
        self._new(spec, origin=[10, 150, 20])
        ctx = self.ctxs[0]
        self.assertEqual(ctx["action"]["spawn_egg_target_source"], "player_station_foot")
        self.assertEqual(ctx["action"]["spawn_egg_target_world"], [11, 150, 21])

    def test_action_failure_keeps_env_active_and_can_rerun(self):
        self.response = {"ok": False, "stage": "expect-log", "error_kind": "action_expect_log",
                         "error": "missing log", "hint": "retry"}
        spec = {
            "name": "failRoom", "inner": [3, 3, 3],
            "objects": [{"name": "btn", "parts": [{"offset": [0, 1, 0], "block": "stone"}],
                         "click_target": 0}],
            "action": {"type": "click", "target": "btn", "expect_log": ["opened"]},
        }
        res = self._new(spec, origin=[10, 150, 20])
        self.assertTrue(res["action"]["executed"])
        self.assertFalse(res["action"]["ok"])
        rec = self.store.get_instance("failRoom@v1")
        self.assertEqual(rec["state"], "active")
        self.assertFalse(rec["runtime"]["action"]["ok"])
        # 单独重跑动作（修好/重试时不用重建环境）
        self.response = {"ok": True, "clicked": True}
        rerun = asyncio.run(self.runtime.run_action("failRoom@v1"))
        self.assertTrue(rerun["ok"])
        self.assertEqual(self.calls, 2)
        rec2 = self.store.get_instance("failRoom@v1")
        self.assertTrue(rec2["runtime"]["action"]["ok"])
        self.assertEqual(rec2["runtime"]["last_action"]["result"]["ok"], True)

    def test_noop_action_skips_executor(self):
        spec = {"name": "noAct", "inner": [3, 3, 3], "action": {"type": "none"}}
        res = self._new(spec, origin=[10, 150, 20])
        self.assertEqual(self.calls, 0)
        self.assertEqual(res["action"]["status"], "noop")
        self.assertFalse(res["action"]["executed"])

    def test_run_action_requires_active_env(self):
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(self.runtime.run_action("ghost"))
        self.assertEqual(cm.exception.kind, "not_found")

    def test_spawn_egg_spawned_objids_tracked_and_cleaned_on_end(self):
        self.response = {"ok": True, "clicked": True, "spawned_objids": [777]}
        spec = {"name": "eggTrack", "inner": [3, 3, 3],
                "action": {"type": "spawn_egg", "spawn_egg_pad": "stone"}}
        res = self._new(spec, origin=[10, 150, 20])
        self.assertEqual(res["action"]["spawned_objids"], [777])
        rec = self.store.get_instance("eggTrack@v1")
        self.assertEqual(rec["runtime"]["action_spawned_objids"], [777])
        end = asyncio.run(self.runtime.end("eggTrack@v1"))
        self.assertTrue(end["cleared"])
        self.assertEqual(self.backend.despawned, [777])
        self.assertEqual(end["entity_cleanup"]["status"], "applied")

    def test_spawn_egg_retry_accumulates_spawned_objids_and_cleans(self):
        self.response = {"ok": False, "stage": "verify", "error_kind": "action_spawn_egg_no_creature",
                         "error": "no creature"}
        spec = {"name": "eggRetry", "inner": [3, 3, 3],
                "action": {"type": "spawn_egg", "spawn_egg_pad": "stone"}}
        res = self._new(spec, origin=[10, 150, 20])
        self.assertFalse(res["action"]["ok"])
        self.assertEqual(self.store.get_instance("eggRetry@v1")["state"], "active")
        self.response = {"ok": True, "clicked": True, "spawned_objids": [888]}
        rerun = asyncio.run(self.runtime.run_action("eggRetry@v1"))
        self.assertTrue(rerun["ok"])
        rec = self.store.get_instance("eggRetry@v1")
        self.assertEqual(rec["runtime"]["action_spawned_objids"], [888])
        end = asyncio.run(self.runtime.end("eggRetry@v1"))
        self.assertEqual(self.backend.despawned, [888])
        self.assertEqual(end["entity_cleanup"]["status"], "applied")

    def test_use_keeps_alive_action_spawned_and_warns_if_missing(self):
        self.response = {"ok": True, "clicked": True, "spawned_objids": [777]}
        spec = {"name": "eggUse", "inner": [3, 3, 3],
                "action": {"type": "spawn_egg", "spawn_egg_pad": "stone"}}
        self._new(spec, origin=[10, 150, 20])
        asyncio.run(self.runtime.end("eggUse@v1", keep=True))
        # 快照保留期间生物仍活着：env use 保留原 objid，不重复生成
        self.backend.creatures[777] = [11, 151, 21]
        use1 = asyncio.run(self.runtime.use("eggUse@v1"))
        self.assertEqual(use1["entities"]["kept_action_objids"], [777])
        self.assertEqual(use1["entities"]["missing_action_objids"], [])
        rec = self.store.get_instance("eggUse@v1")
        self.assertEqual(rec["runtime"]["action_spawned_objids"], [777])
        # 再保留后模拟动作生成的生物丢失：无法凭 objid 还原种类，明确 warning 并提示 env act
        asyncio.run(self.runtime.end("eggUse@v1", keep=True))
        self.backend.creatures.pop(777)
        use2 = asyncio.run(self.runtime.use("eggUse@v1"))
        self.assertEqual(use2["entities"]["missing_action_objids"], [777])
        self.assertTrue(any("env act" in w for w in use2["warnings"]))
        rec2 = self.store.get_instance("eggUse@v1")
        self.assertEqual(rec2["runtime"]["action_spawned_objids"], [])
        self.assertEqual(rec2["runtime"]["action_missing_objids"], [777])


class ActionPipelineTests(RuntimeTestBase):
    def _runtime_with(self, handler):
        calls = []

        async def executor(ctx):
            calls.append(ctx)
            return handler(ctx)

        rt = EnvRuntime(
            world=self.world, backend=self.backend, store=self.store,
            world_id="w1", action_executor=executor,
        )
        return rt, calls

    def test_actions_pipeline_runs_in_order_and_aggregates(self):
        def handler(ctx):
            act = ctx["action"]
            typ = act["type"]
            if typ == "click":
                return {"ok": True, "clicked": True, "warnings": ["click warn"]}
            if typ == "wait":
                return {"ok": True, "waited": act["wait"]}
            if typ == "spawn_egg":
                return {"ok": True, "clicked": True, "spawned_objids": [101, 102]}
            if typ == "shot":
                return {"ok": True, "shot": {"path": "snap.png"}}
            return {"ok": False}

        rt, calls = self._runtime_with(handler)
        spec = {
            "name": "pipeOk", "inner": [4, 3, 4],
            "objects": [{"name": "btn", "parts": [{"offset": [0, 1, 0], "block": "stone"}],
                         "click_target": 0}],
            "actions": [
                {"type": "click", "target": "btn", "wait": 0.2},
                {"type": "wait", "wait": 0.5},
                {"type": "spawn_egg"},
                {"type": "shot", "shot": "pipeline_after"},
            ],
        }
        res = asyncio.run(rt.new(spec, origin=[10, 150, 20]))
        act = res["action"]
        self.assertTrue(act["ok"])
        self.assertTrue(act["executed"])
        self.assertEqual(act["type"], "pipeline")
        self.assertTrue(act["pipeline"])
        self.assertEqual(act["total_steps"], 4)
        self.assertEqual(act["completed_steps"], 4)
        self.assertEqual([s["type"] for s in act["steps"]], ["click", "wait", "spawn_egg", "shot"])
        self.assertEqual([s["index"] for s in act["steps"]], [1, 2, 3, 4])
        self.assertEqual(act["spawned_objids"], [101, 102])
        self.assertEqual(act["warnings"], ["click warn"])
        self.assertEqual(len(calls), 4)
        self.assertTrue(all(c["pipeline"] for c in calls))
        self.assertEqual([c["action_index"] for c in calls], [1, 2, 3, 4])
        self.assertTrue(all(c["action_total"] == 4 for c in calls))
        self.assertEqual(calls[0]["action"]["click_world"], res["instance"]["objects"][0]["click_world"])
        rec = self.store.get_instance("pipeOk@v1")
        self.assertEqual(rec["state"], "active")
        self.assertEqual(rec["runtime"]["action"]["type"], "pipeline")
        self.assertEqual(rec["runtime"]["action_spawned_objids"], [101, 102])
        end = asyncio.run(rt.end("pipeOk@v1"))
        self.assertTrue(end["cleared"])
        self.assertEqual(self.backend.despawned, [101, 102])

    def test_actions_pipeline_stops_on_failure_and_keeps_active(self):
        def handler(ctx):
            typ = ctx["action"]["type"]
            if typ == "click":
                return {"ok": True, "clicked": True}
            if typ == "wait":
                return {
                    "ok": False, "stage": "wait", "error_kind": "action_wait_failed",
                    "error": "wait boom", "hint": "retry", "diagnostics": {"why": "fake"},
                }
            if typ == "shot":
                return {"ok": True, "shot": {"path": "should_not_run.png"}}
            return {"ok": True}

        rt, calls = self._runtime_with(handler)
        spec = {
            "name": "pipeFail", "inner": [3, 3, 3],
            "objects": [{"name": "btn", "parts": [{"offset": [0, 1, 0], "block": "stone"}],
                         "click_target": 0}],
            "actions": [
                {"type": "click", "target": "btn"},
                {"type": "wait", "wait": 0.1},
                {"type": "shot", "shot": "never"},
            ],
        }
        res = asyncio.run(rt.new(spec, origin=[10, 150, 20]))
        act = res["action"]
        self.assertTrue(act["executed"])
        self.assertFalse(act["ok"])
        self.assertTrue(act["pipeline"])
        self.assertEqual(act["failed_step_index"], 2)
        self.assertEqual(act["failed_step"]["type"], "wait")
        self.assertEqual(act["failed_step"]["index"], 2)
        self.assertEqual(act["stage"], "wait")
        self.assertEqual(act["error_kind"], "action_wait_failed")
        self.assertEqual(act["error"], "wait boom")
        self.assertEqual(act["hint"], "retry")
        self.assertEqual(act["diagnostics"], {"why": "fake"})
        self.assertEqual(act["total_steps"], 3)
        self.assertEqual(act["completed_steps"], 1)
        self.assertEqual([s["type"] for s in act["steps"]], ["click", "wait"])
        self.assertEqual(len(calls), 2)  # shot 不应被调用
        rec = self.store.get_instance("pipeFail@v1")
        self.assertEqual(rec["state"], "active")
        self.assertFalse(rec["runtime"]["action"]["ok"])
        self.assertEqual(rec["runtime"]["action"]["failed_step_index"], 2)

        def handler2(ctx):
            typ = ctx["action"]["type"]
            if typ == "wait":
                return {"ok": True, "waited": 0.1}
            if typ == "shot":
                return {"ok": True, "shot": {"path": "ok.png"}}
            return {"ok": True, "clicked": True}

        rt2, calls2 = self._runtime_with(handler2)
        rt2.store = self.store
        rerun = asyncio.run(rt2.run_action("pipeFail@v1"))
        self.assertTrue(rerun["ok"])
        self.assertEqual(len(calls2), 3)
        self.assertTrue(rerun["action"]["ok"])
        self.assertEqual(rerun["action"]["completed_steps"], 3)
        rec2 = self.store.get_instance("pipeFail@v1")
        self.assertEqual(rec2["state"], "active")
        self.assertTrue(rec2["runtime"]["last_action"]["result"]["ok"])

    def test_actions_pipeline_skips_none_without_calling_executor(self):
        def handler(ctx):
            return {"ok": True, "type": ctx["action"]["type"]}

        rt, calls = self._runtime_with(handler)
        spec = {
            "name": "pipeNone", "inner": [3, 3, 3],
            "objects": [{"name": "btn", "parts": [{"offset": [0, 1, 0], "block": "stone"}],
                         "click_target": 0}],
            "actions": [
                {"type": "click", "target": "btn"},
                {"type": "none"},
                {"type": "wait", "wait": 0.1},
            ],
        }
        res = asyncio.run(rt.new(spec, origin=[10, 150, 20]))
        act = res["action"]
        self.assertTrue(act["ok"])
        self.assertEqual(act["total_steps"], 3)
        self.assertEqual(act["completed_steps"], 2)
        self.assertEqual([s["type"] for s in act["steps"]], ["click", "none", "wait"])
        self.assertFalse(act["steps"][1]["executed"])
        self.assertEqual([c["action_index"] for c in calls], [1, 3])


class CliRuntimeTests(RuntimeTestBase):
    def setUp(self):
        super().setUp()
        self.spec_path = Path(self.tmp.name) / "spec.json"
        self.spec_path.write_text(json.dumps(BASE_SPEC, ensure_ascii=False), encoding="utf-8")

    def _ns(self, **kw):
        base = {
            "cmd": "env", "out": None, "bedrock_id": None, "env_cmd": None,
            "spec_file": str(self.spec_path), "origin": None, "alt": 150,
            "name": None, "owid": None, "world_id": "w1", "keep": False,
            "dry_run": False, "ref": None,
        }
        base.update(kw)
        return types.SimpleNamespace(**base)

    def test_cli_new_end_list_show_use_save_preset(self):
        out = cmd_env(self._ns(env_cmd="new", origin=[10, 150, 20]), store=self.store, runtime=self.runtime)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], "env.new")
        self.assertEqual(out["data"]["instance"]["id"], "roomA@v1")
        # list / show 别名
        out_l = cmd_env(self._ns(env_cmd="list"), store=self.store, runtime=self.runtime)
        self.assertTrue(out_l["ok"])
        self.assertEqual(out_l["action"], "env.list")
        self.assertEqual([i["id"] for i in out_l["data"]["instances"]], ["roomA@v1"])
        out_s = cmd_env(self._ns(env_cmd="show", ref="roomA@v1"), store=self.store, runtime=self.runtime)
        self.assertTrue(out_s["ok"])
        self.assertEqual(out_s["data"]["instance"]["id"], "roomA@v1")
        # save-preset 从实例反存稀疏预设
        out_sp = cmd_env(
            self._ns(env_cmd="save-preset", ref="roomA@v1", preset_name="roomPreset", include="inner,materials,player"),
            store=self.store, runtime=self.runtime,
        )
        self.assertTrue(out_sp["ok"], out_sp)
        self.assertEqual(out_sp["action"], "env.save-preset")
        self.assertEqual(out_sp["data"]["preset"]["name"], "roomPreset")
        self.assertEqual(set(out_sp["data"]["preset"]["saved_fields"]), {"inner", "materials", "player"})
        self.assertEqual(set(out_sp["data"]["preset"]["spec"].keys()), {"inner", "materials", "player"})
        # end --keep 再 use
        out_end = cmd_env(self._ns(env_cmd="end", ref="roomA@v1", keep=True), store=self.store, runtime=self.runtime)
        self.assertTrue(out_end["ok"], out_end)
        self.assertEqual(out_end["action"], "env.end")
        self.assertEqual(out_end["data"]["status"], "kept")
        out_use = cmd_env(self._ns(env_cmd="use", ref="roomA@v1"), store=self.store, runtime=self.runtime)
        self.assertTrue(out_use["ok"], out_use)
        self.assertEqual(out_use["action"], "env.use")
        self.assertEqual(out_use["data"]["status"], "activated")
        out_del = cmd_env(self._ns(env_cmd="delete", ref="roomA@v1"), store=self.store, runtime=self.runtime)
        self.assertTrue(out_del["ok"], out_del)
        self.assertEqual(out_del["action"], "env.delete")
        self.assertTrue(out_del["data"]["deleted"])

    def test_cli_new_dry_run_needs_no_game(self):
        out = cmd_env(self._ns(env_cmd="new", dry_run=True, origin=[10, 150, 20]), store=self.store)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["data"]["dry_run"])
        self.assertEqual(self.store.list_instances(), [])

    def test_cli_runtime_error_envelope(self):
        out = cmd_env(self._ns(env_cmd="delete", ref="ghost"), store=self.store, runtime=self.runtime)
        self.assertTrue(out["ok"])
        self.assertEqual(out["data"]["status"], "already_deleted")
        out2 = cmd_env(self._ns(env_cmd="use", ref="ghost"), store=self.store, runtime=self.runtime)
        self.assertFalse(out2["ok"])
        self.assertEqual(out2["error"]["kind"], "not_found")

    def test_cli_action_failure_keeps_instance_and_act_reruns(self):
        spec = {
            "name": "clicAct", "inner": [3, 3, 3],
            "objects": [{"name": "btn", "parts": [{"offset": [0, 1, 0], "block": "stone"}],
                         "click_target": 0}],
            "action": {"type": "click", "target": "btn"},
        }
        self.spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        self.response = {"ok": False, "stage": "aim", "error_kind": "action_aim",
                         "error": "瞄准未命中", "hint": "走位"}
        calls = []

        async def executor(ctx):
            calls.append(ctx)
            return dict(self.response)

        rt = EnvRuntime(world=self.world, backend=self.backend, store=self.store,
                        world_id="w1", action_executor=executor)
        out = cmd_env(self._ns(env_cmd="new", origin=[10, 150, 20]), store=self.store, runtime=rt)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"]["kind"], "action_aim")
        self.assertEqual(out["error"]["stage"], "action")
        self.assertEqual(out["error"]["detail"]["instance_id"], "clicAct@v1")
        self.assertEqual(out["error"]["detail"]["action"]["error_kind"], "action_aim")
        self.assertEqual(self.store.get_instance("clicAct@v1")["state"], "active")
        self.response = {"ok": True, "clicked": True}
        out2 = cmd_env(self._ns(env_cmd="act", ref="clicAct@v1"), store=self.store, runtime=rt)
        self.assertTrue(out2["ok"], out2)
        self.assertEqual(out2["action"], "env.act")
        self.assertTrue(out2["data"]["action"]["ok"])
        self.assertEqual(len(calls), 2)


    def test_cli_action_pipeline_failure_detail_and_act_rerun(self):
        spec = {
            "name": "cliPipe", "inner": [3, 3, 3],
            "objects": [{"name": "btn", "parts": [{"offset": [0, 1, 0], "block": "stone"}],
                         "click_target": 0}],
            "actions": [
                {"type": "click", "target": "btn"},
                {"type": "expect_log", "expect_log": ["OPENED"]},
            ],
        }
        self.spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        calls = []

        async def executor(ctx):
            calls.append(ctx)
            if ctx["action"]["type"] == "expect_log":
                return {
                    "ok": False, "stage": "expect-log", "error_kind": "action_expect_log",
                    "error": "没找到 OPENED", "hint": "看日志",
                }
            return {"ok": True, "clicked": True}

        rt = EnvRuntime(world=self.world, backend=self.backend, store=self.store,
                        world_id="w1", action_executor=executor)
        out = cmd_env(self._ns(env_cmd="new", origin=[10, 150, 20]), store=self.store, runtime=rt)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"]["kind"], "action_expect_log")
        self.assertEqual(out["error"]["stage"], "action")
        detail_action = out["error"]["detail"]["action"]
        self.assertEqual(detail_action["failed_step_index"], 2)
        self.assertEqual(detail_action["failed_step"]["type"], "expect_log")
        self.assertEqual(detail_action["completed_steps"], 1)
        self.assertEqual(self.store.get_instance("cliPipe@v1")["state"], "active")
        calls.clear()

        async def executor_ok(ctx):
            calls.append(ctx)
            return {"ok": True, "type": ctx["action"]["type"]}

        rt.action_executor = executor_ok
        out2 = cmd_env(self._ns(env_cmd="act", ref="cliPipe@v1"), store=self.store, runtime=rt)
        self.assertTrue(out2["ok"], out2)
        self.assertEqual(out2["action"], "env.act")
        self.assertEqual(out2["data"]["action"]["total_steps"], 2)
        self.assertEqual([c["action_index"] for c in calls], [1, 2])


if __name__ == "__main__":
    unittest.main(verbosity=2)
