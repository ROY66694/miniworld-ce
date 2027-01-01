# -*- coding: utf-8 -*-
"""1.6.0 收尾单测（不连游戏，纯函数）：ui add 默认 label 样式 / img-import 短 ID 依赖的解析 /
logs --follow 公共结构 / 日志断言匹配。

    python tests/test_followup_16.py -v
"""
import argparse
import importlib.util
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MODGEN_DIR = os.path.join(ROOT, "modgen")


def _load_modgen():
    if "mcp" not in sys.modules:
        mcp = types.ModuleType("mcp")
        mcp.ClientSession = object
        mcp_client = types.ModuleType("mcp.client")
        mcp_sh = types.ModuleType("mcp.client.streamable_http")
        mcp_sh.streamablehttp_client = lambda *a, **k: None
        sys.modules["mcp"] = mcp
        sys.modules["mcp.client"] = mcp_client
        sys.modules["mcp.client.streamable_http"] = mcp_sh
    if MODGEN_DIR not in sys.path:
        sys.path.insert(0, MODGEN_DIR)
    p = os.path.join(MODGEN_DIR, "modgen.py")
    spec = importlib.util.spec_from_file_location("mwce_modgen_followup16", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Followup16Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mg = _load_modgen()

    def test_spec_has_label(self):
        self.assertTrue(self.mg._ui_spec_has_label({"type": "label"}))
        self.assertTrue(self.mg._ui_spec_has_label({"ui_type": "Label"}))
        self.assertFalse(self.mg._ui_spec_has_label({"type": "button"}))
        self.assertTrue(self.mg._ui_spec_has_label(
            {"type": "panel", "children": [{"type": "texture"}, {"ui_type": "label"}]}))

    def test_pick_label_style_prefers_enabled_template(self):
        rows = [
            {"node_id": "u_1", "name": "off", "attrs": {"_hasAutoSizeType": False, "autoSizeType": 0}},
            {"node_id": "u_2", "name": "on", "attrs": {"_hasAutoSizeType": True, "autoSizeType": 3}},
            {"node_id": "u_3", "name": "on2", "attrs": {"_hasAutoSizeType": True, "autoSizeType": 1}},
        ]
        st = self.mg._ui_pick_label_style(rows, fallback=3)
        self.assertEqual(st["autoSizeType"], 3)
        self.assertEqual(st["source"], "template")
        self.assertEqual(st["from_node_id"], "u_2")

    def test_pick_label_style_fallback(self):
        rows = [{"node_id": "u_1", "attrs": {"_hasAutoSizeType": False, "autoSizeType": 2}}]
        st = self.mg._ui_pick_label_style(rows, fallback=3)
        self.assertEqual(st["autoSizeType"], 3)
        self.assertEqual(st["source"], "fallback")
        self.assertIsNone(self.mg._ui_pick_label_style(rows, fallback=None))
        self.assertIsNone(self.mg._ui_pick_label_style([], fallback=None))

    def test_match_log_expects(self):
        texts = ["[T] A 1", "[T] A 2", "[T] B"]
        matched, missing = self.mg._match_log_expects(texts, ["A ", "C"])
        self.assertEqual([m["expect"] for m in matched], ["A "])
        self.assertEqual(matched[0]["count"], 2)
        self.assertEqual(missing, ["C"])
        self.assertEqual(self.mg._match_log_expects([], []), ([], []))

    def test_log_entry_public(self):
        e = {"ts": 12.5, "level_name": "print", "cmp_name": "system", "cmpid": "system",
             "script_type": None, "message": "hi", "param": "p", "extra_internal": 1}
        pub = self.mg._log_entry_public(e)
        self.assertEqual(pub["time"], 12.5)
        self.assertEqual(pub["message"], "hi")
        self.assertNotIn("extra_internal", pub)

    def test_play_summary(self):
        a = argparse.Namespace(cmd="play", target=[1, 2, 3])
        s = self.mg._modgen_summary(a, {"ok": True, "action": "play"})
        self.assertIn("试玩冒烟", s)
        self.assertIn("通过", s)
        s2 = self.mg._modgen_summary(a, {"ok": False, "stage": "click-block", "error": "被挡"})
        self.assertIn("失败", s2)
        self.assertIn("@click-block", s2)


if __name__ == "__main__":
    unittest.main()
