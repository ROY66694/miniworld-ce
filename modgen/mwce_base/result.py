"""MWCE 底座 v0：统一 Result 信封与错误结构。

契约：
- 所有对外动作都返回 ``mwce.result.v1`` 信封；
- 成功时 ``error`` 必为 None；失败时 ``error`` 必为对象；
- ``artifacts`` 只放可回读的文件绝对路径；
- ``timings`` 至少含 ``total_ms``，``steps`` 记录每个阶段的耗时与结果。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


RESULT_SCHEMA = "mwce.result.v1"


@dataclass
class ErrorInfo:
    """统一错误信息；next_actions 给调用方可直接执行的下一步。"""

    kind: str
    message: str
    stage: str = ""
    retryable: bool = False
    hint: str = ""
    next_actions: list[str] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "stage": self.stage,
            "message": self.message,
            "retryable": bool(self.retryable),
            "hint": self.hint,
            "next_actions": list(self.next_actions),
            "detail": self.detail,
        }


@dataclass
class Result:
    """跨 CLI / Agent / 工作流统一的返回信封。"""

    ok: bool
    action: str
    data: Any = None
    error: ErrorInfo | None = None
    artifacts: list[str] = field(default_factory=list)
    session: dict[str, Any] = field(default_factory=dict)
    timings: dict[str, Any] = field(default_factory=dict)
    schema: str = RESULT_SCHEMA

    def __post_init__(self) -> None:
        if self.ok and self.error is not None:
            raise ValueError("成功 Result 不能带 error")
        if not self.ok and self.error is None:
            raise ValueError("失败 Result 必须带 error")
        # 保证 list 独立，避免调用方复用同一个可变默认对象
        self.artifacts = list(self.artifacts or [])
        self.session = dict(self.session or {})
        self.timings = dict(self.timings or {})
        self.timings.setdefault("total_ms", 0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "ok": bool(self.ok),
            "action": self.action,
            "data": self.data,
            "error": self.error.to_dict() if self.error else None,
            "artifacts": list(self.artifacts),
            "session": self.session,
            "timings": self.timings,
        }


def ok_result(
    action: str,
    data: Any = None,
    *,
    artifacts: list[str] | None = None,
    session: dict[str, Any] | None = None,
    timings: dict[str, Any] | None = None,
) -> Result:
    return Result(
        ok=True,
        action=action,
        data=data,
        error=None,
        artifacts=list(artifacts or []),
        session=dict(session or {}),
        timings=dict(timings or {}),
    )


def fail_result(
    action: str,
    kind: str,
    message: str,
    *,
    stage: str = "",
    retryable: bool = False,
    hint: str = "",
    next_actions: list[str] | None = None,
    detail: dict[str, Any] | None = None,
    artifacts: list[str] | None = None,
    session: dict[str, Any] | None = None,
    timings: dict[str, Any] | None = None,
) -> Result:
    return Result(
        ok=False,
        action=action,
        data=None,
        error=ErrorInfo(
            kind=kind,
            message=message,
            stage=stage,
            retryable=retryable,
            hint=hint,
            next_actions=list(next_actions or []),
            detail=dict(detail or {}),
        ),
        artifacts=list(artifacts or []),
        session=dict(session or {}),
        timings=dict(timings or {}),
    )


def exception_result(
    action: str,
    exc: BaseException,
    *,
    kind: str = "internal_error",
    stage: str = "",
    retryable: bool = False,
    hint: str = "",
    next_actions: list[str] | None = None,
    detail: dict[str, Any] | None = None,
    session: dict[str, Any] | None = None,
    timings: dict[str, Any] | None = None,
) -> Result:
    merged = {"exception": type(exc).__name__, "message": str(exc)[:500]}
    if detail:
        merged.update(detail)
    return fail_result(
        action,
        kind,
        f"{type(exc).__name__}: {str(exc)[:500]}",
        stage=stage,
        retryable=retryable,
        hint=hint,
        next_actions=next_actions,
        detail=merged,
        session=session,
        timings=timings,
    )


class StepTimer:
    """轻量阶段计时器，写入 Result.timings.steps。"""

    def __init__(self) -> None:
        self._t0 = time.perf_counter()
        self.steps: list[dict[str, Any]] = []

    def add(self, name: str, ok: bool = True, **extra: Any) -> dict[str, Any]:
        step = {"name": name, "ok": bool(ok), **extra}
        self.steps.append(step)
        return step

    def snapshot(self) -> dict[str, Any]:
        total_ms = int(round((time.perf_counter() - self._t0) * 1000))
        return {"total_ms": max(0, total_ms), "steps": list(self.steps)}
