# -*- coding: utf-8 -*-
"""1.5.0 工具链反馈轮单测（不连游戏，纯函数）。

    python tests/test_feedback_15.py -v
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
    spec = importlib.util.spec_from_file_location("mwce_modgen_feedback15", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Feedback15Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mg = _load_modgen()

    def test_find_ui_node_short_id(self):
        root = {"id": "7720-9800_1", "children": [
            {"id": "7720-9800_12", "children": []},
            {"id": "7720-9800_13", "children": []},
        ]}
        self.assertEqual([n["id"] for n in self.mg._find_ui_node_matches(root, "_12")],
                         ["7720-9800_12"])
        self.assertEqual([n["id"] for n in self.mg._find_ui_node_matches(root, "13")],
                         ["7720-9800_13"])
        self.assertEqual(self.mg._find_ui_node_matches(root, "_99"), [])
        self.assertEqual([n["id"] for n in self.mg._find_ui_node_matches(root, "7720-9800_1")],
                         ["7720-9800_1"])

    def test_ui_normalize_add_spec_numeric_flags(self):
        spec = {"attrs": {"x": 10, "y": 20, "width": 200, "height": 32},
                "children": [{"attrs": {"width": 80, "height": 24, "widthIsPer": True}}]}
        notes = []
        self.mg._ui_normalize_add_spec(spec, notes)
        self.assertIs(spec["attrs"]["posXIsPer"], False)
        self.assertIs(spec["attrs"]["posYIsPer"], False)
        self.assertIs(spec["attrs"]["widthIsPer"], False)
        self.assertIs(spec["attrs"]["heightIsPer"], False)
        # 显式写的 *IsPer 不覆盖
        self.assertIs(spec["children"][0]["attrs"]["widthIsPer"], True)
        self.assertIs(spec["children"][0]["attrs"]["heightIsPer"], False)
        self.assertEqual(len(notes), 5)

    def test_ui_attrs_of_nested_and_warnings(self):
        nested = {"result": {"attrs": {"_hasAutoSizeType": False, "horizontalAlign": 1}}}
        attrs = self.mg._ui_attrs_of(nested)
        self.assertEqual(attrs["horizontalAlign"], 1)
        warns = self.mg._ui_node_warnings(attrs, node_id="_12", uiid="7720-9800")
        self.assertEqual(len(warns), 1)
        self.assertIn("autoSizeType", warns[0])
        self.assertIn("--value 3", warns[0])
        self.assertEqual(self.mg._ui_node_warnings({"_hasAutoSizeType": True}), [])

    def test_new_log_entries(self):
        def e(msg, ts=1.0):
            return {"ts": ts, "cmpid": "system", "cmp_name": "system", "message": msg, "param": None}
        old = [e("A", 1.0), e("B", 2.0)]
        seen = self.mg._logs_baseline(old)
        now = [e("A", 1.0), e("B", 2.0), e("C", 3.0)]
        new = self.mg._new_log_entries(seen, now)
        self.assertEqual([x["message"] for x in new], ["C"])

    def test_expect_missing_mentions_deployed_and_chat(self):
        entries = [{"message": "hello", "level": 1, "level_name": "print"}]
        diag = self.mg.build_diagnosis(entries, ["EXPECTED"], 10)
        self.assertEqual(diag["phase"], "expect_missing")
        self.assertEqual(diag["error_kind"], "expect_assertion")
        self.assertIn("已部署", diag["message"])
        self.assertIn("聊天栏", diag["message"])
        self.assertTrue(any("Chat:SendSystemMsg" in h for h in diag["hints"]))

    def test_move_to_from_args(self):
        a = argparse.Namespace(move_to=[1, 2, 3], stand_offset=None)
        self.assertEqual(self.mg._move_to_from_args(a, [10, 20, 30]), ([1, 2, 3], None))
        a = argparse.Namespace(move_to=None, stand_offset=[1, 1, 0])
        self.assertEqual(self.mg._move_to_from_args(a, [10, 20, 30]), ([11, 21, 30], None))
        a = argparse.Namespace(move_to=[1, 2, 3], stand_offset=[1, 1, 0])
        self.assertIsNotNone(self.mg._move_to_from_args(a, [10, 20, 30])[1])
        a = argparse.Namespace(move_to=None, stand_offset=None)
        self.assertEqual(self.mg._move_to_from_args(a, [10, 20, 30]), (None, None))

    def test_summary_deployed_expect_failure(self):
        args = argparse.Namespace(cmd="run", script="C:\\tmp\\ice.lua")
        out = {"ok": False, "deployed": True,
               "diagnosis": {"phase": "expect_missing"}}
        s = self.mg._modgen_summary(args, out)
        self.assertIn("已部署", s)
        self.assertIn("断言失败", s)


if __name__ == "__main__":
    unittest.main()
