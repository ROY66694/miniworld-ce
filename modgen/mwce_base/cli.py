"""MWCE 底座 v0：CLI 入口（由 modgen base 调用）。

命令：
- manifest ：导出底座能力清单（离线）
- session  ：查看会话信息；--observe 附带一次 mwctl state 观测
- selftest ：离线自检（不碰游戏）
- exec     ：通过 ActionExecutor 执行一个已注册的内置动作
"""
from __future__ import annotations

import json
import tempfile
import time
from typing import Any

from .actions import ActionExecutor
from .artifacts import ArtifactStore
from .builtin import default_executor
from .capabilities import base_registry
from .channels import ChannelError, InputChannel, LuaChannel, LuaWorldChannel
from .result import Result, exception_result, fail_result, ok_result
from .session import GameSession, SessionInfoProvider
from .state import Coordinate, CursorMode, GameState, Observation


class _StubLua(LuaChannel):
    def __init__(self) -> None:
        self.blocks: dict[tuple[int, int, int], tuple[int, int]] = {}

    async def lua(self, code: str) -> str:
        # 只服务于 selftest 的极简世界读：从代码里抓 getBlockID(x,y,z)
        import re

        m = re.search(r"getBlockID\((-?\d+),(-?\d+),(-?\d+)\)", code)
        if m and "setBlockAll" not in code:
            x, y, z = map(int, m.groups())
            bid, data = self.blocks.get((x, y, z), (0, 0))
            return f"{bid}|{data}"
        if "setBlockAll" in code:
            m2 = re.search(r"w:setBlockAll\(x,y,z,(-?\d+),(-?\d+)\)", code)
            m3 = re.search(r"local x,y,z = (-?\d+),(-?\d+),(-?\d+)", code)
            if m2 and m3:
                self.blocks[tuple(map(int, m3.groups()))] = (int(m2.group(1)), int(m2.group(2)))
                return "OK"
        if "getBlockID(" in code:
            return "0|0"
        return "OK"

    async def ugc(self, code: str, name: str = "modgen") -> Any:
        return {"returns": []}

    async def call(self, tool: str, args: dict[str, Any], timeout: float = 180.0) -> Any:
        return {}

    async def raw_call(self, tool: str, args: dict[str, Any], timeout: float = 180.0) -> tuple[bool, str, Any]:
        return False, "", None


class _StubInput(InputChannel):
    async def run(self, *argv: Any, timeout: float = 40.0) -> dict[str, Any]:
        return {"ok": True, "rc": 0, "stdout": "状态: play (试玩中·准星模式)\ncaptured=True  window=1280x720", "stderr": "", "argv": [str(a) for a in argv], "elapsed_ms": 0}

    async def observe(self) -> Observation:
        return Observation(state=GameState.PLAY, cursor=CursorMode.CAPTURED, evidence={"stub": True}, raw={"stdout": "状态: play"})

    async def ensure_play(self, timeout: float = 15.0, retries: int = 4) -> dict[str, Any]:
        return {"ok": True, "rc": 0, "stage_hint": "play_captured", "stdout": "", "stderr": "", "argv": ["ensure-play"], "elapsed_ms": 0}


def _manifest_data() -> dict[str, Any]:
    session = GameSession(name="manifest")
    ex = ActionExecutor(session, record_runs=False)
    from .builtin import register_builtin_actions

    register_builtin_actions(ex)
    return ex.registry.manifest(
        extra={
            "base_actions": ex.list_actions(),
            "entry": "modgen base <manifest|session|selftest|exec>",
        }
    )


async def _selftest_data() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name: str, cond: bool, detail: Any = None) -> None:
        checks.append({"name": name, "ok": bool(cond), "detail": detail})

    with tempfile.TemporaryDirectory(prefix="mwce_base_selftest_") as td:
        store = ArtifactStore(td)
        session = GameSession(
            name="selftest",
            session_info_fn=lambda: {"session": 1, "vdesk": True, "game_session": 1, "downgraded": False},
            input_channel=_StubInput(),
            lua_channel=_StubLua(),
            artifacts=store,
        )
        ex = default_executor(session, artifacts=store)
        r_noop = await ex.execute("noop", {"echo": "hello"})
        r_noop_dict = json.loads(json.dumps(r_noop.to_dict(), ensure_ascii=False))
        check("result.schema", r_noop_dict.get("schema") == "mwce.result.v1")
        check("noop.ok", r_noop_dict.get("ok") is True)
        check("noop.testbed", bool((r_noop_dict.get("data") or {}).get("testbed", {}).get("run_id")))

        r_obs = await ex.execute("observe")
        check("observe.ok", r_obs.ok is True)
        check("observe.state", ((r_obs.data or {}).get("result") or {}).get("state") == "play")

        r_read = await ex.execute("world_read", {"pos": [1, 2, 3]})
        check("world_read.ok", r_read.ok is True)

        r_write = await ex.execute("world_write", {"pos": [1, 2, 3], "block_id": 100, "data": 0})
        check("world_write.ok", r_write.ok is True and ((r_write.data or {}).get("result") or {}).get("verified") is True)

        r_unknown = await ex.execute("does_not_exist")
        check("unknown_action", r_unknown.ok is False and r_unknown.error is not None and r_unknown.error.kind == "unknown_action")

        manifest = _manifest_data()
        check("manifest.schema", manifest.get("schema") == "mwce.capabilities.v1")
        check("manifest.actions", "observe" in manifest.get("base_actions", []))

        note_run = store.new_run("selftest_note")
        note_run.add_text("note", "selftest")
        runs = store.list_runs(limit=3)
        check("testbed.runs", len(runs) >= 1)

    failed = [c["name"] for c in checks if not c["ok"]]
    return {"ok": not failed, "checks": checks, "failed": failed}


async def cmd_base(args: Any, *, session_info_fn: SessionInfoProvider | None = None) -> dict[str, Any]:
    """处理 ``modgen base ...``；返回统一 Result 信封 dict。"""
    sub = getattr(args, "base_cmd", None) or "manifest"
    t0 = time.perf_counter()
    try:
        if sub == "manifest":
            data = _manifest_data()
            return ok_result("base.manifest", data, timings={"total_ms": int((time.perf_counter() - t0) * 1000)}).to_dict()

        if sub == "session":
            session = GameSession(name="local", session_info_fn=session_info_fn)
            info = session.info()
            data: dict[str, Any] = {"info": info.to_dict(), "channels": session.channels()}
            timings: dict[str, Any] = {}
            if getattr(args, "observe", False):
                obs = await session.observe()
                data["observation"] = obs.to_dict()
            timings["total_ms"] = int((time.perf_counter() - t0) * 1000)
            return ok_result("base.session", data, session=info.to_dict(), timings=timings).to_dict()

        if sub == "selftest":
            data = await _selftest_data()
            timings = {"total_ms": int((time.perf_counter() - t0) * 1000)}
            if data.get("ok"):
                return ok_result("base.selftest", data, timings=timings).to_dict()
            return fail_result(
                "base.selftest",
                "selftest_failed",
                "底座离线自检失败: " + ", ".join(data.get("failed") or []),
                stage="selftest",
                detail=data,
                timings=timings,
            ).to_dict()

        if sub == "exec":
            action = getattr(args, "action_name", None)
            if not action:
                return fail_result("base.exec", "invalid_param", "缺少动作名", stage="args", hint="modgen base exec <action>").to_dict()
            raw_params = getattr(args, "params", None)
            try:
                params = json.loads(raw_params) if raw_params else {}
            except Exception as exc:
                return fail_result(
                    "base.exec",
                    "invalid_json",
                    f"--params 必须是 JSON 对象: {exc}",
                    stage="args",
                    hint='例：--params "{\\"x\\": 1, \\"y\\": 2}"',
                ).to_dict()
            if not isinstance(params, dict):
                return fail_result("base.exec", "invalid_param", "--params 必须是 JSON 对象", stage="args").to_dict()
            session = GameSession(name="local", session_info_fn=session_info_fn)
            ex = default_executor(session)
            res = await ex.execute(
                action,
                params,
                idempotency_key=getattr(args, "idempotency_key", None),
                dry_run=bool(getattr(args, "dry_run", False)),
                run_label=str(getattr(args, "label", "") or ""),
            )
            return res.to_dict()

        return fail_result(
            "base",
            "unknown_command",
            f"未知 base 子命令: {sub}",
            stage="args",
            hint="可用: manifest / session / selftest / exec",
        ).to_dict()
    except Exception as exc:  # pragma: no cover - 兜底转结构化错误
        return exception_result(
            f"base.{sub}",
            exc,
            stage="cli",
            hint="设置 MWCE_DEBUG=1 查看 traceback",
            timings={"total_ms": int((time.perf_counter() - t0) * 1000)},
        ).to_dict()
