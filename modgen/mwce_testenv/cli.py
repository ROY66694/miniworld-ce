"""测试环境 CLI（由 ``modgen env`` 调用）。

离线命令：validate / plan / preset / instance(list|show) / list / show。
运行时命令：new / end / delete / use / save-preset（经 EnvRuntime + GameSession 通道）。
所有输出统一为 ``mwce.result.v1`` 信封。
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from mwce_base.result import exception_result, fail_result, ok_result

from .blocks import DefaultBlockResolver
from .builtin_presets import builtin_presets
from .errors import TestEnvError
from .planner import plan_env
from .runtime import EnvRuntime
from .spec import EnvSpec
from .store import EnvStore


def _fail(action: str, exc: TestEnvError, stage: str = "", t0: float | None = None) -> dict[str, Any]:
    return fail_result(
        action,
        exc.kind,
        exc.message,
        stage=stage,
        hint=exc.hint,
        next_actions=list(exc.next_actions or []),
        detail=exc.detail,
        timings={"total_ms": int((time.perf_counter() - t0) * 1000)} if t0 is not None else None,
    ).to_dict()


def _ok(action: str, data: Any, t0: float) -> dict[str, Any]:
    return ok_result(action, data, timings={"total_ms": int((time.perf_counter() - t0) * 1000)}).to_dict()


def _read_spec_file(path: str) -> dict[str, Any]:
    if path == "-":
        text = sys.stdin.read()
    else:
        p = Path(path).expanduser()
        if not p.is_file():
            raise TestEnvError("file_not_found", f"找不到环境声明文件: {p}", hint="传 JSON 文件路径，或用 - 从 stdin 读取")
        text = p.read_text(encoding="utf-8-sig")
    try:
        data = json.loads(text)
    except Exception as exc:
        raise TestEnvError("invalid_json", f"环境声明不是合法 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise TestEnvError("invalid_type", "环境声明顶层必须是 JSON 对象")
    # 兼容直接喂入 CLI 信封（如 `env preset instantiate` 的输出：{ok,data:{spec:{...}}}）
    inner = data.get("data")
    if isinstance(inner, dict) and isinstance(inner.get("spec"), dict) and isinstance(data.get("ok"), bool):
        data = inner["spec"]
    return data


def _parse_overrides(raw: Any, field: str = "--overrides") -> dict[str, Any] | None:
    if raw in (None, ""):
        return None
    if isinstance(raw, dict):
        return raw
    try:
        val = json.loads(str(raw))
    except Exception as exc:
        raise TestEnvError("invalid_json", f"{field} 不是合法 JSON: {exc}") from exc
    if not isinstance(val, dict):
        raise TestEnvError("invalid_type", f"{field} 必须是 JSON 对象")
    return val


def _spec_from_args(args: Any, st: EnvStore, resolver: DefaultBlockResolver) -> EnvSpec:
    """从 spec_file / --preset 二选一加载环境声明；--preset 可配 --overrides 覆盖字段。"""
    spec_file = getattr(args, "spec_file", None)
    preset = getattr(args, "preset", None)
    raw_ov = getattr(args, "overrides", None)
    if spec_file and preset:
        raise TestEnvError("invalid_args", "spec_file 与 --preset 只能二选一", hint="直接用 modgen env new --preset <预设名> 即可")
    if preset:
        overrides = _parse_overrides(raw_ov)
        return st.instantiate_preset(preset, overrides, include_builtin=builtin_presets(), resolver=resolver)
    if raw_ov not in (None, ""):
        raise TestEnvError("invalid_args", "--overrides 只能与 --preset 一起使用")
    if not spec_file:
        raise TestEnvError(
            "missing_spec",
            "缺少环境声明：请传 spec_file（- 表示 stdin）或 --preset <预设名>",
            hint="示例: modgen env new --preset basic_room；或 modgen env new spec.json",
        )
    return EnvSpec.from_dict(_read_spec_file(spec_file))


def _resolver(bedrock_id: int | None) -> DefaultBlockResolver:
    if bedrock_id is None:
        return DefaultBlockResolver()
    return DefaultBlockResolver(bedrock_id=bedrock_id)


def _real_runtime(args: Any, store: EnvStore, resolver: DefaultBlockResolver, action_executor: Any = None) -> EnvRuntime:
    from mwce_base import GameSession
    from .backend import GameSessionBackend

    owid = getattr(args, "owid", None)
    if owid is None:
        try:
            from mwce_config import default_owid
            owid = int(default_owid() or 0) or None
        except Exception:
            owid = None
    session = GameSession(name="env-admin")
    backend = GameSessionBackend(session)
    return EnvRuntime(
        world=session.world,
        backend=backend,
        store=store,
        resolver=resolver,
        owid=owid,
        world_id=getattr(args, "world_id", None),
        action_executor=action_executor,
    )


def _action_fail(action_name: str, data: dict[str, Any], t0: float) -> dict[str, Any]:
    """动作执行失败：环境仍保持 active，用统一失败信封把动作明细带回去。"""
    act = data.get("action") if isinstance(data.get("action"), dict) else {}
    inst = data.get("instance") if isinstance(data.get("instance"), dict) else {}
    inst_id = data.get("instance_id") or inst.get("id")
    stage = str(act.get("stage") or "action")
    msg = act.get("error") or f"动作执行失败（{stage}）"
    detail: dict[str, Any] = {"action": act, "warnings": data.get("warnings") or []}
    if inst_id:
        detail["instance_id"] = inst_id
    if inst:
        detail["instance"] = {k: inst.get(k) for k in ("id", "name", "version", "state", "cleanup_policy")}
    return fail_result(
        action_name,
        act.get("error_kind") or "action_failed",
        str(msg),
        stage="action",
        hint=act.get("hint") or "环境保持 active；修好后可用 modgen env act 重跑动作，或 modgen env end 收尾",
        detail=detail,
        timings={"total_ms": int((time.perf_counter() - t0) * 1000)},
    ).to_dict()


def _instance_brief(rec: dict[str, Any]) -> dict[str, Any]:
    return {k: rec.get(k) for k in ("id", "name", "version", "state", "immutable", "created_at_text", "world_id", "cleanup_policy")}


async def cmd_env_async(
    args: Any,
    *,
    store: EnvStore | None = None,
    runtime: EnvRuntime | None = None,
    action_executor: Any = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    sub = getattr(args, "env_cmd", None) or ""
    action = f"env.{sub}"
    st = store or EnvStore()
    try:
        if sub == "validate":
            action = "env.validate"
            resolver = _resolver(getattr(args, "bedrock_id", None))
            spec = _spec_from_args(args, st, resolver)
            rep = spec.validate(resolver)
            if not rep.ok:
                return fail_result(
                    action,
                    "validation_failed",
                    f"环境声明校验失败（{len(rep.errors)} 项）: {rep.errors[0]['message']}",
                    stage="validate",
                    detail=rep.to_dict(),
                    timings={"total_ms": int((time.perf_counter() - t0) * 1000)},
                ).to_dict()
            data = {"valid": True, "report": rep.to_dict(), "normalized": spec.to_dict()}
            return _ok(action, data, t0)

        if sub == "plan":
            action = "env.plan"
            resolver = _resolver(getattr(args, "bedrock_id", None))
            spec = _spec_from_args(args, st, resolver)
            origin = list(getattr(args, "origin"))
            plan = plan_env(spec, origin, resolver=resolver)
            include_ops = not bool(getattr(args, "no_ops", False))
            data = {"spec": spec.to_dict(), "plan": plan.to_dict(include_ops=include_ops)}
            return _ok(action, data, t0)

        if sub == "new":
            action = "env.new"
            resolver = _resolver(getattr(args, "bedrock_id", None))
            spec = _spec_from_args(args, st, resolver)
            dry_run = bool(getattr(args, "dry_run", False))
            if dry_run:
                rt = runtime or EnvRuntime(
                    world=None, backend=None, store=st, resolver=resolver,
                    owid=getattr(args, "owid", None), world_id=getattr(args, "world_id", None),
                )
            else:
                rt = runtime or _real_runtime(args, st, resolver, action_executor=action_executor)
            data = await rt.new(
                spec,
                origin=getattr(args, "origin", None),
                name=getattr(args, "name", None),
                dry_run=dry_run,
                keep=bool(getattr(args, "keep", False)),
                alt=int(getattr(args, "alt", 150)),
            )
            act = data.get("action") if isinstance(data, dict) else None
            if isinstance(act, dict) and act.get("executed") and not act.get("ok"):
                return _action_fail(action, data, t0)
            return _ok(action, data, t0)

        if sub == "act":
            action = "env.act"
            rt = runtime or _real_runtime(args, st, _resolver(getattr(args, "bedrock_id", None)),
                                          action_executor=action_executor)
            data = await rt.run_action(getattr(args, "ref", None))
            act = data.get("action") if isinstance(data, dict) else None
            if isinstance(act, dict) and act.get("executed") and not act.get("ok"):
                return _action_fail(action, data, t0)
            return _ok(action, data, t0)

        if sub == "end":
            action = "env.end"
            rt = runtime or _real_runtime(args, st, _resolver(getattr(args, "bedrock_id", None)))
            keep_arg = True if getattr(args, "keep", False) else None
            data = await rt.end(ref=getattr(args, "ref", None), keep=keep_arg)
            return _ok(action, data, t0)

        if sub == "delete":
            action = "env.delete"
            rt = runtime or _real_runtime(args, st, _resolver(getattr(args, "bedrock_id", None)))
            data = await rt.delete(getattr(args, "ref"))
            return _ok(action, data, t0)

        if sub == "use":
            action = "env.use"
            rt = runtime or _real_runtime(args, st, _resolver(getattr(args, "bedrock_id", None)))
            data = await rt.use(getattr(args, "ref"))
            return _ok(action, data, t0)

        if sub == "save-preset":
            action = "env.save-preset"
            rec = st.get_instance(getattr(args, "ref"))
            if rec is None:
                return fail_result(
                    action, "not_found", f"找不到测试环境: {getattr(args, 'ref')!r}",
                    hint="用 modgen env list 查看已有实例/快照",
                    timings={"total_ms": int((time.perf_counter() - t0) * 1000)},
                ).to_dict()
            preset_name = getattr(args, "preset_name", None) or getattr(args, "name", None)
            prec = st.save_preset(
                preset_name, rec.get("spec") or {},
                include=getattr(args, "include", None), exclude=getattr(args, "exclude", None),
            )
            data = {"preset": prec, "source_instance": rec.get("id"), "store_root": str(st.root)}
            return _ok(action, data, t0)

        if sub == "preset":
            psub = getattr(args, "env_preset_cmd", None) or ""
            action = f"env.preset.{psub}"
            if psub == "list":
                data = {"presets": st.list_presets(include_builtin=builtin_presets()), "store_root": str(st.root)}
            elif psub == "save":
                spec = _read_spec_file(args.spec_file)
                rec = st.save_preset(args.name, spec, include=getattr(args, "include", None), exclude=getattr(args, "exclude", None))
                data = {"preset": rec, "store_root": str(st.root)}
            elif psub == "show":
                rec = st.get_preset(args.name, include_builtin=builtin_presets())
                if rec is None:
                    return fail_result(
                        action, "preset_not_found", f"找不到预设: {args.name!r}",
                        hint="用 modgen env preset list 查看已有预设",
                        timings={"total_ms": int((time.perf_counter() - t0) * 1000)},
                    ).to_dict()
                data = {"preset": rec}
            elif psub == "delete":
                deleted = st.delete_preset(args.name)
                data = {"name": args.name, "deleted": deleted}
            elif psub == "instantiate":
                overrides = _parse_overrides(getattr(args, "overrides", None))
                resolver = _resolver(getattr(args, "bedrock_id", None))
                spec = st.instantiate_preset(args.name, overrides, include_builtin=builtin_presets(), resolver=resolver)
                data = {"spec": spec.to_dict()}
                origin = getattr(args, "origin", None)
                if origin:
                    plan = plan_env(spec, list(origin), resolver=resolver)
                    data["plan"] = plan.to_dict(include_ops=False)
            else:
                return fail_result(
                    action, "unknown_command", f"未知 env preset 子命令: {psub!r}",
                    hint="可用: list / save / show / delete / instantiate",
                ).to_dict()
            return _ok(action, data, t0)

        if sub in ("instance", "list", "show"):
            if sub == "instance":
                isub = getattr(args, "env_instance_cmd", None) or ""
                action = f"env.instance.{isub}"
            else:
                isub = sub
                action = f"env.{sub}"
            if isub == "list":
                items = st.list_instances(state=getattr(args, "state", None))
                data = {"instances": [_instance_brief(r) for r in items], "store_root": str(st.root)}
            elif isub == "show":
                rec = st.get_instance(getattr(args, "ref"))
                if rec is None:
                    return fail_result(
                        action, "not_found", f"找不到实例/快照: {getattr(args, 'ref')!r}",
                        hint="用 modgen env list 查看已有记录",
                        timings={"total_ms": int((time.perf_counter() - t0) * 1000)},
                    ).to_dict()
                data = {"instance": rec}
            else:
                return fail_result(
                    action, "unknown_command", f"未知 env instance 子命令: {isub!r}",
                    hint="可用: list / show",
                ).to_dict()
            return _ok(action, data, t0)

        return fail_result(
            action or "env",
            "unknown_command",
            f"未知 env 子命令: {sub!r}",
            hint="可用: validate / plan / new / act / end / delete / use / save-preset / preset / instance / list / show",
        ).to_dict()
    except TestEnvError as exc:
        return _fail(action, exc, stage=sub, t0=t0)
    except Exception as exc:  # pragma: no cover - 兜底
        return exception_result(
            action,
            exc,
            stage="cli",
            hint="设置 MWCE_DEBUG=1 查看 traceback",
            timings={"total_ms": int((time.perf_counter() - t0) * 1000)},
        ).to_dict()


def cmd_env(
    args: Any,
    *,
    store: EnvStore | None = None,
    runtime: EnvRuntime | None = None,
    action_executor: Any = None,
) -> dict[str, Any]:
    """同步包装（供普通脚本/单测直接调用）；事件循环里请 await cmd_env_async。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(cmd_env_async(args, store=store, runtime=runtime, action_executor=action_executor))
    raise RuntimeError("cmd_env() 不能在运行中的事件循环里同步调用；请使用 await cmd_env_async(...)")
