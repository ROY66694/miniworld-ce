# -*- coding: utf-8 -*-
"""底座 v0 离线单测：Result/State/Coordinate、四通道、GameSession、ActionExecutor、Testbed、能力表、CLI。

    python tests/test_base_v0.py -v
"""
from __future__ import annotations

import asyncio
import json
import os
import re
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

from mwce_base import (  # noqa: E402
    BASE_VERSION,
    ActionContext,
    ActionError,
    ActionExecutor,
    ActionOutcome,
    ActionSpec,
    ArtifactStore,
    BridgeLuaChannel,
    Capability,
    CapabilityRegistry,
    ChannelError,
    Coordinate,
    CursorMode,
    CursorPolicy,
    ErrorInfo,
    GameSession,
    GameState,
    InputChannel,
    LuaChannel,
    LuaWorldChannel,
    MwctlInputChannel,
    MwctlSnapChannel,
    Observation,
    Result,
    SessionSnapshot,
    Testbed,
    TestRun,
    base_registry,
    cmd_base,
    default_executor,
    exception_result,
    fail_result,
    ok_result,
    parse_json_output,
    parse_state_text,
    register_builtin_actions,
)
from mwce_base.channels import WorldChannel  # noqa: E402
from mwce_base.artifacts import default_testbed_root  # noqa: E402
from mwce_base.result import StepTimer  # noqa: E402


class FakeLua(LuaChannel):
    def __init__(self) -> None:
        self.blocks: dict[tuple[int, int, int], tuple[int, int]] = {}
        self.calls: list[str] = []
        self.conflict = False
        self.corrupt_after = False

    async def lua(self, code: str) -> str:
        self.calls.append(code)
        if "setBlockAll" in code:
            if self.conflict:
                return "MISMATCH:999/0"
            m3 = re.search(r"local x,y,z = (-?\d+),(-?\d+),(-?\d+)", code)
            m2 = re.search(r"w:setBlockAll\(x,y,z,(-?\d+),(-?\d+)\)", code)
            if m3 and m2:
                key = tuple(map(int, m3.groups()))
                val = (int(m2.group(1)), int(m2.group(2)))
                self.blocks[key] = (val[0] + 1, val[1]) if self.corrupt_after else val
            return "OK"
        if "getBlockID" in code:
            m = re.search(r"getBlockID\((-?\d+),(-?\d+),(-?\d+)\)", code)
            if m:
                x, y, z = map(int, m.groups())
                bid, data = self.blocks.get((x, y, z), (0, 0))
                return f"{bid}|{data}"
            return "0|0"
        return "OK"

    async def ugc(self, code: str, name: str = "modgen"):
        return {"returns": ["ugc-ok"]}

    async def call(self, tool: str, args: dict, timeout: float = 180.0):
        return {"tool": tool, "args": args}

    async def raw_call(self, tool: str, args: dict, timeout: float = 180.0):
        return False, "", None


class FakeInput(InputChannel):
    def __init__(self, *, obs: Observation | None = None, ensure: dict | None = None) -> None:
        self.calls: list[tuple[tuple, float]] = []
        self.obs = obs or Observation(state=GameState.PLAY, cursor=CursorMode.CAPTURED, evidence={"fake": True})
        self.ensure = ensure or {"ok": True, "rc": 0, "stage_hint": "play_captured"}
        self.snap_result: dict | None = None

    async def run(self, *argv, timeout: float = 40.0):
        self.calls.append((argv, timeout))
        if str(argv[0]) == "snap" and self.snap_result is not None:
            return {"ok": True, "rc": 0, "stdout": json.dumps(self.snap_result), "stderr": "", "argv": [str(a) for a in argv], "elapsed_ms": 1}
        return {"ok": True, "rc": 0, "stdout": "", "stderr": "", "argv": [str(a) for a in argv], "elapsed_ms": 1}

    async def observe(self):
        return self.obs

    async def ensure_play(self, timeout: float = 15.0, retries: int = 4):
        return dict(self.ensure)

    async def click(self, x, y, *, right=False, allow_captured=False, ensure_cursor=False, atomic=False, timeout=20.0):
        self.calls.append((("click", x, y, right, allow_captured, ensure_cursor), timeout))
        return {"ok": True, "rc": 0, "stdout": "clicked", "stderr": ""}


def _session(tmp: str, *, lua=None, input_channel=None, snap=None) -> GameSession:
    return GameSession(
        name="test",
        session_info_fn=lambda: {"session": 3, "caller_session": 3, "vdesk": True, "game_session": 3, "downgraded": False},
        input_channel=input_channel or FakeInput(),
        lua_channel=lua or FakeLua(),
        snap_channel=snap or MwctlSnapChannel(FakeInput()),
        artifacts=ArtifactStore(tmp),
    )


class ResultContractTests(unittest.TestCase):
    def test_envelope_fields_and_roundtrip(self):
        r = ok_result("noop", {"x": 1}, artifacts=["/tmp/a"], session={"vdesk": True}, timings={"total_ms": 5})
        d = r.to_dict()
        self.assertEqual(set(d), {"schema", "ok", "action", "data", "error", "artifacts", "session", "timings"})
        self.assertEqual(d["schema"], "mwce.result.v1")
        self.assertTrue(d["ok"])
        self.assertIsNone(d["error"])
        json.dumps(d)

    def test_fail_result_and_error_fields(self):
        r = fail_result("x", "bad", "坏了", stage="s", retryable=True, hint="h", next_actions=["observe"], detail={"a": 1})
        d = r.to_dict()
        self.assertFalse(d["ok"])
        self.assertIsNone(d["data"])
        self.assertEqual(d["error"]["kind"], "bad")
        self.assertEqual(d["error"]["stage"], "s")
        self.assertTrue(d["error"]["retryable"])
        self.assertEqual(d["error"]["next_actions"], ["observe"])
        self.assertEqual(d["error"]["detail"], {"a": 1})

    def test_result_invariants(self):
        with self.assertRaises(ValueError):
            Result(ok=True, action="x", error=ErrorInfo(kind="bad", message="m"))
        with self.assertRaises(ValueError):
            Result(ok=False, action="x", error=None)

    def test_exception_result_and_timer(self):
        r = exception_result("x", RuntimeError("boom"), stage="s")
        self.assertEqual(r.error.kind, "internal_error")
        self.assertIn("RuntimeError", r.error.message)
        t = StepTimer()
        t.add("a", True, n=1)
        snap = t.snapshot()
        self.assertIsInstance(snap["total_ms"], int)
        self.assertEqual(snap["steps"][0]["name"], "a")

    def test_mutable_fields_are_independent(self):
        arts = ["a"]
        r = ok_result("x", artifacts=arts)
        arts.append("b")
        self.assertEqual(r.artifacts, ["a"])


class StateTests(unittest.TestCase):
    def test_game_state_enum_and_parse(self):
        values = {s.value for s in GameState}
        self.assertEqual(
            values,
            {"main_menu", "world_list", "loading", "confirm", "debug", "pause", "menu", "editor",
             "world", "world_captured", "play", "play_cursor", "unknown"},
        )
        self.assertIs(GameState.from_value("PLAY"), GameState.PLAY)
        self.assertIs(GameState.from_value("nope"), GameState.UNKNOWN)

    def test_cursor_policy(self):
        self.assertTrue(CursorPolicy.CROSSHAIR.allows(CursorMode.CAPTURED))
        self.assertTrue(CursorPolicy.CROSSHAIR.allows(True))
        self.assertFalse(CursorPolicy.CROSSHAIR.allows(CursorMode.FREE))
        self.assertTrue(CursorPolicy.CURSOR.allows(False))
        self.assertFalse(CursorPolicy.CURSOR.allows("captured"))
        self.assertTrue(CursorPolicy.ANY.allows("unknown"))

    def test_coordinate(self):
        c = Coordinate.from_any([1, 2, 3], space="local")
        self.assertEqual(c.space, "local")
        self.assertEqual(c.as_tuple(), (1.0, 2.0, 3.0))
        self.assertEqual(c.int_tuple(), (1, 2, 3))
        self.assertEqual(c.translate(1, -1, 0).to_dict(), {"x": 2.0, "y": 1.0, "z": 3.0, "space": "local"})
        self.assertEqual(Coordinate.from_dict(c.to_dict()), c)
        with self.assertRaises(ValueError):
            Coordinate.from_any([1, 2])

    def test_observation_roundtrip(self):
        obs = Observation(
            state=GameState.PLAY,
            cursor=CursorMode.CAPTURED,
            player=Coordinate(1, 2, 3),
            aim=Coordinate(4, 5, 6),
            session={"vdesk": True},
            evidence={"k": "v"},
            raw={"stdout": "x"},
        )
        d = obs.to_dict()
        self.assertTrue(d["captured"])
        self.assertEqual(d["player"]["x"], 1.0)
        obs2 = Observation.from_dict(d)
        self.assertIs(obs2.state, GameState.PLAY)
        self.assertIs(obs2.cursor, CursorMode.CAPTURED)
        self.assertEqual(obs2.aim.as_tuple(), (4.0, 5.0, 6.0))
        legacy = Observation.from_dict({"state": "world", "captured": False})
        self.assertIs(legacy.cursor, CursorMode.FREE)
        self.assertFalse(legacy.captured)


class ChannelTests(unittest.IsolatedAsyncioTestCase):
    def test_parse_state_text(self):
        st, cur, detail = parse_state_text("状态: play (试玩中·准星模式)\ncaptured=True  window=1280x720")
        self.assertIs(st, GameState.PLAY)
        self.assertIs(cur, CursorMode.CAPTURED)
        self.assertEqual(detail["state_token"], "play")
        st2, cur2, _ = parse_state_text("垃圾")
        self.assertIs(st2, GameState.UNKNOWN)
        self.assertIs(cur2, CursorMode.UNKNOWN)

    def test_parse_json_output(self):
        obj = parse_json_output('warning line\n{"ok": true, "path": "a.png"}\ntrailer')
        self.assertEqual(obj, {"ok": True, "path": "a.png"})
        self.assertIsNone(parse_json_output(""))
        self.assertIsNone(parse_json_output("no json"))

    async def test_mwctl_input_channel_observe_and_escape(self):
        calls = []

        async def runner(argv, timeout):
            calls.append((argv, timeout))
            if argv[0] == "state":
                return 0, "状态: world_captured (世界编辑视图·准星模式)\ncaptured=True  window=1280x720", ""
            if argv[0] == "info":
                return 0, "info ok", ""
            if argv[0] == "ensure-play":
                return 2, "", "not in play"
            return 1, "out", "err"

        ch = MwctlInputChannel(script_path="fake_mwctl.py", runner=runner)
        obs = await ch.observe()
        self.assertIs(obs.state, GameState.WORLD_CAPTURED)
        self.assertIs(obs.cursor, CursorMode.CAPTURED)
        self.assertTrue(obs.evidence["ok"])
        self.assertEqual(calls[0][0], ["state"])

        raw = await ch.run("info", timeout=5)
        self.assertTrue(raw["ok"])
        self.assertEqual(raw["argv"], ["info"])

        ep = await ch.ensure_play(timeout=2, retries=1)
        self.assertFalse(ep["ok"])
        self.assertEqual(ep["stage_hint"], "not_in_play")

        with self.assertRaises(ChannelError) as cm:
            await ch.click(10, 20, right=True)
        self.assertEqual(cm.exception.kind, "mwctl_failed")
        self.assertIn("rc=1", cm.exception.message)

    async def test_mwctl_missing_script_returns_127(self):
        ch = MwctlInputChannel(script_path=str(ROOT / "definitely_missing_mwctl.py"))
        r = await ch.run("state")
        self.assertEqual(r["rc"], 127)
        self.assertFalse(r["ok"])

    async def test_world_channel_read_write_verify(self):
        fake = FakeLua()
        world = LuaWorldChannel(fake)
        pos = Coordinate(1, 2, 3, space="world")
        self.assertEqual(await world.read_block(pos), {"id": 0, "data": 0})
        res = await world.write_block(pos, 100, 0)
        self.assertTrue(res["verified"])
        self.assertEqual(res["before"], {"id": 0, "data": 0})
        self.assertEqual(res["after"], {"id": 100, "data": 0})
        self.assertEqual(await world.read_block(pos), {"id": 100, "data": 0})
        # 写入 Lua 带前置守卫
        write_calls = [c for c in fake.calls if "setBlockAll" in c]
        self.assertEqual(len(write_calls), 1)
        self.assertIn("tonumber(id) ~= 0 or tonumber(dt) ~= 0", write_calls[0])

    async def test_world_channel_edge_cases(self):
        fake = FakeLua()
        world = LuaWorldChannel(fake)
        with self.assertRaises(ChannelError) as cm:
            await world.write_block(Coordinate(1, 2, 3, space="local"), 1)
        self.assertEqual(cm.exception.kind, "invalid_param")
        with self.assertRaises(ChannelError) as cm:
            await world.write_block(Coordinate(1, 2, 3), "stone")
        self.assertEqual(cm.exception.kind, "unsupported")

        fake.conflict = True
        with self.assertRaises(ChannelError) as cm:
            await world.write_block(Coordinate(1, 2, 3), 100)
        self.assertEqual(cm.exception.kind, "write_conflict")
        self.assertTrue(cm.exception.retryable)

        fake.conflict = False
        fake.corrupt_after = True
        with self.assertRaises(ChannelError) as cm:
            await world.write_block(Coordinate(1, 2, 3), 100)
        self.assertEqual(cm.exception.kind, "write_mismatch")

    async def test_world_channel_batch_read_and_write(self):
        class BatchFakeLua(LuaChannel):
            def __init__(self):
                self.blocks = {}
                self.calls = []
                self.fail_positions = set()
                self.corrupt_positions = set()

            async def lua(self, code):
                self.calls.append(code)
                if "local ops = {" in code:
                    m = re.search(r"local ops = \{(.*)\}\nlocal wantVerify", code)
                    ops = [tuple(map(int, x)) for x in re.findall(r"\{(-?\d+),(-?\d+),(-?\d+),(-?\d+),(-?\d+)\}", m.group(1) if m else code)]
                    stop = "local stopOnError = true" in code
                    out = []
                    for (x, y, z, bid, dt) in ops:
                        key = (x, y, z)
                        id0, d0 = self.blocks.get(key, (0, 0))
                        if key in self.fail_positions:
                            out.append(f"WRITEERR|{id0}|{d0}|fake")
                            if stop:
                                break
                            continue
                        if key in self.corrupt_positions:
                            self.blocks[key] = (bid, dt)
                            out.append(f"MISMATCH|{id0}|{d0}|{bid + 1}|{dt}")
                            if stop:
                                break
                            continue
                        self.blocks[key] = (bid, dt)
                        out.append(f"OK|{id0}|{d0}|{bid}|{dt}")
                    return "OK|" + ";".join(out)
                m = re.search(r"local pts = \{(.*)\}\nlocal out", code)
                if m:
                    pts = [tuple(map(int, x)) for x in re.findall(r"\{(-?\d+),(-?\d+),(-?\d+)\}", m.group(1))]
                    out = []
                    for key in pts:
                        if key in self.fail_positions:
                            out.append("READERR|fake")
                        else:
                            bid, dt = self.blocks.get(key, (0, 0))
                            out.append(f"{bid}|{dt}")
                    return "OK|" + ";".join(out)
                raise AssertionError("unexpected lua code: " + code[:120])

            async def ugc(self, code, name="modgen"):
                return {"returns": []}

            async def call(self, tool, args, timeout=180.0):
                return {}

            async def raw_call(self, tool, args, timeout=180.0):
                return False, "", None

        fake = BatchFakeLua()
        world = LuaWorldChannel(fake)
        p1 = Coordinate(1, 2, 3)
        p2 = Coordinate(2, 2, 3)
        fake.blocks[(1, 2, 3)] = (100, 0)
        r = await world.read_blocks([p1, p2])
        self.assertEqual(r, [
            {"ok": True, "id": 100, "data": 0},
            {"ok": True, "id": 0, "data": 0},
        ])
        self.assertEqual(len(fake.calls), 1)
        # 批量写入 3 格：单次 Lua 调用完成前值读取 + 写入 + 同调用回读
        w = await world.write_blocks([(p1, 104, 0), (p2, 104, 0), (Coordinate(3, 2, 3), 104, 0)], verify=True)
        self.assertEqual(len(fake.calls), 2)
        self.assertEqual([x["ok"] for x in w], [True, True, True])
        self.assertEqual(w[0]["before"], {"id": 100, "data": 0})
        self.assertEqual(w[0]["after"], {"id": 104, "data": 0})
        self.assertTrue(w[0]["verified"])
        self.assertEqual(fake.blocks[(3, 2, 3)], (104, 0))
        # 遇错即停：第 2 项失败后不再写第 3 项
        fake.fail_positions = {(2, 2, 3)}
        w2 = await world.write_blocks(
            [(Coordinate(4, 2, 3), 104, 0), (Coordinate(5, 2, 3), 104, 0), (Coordinate(6, 2, 3), 104, 0)],
            stop_on_error=False,
        )
        fake.fail_positions = {(5, 2, 3)}
        w3 = await world.write_blocks(
            [(Coordinate(4, 2, 3), 0, 0), (Coordinate(5, 2, 3), 0, 0), (Coordinate(6, 2, 3), 0, 0)],
            stop_on_error=True,
        )
        self.assertEqual([x["ok"] for x in w2], [True, True, True])
        self.assertEqual(len(w3), 2)  # 第 2 项失败即停，第 3 项不返回
        self.assertFalse(w3[1]["ok"])
        self.assertEqual(w3[1]["stage"], "write")
        self.assertEqual(fake.blocks[(4, 2, 3)], (0, 0))
        self.assertEqual(fake.blocks[(5, 2, 3)], (104, 0))  # 失败项未改动前值
        self.assertEqual(fake.blocks[(6, 2, 3)], (104, 0))  # 第 3 项未执行
        # 回读失败与回读不一致
        fake.fail_positions = set()
        fake.corrupt_positions = {(1, 2, 3)}
        w4 = await world.write_blocks([(p1, 104, 0)], verify=True)
        self.assertFalse(w4[0]["ok"])
        self.assertEqual(w4[0]["stage"], "verify")
        self.assertFalse(w4[0]["verified"])
        fake.fail_positions = {(2, 2, 3)}
        r2 = await world.read_blocks([p1, p2])
        self.assertTrue(r2[0]["ok"])
        self.assertFalse(r2[1]["ok"])
        self.assertIn("read_failed", r2[1]["error"])

    async def test_bridge_lua_channel(self):
        class B:
            async def lua(self, code):
                return "42"

            async def ugc(self, code, name="modgen"):
                return {"returns": [name]}

            async def call(self, tool, args):
                return {"ok": True}

            async def raw(self, tool, args, timeout=180.0):
                return False, "raw", {"x": 1}

        ch = BridgeLuaChannel(B())
        self.assertEqual(await ch.lua("return 42"), "42")
        self.assertEqual(await ch.ugc("x", name="n"), {"returns": ["n"]})
        self.assertEqual(await ch.call("t", {}), {"ok": True})
        self.assertEqual(await ch.raw_call("t", {}), (False, "raw", {"x": 1}))

    async def test_snap_channel_ok_and_fail(self):
        fake_in = FakeInput()
        fake_in.snap_result = {"ok": True, "path": "C:/tmp/shot.png", "width": 100, "height": 50}
        snap = MwctlSnapChannel(fake_in)
        d = await snap.snap("tag1", roi="0,0,10,10")
        self.assertTrue(d["ok"])
        self.assertEqual(d["path"], "C:/tmp/shot.png")
        argv = fake_in.calls[-1][0]
        self.assertEqual(argv[:3], ("snap", "tag1", "--json"))
        self.assertIn("--roi", argv)

        fake_in2 = FakeInput()
        fake_in2.snap_result = {"ok": False, "error": "window gone"}
        with self.assertRaises(ChannelError) as cm:
            await MwctlSnapChannel(fake_in2).snap("t")
        self.assertEqual(cm.exception.kind, "snap_failed")


class SessionTests(unittest.IsolatedAsyncioTestCase):
    def test_session_snapshot_and_info(self):
        s = SessionSnapshot.from_dict({"session": 1, "game_sessions": [1, 2], "vdesk": False, "extra": "x"})
        d = s.to_dict()
        self.assertEqual(d["game_sessions"], [1, 2])
        self.assertEqual(d["extra"], "x")

        sess = GameSession(session_info_fn=lambda: {"session": 5, "vdesk": True, "game_session": 5})
        info = sess.info()
        self.assertEqual(info.session, 5)
        self.assertTrue(info.vdesk)
        self.assertEqual(sess.session_dict()["game_session"], 5)
        # 缓存 session_info 只调用一次
        self.assertIs(sess.info(), info)

        broken = GameSession(session_info_fn=lambda: (_ for _ in ()).throw(RuntimeError("probe fail")))
        self.assertIn("probe_error", broken.info().raw)

    def test_session_channels_lazy(self):
        class StubInput(FakeInput):
            pass

        sess = GameSession(input_channel=StubInput(), lua_channel=FakeLua())
        names = sess.channels()
        self.assertEqual(names["input"], "StubInput")
        self.assertEqual(names["lua"], "FakeLua")
        self.assertIn("default", names["world"])
        self.assertIsInstance(sess.world, LuaWorldChannel)

    async def test_session_observe_and_ensure_play(self):
        fake = FakeInput(obs=Observation(state=GameState.EDITOR, cursor=CursorMode.FREE), ensure={"ok": False, "rc": 3, "stage_hint": "capture_failed"})
        sess = GameSession(session_info_fn=lambda: {"vdesk": True}, input_channel=fake, artifacts=ArtifactStore())
        obs = await sess.observe()
        self.assertIs(obs.state, GameState.EDITOR)
        self.assertEqual(obs.session["vdesk"], True)
        ep = await sess.ensure_play(timeout=1, retries=2)
        self.assertFalse(ep["ok"])


class ArtifactsTests(unittest.TestCase):
    def test_testbed_run_layout_and_artifacts(self):
        with tempfile.TemporaryDirectory() as td:
            store = Testbed(td)
            run = store.new_run("demo", label="my run")
            self.assertTrue(run.dir.is_dir())
            self.assertTrue(run.meta_path.is_file())
            self.assertIsInstance(store, ArtifactStore)

            p1 = run.add_text("note", "hello")
            p2 = run.add_text("note", "world")
            self.assertNotEqual(p1, p2)
            self.assertTrue(Path(p1).read_text(encoding="utf-8") == "hello")
            self.assertTrue(Path(p2).read_text(encoding="utf-8") == "world")

            jp = run.add_json("info", {"a": 1})
            self.assertEqual(json.loads(Path(jp).read_text(encoding="utf-8")), {"a": 1})

            src = Path(td) / "src.png"
            src.write_bytes(b"PNGDATA")
            cp = run.add_file(src, name="shot.png")
            self.assertEqual(Path(cp).read_bytes(), b"PNGDATA")

            run.emit("step", n=1)
            self.assertEqual(run.events_count, 1)
            lines = run.events_path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(json.loads(lines[0])["event"], "step")

            rp = run.write_result(ok_result("demo", {"x": 1}, artifacts=[p1]))
            self.assertTrue(Path(rp).is_file())
            meta = json.loads(run.meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["status"], "ok")
            self.assertEqual(meta["run_id"], run.run_id)
            self.assertEqual(len(store.list_runs()), 1)

    def test_default_root_env_override(self):
        old = os.environ.get("MWCE_TESTBED_DIR")
        try:
            os.environ["MWCE_TESTBED_DIR"] = "/tmp/mwce_custom_testbed"
            self.assertEqual(str(default_testbed_root()), str(Path("/tmp/mwce_custom_testbed").expanduser().resolve()))
        finally:
            if old is None:
                os.environ.pop("MWCE_TESTBED_DIR", None)
            else:
                os.environ["MWCE_TESTBED_DIR"] = old


class CapabilityTests(unittest.TestCase):
    def test_base_registry_manifest(self):
        reg = base_registry()
        m = reg.manifest()
        self.assertEqual(m["schema"], "mwce.capabilities.v1")
        self.assertEqual(m["version"], BASE_VERSION)
        names = {(c["kind"], c["name"]) for c in m["capabilities"]}
        for need in [("contract", "result"), ("contract", "observation"), ("contract", "action"),
                     ("contract", "capability_registry"), ("session", "game_session"),
                     ("channel", "lua"), ("channel", "world"), ("channel", "input"), ("channel", "snap"),
                     ("service", "testbed")]:
            self.assertIn(need, names)

    def test_register_duplicate_and_filters(self):
        reg = CapabilityRegistry()
        c = Capability(name="x", kind="channel", tags=["a"])
        reg.register(c)
        with self.assertRaises(ValueError):
            reg.register(Capability(name="x", kind="channel"))
        reg.register(Capability(name="x", kind="channel", tags=["a"]), replace=True)
        self.assertEqual(len(reg.list(kind="channel")), 1)
        self.assertEqual(len(reg.list(tag="a")), 1)
        self.assertEqual(len(reg.list(tag="none")), 0)
        with self.assertRaises(ValueError):
            Capability(name="bad", kind="nope")
        with self.assertRaises(ValueError):
            Capability(name="bad", kind="channel", status="maybe")


class ActionExecutorTests(unittest.IsolatedAsyncioTestCase):
    async def test_success_envelope_and_testbed(self):
        with tempfile.TemporaryDirectory() as td:
            store = ArtifactStore(td)
            ex = default_executor(_session(td), artifacts=store)
            res = await ex.execute("noop", {"echo": "hi"})
            self.assertTrue(res.ok)
            d = res.to_dict()
            self.assertEqual(d["action"], "noop")
            data = d["data"]
            self.assertEqual(data["result"], {"echo": {"echo": "hi"}})
            self.assertEqual(data["retries"], 0)
            self.assertFalse(data["deduplicated"])
            tb = data["testbed"]
            self.assertTrue(tb["run_id"])
            self.assertTrue(Path(tb["result_path"]).is_file())
            saved = json.loads(Path(tb["result_path"]).read_text(encoding="utf-8"))
            self.assertTrue(saved["ok"])
            self.assertIn("result_path", tb)

    async def test_precondition_failure_skips_handler(self):
        calls = []

        def pre(ctx, params):
            return False

        async def handler(ctx, params):
            calls.append("handler")
            return ActionOutcome(data="should not run")

        with tempfile.TemporaryDirectory() as td:
            ex = default_executor(_session(td), artifacts=ArtifactStore(td))
            ex.register(
                ActionSpec(name="prefail", description="x", handler=handler, preconditions=[pre], idempotent=True),
                replace=False,
            )
            res = await ex.execute("prefail")
            self.assertFalse(res.ok)
            self.assertEqual(res.error.kind, "precondition_failed")
            self.assertEqual(res.error.stage, "precondition")
            self.assertEqual(calls, [])

    async def test_postcondition_failure_triggers_rollback(self):
        events = []

        async def handler(ctx, params):
            events.append("handler")
            return ActionOutcome(data={"ok": 1}, warnings=["w1"])

        async def post(ctx, params, outcome):
            return {"ok": False, "hint": "still broken"}

        async def rollback(ctx, params, outcome):
            events.append(("rollback", outcome is not None))

        with tempfile.TemporaryDirectory() as td:
            ex = default_executor(_session(td), artifacts=ArtifactStore(td))
            ex.register(ActionSpec(name="postfail", description="x", handler=handler, postconditions=[post], rollback=rollback))
            res = await ex.execute("postfail")
            self.assertFalse(res.ok)
            self.assertEqual(res.error.kind, "postcondition_failed")
            self.assertEqual(res.error.stage, "postcondition")
            self.assertEqual(events, ["handler", ("rollback", True)])
            self.assertTrue(res.error.detail["rollback"]["ok"])
            self.assertEqual(res.error.detail["postconditions"][0]["hint"], "still broken")

    async def test_retry_then_success(self):
        calls = []

        async def handler(ctx, params):
            calls.append(1)
            if len(calls) == 1:
                raise ActionError("transient", "try again", retryable=True)
            return ActionOutcome(data={"attempts": len(calls)})

        with tempfile.TemporaryDirectory() as td:
            ex = default_executor(_session(td), artifacts=ArtifactStore(td))
            ex.register(ActionSpec(name="retry_ok", description="x", handler=handler, max_retries=1, idempotent=True))
            res = await ex.execute("retry_ok")
            self.assertTrue(res.ok)
            self.assertEqual(calls, [1, 1])
            self.assertEqual(res.data["result"], {"attempts": 2})
            self.assertEqual(res.data["retries"], 1)
            self.assertEqual(res.timings["retries"], 1)

    async def test_retry_exhausted_rollback_none_outcome(self):
        calls = []
        rb = []

        async def handler(ctx, params):
            calls.append(1)
            raise ActionError("still_bad", "nope", retryable=True)

        async def rollback(ctx, params, outcome):
            rb.append(outcome)

        with tempfile.TemporaryDirectory() as td:
            ex = default_executor(_session(td), artifacts=ArtifactStore(td))
            ex.register(ActionSpec(name="retry_bad", description="x", handler=handler, max_retries=1, rollback=rollback))
            res = await ex.execute("retry_bad")
            self.assertFalse(res.ok)
            self.assertEqual(res.error.kind, "still_bad")
            self.assertEqual(len(calls), 2)
            self.assertEqual(rb, [None])
            self.assertTrue(res.error.detail["rollback"]["ok"])

    async def test_unknown_action_lists_available(self):
        with tempfile.TemporaryDirectory() as td:
            ex = default_executor(_session(td), artifacts=ArtifactStore(td))
            res = await ex.execute("missing_action")
            self.assertFalse(res.ok)
            self.assertEqual(res.error.kind, "unknown_action")
            self.assertIn("observe", res.error.next_actions)
            self.assertEqual(res.error.stage, "lookup")

    async def test_idempotency_cache_and_conflict(self):
        calls = []

        async def handler(ctx, params):
            calls.append(1)
            return ActionOutcome(data={"n": len(calls)})

        with tempfile.TemporaryDirectory() as td:
            ex = default_executor(_session(td), artifacts=ArtifactStore(td))
            ex.register(ActionSpec(name="idem", description="x", handler=handler, idempotent=True))
            ex.register(ActionSpec(name="side", description="x", handler=handler, idempotent=False))
            r1 = await ex.execute("idem", idempotency_key="k1")
            r2 = await ex.execute("idem", idempotency_key="k1")
            self.assertTrue(r1.ok and r2.ok)
            self.assertEqual(len(calls), 1)
            self.assertTrue(r2.data["deduplicated"])
            self.assertTrue(r2.timings["deduplicated"])
            self.assertEqual(r2.data["result"], {"n": 1})

            r3 = await ex.execute("idem", idempotency_key="k2")
            self.assertEqual(len(calls), 2)
            self.assertFalse(r3.data["deduplicated"])

            bad = await ex.execute("side", idempotency_key="k1")
            self.assertFalse(bad.ok)
            self.assertEqual(bad.error.kind, "idempotency_conflict")
            self.assertEqual(len(calls), 2)

    async def test_dry_run_unsupported(self):
        calls = []

        async def handler(ctx, params):
            calls.append(1)
            return ActionOutcome(data={})

        with tempfile.TemporaryDirectory() as td:
            ex = default_executor(_session(td), artifacts=ArtifactStore(td))
            ex.register(ActionSpec(name="side", description="x", handler=handler, supports_dry_run=False))
            res = await ex.execute("side", dry_run=True)
            self.assertFalse(res.ok)
            self.assertEqual(res.error.kind, "unsupported_dry_run")
            self.assertEqual(calls, [])

    async def test_handler_timeout(self):
        async def slow(ctx, params):
            await asyncio.sleep(0.25)
            return ActionOutcome(data={})

        with tempfile.TemporaryDirectory() as td:
            ex = default_executor(_session(td), artifacts=ArtifactStore(td))
            ex.register(ActionSpec(name="slow", description="x", handler=slow, timeout_s=0.03))
            res = await ex.execute("slow")
            self.assertFalse(res.ok)
            self.assertEqual(res.error.kind, "timeout")
            self.assertTrue(res.error.retryable)

    async def test_handler_channel_error_converted(self):
        async def handler(ctx, params):
            raise ChannelError("world_unavailable", "no world", retryable=True, hint="enter world", detail={"x": 1})

        with tempfile.TemporaryDirectory() as td:
            ex = default_executor(_session(td), artifacts=ArtifactStore(td))
            ex.register(ActionSpec(name="chan_err", description="x", handler=handler))
            res = await ex.execute("chan_err")
            self.assertFalse(res.ok)
            self.assertEqual(res.error.kind, "world_unavailable")
            self.assertTrue(res.error.retryable)
            self.assertEqual(res.error.hint, "enter world")
            self.assertEqual(res.error.detail["x"], 1)

    async def test_world_write_dry_run_and_real(self):
        lua = FakeLua()
        fake_in = FakeInput()
        with tempfile.TemporaryDirectory() as td:
            sess = _session(td, lua=lua, input_channel=fake_in)
            ex = default_executor(sess, artifacts=ArtifactStore(td))
            dry = await ex.execute("world_write", {"pos": [1, 2, 3], "block_id": 100}, dry_run=True)
            self.assertTrue(dry.ok)
            self.assertTrue(dry.data["result"]["dry_run"])
            self.assertEqual(await sess.world.read_block(Coordinate(1, 2, 3)), {"id": 0, "data": 0})

            real = await ex.execute("world_write", {"pos": [1, 2, 3], "block_id": 100})
            self.assertTrue(real.ok)
            self.assertEqual(real.data["result"]["after"], {"id": 100, "data": 0})

    async def test_snap_copies_artifact_into_run(self):
        fake_in = FakeInput()
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "orig.png"
            src.write_bytes(b"PNG")
            fake_in.snap_result = {"ok": True, "path": str(src), "width": 10, "height": 20}
            snap_ch = MwctlSnapChannel(fake_in)
            sess = _session(td, input_channel=fake_in, snap=snap_ch)
            ex = default_executor(sess, artifacts=ArtifactStore(td))
            res = await ex.execute("snap", {"tag": "t1"})
            self.assertTrue(res.ok)
            art = res.data["result"]["artifact"]
            self.assertTrue(Path(art).is_file())
            self.assertIn(art, res.artifacts)
            self.assertEqual(Path(art).read_bytes(), b"PNG")

    async def test_input_click_dry_run_and_real(self):
        fake_in = FakeInput()
        with tempfile.TemporaryDirectory() as td:
            ex = default_executor(_session(td, input_channel=fake_in), artifacts=ArtifactStore(td))
            dry = await ex.execute("input_click", {"x": 10, "y": 20}, dry_run=True)
            self.assertTrue(dry.ok)
            self.assertTrue(dry.data["result"]["dry_run"])
            self.assertEqual(fake_in.calls, [])
            real = await ex.execute("input_click", {"x": 10, "y": 20, "right": True})
            self.assertTrue(real.ok)
            self.assertEqual(fake_in.calls[-1][0][0], "click")
            self.assertTrue(real.data["result"]["ok"])


class CliTests(unittest.IsolatedAsyncioTestCase):
    async def test_manifest_and_selftest_offline(self):
        r = await cmd_base(types.SimpleNamespace(base_cmd="manifest"))
        self.assertTrue(r["ok"])
        self.assertEqual(r["schema"], "mwce.result.v1")
        self.assertEqual(r["data"]["schema"], "mwce.capabilities.v1")
        self.assertIn("observe", r["data"]["base_actions"])
        kinds = {(c["kind"], c["name"]) for c in r["data"]["capabilities"]}
        self.assertIn(("action", "world_write"), kinds)

        s = await cmd_base(types.SimpleNamespace(base_cmd="selftest"))
        self.assertTrue(s["ok"], s)
        checks = {c["name"]: c["ok"] for c in s["data"]["checks"]}
        self.assertTrue(all(checks.values()))

    async def test_session_no_observe(self):
        r = await cmd_base(
            types.SimpleNamespace(base_cmd="session", observe=False),
            session_info_fn=lambda: {"session": 7, "vdesk": True, "game_session": 7},
        )
        self.assertTrue(r["ok"])
        self.assertEqual(r["data"]["info"]["session"], 7)
        self.assertEqual(r["session"]["vdesk"], True)
        self.assertIn("input", r["data"]["channels"])

    async def test_exec_noop_and_bad_json_with_env_testbed(self):
        old = os.environ.get("MWCE_TESTBED_DIR")
        with tempfile.TemporaryDirectory() as td:
            os.environ["MWCE_TESTBED_DIR"] = td
            try:
                r = await cmd_base(types.SimpleNamespace(base_cmd="exec", action_name="noop", params='{"a": 1}', dry_run=False, idempotency_key=None, label="cli"))
                self.assertTrue(r["ok"])
                self.assertEqual(r["data"]["result"], {"echo": {"a": 1}})
                self.assertTrue(Path(r["data"]["testbed"]["result_path"]).is_file())
                bad = await cmd_base(types.SimpleNamespace(base_cmd="exec", action_name="noop", params="{bad", dry_run=False, idempotency_key=None, label=""))
                self.assertFalse(bad["ok"])
                self.assertEqual(bad["error"]["kind"], "invalid_json")
            finally:
                if old is None:
                    os.environ.pop("MWCE_TESTBED_DIR", None)
                else:
                    os.environ["MWCE_TESTBED_DIR"] = old

    async def test_unknown_base_subcommand(self):
        r = await cmd_base(types.SimpleNamespace(base_cmd="nope"))
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"]["kind"], "unknown_command")


if __name__ == "__main__":
    unittest.main(verbosity=2)
