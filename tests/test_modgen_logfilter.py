# -*- coding: utf-8 -*-
"""modgen.py 日志过滤纯函数单测（不连游戏；用 stub 顶掉 mcp 依赖）。

    python tests/test_modgen_logfilter.py -v

覆盖 1.4.0 真机坑：脚本组件 print 的日志被游戏归到 cmp_name=cmpid="system" 组（script_type=script），
modgen run 按组件 id 过滤抓不到 → 现在按标记（display_name/name/--log-tag）大小写不敏感匹配。
"""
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
    spec = importlib.util.spec_from_file_location("mwce_modgen_logfilter", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ModgenLogFilterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mg = _load_modgen()

    def _sys(self, msg):
        return {"cmpid": "system", "cmp_name": "system", "script_type": "script",
                "message": msg, "level": 1, "level_name": "print"}

    def _trigger(self, name, msg_name="世界组件1"):
        return {"cmpid": "s77232693090197083279337", "cmp_name": msg_name, "script_type": "trigger",
                "message": "输出%1%2", "level": 1, "level_name": "print"}

    def test_system_script_entry(self):
        self.assertTrue(self.mg.is_system_script_entry(self._sys("x")))
        self.assertFalse(self.mg.is_system_script_entry(self._trigger("世界组件1")))

    def test_pick_script_by_tag_case_insensitive(self):
        entries = [
            self._sys("[(12:10:16.920)]Log:  [MWTEST] BOOT uin=1"),
            self._trigger("世界组件1"),
            self._sys("[(12:10:17.000)]Log:  other script line"),
        ]
        mine = self.mg.pick_component_entries(entries, "mwtest", cmp_ids=["c7725"], log_tags=["mwtest"])
        self.assertEqual(len(mine), 1)
        self.assertIn("[MWTEST] BOOT", mine[0]["message"])

    def test_pick_script_by_explicit_log_tag(self):
        entries = [self._sys("hello [MWTEST] world")]
        mine = self.mg.pick_component_entries(entries, "测试模组", cmp_ids=[], log_tags=["测试模组", "MWTEST"])
        self.assertEqual(len(mine), 1)

    def test_pick_trigger_by_cmpid_still_works(self):
        entries = [self._trigger("世界组件1"), self._sys("[MWTEST] BOOT")]
        mine = self.mg.pick_component_entries(entries, "世界组件1",
                                              cmp_ids=["s77232693090197083279337"], log_tags=["世界组件1"])
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["cmp_name"], "世界组件1")

    def test_pick_empty_when_nothing_matches(self):
        entries = [self._sys("[(12:10:16.920)]Log:  other script line")]
        mine = self.mg.pick_component_entries(entries, "mwtest", cmp_ids=["c1"], log_tags=["mwtest"])
        self.assertEqual(mine, [])

    def test_flatten_log_carries_system_script_type(self):
        lg = {"entries": [{"cmp_name": "system", "cmpid": "system", "script_type": "script", "entries": [
            {"level": 1, "level_name": "print",
             "message": "[(12:10:16.920)]Log:  [MWTEST] BOOT"}]}]}
        flat = self.mg.flatten_log(lg)
        self.assertEqual(len(flat), 1)
        self.assertTrue(self.mg.is_system_script_entry(flat[0]))
        self.assertEqual(flat[0]["script_type"], "script")


if __name__ == "__main__":
    unittest.main()
