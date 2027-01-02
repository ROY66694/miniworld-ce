# -*- coding: utf-8 -*-
"""测试环境真实后端离线单测：GameSessionBackend 的 UGC 文本解析、状态应用与还原、姿态标记。

    python tests/test_testenv_backend.py -v
"""
from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MODGEN_DIR = ROOT / "modgen"
if str(MODGEN_DIR) not in sys.path:
    sys.path.insert(0, str(MODGEN_DIR))

from mwce_testenv import EnvSpec, GameSessionBackend, TestEnvError, extract_ugc_text  # noqa: E402


class FakeLua:
    def __init__(self, responder=None):
        self.calls = []
        self.responder = responder or (lambda name, code: "OK")
        self.raise_exc = None

    async def ugc(self, code, name=None):
        self.calls.append((name, code))
        if self.raise_exc is not None:
            raise self.raise_exc
        return self.responder(name, code)


class FakeInput:
    def __init__(self, fail=False):
        self.released = 0
        self.fail = fail

    async def cursor_release(self):
        self.released += 1
        if self.fail:
            raise RuntimeError("cursor release blocked")
        return {"ok": True}


class FakeSession:
    def __init__(self, responder=None):
        self.lua = FakeLua(responder)
        self.input = FakeInput()


def _backend(responder=None):
    session = FakeSession(responder)
    return GameSessionBackend(session), session


class ParseTests(unittest.TestCase):
    def test_extract_ugc_text_variants(self):
        self.assertEqual(extract_ugc_text("abc"), "abc")
        self.assertEqual(extract_ugc_text({"returns": ["a", None, 3]}), "a\n\n3")
        self.assertEqual(extract_ugc_text({"returns": "OK|x"}), "OK|x")
        self.assertEqual(extract_ugc_text({"result": {"text": "hi"}}), "hi")
        self.assertEqual(extract_ugc_text(["a", "b"]), "a\nb")
        self.assertEqual(extract_ugc_text(None), "")
        self.assertEqual(extract_ugc_text(123), "123")


class BasicBackendTests(unittest.TestCase):
    def test_read_player_pos_and_errors(self):
        be, session = _backend(lambda name, code: {"returns": ["OK|10.5|20|30.25"]})
        pos = asyncio.run(be.read_player_pos())
        self.assertEqual(pos, [10.5, 20, 30.25])
        self.assertEqual(session.lua.calls[-1][0], "mwce_env_player_pos")

        be2, _ = _backend(lambda name, code: "ERR:no_uin")
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(be2.read_player_pos())
        self.assertEqual(cm.exception.kind, "player_pos_unavailable")

        be3, _ = _backend(lambda name, code: "OK|abc|def|ghi")
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(be3.read_player_pos())
        self.assertEqual(cm.exception.kind, "player_pos_unavailable")

    def test_world_identity_ok_and_fail(self):
        be, _ = _backend(lambda name, code: "OK|world-123")
        ident = asyncio.run(be.world_identity())
        self.assertTrue(ident["ok"])
        self.assertEqual(ident["world_id"], "world-123")
        self.assertEqual(ident["warnings"], [])

        be2, _ = _backend(lambda name, code: "ERR:nil_id")
        ident2 = asyncio.run(be2.world_identity())
        self.assertFalse(ident2["ok"])
        self.assertIsNone(ident2["world_id"])
        self.assertTrue(ident2["warnings"])

    def test_teleport_player_ok_and_fail(self):
        be, session = _backend(lambda name, code: "OK|11|151|21")
        res = asyncio.run(be.teleport_player([11, 151, 21]))
        self.assertTrue(res["ok"])
        self.assertEqual(res["requested"], [11, 151, 21])
        self.assertEqual(res["actual"], [11, 151, 21])
        self.assertTrue(res["readback"])
        code = session.lua.calls[-1][1]
        self.assertIn("Actor:SetPosition(u, 11, 151, 21)", code)

        be2, _ = _backend(lambda name, code: "ERR:set_failed:blocked")
        res2 = asyncio.run(be2.teleport_player([1.5, 2, 3]))
        self.assertFalse(res2["ok"])
        self.assertIn("set_failed", res2["detail"])

        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(be.teleport_player([1, 2]))
        self.assertEqual(cm.exception.kind, "invalid_param")


    def test_spawn_creature_ok_and_failure(self):
        be, session = _backend(lambda name, code: "OK|9001:10,151,20:true|9002:10.5,151.5,20.5:true")
        res = asyncio.run(be.spawn_creature([10, 151, 20], 3400, 2))
        self.assertTrue(res["ok"])
        self.assertEqual(res["objids"], [9001, 9002])
        self.assertEqual(res["positions"], [[10, 151, 20], [10.5, 151.5, 20.5]])
        self.assertEqual(res["alive"], [True, True])
        self.assertEqual(session.lua.calls[-1][0], "mwce_env_spawn_creature")
        self.assertIn("World:SpawnCreature(10,151,20,3400,2,true)", session.lua.calls[-1][1])

        be2, _ = _backend(lambda name, code: "ERR:spawn_failed:bad_pos")
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(be2.spawn_creature([0, 0, 0], 3400))
        self.assertEqual(cm.exception.kind, "entity_spawn_failed")
        self.assertIn("spawn_failed", cm.exception.message)

        be3, _ = _backend(lambda name, code: "OK|")
        res3 = asyncio.run(be3.spawn_creature([0, 0, 0], 3400))
        self.assertFalse(res3["ok"])
        self.assertEqual(res3["objids"], [])

    def test_despawn_creatures_ok_and_failure(self):
        be, session = _backend(lambda name, code: "OK|9001:despawned|9002:absent")
        res = asyncio.run(be.despawn_creatures([9001, 9002, 9001]))
        self.assertTrue(res["ok"])
        self.assertEqual([i["status"] for i in res["items"]], ["despawned", "absent"])
        self.assertEqual(session.lua.calls[-1][0], "mwce_env_despawn_creatures")
        code = session.lua.calls[-1][1]
        self.assertIn("local ids = {9001,9002}", code)
        self.assertIn("World:DespawnActor(id)", code)

        be2, _ = _backend(lambda name, code: "OK|9001:failed")
        res2 = asyncio.run(be2.despawn_creatures([9001]))
        self.assertFalse(res2["ok"])
        self.assertTrue(res2["warnings"])

        be3, _ = _backend(lambda name, code: "ERR:ugc_down")
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(be3.despawn_creatures([9001]))
        self.assertEqual(cm.exception.kind, "entity_cleanup_failed")

    def test_list_creatures_in_area_ok_and_failure(self):
        be, session = _backend(lambda name, code: "OK|9001,9002,9001")
        res = asyncio.run(be.list_creatures_in_area({"min": [10, 150, 20], "max": [12, 153, 22]}))
        self.assertTrue(res["ok"])
        self.assertEqual(res["objids"], [9001, 9002])
        self.assertEqual(session.lua.calls[-1][0], "mwce_env_list_creatures_in_area")
        code = session.lua.calls[-1][1]
        self.assertIn("Area:GetAllCreaturesInAreaRange", code)
        self.assertIn("{x=10,y=150,z=20}", code)
        self.assertIn("{x=12,y=153,z=22}", code)

        be2, _ = _backend(lambda name, code: "ERR:area_query_failed:down")
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(be2.list_creatures_in_area({"min": [0, 0, 0], "max": [1, 1, 1]}))
        self.assertEqual(cm.exception.kind, "area_creature_query_failed")

        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(be.list_creatures_in_area({"min": [0, 0], "max": [1, 1, 1]}))
        self.assertEqual(cm.exception.kind, "invalid_param")

    def test_creature_status_ok_and_failure(self):
        be, session = _backend(lambda name, code: "OK|9001:alive|9002:absent")
        res = asyncio.run(be.creature_status([9001, 9002, 9001]))
        self.assertTrue(res["ok"])
        self.assertEqual(res["alive_ids"], [9001])
        self.assertEqual(res["absent_ids"], [9002])
        self.assertEqual([i["alive"] for i in res["items"]], [True, False])
        self.assertEqual(session.lua.calls[-1][0], "mwce_env_creature_status")
        self.assertIn("Actor:IsExist(id)", session.lua.calls[-1][1])

        be2, _ = _backend(lambda name, code: "ERR:ugc_down")
        with self.assertRaises(TestEnvError) as cm:
            asyncio.run(be2.creature_status([9001]))
        self.assertEqual(cm.exception.kind, "creature_status_failed")

        res3 = asyncio.run(be.creature_status([]))
        self.assertTrue(res3["ok"])
        self.assertEqual(res3["items"], [])


class BaselineStateTests(unittest.TestCase):
    def _responder(self, name, code):
        if name.endswith("world_id"):
            return "OK|w1"
        if name.endswith("player_pos"):
            return "OK|100|70|200"
        if name.endswith("baseline"):
            return "OK|hours=8|group=3|weather=2|mob=true"
        if name.endswith("set_time"):
            return "OK|now=12"
        if name.endswith("freeze_time"):
            return "OK"
        if name.endswith("set_weather"):
            return "OK|g=3|old=2|ok=true|now=3"
        if name.endswith("lock_mobs"):
            return "OK|ok=true|groups=2|zeroed=5"
        if name.endswith("apply_lighting_1") or name.endswith("apply_lighting_2"):
            return "OK|set=27|already=0|failed=0|total=27"
        if name.endswith("verify_lighting_1") or name.endswith("verify_lighting_2"):
            return "OK|n=27|min=12|max=12"
        if name.endswith("restore_lighting"):
            return "OK|restored=0|failed=0|none=true"
        if name.endswith("restore_time"):
            return "OK"
        if name.endswith("restore_weather"):
            return "OK|now=2"
        if name.endswith("restore_mobs"):
            return "OK"
        if name.endswith("restore_time_speed"):
            return "OK"
        return "OK"

    def test_capture_baseline_parses_fields(self):
        be, session = _backend(self._responder)
        baseline = asyncio.run(be.capture_baseline({"spec": {}}))
        self.assertEqual(baseline["player_pos"], [100, 70, 200])
        self.assertEqual(baseline["world_id"], "w1")
        self.assertEqual(baseline["time"], {"hour": 8})
        self.assertEqual(baseline["weather"], {"group": 3, "id": 2})
        self.assertTrue(baseline["moblock"]["backed_up"])
        self.assertEqual(baseline["warnings"], [])
        names = [c[0] for c in session.lua.calls]
        self.assertIn("mwce_env_player_pos", names)
        self.assertIn("mwce_env_baseline", names)
        baseline_code = dict(session.lua.calls)["mwce_env_baseline"]
        self.assertIn("_G.__MWCE_ENV_MOB_BACKUP", baseline_code)
        self.assertIn("GetBiomeGroup(100,200)", baseline_code)

    def test_capture_baseline_without_player_and_mob_backup(self):
        def responder(name, code):
            if name.endswith("world_id"):
                return "OK|w1"
            if name.endswith("player_pos"):
                return "ERR:no_uin"
            if name.endswith("baseline"):
                return "OK|hours=ERR|group=ERR|weather=ERR|mob=false"
            return "OK"

        be, _ = _backend(responder)
        baseline = asyncio.run(be.capture_baseline({}))
        self.assertIsNone(baseline["player_pos"])
        self.assertFalse(baseline["moblock"]["backed_up"])
        self.assertIsNone(baseline["time"])
        self.assertIsNone(baseline["weather"])
        # 玩家位置失败 + 时间/天气/刷怪读取失败都有 warning
        self.assertGreaterEqual(len(baseline["warnings"]), 4)

    def test_apply_state_applies_lighting_and_verifies(self):
        be, session = _backend(self._responder)
        spec = EnvSpec.from_dict({
            "name": "envA", "inner": [3, 3, 3],
            "time": {"hour": 12, "freeze": True},
            "weather": 3,
            "moblock": True,
            "lighting": {"mode": "auto"},
        })
        state_plan = {"lighting": {"room_world": {"min": [10, 151, 20], "max": [12, 153, 22]}}}
        res = asyncio.run(be.apply_state(state_plan, spec))
        self.assertEqual(res["status"], "applied")
        items = res["items"]
        self.assertEqual(items["time.hour"]["status"], "applied")
        self.assertEqual(items["time.hour"]["now"], 12)
        self.assertEqual(items["time.freeze"]["status"], "applied_best_effort")
        self.assertEqual(items["weather"]["status"], "applied")
        self.assertEqual(items["weather"]["group"], 3)
        self.assertEqual(items["weather"]["now"], 3)
        self.assertEqual(items["moblock"]["status"], "applied")
        self.assertEqual(items["moblock"]["zeroed"], 5)
        self.assertEqual(items["lighting"]["status"], "applied")
        self.assertEqual(items["lighting"]["target_level"], 12)
        self.assertEqual(items["lighting"]["cells"], 27)
        self.assertEqual(items["lighting"]["readback"]["min"], 12)
        self.assertEqual(items["lighting"]["readback"]["verified"], True)
        self.assertTrue(any("SetTimeVanishingSpeed(0)" in w for w in res["warnings"]))
        self.assertFalse(any("光照" in w for w in res["warnings"]))
        names = [c[0] for c in session.lua.calls]
        self.assertEqual(names, [
            "mwce_env_set_time", "mwce_env_freeze_time", "mwce_env_set_weather", "mwce_env_lock_mobs",
            "mwce_env_apply_lighting_1", "mwce_env_verify_lighting_1",
        ])
        lock_code = dict(session.lua.calls)["mwce_env_lock_mobs"]
        self.assertIn("it.weight = 0", lock_code)
        self.assertIn("SetWorldCreateMobRule(cur)", lock_code)
        light_code = dict(session.lua.calls)["mwce_env_apply_lighting_1"]
        self.assertIn("_G.__MWCE_ENV_LIGHT_BACKUP", light_code)
        self.assertIn("SetLightByPos(x,y,z,12)", light_code)
        light_verify = dict(session.lua.calls)["mwce_env_verify_lighting_1"]
        self.assertIn("GetLightByPos(x,y,z)", light_verify)

    def test_apply_state_lighting_missing_room_world(self):
        be, _ = _backend(self._responder)
        spec = EnvSpec.from_dict({"name": "envL", "inner": [3, 3, 3], "moblock": False, "lighting": {"mode": "auto"}})
        res = asyncio.run(be.apply_state({}, spec))
        self.assertEqual(res["items"]["lighting"]["status"], "failed")
        self.assertEqual(res["items"]["lighting"]["reason"], "missing_room_world")
        self.assertEqual(res["status"], "not_applied")
        self.assertTrue(any("房间光照未应用" in w for w in res["warnings"]))

    def test_apply_state_noop_cases_and_moblock_no_backup(self):
        be, session = _backend(lambda name, code: "ERR:no_backup" if name.endswith("lock_mobs") else "OK")
        spec = EnvSpec.from_dict({"name": "envB", "inner": [3, 3, 3], "moblock": True, "lighting": {"mode": "off"}})
        res = asyncio.run(be.apply_state({}, spec))
        self.assertEqual(res["items"]["lighting"]["status"], "noop")
        self.assertEqual(res["items"]["moblock"]["status"], "not_applied")
        self.assertEqual(res["items"]["moblock"]["reason"], "no_backup")
        self.assertEqual(res["status"], "not_applied")
        self.assertTrue(any("未主动锁刷怪" in w for w in res["warnings"]))

        be2, session2 = _backend(self._responder)
        spec2 = EnvSpec.from_dict({"name": "envC", "inner": [3, 3, 3], "moblock": False, "lighting": {"mode": "off"}})
        res2 = asyncio.run(be2.apply_state({}, spec2))
        self.assertEqual(res2["items"]["moblock"]["status"], "noop")
        self.assertEqual(res2["items"]["lighting"]["status"], "noop")
        self.assertEqual(res2["status"], "noop")
        self.assertEqual(session2.lua.calls, [])

    def test_apply_state_time_readback_mismatch(self):
        be, _ = _backend(lambda name, code: "OK|now=15" if name.endswith("set_time") else "OK")
        spec = EnvSpec.from_dict({"name": "envD", "inner": [3, 3, 3], "time": {"hour": 12}, "moblock": False, "lighting": {"mode": "off"}})
        res = asyncio.run(be.apply_state({}, spec))
        self.assertEqual(res["items"]["time.hour"]["status"], "failed")
        self.assertEqual(res["status"], "not_applied")
        self.assertTrue(any("回读为 15" in w for w in res["warnings"]))

    def test_restore_baseline_restores_fields_and_time_speed(self):
        be, session = _backend(self._responder)
        baseline = {
            "time": {"hour": 8},
            "weather": {"group": 3, "id": 2},
            "moblock": {"backed_up": True},
        }
        ctx = {"state": {"items": {"time.freeze": {"status": "applied_best_effort"}}}}
        res = asyncio.run(be.restore_baseline(baseline, ctx))
        self.assertEqual(res["status"], "applied")
        self.assertEqual(res["items"]["time.hour"]["status"], "applied")
        self.assertEqual(res["items"]["weather"]["status"], "applied")
        self.assertEqual(res["items"]["moblock"]["status"], "applied")
        self.assertEqual(res["items"]["time.freeze"]["status"], "applied_best_effort")
        self.assertEqual(res["items"]["lighting"]["status"], "skipped")
        names = [c[0] for c in session.lua.calls]
        self.assertEqual(names, [
            "mwce_env_restore_time", "mwce_env_restore_weather",
            "mwce_env_restore_mobs", "mwce_env_restore_time_speed", "mwce_env_restore_lighting",
        ])
        self.assertTrue(any("默认值未验证" in w for w in res["warnings"]))

    def test_restore_baseline_skips_time_speed_when_not_frozen(self):
        be, session = _backend(self._responder)
        baseline = {"time": {"hour": 8}, "weather": {"group": 3, "id": 2}, "moblock": {"backed_up": False}}
        res = asyncio.run(be.restore_baseline(baseline, {"state": {"items": {"time.freeze": {"status": "skipped"}}}}))
        self.assertEqual(res["status"], "applied")
        self.assertEqual(res["items"]["time.freeze"]["status"], "skipped")
        self.assertEqual(res["items"]["moblock"]["status"], "skipped")
        names = [c[0] for c in session.lua.calls]
        self.assertNotIn("mwce_env_restore_mobs", names)
        self.assertNotIn("mwce_env_restore_time_speed", names)


class PoseTests(unittest.TestCase):
    def test_apply_pose_cursor_and_pending_angles(self):
        be, session = _backend()
        res = asyncio.run(be.apply_player_pose({
            "player": {"input_mode": "cursor", "yaw": 90, "pitch": -15, "look_at_world": [1, 2, 3]},
        }))
        self.assertEqual(res["status"], "partial")
        self.assertEqual(res["items"]["input_mode"]["status"], "applied")
        self.assertEqual(session.input.released, 1)
        self.assertEqual(res["items"]["yaw"]["status"], "pending_real_game")
        self.assertEqual(res["items"]["pitch"]["status"], "pending_real_game")
        self.assertEqual(res["items"]["look_at"]["status"], "pending_real_game")
        self.assertTrue(any("玩家朝向(yaw,pitch,look_at)" in w for w in res["warnings"]))

    def test_apply_pose_cursor_input_failure(self):
        be, session = _backend()
        session.input.fail = True
        res = asyncio.run(be.apply_player_pose({"player": {"input_mode": "cursor"}}))
        self.assertEqual(res["items"]["input_mode"]["status"], "failed")
        self.assertTrue(any("切换光标态失败" in w for w in res["warnings"]))

    def test_apply_pose_crosshair_assumed(self):
        be, session = _backend()
        res = asyncio.run(be.apply_player_pose({"player": {"input_mode": "crosshair"}}))
        self.assertEqual(res["items"]["input_mode"]["status"], "assumed")
        self.assertEqual(res["warnings"], [])
        self.assertEqual(session.input.released, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
