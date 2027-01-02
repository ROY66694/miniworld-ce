# -*- coding: utf-8 -*-
"""内置测试环境预设的离线校验与规划测试。"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MODGEN_DIR = ROOT / "modgen"
if str(MODGEN_DIR) not in sys.path:
    sys.path.insert(0, str(MODGEN_DIR))

from mwce_testenv.builtin_presets import BUILTIN_PRESETS, builtin_preset_names, builtin_presets  # noqa: E402
from mwce_testenv.planner import plan_env  # noqa: E402
from mwce_testenv.spec import EnvSpec  # noqa: E402
from mwce_testenv.store import PRESET_FIELDS  # noqa: E402
from mwce_testenv.version import PRESET_SCHEMA  # noqa: E402


class BuiltinPresetTests(unittest.TestCase):
    def test_records_shape_and_deep_copy(self):
        self.assertEqual(builtin_preset_names(),
                         ["action_pipeline", "click_block", "empty_room", "mob_cage"])
        self.assertIn("actions", PRESET_FIELDS)
        for name, rec in BUILTIN_PRESETS.items():
            self.assertEqual(rec["schema"], PRESET_SCHEMA)
            self.assertEqual(rec["name"], name)
            self.assertEqual(rec["source"], "builtin")
            self.assertEqual(rec["revision"], 1)
            self.assertTrue(rec["title"])
            self.assertTrue(rec["description"])
            self.assertEqual(set(rec["saved_fields"]) | set(rec["unspecified"]), set(PRESET_FIELDS))
            self.assertFalse(set(rec["saved_fields"]) & set(rec["unspecified"]))
            self.assertEqual(set(rec["saved_fields"]), set(rec["spec"]))
        clone = builtin_presets()
        clone["empty_room"]["spec"]["inner"][0] = 99
        self.assertEqual(BUILTIN_PRESETS["empty_room"]["spec"]["inner"][0], 5)

    def test_each_builtin_validates_and_plans(self):
        expected_inner = {
            "empty_room": (5, 4, 5),
            "click_block": (3, 3, 3),
            "mob_cage": (5, 4, 5),
            "action_pipeline": (3, 3, 3),
        }
        for name, rec in BUILTIN_PRESETS.items():
            with self.subTest(name=name):
                spec = EnvSpec.from_dict(copy.deepcopy(rec["spec"]))
                rep = spec.validate()
                self.assertTrue(rep.ok, rep.to_dict())
                self.assertEqual(rep.experimental, [])
                plan = plan_env(spec, [10, 150, 20])
                self.assertEqual((plan.frame.inner.x, plan.frame.inner.y, plan.frame.inner.z), expected_inner[name])
                self.assertTrue(plan.build_ops)
                self.assertTrue(plan.clear_ops)
        # 关键内容：click_block 自动点击命名对象；mob_cage 生成围笼鸡；action_pipeline 四步流水线
        click_plan = plan_env(EnvSpec.from_dict(copy.deepcopy(BUILTIN_PRESETS["click_block"]["spec"])), [10, 150, 20])
        self.assertEqual(click_plan.objects[0].name, "target_block")
        self.assertEqual(click_plan.state_plan["action"]["status"], "resolved")
        mob_plan = plan_env(EnvSpec.from_dict(copy.deepcopy(BUILTIN_PRESETS["mob_cage"]["spec"])), [10, 150, 20])
        ent = mob_plan.entities[0]
        self.assertEqual(ent.mob_id, 3400)
        self.assertTrue(ent.sealed)
        self.assertEqual(len(ent.cage_cells), 6)
        pipe_plan = plan_env(EnvSpec.from_dict(copy.deepcopy(BUILTIN_PRESETS["action_pipeline"]["spec"])), [10, 150, 20])
        aps = pipe_plan.state_plan["actions"]
        self.assertEqual([a["type"] for a in aps], ["wait", "click", "wait", "shot"])
        self.assertEqual(aps[1]["status"], "resolved")
        self.assertEqual(aps[3]["tag"], "action_pipeline")
        # 内置预设稀疏模板：未保存字段不进入 spec
        self.assertNotIn("entities", BUILTIN_PRESETS["empty_room"]["spec"])
        self.assertIn("entities", BUILTIN_PRESETS["empty_room"]["unspecified"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
