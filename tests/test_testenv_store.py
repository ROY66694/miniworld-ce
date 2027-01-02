# -*- coding: utf-8 -*-
"""测试环境 v0 存储离线单测：实例/快照版本化与不可变、歧义引用、预设稀疏模板/覆盖/歧义。

    python tests/test_testenv_store.py -v
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MODGEN_DIR = ROOT / "modgen"
if str(MODGEN_DIR) not in sys.path:
    sys.path.insert(0, str(MODGEN_DIR))

from mwce_testenv import EnvSpec, EnvStore, TestEnvError, plan_env  # noqa: E402


BASE_SPEC = {
    "name": "roomA",
    "inner": [3, 3, 3],
    "materials": {"floor": "stone", "walls": "stone", "ceiling": "stone"},
    "player": {"pos": "center"},
    "objects": [{"name": "special_menu", "parts": [
        {"offset": [0, 0, 0], "block": "stone"},
        {"offset": [0, 0, 1], "block": 104},
    ], "click_target": 1}],
    "action": {"type": "click", "target": "special_menu"},
}


class StoreInstanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = EnvStore(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_list_versions_and_refs(self):
        rec1 = self.store.create_instance(BASE_SPEC, [10, 150, 20], world_id="w1", owid=123, baseline={"mem": "x"})
        self.assertEqual(rec1["id"], "roomA@v1")
        self.assertEqual(rec1["state"], "active")
        self.assertEqual(rec1["version"], 1)
        self.assertEqual(rec1["world_id"], "w1")
        self.assertEqual(rec1["owid"], 123)
        self.assertEqual(rec1["origin"], [10, 150, 20])
        self.assertEqual(len(rec1["blocks"]), 98 + 2)
        self.assertEqual(rec1["clear_range"]["count"], 125)
        self.assertEqual(rec1["blocks"][0]["role"], "floor")
        self.assertEqual(rec1["spec"]["inner"], {"x": 3, "y": 3, "z": 3})
        self.assertTrue(rec1["immutable"] is False)
        # 同名第二版
        rec2 = self.store.create_instance(BASE_SPEC, [30, 150, 20])
        self.assertEqual(rec2["id"], "roomA@v2")
        rec3 = self.store.create_instance({**BASE_SPEC, "name": "roomB"}, [50, 150, 20])
        self.assertEqual(rec3["id"], "roomB@v1")
        # 精确 id 和唯一简称
        self.assertEqual(self.store.get_instance("roomA@v1")["id"], "roomA@v1")
        self.assertEqual(self.store.get_instance("roomB")["id"], "roomB@v1")
        # 多版本简称必须报歧义
        with self.assertRaises(TestEnvError) as cm:
            self.store.get_instance("roomA")
        self.assertEqual(cm.exception.kind, "ambiguous_instance")
        self.assertEqual(cm.exception.detail["candidates"], ["roomA@v1", "roomA@v2"])
        self.assertIsNone(self.store.get_instance("nope"))
        self.assertEqual([r["id"] for r in self.store.list_instances()], ["roomA@v1", "roomA@v2", "roomB@v1"])
        # 重启加载
        store2 = EnvStore(self.tmp.name)
        self.assertEqual(store2.get_instance("roomB@v1")["id"], "roomB@v1")
        self.assertEqual(store2.list_instances(state="kept"), [])

    def test_prebuilt_plan_and_custom_name(self):
        spec = EnvSpec.from_dict({**BASE_SPEC, "name": "ignored"})
        plan = plan_env(spec, [0, 64, 0])
        rec = self.store.create_instance(spec, [0, 64, 0], plan=plan, name="custom")
        self.assertEqual(rec["id"], "custom@v1")
        self.assertEqual(rec["name"], "custom")
        self.assertEqual(rec["spec"]["name"], "custom")
        self.assertEqual(rec["summary"]["objects"][0]["name"], "special_menu")
        self.assertEqual(rec["player"]["station_world"], [1, 65, 1])

    def test_freeze_and_immutability_and_delete(self):
        rec = self.store.create_instance(BASE_SPEC, [10, 150, 20])
        frozen = self.store.freeze_instance("roomA@v1")
        self.assertEqual(frozen["state"], "kept")
        self.assertTrue(frozen["immutable"])
        self.assertIn("kept_at", frozen)
        # 再次 freeze 幂等
        self.assertEqual(self.store.freeze_instance("roomA@v1")["kept_at"], frozen["kept_at"])
        # 快照不可修改
        bad = dict(frozen)
        bad["runtime"] = {"x": 1}
        with self.assertRaises(TestEnvError) as cm:
            self.store.update_instance(bad)
        self.assertEqual(cm.exception.kind, "snapshot_immutable")
        # 新版本不受旧快照影响
        rec2 = self.store.create_instance(BASE_SPEC, [20, 150, 20])
        self.assertEqual(rec2["id"], "roomA@v2")
        self.assertEqual(rec2["state"], "active")
        # 删除
        deleted = self.store.delete_instance("roomA@v1")
        self.assertEqual(deleted["id"], "roomA@v1")
        self.assertIsNone(self.store.delete_instance("roomA@v1"))
        self.assertEqual([r["id"] for r in self.store.list_instances()], ["roomA@v2"])
        with self.assertRaises(TestEnvError) as cm:
            self.store.freeze_instance("missing")
        self.assertEqual(cm.exception.kind, "not_found")

    def test_active_update_and_cleanup_log(self):
        rec = self.store.create_instance(BASE_SPEC, [10, 150, 20])
        rec["runtime"] = {"phase": "built"}
        updated = self.store.update_instance(rec)
        self.assertEqual(updated["runtime"]["phase"], "built")
        self.assertEqual(self.store.get_instance("roomA@v1")["runtime"]["phase"], "built")
        self.store.append_cleanup({"instance": "roomA@v1", "range": [1, 2, 3], "mode": "end"})
        self.store.append_cleanup({"instance": "roomA@v1", "mode": "delete"})
        logs = self.store.list_cleanup()
        self.assertEqual(len(logs), 2)
        self.assertEqual(logs[-1]["mode"], "delete")
        self.assertIn("ts_text", logs[0])
        self.assertEqual(len(self.store.list_cleanup(limit=1)), 1)

    def test_corrupt_store_raises(self):
        self.store.instances_path.parent.mkdir(parents=True, exist_ok=True)
        self.store.instances_path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(TestEnvError) as cm:
            self.store.list_instances()
        self.assertEqual(cm.exception.kind, "store_corrupt")


class StorePresetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = EnvStore(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_preset_include_sparse_and_instantiate(self):
        rec = self.store.save_preset("click_base", BASE_SPEC, include="inner, objects, action")
        self.assertEqual(rec["revision"], 1)
        self.assertEqual(rec["saved_fields"], ["inner", "objects", "action"])
        self.assertEqual(rec["unspecified"], [f for f in rec["unspecified"] if f not in ("inner", "objects", "action")])
        self.assertEqual(set(rec["spec"].keys()), {"inner", "objects", "action"})
        spec = self.store.instantiate_preset("click_base")
        self.assertEqual(spec.name, "env")  # name 未保存 → 系统默认
        self.assertEqual(spec.inner.to_dict(), {"x": 3, "y": 3, "z": 3})
        self.assertEqual(len(spec.objects), 1)
        self.assertEqual(spec.action.target, "special_menu")
        # 覆盖参数：数组整体替换
        spec2 = self.store.instantiate_preset("click_base", {
            "inner": [4, 3, 4],
            "objects": [{"name": "btn2", "block": "stone"}],
            "action": {"type": "click", "target": "btn2"},
        })
        self.assertEqual(spec2.inner.to_dict(), {"x": 4, "y": 3, "z": 4})
        self.assertEqual([o.name for o in spec2.objects], ["btn2"])
        self.assertEqual(spec2.name, "env")
        # 未覆盖的数组保持预设内容
        spec3 = self.store.instantiate_preset("click_base", {"inner": [5, 3, 5]})
        self.assertEqual([o.name for o in spec3.objects], ["special_menu"])

    def test_save_preset_exclude_and_revision(self):
        rec1 = self.store.save_preset("p", BASE_SPEC, exclude=["time", "weather", "name"])
        self.assertNotIn("time", rec1["spec"])
        self.assertNotIn("name", rec1["spec"])
        self.assertIn("inner", rec1["spec"])
        self.assertIn("time", rec1["unspecified"])
        rec2 = self.store.save_preset("p", {**BASE_SPEC, "inner": [4, 4, 4]}, exclude=["action"])
        self.assertEqual(rec2["revision"], 2)
        spec = self.store.instantiate_preset("p")
        self.assertEqual(spec.inner.to_dict(), {"x": 4, "y": 4, "z": 4})
        self.assertIsNone(spec.action)
        # 预设列表
        names = [p["name"] for p in self.store.list_presets()]
        self.assertEqual(names, ["p"])
        # 删除
        self.assertTrue(self.store.delete_preset("p"))
        self.assertFalse(self.store.delete_preset("p"))
        with self.assertRaises(TestEnvError) as cm:
            self.store.instantiate_preset("p")
        self.assertEqual(cm.exception.kind, "preset_not_found")

    def test_preset_conflicts_and_missing_inner(self):
        with self.assertRaises(TestEnvError) as cm:
            self.store.save_preset("x", BASE_SPEC, include=["inner"], exclude=["action"])
        self.assertEqual(cm.exception.kind, "conflict")
        with self.assertRaises(TestEnvError) as cm:
            self.store.save_preset("x", BASE_SPEC, include=["unknown_field"])
        self.assertEqual(cm.exception.kind, "unsupported_field")
        with self.assertRaises(TestEnvError) as cm:
            self.store.save_preset("x", {**BASE_SPEC, "action": {"type": "click", "target": "ghost"}})
        self.assertEqual(cm.exception.kind, "validation_failed")
        # 不保存 inner 的预设实例化时必须补
        self.store.save_preset("no_inner", BASE_SPEC, exclude=["inner"])
        with self.assertRaises(TestEnvError) as cm:
            self.store.instantiate_preset("no_inner")
        self.assertEqual(cm.exception.kind, "missing_required")
        spec = self.store.instantiate_preset("no_inner", {"inner": [2, 3, 2]})
        self.assertEqual(spec.inner.to_dict(), {"x": 2, "y": 3, "z": 2})
        # 非法预设名
        for bad in ("", "a b", "a/b", "x" * 60):
            with self.assertRaises(TestEnvError):
                self.store.save_preset(bad, BASE_SPEC)
        # 实例化后校验失败（override 把 click 目标换没了）
        self.store.save_preset("click_only", BASE_SPEC, include=["inner", "action"])
        with self.assertRaises(TestEnvError) as cm:
            self.store.instantiate_preset("click_only", {"inner": [2, 3, 2]})
        self.assertEqual(cm.exception.kind, "validation_failed")

    def test_preset_dict_override_merges_and_builtin_visibility(self):
        self.store.save_preset("p", BASE_SPEC, include=["inner", "materials", "player"])
        spec = self.store.instantiate_preset("p", {
            "inner": [2, 3, 2],
            "materials": {"floor": "bedrock"},  # 没被覆盖的 walls/ceiling 仍从预设继承
            "player": {"yaw": 45},  # 递归合并保留预设的 pos
        })
        self.assertEqual(spec.materials.floor, "bedrock")
        self.assertEqual(spec.materials.walls, "stone")
        self.assertEqual(spec.player.yaw, 45)
        self.assertEqual(spec.player.pos, "center")
        builtin = {"builtin_small": {"name": "builtin_small", "revision": 1, "saved_fields": ["inner"], "unspecified": [], "spec": {"inner": {"x": 1, "y": 3, "z": 1}}}}
        items = self.store.list_presets(include_builtin=builtin)
        self.assertEqual({(x["name"], x["source"]) for x in items}, {("p", "user"), ("builtin_small", "builtin")})
        sp = self.store.instantiate_preset("builtin_small", include_builtin=builtin)
        self.assertEqual(sp.inner.to_dict(), {"x": 1, "y": 3, "z": 1})
        # 同名用户预设优先
        self.store.save_preset("builtin_small", BASE_SPEC, include=["inner"])
        items2 = self.store.list_presets(include_builtin=builtin)
        match = [x for x in items2 if x["name"] == "builtin_small"]
        self.assertEqual(len(match), 1)
        self.assertEqual(match[0]["source"], "user")

    def test_env_var_default_dir(self):
        import mwce_testenv.store as store_mod
        old = os.environ.get("MWCE_TESTENV_DIR")
        try:
            os.environ["MWCE_TESTENV_DIR"] = self.tmp.name
            self.assertEqual(store_mod.default_testenv_dir(), Path(self.tmp.name).resolve())
            os.environ.pop("MWCE_TESTENV_DIR", None)
            self.assertNotEqual(store_mod.default_testenv_dir(), Path(self.tmp.name).resolve())
        finally:
            if old is not None:
                os.environ["MWCE_TESTENV_DIR"] = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
