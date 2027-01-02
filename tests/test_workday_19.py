# -*- coding: utf-8 -*-
"""1.9.0 工作日 backlog 离线单测（不连游戏/不连 mwrc）：
- 声明式测试工位 tools/env_presets.py + presets（click_block / empty_sky）
- modgen workbench list/show/up/run/down（mock mwtest 聊天 + mwctl）
- TEST_PARAMS 条件降级：test_params.lua 助手 + modgen testparams + testmod param 命令
- testmod.lua 1.9.0 place/fill/block/param
- UGC 全量 API 扫描归档 + lua-api.md §9
- 文档版本/命令对齐

    python tests/test_workday_19.py -v
"""
import argparse
import asyncio
import importlib.util
import inspect
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MODGEN_DIR = os.path.join(ROOT, "modgen")
SCRIPTS_DIR = os.path.join(ROOT, "scripts")
TOOLS_DIR = os.path.join(ROOT, "tools")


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
    spec = importlib.util.spec_from_file_location("mwce_modgen_v19", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_presets():
    if TOOLS_DIR not in sys.path:
        sys.path.insert(0, TOOLS_DIR)
    p = os.path.join(TOOLS_DIR, "env_presets.py")
    spec = importlib.util.spec_from_file_location("mwce_env_presets_v19", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(coro):
    return asyncio.run(coro)


class _FakeBridge:
    mwce_fake = True

    def __init__(self, call_fn=None):
        self._call_fn = call_fn
        self.call_calls = []

    async def call(self, tool, args=None):
        self.call_calls.append((tool, args))
        if self._call_fn:
            r = self._call_fn(tool, args or {})
            if inspect.isawaitable(r):
                r = await r
            return r
        return {}

    async def lua(self, code):
        return ""

    async def ugc(self, code, name=None):
        return {"returns": ["OPEN ok=true r=true uin=1"]}


class Workday19Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mg = _load_modgen()
        cls.ep = _load_presets()
        cls.tmp_root = tempfile.mkdtemp(prefix="mwce_w19_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_root, ignore_errors=True)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="t_", dir=self.tmp_root)
        os.environ["MWCE_WORKBENCH_BACKUP"] = os.path.join(self.tmp, "workbench_last.json")

    def tearDown(self):
        os.environ.pop("MWCE_WORKBENCH_BACKUP", None)

    def _tp_mock(self, calls, fail_marker=None):
        """模拟 workbench 通过 _tp_rpc 走 mwp 到被测脚本 test_params.lua 的往返。"""
        async def fake_rpc(bb, seq, chat, timeout=8.0):
            calls.append(chat)
            if fail_marker and fail_marker in chat:
                return {"ok": False, "seq": seq, "chat": chat, "error_kind": "testparams_no_response",
                        "error": "等了 timeout 秒没等到 [TEST] RSP",
                        "hint": "把 modgen/test_params.lua 内容放进模组脚本并 TP:attach(self)"}
            data = {}
            if " set " in chat:
                parts = chat.split()
                data = {"key": parts[3], "new": parts[4]}
            elif " clear" in chat:
                data = {"cleared": "1"}
            return {"ok": True, "seq": seq, "chat": chat, "rsp": "OK", "data": data}
        return fake_rpc

    # ------------------------------------------------------------ env_presets
    def test_presets_registry_and_validation(self):
        ep = self.ep
        names = [p["name"] for p in ep.list_presets()]
        self.assertEqual(names, ["click_block", "empty_sky"])
        preset, params = ep.resolve_preset("click_block", {"block": "400003", "time": "23", "moblock": "false"})
        self.assertEqual(preset["name"], "click_block")
        self.assertEqual(params["block"], 400003)
        self.assertEqual(params["time"], 23)
        self.assertFalse(params["moblock"])
        self.assertEqual(params["size"], 7)
        self.assertEqual(params["ui"], "")
        with self.assertRaises(ep.PresetError):
            ep.resolve_preset("click_block", {"nope": 1})
        with self.assertRaises(ep.PresetError):
            ep.get_preset("../evil")
        # v1.9.1：平台边长必须是奇数（testmod sky 会自动把偶数 +1，若不拦住 layout 会与实际不符）
        with self.assertRaises(ep.PresetError):
            ep.resolve_preset("click_block", {"size": "6"})
        with self.assertRaises(ep.PresetError):
            ep.resolve_preset("empty_sky", {"size": "4"})
        with self.assertRaises(ep.PresetError):
            ep.resolve_preset("click_block", {"block": "abc"})
        with self.assertRaises(ep.PresetError):
            ep.resolve_preset("empty_sky", {"block": "100"})  # empty_sky 没这个参数
        with self.assertRaises(ep.PresetError):
            ep.resolve_preset("click_block", {"size": "2"})
        with self.assertRaises(ep.PresetError):
            ep.parse_param_pairs(["badpair"])

    def test_build_plan_click_block_center_layout(self):
        ep = self.ep
        preset, params = ep.resolve_preset("click_block", {"block": "400003", "time": "23", "weather": "1", "fill": "2"})
        plan = ep.build_plan(preset, params, center=[100, 150, 200], test_params={"fuelNeed": "1", "chance": "100"})
        ops = [s["op"] for s in plan["steps"]]
        self.assertEqual(ops, ["sky", "place", "place", "place", "moblock", "time", "weather", "test_param", "test_param"])
        self.assertEqual(plan["steps"][0]["args"], ["7", "150", "grass"])
        self.assertEqual(plan["steps"][1]["args"], ["400003", "100", "150", "202"])
        self.assertEqual(plan["steps"][2]["args"], ["400003", "101", "150", "202"])
        self.assertEqual(plan["steps"][3]["args"], ["400003", "102", "150", "202"])
        self.assertEqual(plan["layout"]["target"], [100, 150, 202])
        self.assertEqual(plan["layout"]["stand"], [100, 150, 200])
        self.assertEqual(len(plan["relaxed_params"]), 2)
        self.assertEqual(plan["relaxed_params"][0]["key"], "fuelNeed")

        preset2, params2 = ep.resolve_preset("empty_sky", {"size": "5", "alt": "180", "moblock": "false"})
        plan2 = ep.build_plan(preset2, params2, center=[10, 180, 20])
        self.assertEqual([s["op"] for s in plan2["steps"]], ["sky"])
        self.assertIsNone(plan2["layout"]["target"])

        preview = ep.plan_preview(preset, params)
        self.assertIn("<cx+0>", preview["steps"][1]["args"])
        self.assertIsNone(preview["layout"]["center"])

    # ------------------------------------------------------------ workbench dry-run / list
    def test_workbench_list_show_dry_run(self):
        mg = self.mg
        o = _run(mg.cmd_workbench(None, argparse.Namespace(action="list", preset=None)))
        self.assertTrue(o["ok"])
        self.assertEqual(o["count"], 2)
        self.assertEqual([x["name"] for x in o["presets"]], ["click_block", "empty_sky"])
        o2 = _run(mg.cmd_workbench(None, argparse.Namespace(action="show", preset="click_block")))
        self.assertTrue(o2["ok"])
        self.assertEqual(o2["defaults"]["block"], 100)
        self.assertIn("block", o2["preset"]["params"])

        args = argparse.Namespace(action="run", preset="click_block", param=["block=400003", "ui=772-1"],
                                  test_param=["fuelNeed=1"], timeout=1.0, dry_run=True, keep=False,
                                  expect_log=None, button=None, safe=False, allow_vdesk_left=False,
                                  shot=None, rounds=8, deg_per_px=0.165, steps=8, max_step=160,
                                  settle=0.35, wait=0.8, no_ensure_play=False)
        o3 = _run(mg.cmd_workbench(None, args))
        self.assertTrue(o3["ok"])
        self.assertTrue(o3["dry_run"])
        self.assertEqual(o3["subaction"], "run")
        self.assertEqual(o3["relaxed_params"][0]["key"], "fuelNeed")
        self.assertIn("TEST_PARAMS", o3["relaxed_notice"])
        ops = [s["op"] for s in o3["steps"]]
        self.assertEqual(ops[-2:], ["ui_open", "test_param"])
        self.assertIn("run_plan", o3)
        # 不存在的预设
        bad = argparse.Namespace(action="up", preset="nope", param=None, test_param=None, timeout=1.0, dry_run=True)
        o4 = _run(mg.cmd_workbench(None, bad))
        self.assertFalse(o4["ok"])
        self.assertEqual(o4["error_kind"], "invalid_param")

    # ------------------------------------------------------------ workbench up/down
    def _chat_mock(self, sent, fail_on=None):
        pings = {"n": 0}

        async def fake_chat(bb, words, seq=None, timeout=8.0, dry_run=False):
            words = list(words)
            sent.append(words)
            cmd = words[0]
            if fail_on and cmd == fail_on:
                return {"ok": False, "cmd": cmd, "seq": seq, "error": "boom-" + cmd}
            if cmd == "ping":
                pings["n"] += 1
                if pings["n"] == 1:
                    data = {"pos": "100.4,64.0,200.6", "hours": 10, "weather": 2, "biomegroup": 3}
                else:
                    data = {"pos": "100.0,150.0,200.0", "hours": 23, "weather": 1, "biomegroup": 3}
                return {"ok": True, "cmd": cmd, "seq": seq, "data": data, "chat": "mw x ping"}
            if cmd == "sky":
                return {"ok": True, "cmd": cmd, "seq": seq, "data": {"ok": "true", "placed": 49}, "chat": "mw x sky"}
            if cmd == "place":
                return {"ok": True, "cmd": cmd, "seq": seq,
                        "data": {"ok": "true", "was": 0, "now": int(words[1])}, "chat": "mw x place"}
            return {"ok": True, "cmd": cmd, "seq": seq, "data": {"ok": "true"}, "chat": "mw x " + cmd}

        return fake_chat

    def _up_args(self, **kw):
        base = dict(action="up", preset="click_block", param=["block=400003", "time=23"],
                    test_param=["fuelNeed=1"], timeout=1.0, dry_run=False, keep=False,
                    expect_log=None, button=None, safe=False, allow_vdesk_left=False,
                    shot=None, rounds=8, deg_per_px=0.165, steps=8, max_step=160,
                    settle=0.35, wait=0.8, no_ensure_play=False)
        base.update(kw)
        return argparse.Namespace(**base)

    def test_workbench_up_saves_backup_and_records_layout(self):
        mg = self.mg
        sent = []
        tps = []

        async def fake_list(bb):
            return [{"display_name": "mwtest"}]

        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent)), \
                mock.patch.object(mg, "_tp_rpc", self._tp_mock(tps)):
            out = _run(mg.cmd_workbench(_FakeBridge(), self._up_args()))
        self.assertTrue(out["ok"], out)
        cmds = [x[0] for x in sent]
        self.assertEqual(cmds, ["ping", "sky", "place", "moblock", "time", "ping"])
        self.assertEqual(sent[2], ["place", "400003", "100", "150", "202"])
        # v1.9.1：--test-param 走 mwp 到被测脚本 test_params.lua（不再发 mwtest param）
        self.assertEqual(len(tps), 1)
        self.assertTrue(tps[0].startswith("mwp ") and tps[0].endswith(" set fuelNeed nb"), tps[0])
        self.assertNotIn(["param", "set", "fuelNeed", "1"], sent)
        self.assertEqual(out["layout"]["target"], [100, 150, 202])
        self.assertEqual(out["placed"][0]["pos"], [100, 150, 202])
        self.assertEqual(out["relaxed_params"][0]["key"], "fuelNeed")
        self.assertEqual(out["steps"][-1]["op"], "test_param")
        self.assertTrue(out["steps"][-1]["ok"])
        bk = json.load(open(os.environ["MWCE_WORKBENCH_BACKUP"], encoding="utf-8"))
        self.assertEqual(bk["preset"], "click_block")
        self.assertEqual(bk["original"]["pos"], "100.4,64.0,200.6")
        self.assertTrue(bk["moblock_locked"])
        self.assertEqual(bk["test_params"], {"fuelNeed": "1"})

    def test_workbench_up_missing_mwtest_and_step_failure(self):
        mg = self.mg

        async def no_test(bb):
            return []

        with mock.patch.object(mg, "list_components", no_test):
            o = _run(mg.cmd_workbench(_FakeBridge(), self._up_args()))
        self.assertFalse(o["ok"])
        self.assertEqual(o["error_kind"], "mwtest_not_deployed")
        self.assertIn("testmod.lua", o["hint"])

        async def has_test(bb):
            return [{"display_name": "mwtest"}]

        sent = []
        with mock.patch.object(mg, "list_components", has_test), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent, fail_on="place")):
            o2 = _run(mg.cmd_workbench(_FakeBridge(), self._up_args()))
        self.assertFalse(o2["ok"])
        self.assertEqual(o2["error_kind"], "workbench_step_failed")
        self.assertEqual(o2["stage"], "place")
        self.assertTrue(os.path.isfile(os.environ["MWCE_WORKBENCH_BACKUP"]))

    def test_workbench_down_restores_and_then_refuses_double_restore(self):
        mg = self.mg
        # 先 up 建立备份
        sent = []
        tps = []

        async def fake_list(bb):
            return [{"display_name": "mwtest"}]

        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent)), \
                mock.patch.object(mg, "_tp_rpc", self._tp_mock(tps)):
            up = _run(mg.cmd_workbench(_FakeBridge(), self._up_args()))
        self.assertTrue(up["ok"])
        sent.clear()
        tps.clear()
        dargs = argparse.Namespace(action="down", preset=None, timeout=1.0, dry_run=False)
        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent)), \
                mock.patch.object(mg, "_tp_rpc", self._tp_mock(tps)):
            out = _run(mg.cmd_workbench(_FakeBridge(), dargs))
        self.assertTrue(out["ok"], out)
        cmds = [x[0] for x in sent]
        self.assertEqual(cmds, ["ping", "moblock", "tp", "time", "weather", "param", "ping"])
        self.assertEqual(sent[2], ["tp", "100.4", "64.0", "200.6"])
        self.assertEqual(sent[3], ["time", "10"])
        self.assertEqual(sent[4], ["weather", "2"])
        self.assertEqual(sent[5], ["param", "clear"])
        # v1.9.1：还要通过 mwp clear 清掉被测脚本的 TEST_PARAMS
        self.assertEqual(len(tps), 1)
        self.assertTrue(tps[0].startswith("mwp ") and tps[0].endswith(" clear"), tps[0])
        bk = json.load(open(os.environ["MWCE_WORKBENCH_BACKUP"], encoding="utf-8"))
        self.assertIn("restored_at", bk)
        self.assertFalse(bk["moblock_locked"])
        # 第二次 down 拒绝
        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent)), \
                mock.patch.object(mg, "_tp_rpc", self._tp_mock(tps)):
            out2 = _run(mg.cmd_workbench(_FakeBridge(), dargs))
        self.assertFalse(out2["ok"])
        self.assertEqual(out2["error_kind"], "already_restored")

    # ------------------------------------------------------------ workbench run
    def test_workbench_run_full_cycle_and_keep(self):
        mg = self.mg
        sent = []
        click_calls = []

        async def fake_list(bb):
            return [{"display_name": "mwtest"}]

        async def fake_click(bb, ns):
            click_calls.append(ns)
            return {"ok": True, "target": list(ns.coordinates), "clicked": True,
                    "shot": {"ok": True, "path": "C:/a.png"}}

        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent)), \
                mock.patch.object(mg, "_tp_rpc", self._tp_mock([])), \
                mock.patch.object(mg, "_mwctl", lambda *a, **k: (True, "captured")), \
                mock.patch.object(mg, "cmd_world_click_block", fake_click):
            o = _run(mg.cmd_workbench(_FakeBridge(), self._up_args(action="run", expect_log=["点击机器"], shot="wb")))
        self.assertTrue(o["ok"], o)
        self.assertEqual(click_calls[0].coordinates, [100, 150, 202])
        self.assertEqual(click_calls[0].coords, [100, 150, 202])
        self.assertEqual(click_calls[0].target, [100, 150, 202])
        self.assertEqual(click_calls[0].expect_log, ["点击机器"])
        self.assertEqual(click_calls[0].shot, "wb")
        self.assertTrue(o["ensure_play"]["ok"])
        self.assertIn("down", o)
        self.assertTrue(o["down"]["ok"])
        self.assertEqual(o["shot"]["path"], "C:/a.png")
        # down 清理 param clear（mwtest 调试表 + 被测脚本 mwp clear）
        self.assertIn(["param", "clear"], sent)

        # --keep：不自动 down，备份保持活跃
        sent.clear()
        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent)), \
                mock.patch.object(mg, "_tp_rpc", self._tp_mock([])), \
                mock.patch.object(mg, "_mwctl", lambda *a, **k: (True, "captured")), \
                mock.patch.object(mg, "cmd_world_click_block", fake_click):
            o2 = _run(mg.cmd_workbench(_FakeBridge(), self._up_args(action="run", keep=True)))
        self.assertTrue(o2["ok"], o2)
        self.assertTrue(o2["down"]["skipped"])
        self.assertNotIn(["param", "clear"], sent)
        bk = json.load(open(os.environ["MWCE_WORKBENCH_BACKUP"], encoding="utf-8"))
        self.assertNotIn("restored_at", bk)

    def test_workbench_run_click_failure_still_down(self):
        mg = self.mg
        sent = []

        async def fake_list(bb):
            return [{"display_name": "mwtest"}]

        async def fake_click(bb, ns):
            return {"ok": False, "error_kind": "aim", "error": "瞄准未命中", "hint": "not in play"}

        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent)), \
                mock.patch.object(mg, "_tp_rpc", self._tp_mock([])), \
                mock.patch.object(mg, "_mwctl", lambda *a, **k: (True, "captured")), \
                mock.patch.object(mg, "cmd_world_click_block", fake_click):
            o = _run(mg.cmd_workbench(_FakeBridge(), self._up_args(action="run")))
        self.assertFalse(o["ok"])
        self.assertEqual(o["error_kind"], "aim")
        self.assertTrue(o["down"]["ok"])
        self.assertIn(["param", "clear"], sent)

    def test_workbench_up_ui_open(self):
        mg = self.mg
        sent = []

        async def fake_list(bb):
            return [{"display_name": "mwtest"}]

        opened = []

        async def fake_open(bb, uiid, uin=None):
            opened.append(uiid)
            return {"ok": True, "uiid": uiid, "detail": "OPEN ok=true r=true uin=1"}

        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent)), \
                mock.patch.object(mg, "open_ui_view", fake_open):
            out = _run(mg.cmd_workbench(_FakeBridge(), self._up_args(
                preset="empty_sky", param=["ui=772-1"], test_param=None)))
        self.assertFalse(out["ok"])  # empty_sky 没有 ui 参数
        self.assertEqual(out["error_kind"], "invalid_param")
        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent)), \
                mock.patch.object(mg, "open_ui_view", fake_open):
            out2 = _run(mg.cmd_workbench(_FakeBridge(), self._up_args(param=["block=400003", "ui=772-1"], test_param=None)))
        self.assertTrue(out2["ok"], out2)
        self.assertEqual(opened, ["772-1"])
        self.assertEqual(out2["layout"]["ui"], "772-1")
        self.assertEqual(out2["steps"][-1]["op"], "ui_open")

    def test_workbench_up_test_param_no_response_and_reused_sky(self):
        mg = self.mg
        sent = []
        tps = []

        async def fake_list(bb):
            return [{"display_name": "mwtest"}]

        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent)), \
                mock.patch.object(mg, "_tp_rpc", self._tp_mock(tps, fail_marker="set fuelNeed")):
            o = _run(mg.cmd_workbench(_FakeBridge(), self._up_args()))
        self.assertFalse(o["ok"])
        self.assertEqual(o["error_kind"], "testparams_no_response")
        self.assertEqual(o["stage"], "test_param")
        self.assertIn("test_params.lua", o["hint"])
        bk = json.load(open(os.environ["MWCE_WORKBENCH_BACKUP"], encoding="utf-8"))
        self.assertNotIn("restored_at", bk)

        # 上次 down 留下的高空平台：sky placed=0 但 reused>0 应复用成功，不是报错
        os.environ["MWCE_WORKBENCH_BACKUP"] = os.path.join(self.tmp, "wb_reused.json")
        sent2 = []
        base_chat = self._chat_mock(sent2)

        async def fake_chat_reused(bb, words, seq=None, timeout=8.0, dry_run=False):
            if words and words[0] == "sky":
                sent2.append(list(words))
                return {"ok": True, "cmd": "sky", "seq": seq,
                        "data": {"ok": "true", "placed": 0, "skipped": 49, "reused": 49}, "chat": "mw x sky"}
            return await base_chat(bb, words, seq=seq, timeout=timeout, dry_run=dry_run)

        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", fake_chat_reused):
            o2 = _run(mg.cmd_workbench(_FakeBridge(), self._up_args(test_param=None)))
        self.assertTrue(o2["ok"], o2)
        self.assertTrue(any("reused=49" in w for w in o2.get("warnings", [])), o2.get("warnings"))

    def test_workbench_down_closes_ui_and_retries_after_partial_failure(self):
        mg = self.mg
        bk_path = os.environ["MWCE_WORKBENCH_BACKUP"]
        base = {"preset": "click_block",
                "original": {"pos": "1.0,2.0,3.0", "hours": 5, "weather": 1},
                "baseline": {"pos": "1.0,2.0,3.0", "hours": 5, "weather": 1},
                "moblock_locked": False, "ui_opened": "772-1",
                "test_params": {"fuelNeed": "1"}, "placed": [], "layout": {}}
        with open(bk_path, "w", encoding="utf-8") as f:
            json.dump(base, f)

        async def fake_list(bb):
            return [{"display_name": "mwtest"}]

        hidden = []
        tps = []

        async def fake_hide(bb, uiid, uin=None):
            hidden.append(uiid)
            return {"ok": True, "uiid": uiid, "detail": "HIDE ok=true"}

        dargs = argparse.Namespace(action="down", preset=None, timeout=1.0, dry_run=False)
        sent = []
        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent)), \
                mock.patch.object(mg, "_hide_ui_view", fake_hide), \
                mock.patch.object(mg, "_tp_rpc", self._tp_mock(tps)):
            out = _run(mg.cmd_workbench(_FakeBridge(), dargs))
        self.assertTrue(out["ok"], out)
        self.assertEqual(hidden, ["772-1"])
        self.assertEqual(len(tps), 1)
        self.assertIn("ui_close", [s.get("cmd") for s in out["steps"]])
        self.assertIn("mwp", [s.get("cmd") for s in out["steps"]])
        bk = json.load(open(bk_path, encoding="utf-8"))
        self.assertIsNone(bk["ui_opened"])
        self.assertIn("restored_at", bk)

        # 部分失败：不写 restored_at，保留备份可重试
        with open(bk_path, "w", encoding="utf-8") as f:
            json.dump(base, f)
        sent2 = []
        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock(sent2, fail_on="tp")), \
                mock.patch.object(mg, "_hide_ui_view", fake_hide), \
                mock.patch.object(mg, "_tp_rpc", self._tp_mock([])):
            out2 = _run(mg.cmd_workbench(_FakeBridge(), dargs))
        self.assertFalse(out2["ok"])
        self.assertFalse(out2["restored"])
        bk2 = json.load(open(bk_path, encoding="utf-8"))
        self.assertNotIn("restored_at", bk2)
        self.assertFalse(bk2["last_restore"]["ok"])
        self.assertIsNone(bk2["ui_opened"])  # 已成功的 ui_close 不会被回滚成未关
        # 重试成功
        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", self._chat_mock([])), \
                mock.patch.object(mg, "_hide_ui_view", fake_hide), \
                mock.patch.object(mg, "_tp_rpc", self._tp_mock([])):
            out3 = _run(mg.cmd_workbench(_FakeBridge(), dargs))
        self.assertTrue(out3["ok"], out3)
        bk3 = json.load(open(bk_path, encoding="utf-8"))
        self.assertIn("restored_at", bk3)

    # ------------------------------------------------------------ TEST_PARAMS
    def test_testparams_dry_run_and_encoding(self):
        mg = self.mg
        a = argparse.Namespace(action="set", key="fuelNeed", value="15", timeout=1.0, dry_run=True, seq=2)
        o = _run(mg.cmd_testparams(None, a))
        self.assertTrue(o["ok"])
        self.assertEqual(o["chat"], "mwp c set fuelNeed nbf")  # 15 -> n + b f
        a2 = argparse.Namespace(action="set", key="chance", value="1.5", timeout=1.0, dry_run=True, seq=3)
        self.assertEqual(_run(mg.cmd_testparams(None, a2))["chat"], "mwp d set chance nblf")
        a3 = argparse.Namespace(action="clear", key=None, value=None, timeout=1.0, dry_run=True, seq=4)
        self.assertEqual(_run(mg.cmd_testparams(None, a3))["chat"], "mwp e clear")
        a4 = argparse.Namespace(action="set", key="x", value=None, timeout=1.0, dry_run=True, seq=5)
        self.assertEqual(_run(mg.cmd_testparams(None, a4))["error_kind"], "usage_error")

    def test_testparams_actual_ok_err_and_no_response(self):
        mg = self.mg
        seq = 1234
        enc_seq = mg._chat_contract().encode_number(seq)
        logs = {"entries": [{"entries": [{"message": "[TEST] RSP %s OK key=fuelNeed old=100 new=1 overridden=true" % enc_seq}]}]}

        async def fake_call(tool, args=None):
            return logs

        with mock.patch.object(mg, "send_chat_text", lambda text, gap=0.35: (True, "ok")), \
                mock.patch.object(mg.asyncio, "sleep", mock.AsyncMock()):
            o = _run(mg.cmd_testparams(_FakeBridge(fake_call),
                                       argparse.Namespace(action="set", key="fuelNeed", value="1",
                                                          timeout=0.2, dry_run=False, seq=seq)))
        self.assertTrue(o["ok"], o)
        self.assertEqual(o["data"]["old"], "100")
        self.assertEqual(o["data"]["new"], "1")

        logs["entries"][0]["entries"][0]["message"] = "[TEST] RSP %s ERR unknown_key" % enc_seq
        with mock.patch.object(mg, "send_chat_text", lambda text, gap=0.35: (True, "ok")), \
                mock.patch.object(mg.asyncio, "sleep", mock.AsyncMock()):
            o2 = _run(mg.cmd_testparams(_FakeBridge(fake_call),
                                        argparse.Namespace(action="set", key="nope", value="1",
                                                           timeout=0.2, dry_run=False, seq=seq)))
        self.assertFalse(o2["ok"])
        self.assertEqual(o2["error_kind"], "testparams_err")
        self.assertIn("unknown_key", o2["error"])

        logs["entries"] = []
        with mock.patch.object(mg, "send_chat_text", lambda text, gap=0.35: (True, "ok")), \
                mock.patch.object(mg.asyncio, "sleep", mock.AsyncMock()):
            o3 = _run(mg.cmd_testparams(_FakeBridge(fake_call),
                                        argparse.Namespace(action="list", key=None, value=None,
                                                           timeout=0.1, dry_run=False, seq=seq)))
        self.assertFalse(o3["ok"])
        self.assertEqual(o3["error_kind"], "testparams_no_response")
        self.assertIn("test_params.lua", o3["hint"])

    # ------------------------------------------------------------ v1.9.2 真机回归
    def test_v192_click_block_accepts_coordinates_namespace(self):
        mg = self.mg
        ns = argparse.Namespace(coords=None, coordinates=[1, 2, 3], target=None,
                                button="left", safe=True, allow_vdesk_left=False, shot=None,
                                no_aim=True, dry_run=False, cmd="world", rounds=8,
                                deg_per_px=0.165, steps=8, max_step=160, settle=0.35, wait=0.8)
        with mock.patch.object(mg, "session_info", lambda: {"vdesk": False}):
            out = _run(mg.cmd_world_click_block(_FakeBridge(), ns))
        self.assertEqual(out["target"], [1, 2, 3])
        self.assertEqual(out["stage"], "safe-left-refused")

    def test_v192_test_params_lua_set_returns_old_nil(self):
        p = os.path.join(MODGEN_DIR, "test_params.lua")
        txt = open(p, encoding="utf-8").read()
        self.assertIn("\n    return old, nil", txt)
        self.assertNotIn("\n    return old, value", txt)
        self.assertIn("OK key=", txt)
        self.assertIn("overridden=", txt)

    def test_v192_workbench_chat_release_and_retry(self):
        mg = self.mg
        calls = []

        def fake_mwctl(*argv, quiet=False, timeout=40):
            calls.append(list(argv))
            if argv[:1] == ("info",):
                return True, "窗口尺寸\n光标: 捕获(captured): True"
            return True, "released"

        with mock.patch.object(mg, "_mwctl", fake_mwctl):
            mg._release_cursor_if_captured(_FakeBridge())
        self.assertEqual(calls, [])  # fake bridge 不触发真实 mwctl
        with mock.patch.object(mg, "_mwctl", fake_mwctl):
            mg._release_cursor_if_captured(None)
        self.assertEqual(calls, [["info"], ["cursor", "release"]])

        calls2 = []

        def fake_mwctl2(*argv, quiet=False, timeout=40):
            calls2.append(list(argv))
            if argv[:1] == ("info",):
                return True, "光标: 捕获(captured): False"
            return True, ""

        responses = [
            {"ok": False, "waited_s": 10.0, "error": "等了 10s 没等到"},
            {"ok": True, "rsp_line": "[MWTEST] RSP x OK", "data": {}},
        ]

        async def fake_chat(b, words, seq=None, timeout=8.0, dry_run=False):
            return responses.pop(0)

        with mock.patch.object(mg, "_mwctl", fake_mwctl2), \
                mock.patch.object(mg, "_chat_send_words", fake_chat), \
                mock.patch.object(mg.asyncio, "sleep", mock.AsyncMock()):
            r = _run(mg._workbench_chat(None, ["ping"], 1, 10.0))
        self.assertTrue(r["ok"])
        self.assertTrue(r.get("retried_after_timeout"))
        self.assertEqual(calls2, [["info"], ["info"]])  # 每次发送前都检查一次捕获态

    # ------------------------------------------------------------ parser / lua / docs
    def test_parser_workbench_and_testparams(self):
        ap = self.mg.build_parser()
        a = ap.parse_args(["workbench", "run", "click_block", "--param", "block=400003",
                           "--test-param", "fuelNeed=1", "--expect-log", "X", "--shot", "t", "--keep"])
        self.assertEqual(a.cmd, "workbench")
        self.assertEqual(a.action, "run")
        self.assertEqual(a.preset, "click_block")
        self.assertEqual(a.param, ["block=400003"])
        self.assertEqual(a.test_param, ["fuelNeed=1"])
        self.assertEqual(a.expect_log, ["X"])
        self.assertEqual(a.shot, "t")
        self.assertTrue(a.keep)
        a2 = ap.parse_args(["workbench", "down"])
        self.assertEqual(a2.action, "down")
        a3 = ap.parse_args(["workbench", "run", "empty_sky", "--shot"])
        self.assertEqual(a3.shot, "workbench_run")
        a4 = ap.parse_args(["testparams", "set", "fuelNeed", "1", "--dry-run"])
        self.assertEqual((a4.action, a4.key, a4.value, a4.dry_run), ("set", "fuelNeed", "1", True))
        a5 = ap.parse_args(["testparams", "list", "--seq", "1234"])
        self.assertEqual(a5.seq, 1234)

    def test_testmod_lua_v19_commands(self):
        p = os.path.join(MODGEN_DIR, "testmod.lua")
        txt = open(p, encoding="utf-8").read()
        self.assertIn("version=1.12.0", txt)
        self.assertNotIn("version=1.9.1", txt)
        self.assertNotIn("version=1.8.0", txt)
        for needle in ['cmd == "place"', 'cmd == "fill"', 'cmd == "block"', 'cmd == "param"',
                       "too_large_", "testParams = {}", "place <block>", "param set <k>",
                       "reused=~"]:
            self.assertIn(needle, txt)
        p2 = os.path.join(MODGEN_DIR, "test_params.lua")
        txt2 = open(p2, encoding="utf-8").read()
        for needle in ["MWCE_TestParams", "[TEST] 放宽:", "function TP:attach", "function TP:handle_chat",
                       "function TP:get", "overridden=", "CurEventParam"]:
            self.assertIn(needle, txt2)

    def test_ugc_surface_archive_and_lua_api_section(self):
        for ext in ("txt", "json"):
            p = os.path.join(ROOT, "references", "ugc_surface_20270101." + ext)
            self.assertTrue(os.path.isfile(p), p)
            self.assertGreater(os.path.getsize(p), 1000)
        data = json.load(open(os.path.join(ROOT, "references", "ugc_surface_20270101.json"), encoding="utf-8"))
        ns = data["namespaces"]
        self.assertEqual(len(ns), 21)
        self.assertIn("#COUNT\tPlayer\t99", ns["Player"])
        self.assertIn("#COUNT\tTriggerEvent\t262", ns["TriggerEvent"])
        la = open(os.path.join(ROOT, "references", "lua-api.md"), encoding="utf-8").read()
        self.assertIn("## 9. 全量 UGC API 沙箱扫描", la)
        self.assertIn("ugc_surface_20270101.txt", la)
        self.assertIn("Player | 99", la)

    def test_docs_v19_workbench_and_testparams(self):
        skill = open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8").read()
        readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
        notes = open(os.path.join(ROOT, "references", "NOTES.md"), encoding="utf-8").read()
        la = open(os.path.join(ROOT, "references", "lua-api.md"), encoding="utf-8").read()
        for s in ["modgen workbench", "modgen testparams", "modgen env", "env_presets", "TEST_PARAMS",
                  "MWCE-Setup-1.12.0.exe", "test_params.lua", "1.12.0", "1.9.2", "mwp"]:
            self.assertIn(s, skill, s)
        for s in ["1.12.0", "1.9.2", "workbench", "modgen env", "TEST_PARAMS", "MWCE-Setup-1.12.0.exe", "mwp"]:
            self.assertIn(s, readme, s)
        self.assertIn("1.10.0", notes)
        self.assertIn("1.9.2", notes)
        self.assertIn("mwp clear", notes)
        for s in ["block <x> <y> <z>", "place <block> <x> <y> <z>", "fill <block>", "mwp", "test_params.lua"]:
            self.assertIn(s, la, s)


if __name__ == "__main__":
    unittest.main(verbosity=2)
