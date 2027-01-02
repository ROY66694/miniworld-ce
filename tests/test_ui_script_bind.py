# -*- coding: utf-8 -*-
"""UI 界面脚本数据绑定命令行单测（离线，不连游戏）。

覆盖 v1.14.0 新增：
- UIObjectMgr 场景树节点实际绑定的 ScriptDev 读取（_parse_ui_bound_map / _find_ui_script_component）
- `ui-script create` / `ui-script bind` 的解析、幂等复用与静态检查拦截
- `ui list` 展示实际绑定关系

    python tests/test_ui_script_bind.py -v
"""
import argparse
import asyncio
import importlib.util
import os
import sys
import tempfile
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
    spec = importlib.util.spec_from_file_location("mwce_modgen_ui_bind", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeBridge:
    def __init__(self, mg, bind_result="OK\tc777\ttrue\tfalse\ttree=true,scene=true,proj=true",
                 bound_map="", comp_line="c777\tMyUI\t1\t101\t1\t0"):
        self.mg = mg
        self.bind_result = bind_result
        self.bound_map = bound_map
        self.comp_line = comp_line
        self.calls = []
        self.lua_calls = []

    async def call(self, name, args=None):
        args = args or {}
        self.calls.append((name, args))
        if name == "ui_project" and args.get("action") == "open_editor":
            return {"opened_editor": True}
        if name == "ui_project" and args.get("action") == "list":
            return {"editor_open": False, "total": 1, "projects": [
                {"uiid": "7726123456789012345-9301", "name": "demo_ui", "nodecount": 1}]}
        if name == "component_code" and args.get("action") == "save":
            return {"saved": True, "result": "{\"ok\":true}"}
        if name == "component_code" and args.get("action") == "get":
            return "return {}"
        return {}

    async def lua(self, code):
        self.lua_calls.append(code)
        if "CreateComponent" in code and "OnSaveEditData" in code:
            return self.bind_result
        if "SerializeTo(t, SceneTreeDefine.SerializeType.NormalSerialize)" in code and "out[#out + 1]" in code:
            return self.bound_map
        if code == self.mg.LUA_LIST:
            return self.comp_line
        return ""


class UiScriptBindTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mg = _load_modgen()

    def test_parse_bound_map(self):
        txt = "7726115059860757415-9305\tc77261199002889000079306\n" \
              "7726115059860757415-9305\tc77261199002889000079306\n" \
              "7726121704175164327-9308\tc77261217814845756559310\n" \
              "badline\nother\tnotc123\n"
        m = self.mg._parse_ui_bound_map(txt)
        self.assertEqual(m["7726115059860757415-9305"], ["c77261199002889000079306"])
        self.assertEqual(m["7726121704175164327-9308"], ["c77261217814845756559310"])
        self.assertNotIn("other", m)

    def test_find_ui_script_prefers_bound(self):
        comps = [
            {"uiid": "c111", "display_name": "其他", "kind": "script", "attached": False},
            {"uiid": "c777", "display_name": "MyUI", "kind": "script", "attached": False},
        ]
        b = FakeBridge(self.mg, bound_map="u-1\tc777\n")
        comp, how = asyncio.run(self.mg._find_ui_script_component(b, comps, uiid="u-1"))
        self.assertEqual(comp["uiid"], "c777")
        self.assertEqual(how, "bound")

    def test_find_ui_script_prefix_fallback(self):
        comps = [{"uiid": "c7726123456789012345", "display_name": "旧命名", "kind": "script", "attached": False}]
        b = FakeBridge(self.mg, bound_map="")
        comp, how = asyncio.run(self.mg._find_ui_script_component(b, comps, uiid="7726123456789012345-9301"))
        self.assertEqual(comp["uiid"], "c7726123456789012345")
        self.assertEqual(how, "id-prefix")

    def _args(self, **kw):
        base = dict(ui_cmd="ui-script", ui_script_cmd="create", uiid="7726123456789012345-9301",
                    display_name="MyUI", file=None, force=False, no_check=False,
                    allow_static=False, script_id=None)
        base.update(kw)
        return argparse.Namespace(**base)

    def test_create_command_success(self):
        b = FakeBridge(self.mg)
        out = asyncio.run(self.mg.cmd_ui(b, self._args()))
        self.assertTrue(out["ok"])
        self.assertEqual(out["component_id"], "c777")
        self.assertTrue(out["created"])
        self.assertFalse(out["already_bound"])
        self.assertTrue(out["listed"])
        self.assertEqual(out["save"], "tree=true,scene=true,proj=true")
        self.assertIn(("ui_project", {"action": "open_editor", "uiid": "7726123456789012345-9301"}), b.calls)

    def test_create_existing_is_idempotent(self):
        b = FakeBridge(self.mg, bind_result="EXISTS\tc777,c888")
        out = asyncio.run(self.mg.cmd_ui(b, self._args()))
        self.assertTrue(out["ok"])
        self.assertTrue(out["existing"])
        self.assertEqual(out["component_id"], "c777")
        self.assertEqual(out["bound_scripts"], ["c777", "c888"])
        self.assertEqual(out["opened_editor"], True)

    def test_create_with_file_saves_code(self):
        b = FakeBridge(self.mg)
        with tempfile.TemporaryDirectory() as td:
            f = os.path.join(td, "cb.lua")
            with open(f, "w", encoding="utf-8") as fh:
                fh.write("local Script = {}\nfunction Script:OnStart() end\nreturn Script\n")
            out = asyncio.run(self.mg.cmd_ui(b, self._args(file=f)))
        self.assertTrue(out["ok"])
        self.assertTrue(out["saved"])
        saves = [a for n, a in b.calls if n == "component_code" and a.get("action") == "save"]
        self.assertEqual(len(saves), 1)
        self.assertEqual(saves[0]["component_id"], "c777")
        self.assertTrue(saves[0]["check"])

    def test_create_static_error_blocks_before_bridge(self):
        b = FakeBridge(self.mg)
        with tempfile.TemporaryDirectory() as td:
            f = os.path.join(td, "bad.lua")
            with open(f, "w", encoding="utf-8") as fh:
                fh.write("local Script = {}\nfunction Script:OnStart() Script:PushCustomEvent('x') end\nreturn Script\n")
            out = asyncio.run(self.mg.cmd_ui(b, self._args(file=f)))
        self.assertFalse(out["ok"])
        self.assertIn("静态检查未通过", out["error"])
        self.assertEqual(b.calls, [])
        self.assertEqual(b.lua_calls, [])

    def test_bind_requires_script_id(self):
        b = FakeBridge(self.mg)
        out = asyncio.run(self.mg.cmd_ui(b, self._args(ui_script_cmd="bind", script_id=None)))
        self.assertFalse(out["ok"])
        self.assertIn("--script-id", out["error"])

    def test_bind_existing_passes_sid_to_lua(self):
        b = FakeBridge(self.mg, bind_result="OK\tc555\tfalse\ttrue\ttree=true,scene=true,proj=true")
        out = asyncio.run(self.mg.cmd_ui(b, self._args(ui_script_cmd="bind", script_id="c555")))
        self.assertTrue(out["ok"])
        self.assertFalse(out["created"])
        self.assertTrue(out["already_bound"])
        self.assertEqual(out["component_id"], "c555")
        self.assertTrue(any('local want_sid = "c555"' in code for code in b.lua_calls))

    def test_ui_list_shows_bound_components(self):
        comp_line = "c777\tMyUI\t1\t101\t1\t0\n"
        b = FakeBridge(self.mg, bound_map="7726123456789012345-9301\tc777\n", comp_line=comp_line)
        out = asyncio.run(self.mg.cmd_ui(b, argparse.Namespace(ui_cmd="list", include_templates=False)))
        self.assertTrue(out["ok"])
        p = out["projects"][0]
        self.assertEqual(p["script_components"], ["c777"])
        self.assertEqual(p["bound_script_components"], ["c777"])
        self.assertEqual(out["ui_script_components"][0]["bound_uiids"], ["7726123456789012345-9301"])


if __name__ == "__main__":
    unittest.main()
