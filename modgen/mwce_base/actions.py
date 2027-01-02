"""MWCE 底座 v0：动作契约与 ActionExecutor。

动作契约（v1）：
- 语义动作名（如 ``observe`` / ``world_write``），不把裸坐标/裸命令散落到调用方；
- ``ActionSpec`` 声明参数、安全等级、幂等性、超时、最大重试次数、是否支持 dry-run；
- ``preconditions``：任意一个失败 → 不执行 handler；
- handler：成功后进入 ``postconditions``；抛错可按 ``retryable`` 与 ``max_retries`` 重试；
- 失败时若声明 ``rollback``，按 ``rollback(ctx, params, outcome_or_none)`` 调用；
- 每次执行默认在 Testbed 下落一个 run 目录（run.json/events.jsonl/artifacts/result.json）；
- 成功返回的 ``data`` 固定包一层：
  ``{result, preconditions, postconditions, steps, retries, warnings, deduplicated, testbed}``；
- ``idempotency_key`` 仅对 ``idempotent=True`` 的动作生效；同一 key 复用最近一次成功结果；
  非幂等动作复用 key 会得到 ``idempotency_conflict``，避免静默重放有副作用的操作。
"""
from __future__ import annotations

import asyncio
import copy
import inspect
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .artifacts import ArtifactStore, TestRun
from .capabilities import Capability, CapabilityRegistry, base_registry
from .channels import ChannelError
from .result import ErrorInfo, Result, StepTimer, fail_result, ok_result
from .session import GameSession


class ActionError(RuntimeError):
    def __init__(
        self,
        kind: str,
        message: str,
        *,
        stage: str = "",
        retryable: bool = False,
        hint: str = "",
        detail: dict[str, Any] | None = None,
        next_actions: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.stage = stage
        self.retryable = bool(retryable)
        self.hint = hint
        self.detail = dict(detail or {})
        self.next_actions = list(next_actions or [])


@dataclass
class ConditionResult:
    ok: bool
    name: str = ""
    detail: dict[str, Any] = field(default_factory=dict)
    hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "ok": bool(self.ok), "detail": self.detail, "hint": self.hint}


@dataclass
class ActionOutcome:
    data: Any = None
    artifacts: list[str] = field(default_factory=list)
    preconditions: list[dict[str, Any]] = field(default_factory=list)
    postconditions: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ActionContext:
    session: GameSession
    action: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    run: TestRun | None = None
    dry_run: bool = False
    timeout_s: float = 30.0

    def event(self, name: str, **fields: Any) -> None:
        if self.run is not None:
            try:
                self.run.emit(name, **fields)
            except Exception:
                pass

    def add_artifact(self, src: str, name: str | None = None) -> str:
        """把源文件复制进当前 run 的 artifacts/；没有 run 时原样返回路径。"""
        if self.run is None:
            return str(src)
        return self.run.add_file(src, name=name)

    def add_text(self, name: str, text: str) -> str:
        if self.run is None:
            raise ActionError("testbed_unavailable", "当前动作没有 Testbed run 目录，无法写文本产物")
        return self.run.add_text(name, text)

    def add_json(self, name: str, obj: Any) -> str:
        if self.run is None:
            raise ActionError("testbed_unavailable", "当前动作没有 Testbed run 目录，无法写 JSON 产物")
        return self.run.add_json(name, obj)


AsyncOrSync = Any
Handler = Callable[[ActionContext, dict[str, Any]], Awaitable[ActionOutcome | Any] | ActionOutcome | Any]
ConditionFn = Callable[..., Any]
RollbackFn = Callable[[ActionContext, dict[str, Any], ActionOutcome | None], Any]


@dataclass
class ActionSpec:
    name: str
    description: str
    handler: Handler
    params: dict[str, Any] = field(default_factory=dict)
    safety: str = "read"  # read | input | world_write | ui_write | irreversible
    idempotent: bool = False
    supports_dry_run: bool = False
    timeout_s: float = 30.0
    max_retries: int = 0
    retry_delay_s: float = 0.0
    preconditions: list[ConditionFn] = field(default_factory=list)
    postconditions: list[ConditionFn] = field(default_factory=list)
    rollback: RollbackFn | None = None
    next_actions_on_error: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    status: str = "stable"
    version: str = "1"


def _err_from_exception(exc: BaseException, *, stage: str = "handler") -> ActionError:
    if isinstance(exc, ActionError):
        if not exc.stage:
            exc.stage = stage
        return exc
    if isinstance(exc, ChannelError):
        return ActionError(
            exc.kind or "channel_error",
            exc.message or str(exc),
            stage=exc.stage or stage,
            retryable=exc.retryable,
            hint=exc.hint,
            detail=exc.detail,
        )
    return ActionError(
        "internal_error",
        f"{type(exc).__name__}: {str(exc)[:500]}",
        stage=stage,
        detail={"exception": type(exc).__name__},
    )


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _cond_name(fn: Any, fallback: str) -> str:
    return getattr(fn, "__name__", None) or fallback


async def _eval_condition(fn: ConditionFn, fallback_name: str, *args: Any) -> dict[str, Any]:
    name = _cond_name(fn, fallback_name)
    try:
        val = await _maybe_await(fn(*args))
    except Exception as exc:
        return {"name": name, "ok": False, "detail": {"exception": type(exc).__name__}, "hint": str(exc)[:300]}
    if isinstance(val, ConditionResult):
        d = val.to_dict()
        d["name"] = d["name"] or name
        return d
    if isinstance(val, dict):
        return {
            "name": val.get("name") or name,
            "ok": bool(val.get("ok", False)),
            "detail": dict(val.get("detail") or {}),
            "hint": str(val.get("hint") or ""),
        }
    return {"name": name, "ok": bool(val), "detail": {}, "hint": ""}


def _uniq(items: list[str]) -> list[str]:
    out: list[str] = []
    for item in items:
        s = str(item)
        if s and s not in out:
            out.append(s)
    return out


class ActionExecutor:
    def __init__(
        self,
        session: GameSession,
        *,
        registry: CapabilityRegistry | None = None,
        artifacts: ArtifactStore | None = None,
        record_runs: bool = True,
    ) -> None:
        self.session = session
        self.registry = registry or base_registry()
        self.artifacts = artifacts if artifacts is not None else ArtifactStore()
        self.record_runs = bool(record_runs)
        self._actions: dict[str, ActionSpec] = {}
        self._idem_cache: dict[tuple[str, str], ActionOutcome] = {}

    # ---- registration ----
    def register(self, spec: ActionSpec, *, replace: bool = False) -> ActionSpec:
        if spec.name in self._actions and not replace:
            raise ValueError(f"动作已注册: {spec.name}")
        if spec.safety not in ("read", "input", "world_write", "ui_write", "irreversible"):
            raise ValueError(f"非法 safety 等级: {spec.safety!r}")
        self._actions[spec.name] = spec
        cap = Capability(
            name=spec.name,
            kind="action",
            description=spec.description,
            version=spec.version,
            status=spec.status,
            tags=["action", spec.safety, *spec.tags],
            params=spec.params,
            returns="mwce.result.v1 action data",
            detail={
                "idempotent": bool(spec.idempotent),
                "supports_dry_run": bool(spec.supports_dry_run),
                "safety": spec.safety,
                "timeout_s": spec.timeout_s,
                "max_retries": spec.max_retries,
                "has_rollback": spec.rollback is not None,
            },
        )
        self.registry.register(cap, replace=replace)
        return spec

    def register_action(self, **kwargs: Any) -> ActionSpec:
        return self.register(ActionSpec(**kwargs))

    def get(self, name: str) -> ActionSpec | None:
        return self._actions.get(name)

    def list_actions(self) -> list[str]:
        return sorted(self._actions)

    def clear_idempotency_cache(self) -> None:
        self._idem_cache.clear()

    # ---- execution ----
    async def execute(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        idempotency_key: str | None = None,
        dry_run: bool = False,
        run_label: str = "",
    ) -> Result:
        spec = self._actions.get(str(action))
        timer = StepTimer()
        if spec is None:
            return fail_result(
                str(action),
                "unknown_action",
                f"未注册的动作: {action}",
                stage="lookup",
                hint=f"可用动作: {', '.join(self.list_actions()) or '(none)'}",
                next_actions=self.list_actions(),
                session=self.session.session_dict(),
                timings=timer.snapshot(),
            )

        run: TestRun | None = None
        if self.record_runs:
            run = self.artifacts.new_run(spec.name, label=run_label)
            try:
                run.emit(
                    "action_start",
                    action=spec.name,
                    params=dict(params or {}),
                    idempotency_key=idempotency_key,
                    dry_run=bool(dry_run),
                )
            except Exception:
                pass

        ctx = ActionContext(
            session=self.session,
            action=spec.name,
            params=dict(params or {}),
            run=run,
            dry_run=bool(dry_run),
            timeout_s=spec.timeout_s,
        )

        def finish_error(err: ActionError, *, detail: dict[str, Any] | None = None, artifacts: list[str] | None = None) -> Result:
            merged = dict(err.detail)
            if detail:
                merged.update(detail)
            if run is not None:
                merged.setdefault("testbed", run.to_dict())
            arts = _uniq(list(artifacts or []) + (list(run.artifacts) if run else []))
            res = fail_result(
                spec.name,
                err.kind,
                err.message,
                stage=err.stage,
                retryable=err.retryable,
                hint=err.hint,
                next_actions=err.next_actions or spec.next_actions_on_error,
                detail=merged,
                artifacts=arts,
                session=self.session.session_dict(),
                timings=timer.snapshot(),
            )
            if run is not None:
                try:
                    run.emit("action_error", kind=err.kind, stage=err.stage, message=err.message[:300])
                    run.write_result(res)
                except Exception:
                    pass
            return res

        # 1) 幂等冲突检查（在 dry-run / 前置条件之前）
        if idempotency_key:
            key = (spec.name, str(idempotency_key))
            if not spec.idempotent:
                return finish_error(
                    ActionError(
                        "idempotency_conflict",
                        f"动作 {spec.name} 不是幂等动作，不能复用 idempotency_key={idempotency_key!r}",
                        stage="idempotency",
                        hint="去掉 idempotency_key，或改用幂等动作",
                    )
                )
            if key in self._idem_cache:
                cached = copy.deepcopy(self._idem_cache[key])
                timer.add("idempotency_cache_hit", True)
                return self._success_result(
                    spec, ctx, cached, timer, params, deduplicated=True, retries=0, run=run
                )

        # 2) dry-run 能力检查
        if dry_run and not spec.supports_dry_run:
            return finish_error(
                ActionError(
                    "unsupported_dry_run",
                    f"动作 {spec.name} 不支持 dry-run（会拒绝执行，避免静默产生副作用）",
                    stage="dry_run",
                    hint="去掉 --dry-run，或换用声明 supports_dry_run 的动作",
                )
            )

        # 3) 前置条件
        pre_checks: list[dict[str, Any]] = []
        for i, fn in enumerate(spec.preconditions):
            chk = await _eval_condition(fn, f"precondition_{i}", ctx, params)
            pre_checks.append(chk)
            if not chk["ok"]:
                timer.add("preconditions", False)
                err = ActionError(
                    "precondition_failed",
                    f"前置条件失败: {chk['name']}",
                    stage="precondition",
                    hint=chk.get("hint") or "",
                    detail={"preconditions": pre_checks},
                )
                return finish_error(err)
        if pre_checks:
            timer.add("preconditions", True, count=len(pre_checks))

        # 4) handler（含超时与重试）
        attempts = 0
        max_attempts = 1 + max(0, int(spec.max_retries))
        outcome: ActionOutcome | None = None
        last_err: ActionError | None = None
        while attempts < max_attempts:
            attempts += 1
            t_h = time.perf_counter()
            try:
                coro = _maybe_await(spec.handler(ctx, params))
                if spec.timeout_s and spec.timeout_s > 0:
                    raw = await asyncio.wait_for(coro, timeout=float(spec.timeout_s))
                else:
                    raw = await coro
                outcome = raw if isinstance(raw, ActionOutcome) else ActionOutcome(data=raw)
                timer.add(
                    "handler",
                    True,
                    attempt=attempts,
                    elapsed_ms=int(round((time.perf_counter() - t_h) * 1000)),
                )
                last_err = None
                break
            except asyncio.TimeoutError:
                last_err = ActionError(
                    "timeout",
                    f"动作 {spec.name} 超时 ({spec.timeout_s}s)",
                    stage="handler",
                    retryable=True,
                    hint="检查游戏/mwrc 是否卡住，或调大 timeout_s",
                    detail={"attempt": attempts},
                )
            except Exception as exc:
                last_err = _err_from_exception(exc, stage="handler")
                if last_err.kind == "timeout":
                    last_err.retryable = True
            elapsed = int(round((time.perf_counter() - t_h) * 1000))
            timer.add("handler", False, attempt=attempts, kind=last_err.kind, elapsed_ms=elapsed)
            try:
                if run is not None:
                    run.emit("handler_error", attempt=attempts, kind=last_err.kind, message=last_err.message[:300])
            except Exception:
                pass
            if last_err.retryable and attempts < max_attempts:
                if spec.retry_delay_s:
                    await asyncio.sleep(max(0.0, float(spec.retry_delay_s)))
                continue
            break

        if last_err is not None or outcome is None:
            err = last_err or ActionError("internal_error", f"动作 {spec.name} 没有返回结果")
            rb = await self._run_rollback(spec, ctx, params, outcome, timer, run)
            return finish_error(err, detail={"preconditions": pre_checks, "attempts": attempts, "rollback": rb})

        outcome.preconditions = pre_checks

        # 5) 后置条件
        post_checks: list[dict[str, Any]] = []
        for i, fn in enumerate(spec.postconditions):
            chk = await _eval_condition(fn, f"postcondition_{i}", ctx, params, outcome)
            post_checks.append(chk)
            if not chk["ok"]:
                outcome.postconditions = post_checks
                timer.add("postconditions", False)
                rb = await self._run_rollback(spec, ctx, params, outcome, timer, run)
                err = ActionError(
                    "postcondition_failed",
                    f"后置条件失败: {chk['name']}",
                    stage="postcondition",
                    hint=chk.get("hint") or "",
                    detail={"preconditions": pre_checks, "postconditions": post_checks, "rollback": rb},
                )
                return finish_error(err, artifacts=outcome.artifacts)
        outcome.postconditions = post_checks
        if post_checks:
            timer.add("postconditions", True, count=len(post_checks))

        if idempotency_key:
            self._idem_cache[(spec.name, str(idempotency_key))] = copy.deepcopy(outcome)

        return self._success_result(
            spec,
            ctx,
            outcome,
            timer,
            params,
            deduplicated=False,
            retries=attempts - 1,
            run=run,
        )

    async def _run_rollback(
        self,
        spec: ActionSpec,
        ctx: ActionContext,
        params: dict[str, Any],
        outcome: ActionOutcome | None,
        timer: StepTimer,
        run: TestRun | None,
    ) -> dict[str, Any] | None:
        if spec.rollback is None:
            return None
        t0 = time.perf_counter()
        try:
            await _maybe_await(spec.rollback(ctx, params, outcome))
            info = {"ok": True, "elapsed_ms": int(round((time.perf_counter() - t0) * 1000))}
            timer.add("rollback", True)
        except Exception as exc:
            info = {
                "ok": False,
                "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                "elapsed_ms": int(round((time.perf_counter() - t0) * 1000)),
            }
            timer.add("rollback", False, error=info["error"])
        try:
            if run is not None:
                run.emit("rollback", **(info or {}))
        except Exception:
            pass
        return info

    def _success_result(
        self,
        spec: ActionSpec,
        ctx: ActionContext,
        outcome: ActionOutcome,
        timer: StepTimer,
        params: dict[str, Any],
        *,
        deduplicated: bool,
        retries: int,
        run: TestRun | None,
    ) -> Result:
        timings = timer.snapshot()
        timings["retries"] = int(retries)
        if deduplicated:
            timings["deduplicated"] = True
        data_wrapper = {
            "result": outcome.data,
            "preconditions": list(outcome.preconditions),
            "postconditions": list(outcome.postconditions),
            "steps": list(timings.get("steps") or []) + list(outcome.steps or []),
            "retries": int(retries),
            "warnings": list(outcome.warnings or []),
            "deduplicated": bool(deduplicated),
            "testbed": run.to_dict() if run is not None else None,
        }
        arts = _uniq(list(outcome.artifacts or []) + (list(run.artifacts) if run else []))
        res = ok_result(
            spec.name,
            data_wrapper,
            artifacts=arts,
            session=self.session.session_dict(),
            timings=timings,
        )
        if run is not None:
            try:
                run.emit("action_done", ok=True, deduplicated=deduplicated, artifacts=arts)
                run.write_result(res)
            except Exception:
                pass
        return res
