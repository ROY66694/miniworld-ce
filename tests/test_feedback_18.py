# -*- coding: utf-8 -*-
"""1.8.0 使用反馈单测（不连游戏/不连 mwrc，全部离线 mock）：

覆盖：
- world set 的 new_op_id 不再 NameError；prefab UUID/名字解析；Unknown block ID 自动回退自定义 Lua 写入 + journal；
- world get --with-uuid / world restore 自定义 journal；vdesk 左键拦截/自动右键/方块被挖检测/嵌入 shot；
- logs 200 条满缓冲告警、--clear 计数、--limit 别名；hide_all_ui_views 来源标注；
- play 的 already_playing/entered_playtest/session/game_session 语义；shot --tag；testenv 新命令；
- testmod.lua sky block 参数；runlog 跨轮 user_hint 清理；mwctl game_session；SKILL 强制条款/文档对齐；
- 非连接异常结构化 internal_error（不再整屏 traceback）。

    python tests/test_feedback_18.py -v
"""
import argparse
import asyncio
import contextlib
import importlib.util
import inspect
import io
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
    spec = importlib.util.spec_from_file_location("mwce_modgen_feedback18", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_mwctl():
    if SCRIPTS_DIR not in sys.path:
        sys.path.insert(0, SCRIPTS_DIR)
    p = os.path.join(SCRIPTS_DIR, "mwctl.py")
    spec = importlib.util.spec_from_file_location("mwce_mwctl_feedback18", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_runlog():
    if TOOLS_DIR not in sys.path:
        sys.path.insert(0, TOOLS_DIR)
    p = os.path.join(TOOLS_DIR, "runlog.py")
    spec = importlib.util.spec_from_file_location("mwce_runlog_feedback18", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(coro):
    return asyncio.run(coro)


class _FakeBridge:
    """最小 mwrc Bridge 替身：lua/call + fgui/ugc 默认返回。"""

    def __init__(self, lua_fn=None, call_fn=None, ugc_fn=None):
        self._lua_fn = lua_fn
        self._call_fn = call_fn
        self._ugc_fn = ugc_fn
        self.lua_calls = []
        self.call_calls = []

    async def lua(self, code):
        self.lua_calls.append(code)
        if self._lua_fn:
            return self._lua_fn(code)
        return ""

    async def call(self, tool, args=None):
        self.call_calls.append((tool, args))
        if self._call_fn:
            res = self._call_fn(tool, args or {})
            if inspect.isawaitable(res):
                res = await res
            return res
        return {}

    async def ugc(self, code, name=None):
        if self._ugc_fn:
            res = self._ugc_fn(code)
            if inspect.isawaitable(res):
                res = await res
            return res
        return {"returns": ["ok"]}


class _FakeMd:
    """最小 minidive 替身。"""

    def __init__(self, blocks, token="tok-1", apply_cb=None):
        self.blocks = {(b["x"], b["y"], b["z"]): dict(b) for b in blocks}
        self._token = token
        self.apply_calls = []
        self.apply_cb = apply_cb
        self.read_calls = []

    async def token(self):
        return self._token

    async def read(self, coords):
        self.read_calls.append(list(coords))
        out = []
        for (x, y, z) in coords:
            b = self.blocks.get((x, y, z), {"x": x, "y": y, "z": z, "id": 0, "data": 0})
            out.append({"x": x, "y": y, "z": z, "id": b["id"], "data": b.get("data", 0)})
        return {"world_token": self._token, "blocks": out}

    async def apply(self, op, token, rows):
        self.apply_calls.append((op, token, rows))
        if self.apply_cb:
            return self.apply_cb(self, op, token, rows)
        raise RuntimeError("Unknown block ID: 400004")

    async def restore(self, op, token):
        return {"op": op, "status": "restored_id_data", "written_this_call": 0}


class Feedback18Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mg = _load_modgen()
        cls.mw = _load_mwctl()
        cls.rl = _load_runlog()
        cls.tmp_root = tempfile.mkdtemp(prefix="mwce_f18_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_root, ignore_errors=True)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="t_", dir=self.tmp_root)
        self.ops_dir = os.path.join(self.tmp, "ops")
        os.environ["MWCE_WORLD_OPS_DIR"] = self.ops_dir
        os.environ["MWCE_TESTENV_BACKUP"] = os.path.join(self.tmp, "testenv_last.json")

    def tearDown(self):
        os.environ.pop("MWCE_WORLD_OPS_DIR", None)
        os.environ.pop("MWCE_TESTENV_BACKUP", None)

    # ------------------------------------------------------------------ world set / id-map
    def test_new_op_id_available(self):
        a = self.mg.new_op_id("t")
        b = self.mg.new_op_id("t")
        self.assertTrue(a.startswith("t_"))
        self.assertNotEqual(a, b)

    def test_parse_world_block_probe(self):
        mg = self.mg
        self.assertEqual(mg._parse_world_block_probe("400003|2"), {"id": 400003, "data": 2})
        self.assertEqual(mg._parse_world_block_probe("0|0"), {"id": 0, "data": 0})
        self.assertEqual(mg._parse_world_block_probe("-1|0")["id"], -1)
        self.assertIsNone(mg._parse_world_block_probe("ERR:no_world"))
        self.assertIsNone(mg._parse_world_block_probe(""))

    def _make_prefab_bridge(self, owid_txt="83478407011239"):
        prefs = [
            {"uuid": "r0_7720839972437875623_9497", "name": "霜髓", "classType": 5},
            {"uuid": "r0_7720872644254096295_9658", "name": "加热台", "classType": 5},
            {"uuid": "r0_7720874452435327911_9729", "name": "热量工作台", "classType": 5},
            {"uuid": "p0_other", "name": "某个模型", "classType": 1},
        ]
        alloc = {
            "r0_7720839972437875623_9497": 400002,
            "r0_7720872644254096295_9658": 400003,
            "r0_7720874452435327911_9729": 400004,
            "p0_other": 500001,
        }

        def lua_fn(code):
            if "GetCurOwid" in code:
                return owid_txt
            if "GetAllocatedId" in code:
                lines = []
                for u, v in alloc.items():
                    if u in code:
                        lines.append("%s\t%d" % (u, v))
                return "\n".join(lines)
            return ""

        def call_fn(tool, args):
            if tool == "list_prefabs":
                return {"prefabs": prefs}
            return {}

        return _FakeBridge(lua_fn=lua_fn, call_fn=call_fn)

    def test_resolve_world_block_id_uuid_name_ambiguous(self):
        mg = self.mg
        b = self._make_prefab_bridge()
        r = _run(mg.resolve_world_block_id(b, "r0_7720874452435327911_9729", owid=1))
        self.assertTrue(r["ok"])
        self.assertEqual(r["id"], 400004)
        self.assertEqual(r["resolved_from"], "prefab_uuid")
        r2 = _run(mg.resolve_world_block_id(b, "热量工作台", owid=1))
        self.assertTrue(r2["ok"])
        self.assertEqual(r2["id"], 400004)
        self.assertEqual(r2["resolved_from"], "prefab_name")
        r3 = _run(mg.resolve_world_block_id(b, "工作台", owid=1))
        self.assertTrue(r3["ok"])
        self.assertEqual(r3["resolved_from"], "prefab_name_substr")
        r4 = _run(mg.resolve_world_block_id(b, "台", owid=1))
        self.assertFalse(r4["ok"])
        self.assertEqual(r4["error_kind"], "ambiguous_prefab")
        r5 = _run(mg.resolve_world_block_id(b, "不存在", owid=1))
        self.assertFalse(r5["ok"])
        self.assertEqual(r5["error_kind"], "unknown_block_id")
        r6 = _run(mg.resolve_world_block_id(b, "400003", owid=1))
        self.assertEqual(r6, {"ok": True, "id": 400003, "resolved_from": "numeric"})

    def test_prefab_id_map_prefers_current_world_owid(self):
        mg = self.mg
        b = self._make_prefab_bridge("83478407011239")
        m = _run(mg._world_prefab_id_map(b, None))
        self.assertTrue(m["ok"])
        self.assertEqual(m["owid"], 83478407011239)
        self.assertEqual(m["owid_source"], "current_world")
        self.assertEqual(m["by_id"]["400004"]["name"], "热量工作台")

    def test_custom_journal_write_restore_and_conflict(self):
        mg = self.mg
        md = _FakeMd([{"x": 1, "y": 2, "z": 3, "id": 0, "data": 0}])
        b = _FakeBridge(lua_fn=lambda code: "OK")
        rows = [{"x": 1, "y": 2, "z": 3, "id": 400004, "data": 0, "expected_id": 0, "expected_data": 0}]
        res, rec = _run(mg._world_custom_apply_verified(md, b, "op1", "tok-1", rows, kind="set"))
        self.assertEqual(res["via"], "mwce_custom_lua")
        self.assertEqual(res["status"], "storage_verified")
        j = mg._load_custom_journal("op1")
        self.assertIsNotNone(j)
        self.assertEqual(j["engine"], "mwce_custom")
        self.assertEqual(j["status"], "lua_written")
        self.assertEqual(j["rows"][0]["target_id"], 400004)
        # 写入后世界变成 400004
        md.blocks[(1, 2, 3)]["id"] = 400004
        writes = []

        def lua_fn(code):
            if "setBlockAll" in code:
                writes.append(code)
                md.blocks[(1, 2, 3)]["id"] = 0
            return "OK"

        b2 = _FakeBridge(lua_fn=lua_fn)
        rr = _run(mg._world_custom_restore(md, b2, "op1"))
        self.assertEqual(rr["status"], "restored_id_data")
        self.assertEqual(rr["written_this_call"], 1)
        self.assertTrue(writes)
        self.assertEqual(md.blocks[(1, 2, 3)]["id"], 0)
        # 冲突：目标格被改成别的方块 → 拒绝覆盖
        md.blocks[(1, 2, 3)]["id"] = 400004
        _run(mg._world_custom_apply_verified(md, _FakeBridge(lua_fn=lambda c: "OK"), "op2", "tok-1", rows))
        md.blocks[(1, 2, 3)]["id"] = 123
        rc = _run(mg._world_custom_restore(md, _FakeBridge(lua_fn=lambda c: "OK"), "op2"))
        self.assertEqual(rc["status"], "conflict")
        self.assertEqual(rc["conflicts"][0]["coord"], [1, 2, 3])

    def test_world_set_unknown_block_falls_back_to_custom_lua_and_resolves_name(self):
        mg = self.mg

        def apply_cb(md_self, op, token, rows):
            raise RuntimeError("Unknown block ID 400004")

        md = _FakeMd([{"x": 10, "y": 64, "z": 20, "id": 0, "data": 0}], apply_cb=apply_cb)
        state = {"id": 0}

        def lua_fn(code):
            if "GetCurOwid" in code:
                return "83478407011239"
            if "GetAllocatedId" in code:
                return "r0_7720874452435327911_9729\t400004"
            if "getBlockID" in code and "setBlockAll" not in code:
                return "%d|0" % state["id"]
            if "setBlockAll" in code:
                state["id"] = 400004
                md.blocks[(10, 64, 20)]["id"] = 400004
                return "OK"
            return ""

        def call_fn(tool, args):
            if tool == "list_prefabs":
                return {"prefabs": [{"uuid": "r0_7720874452435327911_9729", "name": "热量工作台",
                                     "classType": 5, "saved": True}]}
            return {}

        b = _FakeBridge(lua_fn=lua_fn, call_fn=call_fn)
        b.raw = True
        md.read = _make_md_read(md, state)

        async def fake_with_bridge(fn):
            return await fn(b)

        args = argparse.Namespace(world_cmd="set", coords=[10, 64, 20], id="热量工作台",
                                  data=0, op="op_set_name", owid=None)
        with mock.patch.object(mg, "_with_bridge", fake_with_bridge):
            out = _run(mg.cmd_world(md, args))
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["via"], "mwce_custom_lua")
        self.assertEqual(out["after"]["id"], 400004)
        self.assertEqual(out["resolved"]["prefab_name"], "热量工作台")
        self.assertEqual(out["resolved"]["resolved_from"], "prefab_name")
        self.assertTrue(os.path.isfile(os.path.join(self.ops_dir, "op_set_name.json")))

    def test_world_get_with_uuid_and_restore_custom_journal(self):
        mg = self.mg
        md = _FakeMd([{"x": 1, "y": 2, "z": 3, "id": 400003, "data": 0},
                      {"x": 1, "y": 2, "z": 4, "id": 0, "data": 0}])
        b = self._make_prefab_bridge()

        async def fake_with_bridge(fn):
            return await fn(b)

        args = argparse.Namespace(world_cmd="get", coords=[1, 2, 3, 1, 2, 4],
                                  with_uuid=True, owid=1)
        with mock.patch.object(mg, "_with_bridge", fake_with_bridge):
            out = _run(mg.cmd_world(md, args))
        self.assertTrue(out["ok"])
        self.assertTrue(out["id_map"]["ok"])
        blk = out["blocks"][0]
        self.assertEqual(blk["id"], 400003)
        self.assertEqual(blk["uuid"], "r0_7720872644254096295_9658")
        self.assertEqual(blk["prefab_name"], "加热台")
        self.assertTrue(blk["is_custom_prefab"])
        self.assertIsNone(out["blocks"][1]["uuid"])

        # restore 走自定义 journal（mock _with_bridge 与 md.read）
        rec = {"engine": "mwce_custom", "operation_id": "opr", "world_token": "tok-1",
               "status": "storage_verified",
               "rows": [{"x": 1, "y": 2, "z": 4, "before_id": 0, "before_data": 0,
                         "target_id": 400004, "target_data": 0}]}
        mg._write_custom_journal(rec)
        md.blocks[(1, 2, 4)]["id"] = 400004

        def lua_fn(code):
            if "GetAllocatedId" in code:
                return ""
            if "setBlockAll" in code:
                md.blocks[(1, 2, 4)]["id"] = 0
                return "OK"
            return "83478407011239"

        async def fake_with_bridge2(fn):
            return await fn(_FakeBridge(lua_fn=lua_fn))

        rargs = argparse.Namespace(world_cmd="restore", op=["opr"])
        with mock.patch.object(mg, "_with_bridge", fake_with_bridge2):
            rout = _run(mg.cmd_world(md, rargs))
        self.assertTrue(rout["ok"], rout)
        self.assertEqual(rout["results"][0]["via"], "mwce_custom_lua")
        self.assertEqual(rout["results"][0]["status"], "restored_id_data")
        self.assertEqual(md.blocks[(1, 2, 4)]["id"], 0)

    # ------------------------------------------------------------------ click-block 防护
    def _click_args(self, **kw):
        base = dict(cmd="world", coords=[10, 64, 20], button=None, safe=False,
                    allow_vdesk_left=False, shot=None, no_aim=True, dry_run=False,
                    rounds=1, deg_per_px=0.165, steps=1, max_step=10, settle=0,
                    wait=0.0, expect_log=None, move_to=None, stand_offset=None)
        base.update(kw)
        return argparse.Namespace(**base)

    def test_click_block_vdesk_defaults_right_and_detects_break(self):
        mg = self.mg
        b = _FakeBridge()
        calls = []

        def fake_mwctl(*argv, **kw):
            calls.append(argv)
            return True, "ok"

        probes = [{"id": 400003, "data": 0}, {"id": 400003, "data": 0}]

        async def fake_probe(bb, x, y, z):
            return probes.pop(0) if probes else {"id": 0, "data": 0}

        async def fake_aim(bb):
            return ({"pos": [10.0, 64.0, 20.0], "eye": [10.0, 65.6, 20.0],
                     "yaw": 0.0, "pitch": 0.0, "aim": [10, 64, 20], "aim_block_id": 400003}, None)

        args = self._click_args(shot="s1")
        with mock.patch.object(mg, "session_info", lambda: {"vdesk": True, "game_session": 18}), \
                mock.patch.object(mg, "_mwctl", fake_mwctl), \
                mock.patch.object(mg, "world_block_probe", fake_probe), \
                mock.patch.object(mg, "ugc_aim_state", fake_aim), \
                mock.patch.object(mg.time, "sleep", lambda *_: None), \
                mock.patch.object(mg, "_mwctl_snap_json", lambda tag: (True, {"ok": True, "path": "C:/x.png", "w": 10, "h": 10}, None)):
            out = _run(mg.cmd_world_click_block(b, args))
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["button"], "right")
        self.assertTrue(out["button_defaulted"])
        self.assertFalse(out["block_broken"])
        self.assertTrue(out["clicked"])
        self.assertTrue(any("--right" in c for c in calls))
        self.assertEqual(out["shot"]["tag"], "s1")
        self.assertTrue(out["shot"]["ok"])
        # vdesk 显式左键（未 allow）→ 拒绝
        calls.clear()
        args2 = self._click_args(button="left")
        with mock.patch.object(mg, "session_info", lambda: {"vdesk": True, "game_session": 18}), \
                mock.patch.object(mg, "_mwctl", fake_mwctl):
            out2 = _run(mg.cmd_world_click_block(b, args2))
        self.assertFalse(out2["ok"])
        self.assertEqual(out2["stage"], "vdesk-left-refused")
        self.assertFalse(out2["clicked"])
        self.assertFalse(calls)
        # --safe + left → 拒绝
        args3 = self._click_args(button="left", safe=True)
        with mock.patch.object(mg, "session_info", lambda: {"vdesk": False}), \
                mock.patch.object(mg, "_mwctl", fake_mwctl):
            out3 = _run(mg.cmd_world_click_block(b, args3))
        self.assertEqual(out3["stage"], "safe-left-refused")
        self.assertFalse(calls)
        # vdesk + allow + 左键把方块挖掉 → block_broken
        probes[:] = [{"id": 400003, "data": 0}, {"id": 0, "data": 0}]
        args4 = self._click_args(button="left", allow_vdesk_left=True)
        with mock.patch.object(mg, "session_info", lambda: {"vdesk": True}), \
                mock.patch.object(mg, "_mwctl", fake_mwctl), \
                mock.patch.object(mg, "world_block_probe", fake_probe), \
                mock.patch.object(mg, "ugc_aim_state", fake_aim), \
                mock.patch.object(mg.time, "sleep", lambda *_: None):
            out4 = _run(mg.cmd_world_click_block(b, args4))
        self.assertFalse(out4["ok"])
        self.assertEqual(out4["stage"], "block_broken")
        self.assertTrue(out4["block_broken"])
        self.assertTrue(out4["warning"])

    # ------------------------------------------------------------------ logs / ui
    def _lg_200(self):
        return {"entries": [{
            "cmp_name": "system", "cmpid": "system", "script_type": "script",
            "entries": [{"message": "[12:00:%02d.%03d] hi %d" % (i // 10, (i % 10) * 10, i),
                         "level": 0, "level_name": "info"}]
        } for i in range(200)]}

    def test_logs_buffer_full_clear_and_grep_zero_hint(self):
        mg = self.mg
        lg = self._lg_200()
        seen = []

        def call_fn(tool, args):
            seen.append((tool, args))
            if tool != "read_debug_log":
                return {}
            if args.get("clear"):
                return {}
            return lg

        b = _FakeBridge(call_fn=call_fn)
        args = argparse.Namespace(grep="zzz", component=None, level=None, tail=50,
                                  clear=True, wait_new=False, follow=False)
        out = _run(mg.cmd_logs(b, args))
        self.assertTrue(out["ok"])
        self.assertEqual(out["total_groups"], 200)
        self.assertEqual(out["total_messages"], 200)
        self.assertTrue(out["buffer_full"])
        self.assertTrue(out["truncated"])
        self.assertIn("200", out["hint"])
        self.assertIn("modgen logs --clear", out["hint"])
        self.assertEqual(out["matched"], 0)
        self.assertIn("聊天栏/Toast 不进入调试日志", out["hint"])
        self.assertTrue(out["cleared"])
        self.assertEqual(out["cleared_count"], 200)
        self.assertEqual(out["cleared_groups"], 200)
        self.assertTrue(out["entries_are_before_clear"])
        # watch 初始满缓冲 → 直接结构化报错
        args2 = argparse.Namespace(grep=None, component=None, level=None, tail=50,
                                   clear=False, wait_new=True, follow=False,
                                   interval=0.1, timeout=0.2)
        out2 = _run(mg.cmd_logs(b, args2))
        self.assertFalse(out2["ok"])
        self.assertEqual(out2["error_kind"], "log_buffer_full")
        self.assertEqual(out2["new_count"], 0)

    def test_hide_all_ui_views_items_source(self):
        mg = self.mg

        def call_fn(tool, args):
            if tool == "ui_project":
                return {"projects": [{"uiid": "u1", "name": "hud", "record": "MAP"},
                                     {"uiid": "u2", "name": "mwce_t170", "record": "MAP"}]}
            return {}

        b = _FakeBridge(call_fn=call_fn, ugc_fn=lambda code: {"returns": ["u1=true:1 | u2=true:1"]})
        out = _run(mg.hide_all_ui_views(b))
        self.assertTrue(out["ok"])
        self.assertEqual(out["scope"], "current_map")
        self.assertEqual([x["source"] for x in out["items"]], ["current_map", "current_map"])
        self.assertEqual(out["leftover_test_uiids"], ["u2"])

    # ------------------------------------------------------------------ play / shot / testenv
    def _play_args(self, **kw):
        base = dict(target=None, move_to=None, stand_offset=None, script=None, name=None,
                    deploy_timeout=1.0, owid=123, fresh_ui=True, capture=True,
                    ensure_timeout=2.0, retries=1, shot=None, expect_log=None, wait=0.0,
                    back_to_editor=False, no_fresh_ui=False, dry_run=False)
        base.update(kw)
        return argparse.Namespace(**base)

    def test_play_already_playing_semantics(self):
        mg = self.mg
        b = _FakeBridge()

        async def fake_state(bb):
            return "false"

        async def fake_hide(bb):
            return {"ok": True, "detail": "hidden", "items": [], "scope": "current_map"}

        args = self._play_args()
        with mock.patch.object(mg, "get_state", fake_state), \
                mock.patch.object(mg, "hide_all_ui_views", fake_hide), \
                mock.patch.object(mg, "_mwctl", lambda *a, **k: (True, "ok")):
            out = _run(mg.cmd_play(b, args))
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["state_initial"], "false")
        self.assertTrue(out["was_playing_before_deploy"])
        self.assertTrue(out["already_playing"])
        self.assertFalse(out["entered_playtest"])
        self.assertFalse(out["deploy_entered_playtest"])
        self.assertEqual(out["state_before_play_phase"], "false")
        self.assertTrue(out["already_playing_after_deploy"])
        self.assertTrue(out["fresh_ui"]["ok"])

    def test_play_script_deploy_enters_playtest_flags(self):
        mg = self.mg
        script = os.path.join(self.tmp, "demo.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write("return {}\n")
        b = _FakeBridge()
        states = ["true", "false"]

        async def fake_state(bb):
            return states.pop(0) if states else "false"

        async def fake_run(bb, code, **kw):
            return {"deployed": True, "entered_playtest": True, "diagnosis": None, "ok": True}

        async def fake_hide(bb):
            return {"ok": True, "detail": "hidden", "items": [], "scope": "current_map"}

        args = self._play_args(script=script, name="demo")
        with mock.patch.object(mg, "get_state", fake_state), \
                mock.patch.object(mg, "do_run", fake_run), \
                mock.patch.object(mg, "hide_all_ui_views", fake_hide), \
                mock.patch.object(mg, "_mwctl", lambda *a, **k: (True, "ok")):
            out = _run(mg.cmd_play(b, args))
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["state_initial"], "true")
        self.assertFalse(out["already_playing"])
        self.assertFalse(out["was_playing_before_deploy"])
        self.assertTrue(out["entered_playtest"])
        self.assertTrue(out["deploy_entered_playtest"])
        self.assertEqual(out["state_before"], "false")
        self.assertEqual(out["state_before_play_phase"], "false")
        self.assertTrue(out["already_playing_after_deploy"])

    def test_shot_tag_uses_mwctl_snap_structured(self):
        mg = self.mg
        data = {"ok": True, "path": "C:/long/path/snaps/a.png", "w": 1296, "h": 759,
                "window_foreground": True, "frame_age_ms": 12}
        with mock.patch.object(mg, "_mwctl_snap_json", lambda tag: (True, data, None)):
            out = _run(mg.cmd_shot(_FakeBridge(), argparse.Namespace(tag="t1", name=None)))
        self.assertTrue(out["ok"])
        self.assertEqual(out["tag"], "t1")
        self.assertEqual(out["path"], "C:/long/path/snaps/a.png")
        self.assertEqual(out["frame_age_ms"], 12)
        self.assertTrue(out["foreground"])
        self.assertEqual(out["via"], "mwctl_snap")

    def _testenv_args(self, **kw):
        base = dict(size=5, alt=150, block="auto", time=None, weather=None, moblock=None,
                    restore=False, no_sky=False, timeout=1.0, dry_run=False)
        base.update(kw)
        return argparse.Namespace(**base)

    def test_testenv_dry_run_and_missing_mwtest(self):
        mg = self.mg
        args = self._testenv_args(time="23", weather="1", moblock="on", dry_run=True)
        out = _run(mg.cmd_testenv(_FakeBridge(), args))
        self.assertTrue(out["ok"])
        self.assertTrue(out["dry_run"])
        cmds = [p["cmd"] for p in out["plan"]]
        self.assertEqual(cmds, ["sky", "time", "weather", "moblock"])
        self.assertTrue(all("chat" in p and p["chat"].startswith("mw ") for p in out["plan"]))

        async def fake_list(bb):
            return []

        args2 = self._testenv_args(time="23")
        with mock.patch.object(mg, "list_components", fake_list):
            out2 = _run(mg.cmd_testenv(_FakeBridge(), args2))
        self.assertFalse(out2["ok"])
        self.assertEqual(out2["error_kind"], "mwtest_not_deployed")
        self.assertIn("testmod.lua", out2["hint"])
        self.assertIn("--name mwtest", out2["hint"])

    def test_testenv_run_and_restore_with_mock_chat(self):
        mg = self.mg
        sent = []
        ping_calls = {"n": 0}

        async def fake_chat(bb, words, seq=None, timeout=8.0, dry_run=False):
            words = list(words)
            sent.append(words)
            cmd = words[0]
            if cmd == "ping":
                ping_calls["n"] += 1
                if ping_calls["n"] == 1:
                    data = {"pos": "100.0,64.0,200.0", "hours": 10, "weather": 2, "biomegroup": 3}
                else:
                    data = {"pos": "100.0,150.0,200.0", "hours": 23, "weather": 1, "biomegroup": 3}
                return {"ok": True, "cmd": cmd, "data": data, "seq": seq, "chat": "mw x ping"}
            return {"ok": True, "cmd": cmd, "data": {"ok": "true"}, "seq": seq, "chat": "mw x " + cmd}

        async def fake_list(bb):
            return [{"display_name": "mwtest"}]

        args = self._testenv_args(size=5, alt=150, block="grass", time="23",
                                  weather="1", moblock="on")
        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", fake_chat):
            out = _run(mg.cmd_testenv(_FakeBridge(), args))
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["changed"], ["sky 5 150 grass", "time 23", "weather 1", "moblock on"])
        self.assertEqual(sent[0], ["ping"])
        self.assertEqual([x[0] for x in sent[1:5]], ["sky", "time", "weather", "moblock"])
        bk = json.load(open(os.environ["MWCE_TESTENV_BACKUP"], encoding="utf-8"))
        self.assertTrue(bk["moblock_locked"])
        self.assertEqual(bk["original"]["pos"], "100.0,64.0,200.0")
        self.assertEqual(bk["original"]["hours"], 10)
        self.assertEqual(out["final"]["hours"], 23)

        sent.clear()
        rargs = self._testenv_args(restore=True)
        with mock.patch.object(mg, "list_components", fake_list), \
                mock.patch.object(mg, "_chat_send_words", fake_chat):
            rout = _run(mg.cmd_testenv(_FakeBridge(), rargs))
        self.assertTrue(rout["ok"], rout)
        cmds = [x for x in sent]
        self.assertEqual([c[0] for c in cmds[:5]], ["ping", "moblock", "tp", "time", "weather"])
        self.assertEqual(cmds[2], ["tp", "100.0", "64.0", "200.0"])
        self.assertEqual(cmds[3], ["time", "10"])
        self.assertEqual(cmds[4], ["weather", "2"])
        bk2 = json.load(open(os.environ["MWCE_TESTENV_BACKUP"], encoding="utf-8"))
        self.assertFalse(bk2["moblock_locked"])
        self.assertIn("restored_at", bk2)

    # ------------------------------------------------------------------ 文档 / 脚本
    def test_testmod_lua_sky_block_and_version(self):
        p = os.path.join(MODGEN_DIR, "testmod.lua")
        txt = open(p, encoding="utf-8").read()
        self.assertIn("resolve_sky_block", txt)
        self.assertIn("block_src=", txt)
        self.assertIn("version=1.14.0", txt)
        self.assertIn("build_sky(size, alt, args[3])", txt)
        self.assertIn("grass = 100, brown = 101", txt)

    def test_parser_accepts_new_flags(self):
        mg = self.mg
        ap = mg.build_parser()
        a = ap.parse_args(["play", "--fresh-ui", "--safe", "--allow-vdesk-left"])
        self.assertTrue(a.fresh_ui)
        self.assertTrue(a.safe)
        self.assertTrue(a.allow_vdesk_left)
        self.assertIsNone(a.button)
        a2 = ap.parse_args(["play", "--no-fresh-ui"])
        self.assertFalse(a2.fresh_ui)
        a3 = ap.parse_args(["logs", "--limit", "10"])
        self.assertEqual(a3.tail, 10)
        a4 = ap.parse_args(["world", "click-block", "1", "2", "3", "--safe", "--shot", "abc"])
        self.assertIsNone(a4.button)
        self.assertTrue(a4.safe)
        self.assertEqual(a4.shot, "abc")
        a5 = ap.parse_args(["world", "get", "0", "64", "0", "--with-uuid"])
        self.assertTrue(a5.with_uuid)
        a6 = ap.parse_args(["world", "set", "0", "64", "0", "热量工作台"])
        self.assertEqual(a6.id, "热量工作台")
        a7 = ap.parse_args(["world", "id-map"])
        self.assertEqual(a7.world_cmd, "id-map")
        a8 = ap.parse_args(["shot", "--tag", "x"])
        self.assertEqual(a8.tag, "x")
        a9 = ap.parse_args(["testenv", "--restore", "--dry-run"])
        self.assertTrue(a9.restore and a9.dry_run)

    def test_runlog_user_hint_not_left_over_across_rounds(self):
        rl = self.rl
        old_root = os.environ.get("MWCE_RUNLOG_ROOT")
        old_temp = os.environ.get("TEMP")
        old_rid = os.environ.get("MWCE_ROUND_ID")
        os.environ["MWCE_RUNLOG_ROOT"] = os.path.join(self.tmp, "rounds")
        os.environ["TEMP"] = os.path.join(self.tmp, "temp")
        os.environ.pop("MWCE_ROUND_ID", None)
        try:
            r1 = rl.new_round(round_id="round-a")
            self.assertEqual(r1, "round-a")
            rl.add_user_hint("先别动这个界面")
            info1 = rl.status_info()
            self.assertEqual(info1["user_hint"], "先别动这个界面")
            self.assertTrue(info1["hint_current"])
            self.assertEqual(info1["hint_round_id"], "round-a")
            self.assertTrue(info1["hint_ts"])
            self.assertEqual(info1["hint_source"], "event")
            self.assertIn("user_hint (round=round-a, ts=", rl.format_status(info1))
            r2 = rl.new_round(round_id="round-b")
            self.assertEqual(r2, "round-b")
            self.assertTrue(os.path.isfile(os.path.join(os.environ["MWCE_RUNLOG_ROOT"], "round-a", "user_hint.last.txt")))
            self.assertFalse(os.path.exists(rl.user_hint_file()))
            info2 = rl.status_info()
            self.assertIsNone(info2["user_hint"])
            self.assertFalse(info2["hint_current"])
            # 新轮写入旧 user_hint.txt 但 mtime/来源不是当前轮：仍不应显示
            with open(rl.user_hint_file(), "w", encoding="utf-8") as f:
                f.write("上一轮残留\n")
            os.utime(rl.user_hint_file(), (1, 1))
            info3 = rl.status_info()
            self.assertIsNone(info3["user_hint"])
            self.assertTrue(info3["hint_stale_ignored"])
        finally:
            if old_root is None:
                os.environ.pop("MWCE_RUNLOG_ROOT", None)
            else:
                os.environ["MWCE_RUNLOG_ROOT"] = old_root
            if old_temp is None:
                os.environ.pop("TEMP", None)
            else:
                os.environ["TEMP"] = old_temp
            if old_rid is not None:
                os.environ["MWCE_ROUND_ID"] = old_rid

    def test_mwctl_session_status_game_session(self):
        mw = self.mw
        with mock.patch.object(mw, "_proc_session_id", lambda: 1), \
                mock.patch.object(mw, "_vdesk_state_sid", lambda: 18), \
                mock.patch.object(mw, "_game_sessions", lambda: [18]):
            si = mw.session_status()
        self.assertTrue(si["vdesk"] is False)
        self.assertEqual(si["game_session"], 18)
        with mock.patch.object(mw, "_proc_session_id", lambda: 1), \
                mock.patch.object(mw, "_vdesk_state_sid", lambda: 0), \
                mock.patch.object(mw, "_game_sessions", lambda: [5]):
            si2 = mw.session_status()
        self.assertEqual(si2["game_session"], 5)

    def test_internal_error_is_structured_not_traceback(self):
        mg = self.mg
        buf = io.StringIO()

        def boom(*a, **k):
            raise RuntimeError("boom-internal")

        with mock.patch.object(mg, "session_info", lambda: None), \
                mock.patch.object(mg, "_ensure_actlog_viewer", lambda: None), \
                mock.patch.object(mg, "streamablehttp_client", boom), \
                contextlib.redirect_stdout(buf):
            rc = _run(mg.main(["state"]))
        txt = buf.getvalue()
        self.assertEqual(rc, 1)
        data = json.loads(txt)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error_kind"], "internal_error")
        self.assertEqual(data["stage"], "state")
        self.assertIn("boom-internal", data["error"])
        self.assertNotIn("Traceback (most recent call last)", txt)

    def test_docs_require_high_sky_testenv_and_align_cli(self):
        skill = open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8").read()
        self.assertIn("高空测试环境", skill)
        self.assertIn("modgen testenv", skill)
        self.assertIn("--fresh-ui", skill)
        self.assertIn("--limit", skill)
        self.assertIn("world id-map", skill)
        self.assertIn("--with-uuid", skill)
        self.assertIn("--allow-vdesk-left", skill)
        self.assertIn("MWCE-Setup-1.14.0.exe", skill)
        notes = open(os.path.join(ROOT, "references", "NOTES.md"), encoding="utf-8").read()
        self.assertIn("1.9.2", notes)
        readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
        self.assertIn("1.9.2", readme)


def _make_md_read(md, state):
    """让 FakeMd.read 返回随 state 变化的方块状态（用于 world set 回读验证）。"""
    async def _read(coords):
        out = []
        for (x, y, z) in coords:
            out.append({"x": x, "y": y, "z": z, "id": state["id"], "data": 0})
        return {"world_token": md._token, "blocks": out}
    return _read


if __name__ == "__main__":
    unittest.main(verbosity=2)
