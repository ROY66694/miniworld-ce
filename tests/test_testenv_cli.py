# -*- coding: utf-8 -*-
"""测试环境 v0 离线 CLI 单测（modgen env validate/plan/preset/instance）。

    python tests/test_testenv_cli.py -v
"""
from __future__ import annotations

import json
import os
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

from mwce_testenv.cli import cmd_env  # noqa: E402
from mwce_testenv.store import EnvStore  # noqa: E402


BASE_SPEC = {
    "name": "roomA",
    "inner": [3, 3, 3],
    "materials": {"floor": "stone", "walls": "stone", "ceiling": "stone"},
    "objects": [{"name": "special_menu", "parts": [
        {"offset": [0, 0, 0], "block": "stone"},
        {"offset": [0, 0, 1], "block": 104},
    ], "click_target": 1}],
    "action": {"type": "click", "target": "special_menu"},
}


def _ns(**kw):
    base = {"cmd": "env", "out": None, "bedrock_id": None}
    base.update(kw)
    return types.SimpleNamespace(**base)


class TestEnvCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = EnvStore(self.root / "store")
        self.spec_path = self.root / "spec.json"
        self.spec_path.write_text(json.dumps(BASE_SPEC, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_validate_ok_and_errors(self):
        out = cmd_env(_ns(env_cmd="validate", spec_file=str(self.spec_path)), store=self.store)
        self.assertEqual(out["schema"], "mwce.result.v1")
        self.assertTrue(out["ok"])
        self.assertEqual(out["action"], "env.validate")
        self.assertIsNone(out["error"])
        self.assertTrue(out["data"]["valid"])
        self.assertEqual(out["data"]["report"]["warnings"], [])
        self.assertEqual(out["data"]["normalized"]["inner"], {"x": 3, "y": 3, "z": 3})
        # 非法 JSON 文件
        bad = self.root / "bad.json"
        bad.write_text("{oops", encoding="utf-8")
        out2 = cmd_env(_ns(env_cmd="validate", spec_file=str(bad)), store=self.store)
        self.assertFalse(out2["ok"])
        self.assertEqual(out2["error"]["kind"], "invalid_json")
        # 文件不存在
        out3 = cmd_env(_ns(env_cmd="validate", spec_file=str(self.root / "nope.json")), store=self.store)
        self.assertEqual(out3["error"]["kind"], "file_not_found")
        # 校验失败：click 目标不存在
        badspec = self.root / "badspec.json"
        badspec.write_text(json.dumps({"inner": [3, 3, 3], "action": {"type": "click", "target": "ghost"}}), encoding="utf-8")
        out4 = cmd_env(_ns(env_cmd="validate", spec_file=str(badspec)), store=self.store)
        self.assertFalse(out4["ok"])
        self.assertEqual(out4["error"]["kind"], "validation_failed")
        self.assertFalse(out4["error"]["detail"]["ok"])
        # 基岩禁生物蛋
        egg = self.root / "egg.json"
        egg.write_text(json.dumps({"inner": [3, 3, 3], "materials": {"floor": "bedrock"}, "action": {"type": "spawn_egg"}}), encoding="utf-8")
        out5 = cmd_env(_ns(env_cmd="validate", spec_file=str(egg)), store=self.store)
        self.assertEqual(out5["error"]["kind"], "validation_failed")
        out5b = cmd_env(_ns(env_cmd="validate", spec_file=str(egg), bedrock_id=9), store=self.store)
        self.assertEqual(out5b["error"]["kind"], "validation_failed")
        # 基岩防爆壳 + spawn_egg_pad 声明后可通过
        egg_pad = self.root / "egg_pad.json"
        egg_pad.write_text(json.dumps({
            "inner": [3, 3, 3],
            "materials": {"floor": "bedrock", "walls": "bedrock", "ceiling": "bedrock"},
            "protection": {"blast": True},
            "action": {"type": "spawn_egg", "spawn_egg_pad": "stone"},
        }), encoding="utf-8")
        out5c = cmd_env(_ns(env_cmd="validate", spec_file=str(egg_pad), bedrock_id=9), store=self.store)
        self.assertTrue(out5c["ok"], out5c)
        out5d = cmd_env(_ns(env_cmd="plan", spec_file=str(egg_pad), origin=[10, 150, 20], no_ops=False, bedrock_id=9), store=self.store)
        self.assertTrue(out5d["ok"], out5d)
        pad_ops = [op for op in out5d["data"]["plan"]["build_ops"] if op["role"] == "spawn_egg_pad"]
        self.assertEqual(len(pad_ops), 1)
        self.assertEqual(pad_ops[0]["block"]["id"], 104)

    def test_plan_ok_and_no_ops(self):
        out = cmd_env(_ns(env_cmd="plan", spec_file=str(self.spec_path), origin=[10, 150, 20], no_ops=False), store=self.store)
        self.assertTrue(out["ok"])
        plan = out["data"]["plan"]
        self.assertEqual(plan["summary"]["build_ops"], 98 + 2)
        self.assertEqual(plan["summary"]["clear_ops"], 125)
        self.assertEqual(len(plan["build_ops"]), 100)
        self.assertEqual(len(plan["clear_ops"]), 125)
        self.assertEqual(plan["player"]["station_world"], [11, 151, 21])
        self.assertEqual(plan["objects"][0]["click_world"], [10, 151, 21])
        self.assertEqual(plan["state_plan"]["action"]["status"], "resolved")
        out2 = cmd_env(_ns(env_cmd="plan", spec_file=str(self.spec_path), origin=[10, 150, 20], no_ops=True), store=self.store)
        self.assertTrue(out2["ok"])
        plan2 = out2["data"]["plan"]
        self.assertEqual(plan2["summary"]["build_ops"], 100)
        self.assertNotIn("build_ops", plan2)
        self.assertNotIn("clear_ops", plan2)
        # 未解析方块 / 站位非法都返回统一错误
        bogus = self.root / "bogus.json"
        bogus.write_text(json.dumps({"inner": [3, 3, 3], "materials": {"walls": "bedrock"}}), encoding="utf-8")
        out3 = cmd_env(_ns(env_cmd="plan", spec_file=str(bogus), origin=[0, 0, 0], no_ops=False), store=self.store)
        self.assertFalse(out3["ok"])
        self.assertEqual(out3["error"]["kind"], "block_unresolved")
        out4 = cmd_env(_ns(env_cmd="plan", spec_file=str(self.spec_path), origin=[10, 150, 20], no_ops=False), store=self.store)
        self.assertTrue(out4["ok"])

    def test_preset_flow(self):
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="save", name="click_base",
                           spec_file=str(self.spec_path), include="inner,objects,action", exclude=None), store=self.store)
        self.assertTrue(out["ok"])
        self.assertEqual(out["data"]["preset"]["saved_fields"], ["inner", "objects", "action"])
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="list"), store=self.store)
        by_name = {p["name"]: p for p in out["data"]["presets"]}
        self.assertIn("click_base", by_name)
        self.assertEqual(by_name["click_base"]["source"], "user")
        self.assertEqual(by_name["empty_room"]["source"], "builtin")
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="show", name="click_base"), store=self.store)
        self.assertEqual(out["data"]["preset"]["spec"]["inner"], {"x": 3, "y": 3, "z": 3})
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="show", name="nope"), store=self.store)
        self.assertEqual(out["error"]["kind"], "preset_not_found")
        # instantiate 覆盖 + origin
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="instantiate", name="click_base",
                          overrides=json.dumps({"inner": [4, 3, 4]}), origin=[0, 80, 0], bedrock_id=None), store=self.store)
        self.assertTrue(out["ok"])
        self.assertEqual(out["data"]["spec"]["inner"], {"x": 4, "y": 3, "z": 4})
        self.assertEqual(out["data"]["plan"]["summary"]["build_ops"], 36 + 60 + 36 + 2)
        # 覆盖参数非法 JSON
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="instantiate", name="click_base",
                          overrides="{bad", origin=None, bedrock_id=None), store=self.store)
        self.assertEqual(out["error"]["kind"], "invalid_json")
        # exclude 冲突
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="save", name="x",
                          spec_file=str(self.spec_path), include=["inner"], exclude=["action"]), store=self.store)
        self.assertEqual(out["error"]["kind"], "conflict")
        # delete 幂等
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="delete", name="click_base"), store=self.store)
        self.assertTrue(out["data"]["deleted"])
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="delete", name="click_base"), store=self.store)
        self.assertFalse(out["data"]["deleted"])

    def test_preset_short_command_and_envelope_input(self):
        ent_spec = {
            "name": "mob_base", "inner": [4, 4, 4],
            "entities": [{"name": "chick", "mob": "鸡", "confine": True}],
        }
        ent_path = self.root / "entity_spec.json"
        ent_path.write_text(json.dumps(ent_spec, ensure_ascii=False), encoding="utf-8")
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="save", name="mob_base",
                          spec_file=str(ent_path), include="inner,entities", exclude=None, bedrock_id=None), store=self.store)
        self.assertTrue(out["ok"], out)
        # env new --preset --dry-run（无 spec_file）
        out2 = cmd_env(_ns(env_cmd="new", spec_file=None, preset="mob_base", overrides=None,
                           dry_run=True, origin=[10, 150, 20], alt=150, name=None,
                           owid=None, world_id=None, keep=False, bedrock_id=None), store=self.store)
        self.assertTrue(out2["ok"], out2)
        self.assertEqual(out2["data"]["plan"]["entities"][0]["mob_id"], 3400)
        # --overrides 覆盖 inner，再叠加到实体
        out3 = cmd_env(_ns(env_cmd="new", spec_file=None, preset="mob_base", overrides='{"inner":[5,4,5]}',
                           dry_run=True, origin=[10, 150, 20], alt=150, name=None,
                           owid=None, world_id=None, keep=False, bedrock_id=None), store=self.store)
        self.assertTrue(out3["ok"], out3)
        self.assertEqual(out3["data"]["plan"]["summary"]["inner"], {"x": 5, "y": 4, "z": 5})
        # validate 也支持 --preset
        out4 = cmd_env(_ns(env_cmd="validate", spec_file=None, preset="mob_base",
                           overrides='{"inner":[3,3,3]}', bedrock_id=None), store=self.store)
        self.assertTrue(out4["ok"], out4)
        self.assertEqual(out4["data"]["normalized"]["inner"], {"x": 3, "y": 3, "z": 3})
        # 自动解包 env preset instantiate 输出信封
        envelope = {
            "schema": "mwce.result.v1", "ok": True, "action": "env.preset.instantiate",
            "data": {"spec": {"inner": [4, 3, 4], "entities": [{"mob": 3400}]}},
        }
        env_path = self.root / "instantiated.json"
        env_path.write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")
        out5 = cmd_env(_ns(env_cmd="validate", spec_file=str(env_path), preset=None,
                           overrides=None, bedrock_id=None), store=self.store)
        self.assertTrue(out5["ok"], out5)
        self.assertEqual(out5["data"]["normalized"]["inner"], {"x": 4, "y": 3, "z": 4})
        self.assertEqual(len(out5["data"]["normalized"]["entities"]), 1)
        # 缺声明 / spec_file 与 --preset 互斥 / 孤儿 --overrides
        out6 = cmd_env(_ns(env_cmd="new", spec_file=None, preset=None, overrides=None,
                           dry_run=True, origin=None, alt=150, name=None,
                           owid=None, world_id=None, keep=False, bedrock_id=None), store=self.store)
        self.assertEqual(out6["error"]["kind"], "missing_spec")
        out7 = cmd_env(_ns(env_cmd="new", spec_file=str(self.spec_path), preset="mob_base",
                           overrides=None, dry_run=True, origin=None, alt=150, name=None,
                           owid=None, world_id=None, keep=False, bedrock_id=None), store=self.store)
        self.assertEqual(out7["error"]["kind"], "invalid_args")
        out8 = cmd_env(_ns(env_cmd="validate", spec_file=str(self.spec_path), preset=None,
                           overrides='{"inner":[3,3,3]}', bedrock_id=None), store=self.store)
        self.assertEqual(out8["error"]["kind"], "invalid_args")

    def test_builtin_presets_cli_flow_and_user_override(self):
        names = {"empty_room", "click_block", "mob_cage", "action_pipeline"}
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="list"), store=self.store)
        self.assertTrue(out["ok"], out)
        items = {p["name"]: p for p in out["data"]["presets"]}
        for name in names:
            self.assertIn(name, items)
            self.assertEqual(items[name]["source"], "builtin")
            self.assertTrue(items[name].get("title"))
            self.assertTrue(items[name].get("description"))
        # show 内置预设：action_pipeline 含 actions 且 saved_fields 包含 actions
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="show", name="action_pipeline"), store=self.store)
        self.assertTrue(out["ok"], out)
        rec = out["data"]["preset"]
        self.assertEqual(rec["source"], "builtin")
        self.assertIn("actions", rec["saved_fields"])
        self.assertEqual(len(rec["spec"]["actions"]), 4)
        # instantiate 内置预设 + 覆盖 inner
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="instantiate", name="click_block",
                          overrides='{"inner":[4,3,4]}', origin=[0, 80, 0], bedrock_id=None), store=self.store)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["data"]["spec"]["inner"], {"x": 4, "y": 3, "z": 4})
        self.assertIn("plan", out["data"])
        # validate / plan / new --dry-run 走内置预设短命令
        out = cmd_env(_ns(env_cmd="validate", spec_file=None, preset="mob_cage", overrides=None, bedrock_id=None), store=self.store)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["data"]["normalized"]["entities"][0]["mob"], "鸡")
        out = cmd_env(_ns(env_cmd="plan", spec_file=None, preset="action_pipeline", overrides=None,
                          origin=[10, 150, 20], no_ops=False, bedrock_id=None), store=self.store)
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(out["data"]["plan"]["state_plan"]["actions"]), 4)
        out = cmd_env(_ns(env_cmd="new", spec_file=None, preset="empty_room", overrides=None,
                          dry_run=True, origin=[10, 150, 20], alt=150, name=None,
                          owid=None, world_id=None, keep=False, bedrock_id=None), store=self.store)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["data"]["plan"]["summary"]["inner"], {"x": 5, "y": 4, "z": 5})
        # 内置不可删除
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="delete", name="empty_room"), store=self.store)
        self.assertTrue(out["ok"])
        self.assertFalse(out["data"]["deleted"])
        # 同名用户预设覆盖内置展示；删除用户预设后内置恢复可见
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="save", name="click_block",
                          spec_file=str(self.spec_path), include="inner", exclude=None), store=self.store)
        self.assertTrue(out["ok"], out)
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="list"), store=self.store)
        matches = [p for p in out["data"]["presets"] if p["name"] == "click_block"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["source"], "user")
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="show", name="click_block"), store=self.store)
        self.assertEqual(out["data"]["preset"]["source"], "user")
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="delete", name="click_block"), store=self.store)
        self.assertTrue(out["data"]["deleted"])
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="show", name="click_block"), store=self.store)
        self.assertEqual(out["data"]["preset"]["source"], "builtin")

    def test_instance_list_show(self):
        rec = self.store.create_instance(BASE_SPEC, [10, 150, 20], world_id="w1")
        rec2 = self.store.create_instance(BASE_SPEC, [30, 150, 20])
        self.store.freeze_instance("roomA@v2")
        out = cmd_env(_ns(env_cmd="instance", env_instance_cmd="list", state=None), store=self.store)
        self.assertTrue(out["ok"])
        ids = [r["id"] for r in out["data"]["instances"]]
        self.assertEqual(ids, ["roomA@v1", "roomA@v2"])
        self.assertEqual([r["state"] for r in out["data"]["instances"]], ["active", "kept"])
        self.assertNotIn("blocks", out["data"]["instances"][0])
        out = cmd_env(_ns(env_cmd="instance", env_instance_cmd="list", state="kept"), store=self.store)
        self.assertEqual([r["id"] for r in out["data"]["instances"]], ["roomA@v2"])
        out = cmd_env(_ns(env_cmd="instance", env_instance_cmd="show", ref="roomA@v1"), store=self.store)
        self.assertEqual(out["data"]["instance"]["id"], rec["id"])
        self.assertEqual(len(out["data"]["instance"]["blocks"]), 100)
        out = cmd_env(_ns(env_cmd="instance", env_instance_cmd="show", ref="roomA"), store=self.store)
        self.assertEqual(out["error"]["kind"], "ambiguous_instance")
        self.assertEqual(out["error"]["detail"]["candidates"], ["roomA@v1", "roomA@v2"])
        out = cmd_env(_ns(env_cmd="instance", env_instance_cmd="show", ref="missing"), store=self.store)
        self.assertEqual(out["error"]["kind"], "not_found")

    def test_unknown_commands_and_env_var_store(self):
        out = cmd_env(_ns(env_cmd="nope"), store=self.store)
        self.assertEqual(out["error"]["kind"], "unknown_command")
        out = cmd_env(_ns(env_cmd="preset", env_preset_cmd="nope"), store=self.store)
        self.assertEqual(out["error"]["kind"], "unknown_command")
        out = cmd_env(_ns(env_cmd="instance", env_instance_cmd="nope"), store=self.store)
        self.assertEqual(out["error"]["kind"], "unknown_command")


class TestEnvParserWiring(unittest.TestCase):
    def test_modgen_parser_and_main_early_branch(self):
        """用 fake mcp 加载 modgen.py，确认 env 子命令解析与 main 早退分支可用。"""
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
            import importlib.util
            spec = importlib.util.spec_from_file_location("modgen_under_test_envcli", MODGEN_DIR / "modgen.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            ap = mod.build_parser()
            args = ap.parse_args(["env", "plan", "x.json", "--origin", "1", "2", "3", "--no-ops"])
            self.assertEqual(args.cmd, "env")
            self.assertEqual(args.env_cmd, "plan")
            self.assertEqual(args.origin, [1, 2, 3])
            self.assertTrue(args.no_ops)
            args2 = ap.parse_args(["env", "preset", "save", "p", "s.json", "--include", "inner,objects"])
            self.assertEqual(args2.env_preset_cmd, "save")
            args3 = ap.parse_args(["env", "instance", "show", "roomA@v1"])
            self.assertEqual(args3.env_instance_cmd, "show")
            # main 早退分支：不依赖 session_info / owid / vdesk
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                spec_path = root / "spec.json"
                spec_path.write_text(json.dumps({"inner": [3, 3, 3]}), encoding="utf-8")
                out_path = root / "out.json"
                old = os.environ.get("MWCE_TESTENV_DIR")
                os.environ["MWCE_TESTENV_DIR"] = str(root / "store")
                try:
                    import asyncio
                    rc = asyncio.run(mod.main(["env", "validate", str(spec_path), "--out", str(out_path)]))
                    self.assertEqual(rc, 0)
                    envd = json.loads(out_path.read_text(encoding="utf-8"))
                    self.assertTrue(envd["ok"])
                    self.assertEqual(envd["action"], "env.validate")
                    rc2 = asyncio.run(mod.main(["env", "validate", str(root / "missing.json")]))
                    self.assertEqual(rc2, 1)
                finally:
                    if old is None:
                        os.environ.pop("MWCE_TESTENV_DIR", None)
                    else:
                        os.environ["MWCE_TESTENV_DIR"] = old
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v

    def test_ui_click_match_ranking_prefers_real_button(self):
        """ui_click 按文本匹配时，不能被带聚合文本的对话框父容器抢走第一候选。"""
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
            import importlib.util
            spec = importlib.util.spec_from_file_location("modgen_under_test_ui_score", MODGEN_DIR / "modgen.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            parent = {
                "ref": "1", "path": "0/4/0/0/0", "cls": "miniui.GComponent", "text": "看看商品",
                "visible": True, "touchable": True, "children": 6,
                "click_ref": "1", "click_path": "0/4/0/0/0",
                "click_target": {"ref": "1", "path": "0/4/0/0/0", "cls": "miniui.GComponent"},
            }
            button = {
                "ref": "2", "path": "0/4/0/0/0/4", "cls": "miniui.GButton", "text": "看看商品",
                "visible": True, "touchable": True, "children": 2,
                "click_ref": "2", "click_path": "0/4/0/0/0/4",
                "click_target": {"ref": "2", "path": "0/4/0/0/0/4", "cls": "miniui.GButton"},
            }
            label = {
                "ref": "3", "path": "0/4/0/0/0/4/0", "cls": "miniui.GBasicTextField", "text": "看看商品",
                "visible": True, "touchable": True, "children": 0,
                "click_ref": "2", "click_path": "0/4/0/0/0/4",
                "click_target": {"ref": "2", "path": "0/4/0/0/0/4", "cls": "miniui.GButton"},
            }
            ranked = sorted([parent, label, button], key=mod._env_ui_match_score, reverse=True)
            self.assertEqual(ranked[0]["ref"], "2")
            self.assertEqual(mod._env_ui_pick_target(ranked[0]), {"ref": "2", "path": "0/4/0/0/0/4"})
            # 只有父容器 + 按钮内文字节点时，文字节点也凭 click_target=GButton 胜出，并映射到按钮本身
            ranked2 = sorted([parent, label], key=mod._env_ui_match_score, reverse=True)
            self.assertEqual(ranked2[0]["ref"], "3")
            self.assertEqual(mod._env_ui_pick_target(ranked2[0]), {"ref": "2", "path": "0/4/0/0/0/4"})
            self.assertEqual(mod._env_ui_pick_target({"ref": "9", "path": "0/9", "click_ref": "8", "click_path": "0/8"}),
                             {"ref": "8", "path": "0/8"})
            self.assertEqual(mod._env_ui_pick_target({"ref": "9", "path": "0/9"}), {"ref": "9", "path": "0/9"})

            class FakeBridge:
                def __init__(self):
                    self.calls = []

                async def fgui(self, **kw):
                    self.calls.append(("fgui", dict(kw)))
                    if kw.get("action") == "find":
                        return {"matches": [parent, button, label]}
                    if kw.get("action") == "act":
                        return {"success": True, "result": "ok"}
                    return {}

                async def call(self, name, args):
                    self.calls.append((name, dict(args)))
                    if "clear" in args:
                        return {"entries": []}
                    return {"entries": [{
                        "cmp_name": "system", "cmpid": "system", "script_type": "script",
                        "entries": [{"message": "[TEST] UI_CLICK_SIG", "level": "print"}],
                    }]}

            import asyncio
            fb = FakeBridge()
            act = {"type": "ui_click", "target": "text:看看商品", "wait": 0, "timeout": 0.5,
                   "expect_log": ["UI_CLICK_SIG"]}
            out = asyncio.run(mod._env_ui_click(fb, act))
            self.assertTrue(out.get("ok"), out)
            self.assertTrue(out.get("logs_cleared"))
            self.assertEqual(out.get("click_target"), {"ref": "2", "path": "0/4/0/0/0/4"})
            idx_clear = next(i for i, (n, a) in enumerate(fb.calls)
                             if n == "read_debug_log" and a.get("clear"))
            idx_act = next(i for i, (n, a) in enumerate(fb.calls)
                           if n == "fgui" and a.get("action") == "act")
            self.assertLess(idx_clear, idx_act)
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v

    def test_ui_click_confirm_required_error_and_confirm_true(self):
        """fgui 对受保护节点抛 CONFIRM_REQUIRED 时应映射为 action_ui_confirm_required；confirm:true 透传并成功。"""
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
            import importlib.util
            spec = importlib.util.spec_from_file_location("modgen_under_test_ui_confirm", MODGEN_DIR / "modgen.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            button = {
                "ref": "2", "path": "0/4/0/0/0/4", "name": "guarded_btn",
                "cls": "miniui.GButton", "text": "购买", "visible": True,
                "touchable": True, "children": 0,
                "click_ref": "2", "click_path": "0/4/0/0/0/4",
                "click_target": {"ref": "2", "path": "0/4/0/0/0/4", "cls": "miniui.GButton"},
            }

            class GuardedBridge:
                def __init__(self):
                    self.calls = []

                async def fgui(self, **kw):
                    self.calls.append(("fgui", dict(kw)))
                    if kw.get("action") == "find":
                        return {"matches": [button]}
                    if kw.get("action") == "act":
                        if kw.get("confirm") is True:
                            return {"success": True, "result": "ok", "via": "InputProcessor:simulateClick"}
                        raise mod.ToolError(
                            "fgui", "TOOL_ERROR",
                            "fgui [CONFIRM_REQUIRED] target matches a guarded action ('购买'); pass confirm=true",
                        )
                    return {}

                async def call(self, name, args):
                    self.calls.append((name, dict(args)))
                    if "clear" in args:
                        return {"entries": []}
                    return {"entries": [{
                        "cmp_name": "system", "cmpid": "system", "script_type": "script",
                        "entries": [{"message": "[TEST] PROTECTED_HIT", "level": "print"}],
                    }]}

            import asyncio
            fb1 = GuardedBridge()
            act1 = {"type": "ui_click", "target": "name:guarded_btn", "wait": 0}
            out1 = asyncio.run(mod._env_ui_click(fb1, act1))
            self.assertFalse(out1["ok"])
            self.assertEqual(out1["stage"], "ui_click")
            self.assertEqual(out1["error_kind"], "action_ui_confirm_required")
            self.assertIn("confirm", out1["hint"])
            act_calls1 = [a for n, a in fb1.calls if n == "fgui" and a.get("action") == "act"]
            self.assertEqual(len(act_calls1), 1)
            self.assertNotIn("confirm", act_calls1[0])

            fb2 = GuardedBridge()
            act2 = {"type": "ui_click", "target": "name:guarded_btn", "confirm": True, "wait": 0}
            out2 = asyncio.run(mod._env_ui_click(fb2, act2))
            self.assertTrue(out2["ok"], out2)
            self.assertNotIn("error_kind", out2)
            self.assertEqual(out2.get("ui_result", {}).get("via"), "InputProcessor:simulateClick")
            act_calls2 = [a for n, a in fb2.calls if n == "fgui" and a.get("action") == "act"]
            self.assertEqual(len(act_calls2), 1)
            self.assertTrue(act_calls2[0].get("confirm"))
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v


if __name__ == "__main__":
    unittest.main(verbosity=2)
