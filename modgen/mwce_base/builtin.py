"""MWCE 底座 v0：内置基础动作。

这些动作是底座最小竖切片，证明四类通道 + Result/ActionExecutor/Testbed 可工作；
测试环境等领域动作后续再注册进同一个 ActionExecutor。
"""
from __future__ import annotations

import time
from typing import Any

from .actions import ActionContext, ActionError, ActionExecutor, ActionOutcome, ActionSpec
from .channels import ChannelError
from .state import Coordinate


def _require(params: dict[str, Any], name: str) -> Any:
    if name not in params or params[name] is None:
        raise ActionError("invalid_param", f"缺少参数: {name}", stage="params")
    return params[name]


def _p(ptype: str, *, required: bool = False, description: str = "") -> dict[str, Any]:
    return {"type": ptype, "required": bool(required), "description": description}


def register_builtin_actions(executor: ActionExecutor, *, replace: bool = False) -> list[str]:
    """向 executor 注册底座内置动作，返回动作名列表。"""

    async def noop_handler(ctx: ActionContext, params: dict[str, Any]) -> ActionOutcome:
        ctx.event("noop", echo=params)
        return ActionOutcome(data={"echo": dict(params)}, steps=[{"name": "noop", "ok": True}])

    async def observe_handler(ctx: ActionContext, params: dict[str, Any]) -> ActionOutcome:
        obs = await ctx.session.observe()
        data = obs.to_dict()
        ctx.event("observe", state=data.get("state"), cursor=data.get("cursor"))
        return ActionOutcome(data=data)

    async def ensure_play_handler(ctx: ActionContext, params: dict[str, Any]) -> ActionOutcome:
        timeout = float(params.get("timeout", 15.0))
        retries = int(params.get("retries", 4))
        if ctx.dry_run:
            data = {"dry_run": True, "planned": {"timeout": timeout, "retries": retries}}
            return ActionOutcome(data=data)
        r = await ctx.session.ensure_play(timeout=timeout, retries=retries)
        ctx.event("ensure_play", ok=bool(r.get("ok")), rc=r.get("rc"), stage_hint=r.get("stage_hint"))
        if not r.get("ok"):
            raise ActionError(
                "ensure_play_failed",
                f"ensure-play 未成功: rc={r.get('rc')} stage={r.get('stage_hint')}",
                stage=str(r.get("stage_hint") or "ensure_play"),
                retryable=True,
                hint="确认游戏已启动并在编辑/试玩流程；看 detail.stdout/stderr",
                detail={"rc": r.get("rc"), "stage_hint": r.get("stage_hint"), "stdout": (r.get("stdout") or "")[-500:]},
            )
        return ActionOutcome(data=r)

    async def snap_handler(ctx: ActionContext, params: dict[str, Any]) -> ActionOutcome:
        tag = str(params.get("tag") or "snap")
        roi = params.get("roi")
        directory = params.get("directory")
        if ctx.dry_run:
            return ActionOutcome(data={"dry_run": True, "planned": {"tag": tag, "roi": roi, "directory": directory}})
        shot = await ctx.session.snap.snap(tag, roi=roi, directory=directory)
        src = str(shot.get("path") or "")
        copied = ""
        if src:
            try:
                copied = ctx.add_artifact(src)
            except Exception as exc:
                raise ActionError(
                    "artifact_failed",
                    f"截图已生成但复制进 Testbed 失败: {type(exc).__name__}: {str(exc)[:240]}",
                    stage="artifact",
                    detail={"shot": shot},
                ) from exc
        ctx.event("snap", tag=tag, path=src, artifact=copied)
        out = dict(shot)
        if copied:
            out["artifact"] = copied
        return ActionOutcome(data=out, artifacts=[copied or src] if (copied or src) else [])

    async def world_read_handler(ctx: ActionContext, params: dict[str, Any]) -> ActionOutcome:
        pos = Coordinate.from_any(_require(params, "pos"))
        block = await ctx.session.world.read_block(pos)
        return ActionOutcome(data={"pos": pos.to_dict(), "block": block})

    async def world_write_handler(ctx: ActionContext, params: dict[str, Any]) -> ActionOutcome:
        pos = Coordinate.from_any(_require(params, "pos"))
        block_id = params.get("block_id")
        if block_id is None:
            raise ActionError("invalid_param", "缺少参数: block_id", stage="params")
        data = int(params.get("data", 0))
        verify = bool(params.get("verify", True))
        if ctx.dry_run:
            before = await ctx.session.world.read_block(pos)
            return ActionOutcome(
                data={
                    "dry_run": True,
                    "planned": {"pos": pos.to_dict(), "block_id": block_id, "data": data, "verify": verify},
                    "before": before,
                }
            )
        res = await ctx.session.world.write_block(pos, block_id, data, verify=verify)
        ctx.event("world_write", pos=res.get("pos"), verified=res.get("verified"))
        return ActionOutcome(data=res)

    async def input_click_handler(ctx: ActionContext, params: dict[str, Any]) -> ActionOutcome:
        x = float(_require(params, "x"))
        y = float(_require(params, "y"))
        right = bool(params.get("right", False))
        allow_captured = bool(params.get("allow_captured", False))
        ensure_cursor = bool(params.get("ensure_cursor", False))
        if ctx.dry_run:
            return ActionOutcome(
                data={
                    "dry_run": True,
                    "planned": {
                        "x": x,
                        "y": y,
                        "right": right,
                        "allow_captured": allow_captured,
                        "ensure_cursor": ensure_cursor,
                    },
                }
            )
        r = await ctx.session.input.click(
            x, y, right=right, allow_captured=allow_captured, ensure_cursor=ensure_cursor
        )
        ctx.event("input_click", x=x, y=y, right=right)
        return ActionOutcome(data=r)

    specs = [
        ActionSpec(
            name="noop",
            description="底座自检动作：原样返回参数",
            handler=noop_handler,
            params={"echo": _p("any", description="任意回显内容")},
            safety="read",
            idempotent=True,
            supports_dry_run=True,
            tags=["builtin"],
        ),
        ActionSpec(
            name="observe",
            description="读当前界面状态与光标形态（mwctl state）",
            handler=observe_handler,
            params={},
            safety="read",
            idempotent=True,
            supports_dry_run=True,
            tags=["builtin"],
        ),
        ActionSpec(
            name="ensure_play",
            description="确保进入试玩准星捕获态（mwctl ensure-play）",
            handler=ensure_play_handler,
            params={"timeout": _p("number", description="总超时秒数，默认 15"), "retries": _p("integer", description="尝试次数，默认 4")},
            safety="input",
            idempotent=True,
            supports_dry_run=True,
            timeout_s=80.0,
            tags=["builtin"],
        ),
        ActionSpec(
            name="snap",
            description="截一张游戏窗口图，并复制进当前 Testbed run 的 artifacts/",
            handler=snap_handler,
            params={
                "tag": _p("string", description="截图标签，默认 snap"),
                "roi": _p("string", description="可选 ROI，mwctl snap --roi 格式"),
                "directory": _p("string", description="可选输出目录；默认 mwctl 的 snaps 目录"),
            },
            safety="input",
            idempotent=False,
            supports_dry_run=True,
            timeout_s=75.0,
            tags=["builtin", "artifact"],
        ),
        ActionSpec(
            name="world_read",
            description="读世界坐标的一格方块（global CurWorld getBlockID/getBlockData）",
            handler=world_read_handler,
            params={"pos": _p("coordinate", required=True, description="世界坐标 [x,y,z] 或 {x,y,z,space}")},
            safety="read",
            idempotent=True,
            supports_dry_run=True,
            tags=["builtin", "world"],
        ),
        ActionSpec(
            name="world_write",
            description="写世界坐标的一格方块（守卫写 + 默认回读校验；仅数字 id）",
            handler=world_write_handler,
            params={
                "pos": _p("coordinate", required=True, description="世界坐标"),
                "block_id": _p("integer", required=True, description="数字方块 id"),
                "data": _p("integer", description="方块 data，默认 0"),
                "verify": _p("boolean", description="是否回读校验，默认 true"),
            },
            safety="world_write",
            idempotent=False,
            supports_dry_run=True,
            tags=["builtin", "world"],
            next_actions_on_error=["world_read"],
        ),
        ActionSpec(
            name="input_click",
            description="按设计坐标点屏幕（mwctl click）",
            handler=input_click_handler,
            params={
                "x": _p("number", required=True, description="设计坐标 x"),
                "y": _p("number", required=True, description="设计坐标 y"),
                "right": _p("boolean", description="右键"),
                "allow_captured": _p("boolean", description="允许捕获态点击"),
                "ensure_cursor": _p("boolean", description="点击前自动释放光标"),
            },
            safety="input",
            idempotent=False,
            supports_dry_run=True,
            tags=["builtin", "input"],
            next_actions_on_error=["observe"],
        ),
    ]
    names: list[str] = []
    for spec in specs:
        executor.register(spec, replace=replace)
        names.append(spec.name)
    return names


def default_executor(session: Any, *, artifacts: Any = None, record_runs: bool = True) -> ActionExecutor:
    """构造带内置动作的 ActionExecutor。"""
    ex = ActionExecutor(session, artifacts=artifacts, record_runs=record_runs)
    register_builtin_actions(ex)
    return ex
