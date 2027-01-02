# -*- coding: utf-8 -*-
"""触发器编写底座离线单测：目录数据、查询、spec 校验、自动建组件逻辑、CLI 离线入口。

    python -m unittest tests.test_trigger_foundation -v
"""
from __future__ import annotations

import asyncio
import importlib.util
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
CATALOG_PATH = MODGEN_DIR / "trigger_blocks.json"
if str(MODGEN_DIR) not in sys.path:
    sys.path.insert(0, str(MODGEN_DIR))

import mwce_trigger  # noqa: E402


def _load_modgen(name="mwce_modgen_trigger_test"):
    if "mcp" not in sys.modules:
        mcp = types.ModuleType("mcp")
        mcp.ClientSession = object
        mcp_client = types.ModuleType("mcp.client")
        mcp_sh = types.ModuleType("mcp.client.streamable_http")
        mcp_sh.streamablehttp_client = object
        sys.modules["mcp"] = mcp
        sys.modules["mcp.client"] = mcp_client
        sys.modules["mcp.client.streamable_http"] = mcp_sh
    spec = importlib.util.spec_from_file_location(name, MODGEN_DIR / "modgen.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TriggerCatalogDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = mwce_trigger.load_catalog(CATALOG_PATH)

    def test_schema_and_counts(self):
        self.assertEqual(self.catalog.get("schema"), "mwce.trigger_catalog.v1")
        stats = mwce_trigger.catalog_stats(self.catalog)
        self.assertEqual(stats["blocks"], 1362)
        self.assertEqual(stats["categories"], {"event": 232, "condition": 126, "action": 526, "value": 478})

    def test_print_block_detail(self):
        d = mwce_trigger.get_block_detail(self.catalog, 60300001)
        self.assertIsNotNone(d)
        self.assertEqual(d["name"], "输出日志")
        self.assertEqual(d["category"], "action")
        self.assertEqual(d["messages"][0]["template"], "输出%1%2")
        args = {a["paramid"]: a for a in d["messages"][0]["args"]}
        self.assertEqual(sorted(args), [3114, 3115])
        self.assertEqual(args[3115]["checktype"], "String")
        self.assertEqual(d["function"], "Trigger:PrintTag")

    def test_search_and_category_filter(self):
        r = mwce_trigger.list_blocks(self.catalog, search="输出日志", limit=5)
        self.assertEqual(r["total"], 1)
        self.assertEqual(r["blocks"][0]["id"], 60300001)
        rv = mwce_trigger.list_blocks(self.catalog, category="取值", limit=0)
        self.assertGreater(rv["total"], 0)
        self.assertTrue(all(b["category"] == "value" for b in rv["blocks"]))
        self.assertFalse(rv["truncated"])
        self.assertEqual(rv["count"], rv["total"])

    def test_limit_and_truncation(self):
        r = mwce_trigger.list_blocks(self.catalog, category="event", limit=3)
        self.assertEqual(r["count"], 3)
        self.assertTrue(r["truncated"])
        self.assertGreater(r["total"], 3)

    def test_unknown_category_raises(self):
        with self.assertRaises(ValueError):
            mwce_trigger.list_blocks(self.catalog, category="nope")

    def test_unknown_block_detail_none(self):
        self.assertIsNone(mwce_trigger.get_block_detail(self.catalog, 99999999))


class TriggerValidateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = mwce_trigger.load_catalog(CATALOG_PATH)

    def _codes(self, res):
        return [e["code"] for e in res["errors"]]

    def test_example_spec_valid(self):
        spec = mwce_trigger.read_spec_file(MODGEN_DIR / "specs" / "example_two_prints.json")
        res = mwce_trigger.validate_spec(spec, self.catalog)
        self.assertTrue(res["ok"])
        self.assertTrue(res["valid"])
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["summary"]["action_count"], 2)
        self.assertEqual(res["normalized"]["actions"][0]["args"]["3115"], "cli_hello")

    def test_unknown_block_and_wrong_category(self):
        res = mwce_trigger.validate_spec({"event": {"id": 99999999}, "actions": []}, self.catalog)
        self.assertFalse(res["ok"])
        self.assertIn("unknown_block", self._codes(res))
        self.assertEqual(res["errors"][0]["path"], "event.id")

        res2 = mwce_trigger.validate_spec(
            {"event": {"id": 60300001}, "actions": [{"id": 1020001}]}, self.catalog)
        self.assertFalse(res2["ok"])
        self.assertEqual(self._codes(res2).count("wrong_category"), 2)

    def test_unknown_arg_and_non_scalar_value(self):
        spec = {"event": {"id": 1020001},
                "actions": [{"id": 60300001, "args": {"9999": "x", "3115": {"a": 1}}}]}
        res = mwce_trigger.validate_spec(spec, self.catalog)
        self.assertFalse(res["ok"])
        self.assertIn("unknown_arg", self._codes(res))
        self.assertIn("invalid_arg_value", self._codes(res))
        unk = [e for e in res["errors"] if e["code"] == "unknown_arg"][0]
        self.assertEqual(unk["known_paramids"], [3114, 3115])

    def test_args_not_object(self):
        res = mwce_trigger.validate_spec(
            {"event": {"id": 1020001}, "actions": [{"id": 60300001, "args": ["x"]}]}, self.catalog)
        self.assertFalse(res["ok"])
        self.assertIn("args_not_object", self._codes(res))

    def test_missing_args_warns_with_known_paramids(self):
        res = mwce_trigger.validate_spec(
            {"event": {"id": 1020001}, "actions": [{"id": 60300001}]}, self.catalog)
        self.assertTrue(res["ok"])
        warn = [w for w in res["warnings"] if w["code"] == "args_empty"]
        self.assertEqual(len(warn), 1)
        self.assertEqual(warn[0]["known_paramids"], [3114, 3115])

    def test_struct_errors(self):
        res = mwce_trigger.validate_spec({"actions": "x", "expect": "hello"}, self.catalog)
        self.assertFalse(res["ok"])
        codes = self._codes(res)
        self.assertIn("event_required", codes)
        self.assertIn("actions_not_list", codes)
        self.assertIn("expect_not_string_list", codes)
        res2 = mwce_trigger.validate_spec({"event": {"id": 1020001}, "actions": [3]}, self.catalog)
        self.assertIn("action_not_object", self._codes(res2))
        res3 = mwce_trigger.validate_spec({"event": {"id": 1020001}, "actions": []}, self.catalog)
        self.assertTrue(res3["ok"])
        self.assertIn("no_actions", [w["code"] for w in res3["warnings"]])
        res4 = mwce_trigger.validate_spec("not dict", self.catalog)
        self.assertIn("spec_not_object", self._codes(res4))

    def test_invalid_block_id(self):
        res = mwce_trigger.validate_spec({"event": {"id": "abc"}, "actions": []}, self.catalog)
        self.assertIn("invalid_block_id", self._codes(res))
        res2 = mwce_trigger.validate_spec({"event": {"id": True}, "actions": []}, self.catalog)
        self.assertIn("invalid_block_id", self._codes(res2))

    def test_duplicate_paramid_warning_and_type_hint(self):
        catalog = {"blocks": {
            "1": {"id": 1, "name": "E", "category": "event", "messages": [{"msg": "e", "args": []}]},
            "2": {"id": 2, "name": "A", "category": "action", "messages": [{"msg": "%1%2", "args": [
                {"paramid": 7, "type": "input_value", "valuetype": 2, "checktype": "String"},
                {"paramid": 7, "type": "input_value", "valuetype": 2},
            ]}]},
        }}
        res = mwce_trigger.validate_spec(
            {"event": {"id": 1}, "actions": [{"id": 2, "args": {"7": 123}}]}, catalog)
        self.assertTrue(res["ok"])
        codes = [w["code"] for w in res["warnings"]]
        self.assertIn("duplicate_paramid", codes)
        self.assertIn("arg_type_hint", codes)

    def test_string_numeric_id_accepted(self):
        res = mwce_trigger.validate_spec(
            {"event": {"id": "1020001"}, "actions": [{"id": "60300001", "args": {"3114": 1, "3115": "hi"}}]},
            self.catalog)
        self.assertTrue(res["ok"])
        self.assertEqual(res["normalized"]["event"]["id"], 1020001)


class TriggerSpecFileTest(unittest.TestCase):
    def test_missing_and_bad_json(self):
        with self.assertRaises(mwce_trigger.TriggerSpecError) as cm:
            mwce_trigger.read_spec_file(MODGEN_DIR / "specs" / "__missing__.json")
        self.assertEqual(cm.exception.kind, "file_not_found")
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.json"
            bad.write_text("{nope", encoding="utf-8")
            with self.assertRaises(mwce_trigger.TriggerSpecError) as cm2:
                mwce_trigger.read_spec_file(bad)
            self.assertEqual(cm2.exception.kind, "invalid_json")

    def test_bom_json_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bom.json"
            p.write_text("\ufeff{\"event\": {\"id\": 1020001}, \"actions\": []}", encoding="utf-8")
            spec = mwce_trigger.read_spec_file(p)
            self.assertEqual(spec["event"]["id"], 1020001)


class _FakeBridge:
    def __init__(self, list_text="", create_uiid="s77260000000000000000001"):
        self.list_text = list_text
        self.create_uiid = create_uiid
        self.calls = []
        self.lua_codes = []

    async def lua(self, code):
        self.lua_codes.append(code)
        if "ComponentsMgr" in code and "att[id]" in code:
            return self.list_text
        return "OK\tattached=true saved=true"

    async def call(self, name, params=None):
        self.calls.append((name, params or {}))
        return {"ok": True, "component": {"uiid": self.create_uiid, "attached": False}}


class TriggerComponentEnsureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mg = _load_modgen()

    def _args(self, **kw):
        base = {"uiid": None, "name": None, "no_create": False, "create_name": "modgen_trigger"}
        base.update(kw)
        return types.SimpleNamespace(**base)

    def test_no_trigger_auto_creates_and_attaches(self):
        b = _FakeBridge()
        res = asyncio.run(self.mg._ensure_trigger_component(b, self._args(create_name="my_trig")))
        self.assertTrue(res["ok"])
        self.assertTrue(res["created"])
        self.assertTrue(res["attached"])
        self.assertEqual(res["uiid"], "s77260000000000000000001")
        self.assertEqual(b.calls[0][0], "create_component")
        self.assertEqual(b.calls[0][1]["kind"], "trigger")
        self.assertEqual(b.calls[0][1]["name"], "my_trig")
        self.assertTrue(b.calls[0][1]["open_editor"])
        self.assertTrue(any("s77260000000000000000001" in c and "AttachScriptToWorld" in c for c in b.lua_codes))

    def test_no_trigger_no_create_errors(self):
        b = _FakeBridge()
        res = asyncio.run(self.mg._ensure_trigger_component(b, self._args(no_create=True)))
        self.assertFalse(res["ok"])
        self.assertEqual(res["error_kind"], "no_trigger_component")
        self.assertEqual(b.calls, [])
        self.assertFalse(any("AttachScriptToWorld" in c for c in b.lua_codes))

    def test_existing_attached_trigger_reused_no_create(self):
        line = "s77260000000000000000009\t世界组件1\t1\t102\ttrue\t1"
        b = _FakeBridge(list_text=line)
        res = asyncio.run(self.mg._ensure_trigger_component(b, self._args(create_name="ignored")))
        self.assertTrue(res["ok"])
        self.assertFalse(res["created"])
        self.assertTrue(res["attached"])
        self.assertEqual(res["uiid"], "s77260000000000000000009")
        self.assertEqual(b.calls, [])

    def test_existing_detached_trigger_gets_attached(self):
        line = "s77260000000000000000008\t世界组件1\t1\t102\ttrue\t0"
        b = _FakeBridge(list_text=line)
        res = asyncio.run(self.mg._ensure_trigger_component(b, self._args()))
        self.assertTrue(res["ok"])
        self.assertFalse(res["created"])
        self.assertTrue(res["attached"])
        self.assertEqual(len(b.calls), 0)
        self.assertTrue(any("AttachScriptToWorld" in c and "s77260000000000000000008" in c for c in b.lua_codes))

    def test_missing_name_and_uiid_errors_without_create(self):
        b = _FakeBridge()
        res = asyncio.run(self.mg._ensure_trigger_component(b, self._args(name="nope")))
        self.assertFalse(res["ok"])
        self.assertEqual(res["error_kind"], "trigger_not_found")
        res2 = asyncio.run(self.mg._ensure_trigger_component(b, self._args(uiid="s1")))
        self.assertFalse(res2["ok"])
        self.assertEqual(res2["error_kind"], "trigger_not_found")
        self.assertEqual(b.calls, [])

    def test_multiple_triggers_default_to_newest_attached(self):
        lines = "\n".join([
            "s77260000000000000000002\t世界组件1\t1\t102\ttrue\t1",
            "s77260000000000000000009\t世界组件1\t1\t102\ttrue\t1",
            "s77260000000000000000020\t世界组件2\t1\t102\ttrue\t0",
        ])
        b = _FakeBridge(list_text=lines)
        res = asyncio.run(self.mg._ensure_trigger_component(b, self._args()))
        self.assertTrue(res["ok"])
        self.assertEqual(res["uiid"], "s77260000000000000000009")
        self.assertFalse(res["created"])
        self.assertEqual(b.calls, [])


class TriggerCliTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mg = _load_modgen()
        cls.ap = cls.mg.build_parser()

    def test_parser_wiring(self):
        a = self.ap.parse_args(["trigger", "blocks", "--search", "输出日志", "--limit", "5"])
        self.assertEqual((a.cmd, a.trigger_cmd, a.search, a.limit), ("trigger", "blocks", "输出日志", 5))
        a2 = self.ap.parse_args(["trigger", "validate", "--spec", "s.json"])
        self.assertEqual((a2.trigger_cmd, a2.spec), ("validate", "s.json"))
        a3 = self.ap.parse_args(["trigger", "apply", "--spec", "s.json", "--skip-playtest"])
        self.assertEqual(a3.trigger_cmd, "apply")
        self.assertTrue(a3.skip_playtest)
        self.assertEqual(a3.create_name, "modgen_trigger")
        self.assertFalse(a3.no_create)
        a4 = self.ap.parse_args(["trigger", "--spec", "s.json"])
        self.assertIsNone(a4.trigger_cmd)
        self.assertEqual(a4.spec, "s.json")

    def test_offline_blocks_and_validate(self):
        args = self.ap.parse_args(["trigger", "blocks", "--search", "输出日志"])
        out = self.mg.cmd_trigger_offline(args)
        self.assertTrue(out["ok"])
        self.assertEqual(out["blocks"][0]["id"], 60300001)
        args2 = self.ap.parse_args(["trigger", "validate", "--spec",
                                    str(MODGEN_DIR / "specs" / "example_two_prints.json")])
        out2 = self.mg.cmd_trigger_offline(args2)
        self.assertTrue(out2["ok"])
        self.assertEqual(out2["summary"]["action_count"], 2)
        args3 = self.ap.parse_args(["trigger", "blocks", "--id", "99999999"])
        out3 = self.mg.cmd_trigger_offline(args3)
        self.assertFalse(out3["ok"])
        self.assertEqual(out3["error_kind"], "unknown_block")

    def test_main_offline_early_return(self):
        with tempfile.TemporaryDirectory() as td:
            out_path = Path(td) / "blocks.json"
            rc = asyncio.run(self.mg.main(["trigger", "blocks", "--search", "输出日志", "--out", str(out_path)]))
            self.assertEqual(rc, 0)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertTrue(data["ok"])
            self.assertEqual(data["total"], 1)

            rc2 = asyncio.run(self.mg.main(["trigger", "validate", "--spec", str(Path(td) / "missing.json")]))
            self.assertEqual(rc2, 1)
            rc3 = asyncio.run(self.mg.main(["trigger"]))
            self.assertEqual(rc3, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
