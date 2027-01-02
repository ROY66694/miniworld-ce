# -*- coding: utf-8 -*-
"""use_item 结果校验单测（消耗数量 + 新生成生物差集 + verify 开关）。

    python tests/test_testenv_use_item_verify.py -v
"""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MODGEN_DIR = ROOT / "modgen"
if str(MODGEN_DIR) not in sys.path:
    sys.path.insert(0, str(MODGEN_DIR))


def _load_modgen():
    mcp = types.ModuleType("mcp")
    mcp.ClientSession = object
    client = types.ModuleType("mcp.client")
    sh = types.ModuleType("mcp.client.streamable_http")
    sh.streamablehttp_client = object
    saved = {k: sys.modules.get(k) for k in ("mcp", "mcp.client", "mcp.client.streamable_http")}
    sys.modules["mcp"] = mcp
    sys.modules["mcp.client"] = client
    sys.modules["mcp.client.streamable_http"] = sh
    try:
        spec = importlib.util.spec_from_file_location("modgen_under_test_use_item", MODGEN_DIR / "modgen.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


OUTER = {"min": [0, 0, 0], "max": [5, 5, 5]}


class FakeBridge:
    def __init__(self, counts, area_before="", area_after="", give_detail="ADD ok=true ret=1",
                 place_detail="PLACE ok=false err=no_empty_shortcut_slot"):
        self.counts = list(counts)
        self.area_before = area_before
        self.area_after = area_after
        self.give_detail = give_detail
        self.place_detail = place_detail
        self.calls = []
        self._area_i = 0

    async def ugc(self, code, name="lua_ugc"):
        self.calls.append((name, code))
        if name == "env_use_item_give":
            return {"returns": [self.give_detail]}
        if name == "env_use_item_place":
            return {"returns": [self.place_detail]}
        if name == "env_use_item_count":
            val = self.counts.pop(0)
            if isinstance(val, int):
                return {"returns": ["CNT ok=true num=%d" % val]}
            return {"returns": [str(val)]}
        if name == "env_action_area_creatures":
            if self._area_i == 0:
                self._area_i += 1
                return {"returns": [self.area_before]}
            return {"returns": [self.area_after]}
        return {"returns": [""]}

    async def call(self, name, args):
        self.calls.append((name, dict(args)))
        return {"entries": []}


class UseItemVerifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_modgen()

    def _run(self, bridge, action, outer_world=OUTER):
        with patch.object(self.mod, "_mwctl", return_value=(True, "clicked")):
            return asyncio.run(self.mod._env_use_item(bridge, action, outer_world=outer_world))

    def test_consumption_and_spawn_verified(self):
        fb = FakeBridge([1, 2, 1], area_after="4296496372")
        out = self._run(fb, {"type": "use_item", "item": 13400, "count": 1, "wait": 0})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["consumed"], 1)
        self.assertEqual(out["spawned"], 1)
        self.assertTrue(out["verified"])
        self.assertEqual(out["spawned_objids"], [4296496372])
        self.assertEqual(out["item_count_baseline"], 1)
        self.assertEqual(out["item_count_before"], 2)
        self.assertEqual(out["item_count_after"], 1)
        self.assertEqual(out["area_creatures_before"], 0)
        self.assertEqual(out["area_creatures_after"], 1)

    def test_wall_no_effect_fails_by_default(self):
        fb = FakeBridge([0, 1, 1], area_before="", area_after="")
        out = self._run(fb, {"type": "use_item", "item": 13400, "count": 1, "wait": 0})
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["stage"], "verify")
        self.assertEqual(out["error_kind"], "action_use_item_no_effect")
        self.assertEqual(out["consumed"], 0)
        self.assertEqual(out["spawned"], 0)
        self.assertFalse(out["verified"])
        self.assertEqual(out["spawned_objids"], [])
        self.assertTrue(out["clicked"])

    def test_verify_false_keeps_old_behavior(self):
        fb = FakeBridge([0, 1, 1], area_before="", area_after="")
        out = self._run(fb, {"type": "use_item", "item": 13400, "count": 1, "wait": 0, "verify": False})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["consumed"], 0)
        self.assertEqual(out["spawned"], 0)
        self.assertFalse(out["verified"])
        self.assertFalse(out.get("error_kind"))

    def test_consumption_only_passes_without_spawn(self):
        fb = FakeBridge([0, 1, 0], area_before="", area_after="")
        out = self._run(fb, {"type": "use_item", "item": 100, "count": 1, "wait": 0})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["consumed"], 1)
        self.assertEqual(out["spawned"], 0)
        self.assertTrue(out["verified"])

    def test_give_zero_fails_before_click(self):
        fb = FakeBridge([0, 0], give_detail="ADD ok=true ret=0")
        out = self._run(fb, {"type": "use_item", "item": 13400, "count": 1, "wait": 0})
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["stage"], "give")
        self.assertEqual(out["error_kind"], "action_use_item_give_failed")
        self.assertFalse(out.get("clicked"))
        self.assertNotIn("spawned_objids", out)

    def test_give_silent_no_increase_fails_before_click(self):
        fb = FakeBridge([0, 0], give_detail="ADD ok=true ret=1")
        out = self._run(fb, {"type": "use_item", "item": 13400, "count": 1, "wait": 0})
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["stage"], "give")
        self.assertEqual(out["error_kind"], "action_use_item_give_failed")
        self.assertEqual(out["item_count_baseline"], 0)
        self.assertEqual(out["item_count_before"], 0)
        self.assertFalse(out.get("clicked"))

    def test_give_fallback_set_grid_item_then_verifies(self):
        fb = FakeBridge([0, 0, 1, 0], area_after="4296496372",
                        give_detail="ADD ok=true ret=1",
                        place_detail="PLACE ok=true ret=true slot=1000")
        out = self._run(fb, {"type": "use_item", "item": 13400, "count": 2, "wait": 0})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["give_fallback"], {"mode": "set_grid_item", "slot": 1000})
        self.assertEqual(out["item_count_before"], 1)
        self.assertEqual(out["consumed"], 1)
        self.assertEqual(out["spawned"], 1)
        self.assertTrue(out["verified"])

    def test_unverifiable_fails_closed_when_verify_enabled(self):
        fb = FakeBridge(["CNT ok=false err=boom", "CNT ok=false err=boom", "CNT ok=false err=boom"])
        out = self._run(fb, {"type": "use_item", "item": 13400, "count": 1, "wait": 0}, outer_world=None)
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["stage"], "verify")
        self.assertEqual(out["error_kind"], "action_use_item_unverifiable")
        self.assertIsNone(out["verified"])
        self.assertIsNone(out["consumed"])
        self.assertIsNone(out["spawned"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
