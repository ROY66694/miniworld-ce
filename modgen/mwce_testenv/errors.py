"""测试环境领域错误。"""
from __future__ import annotations

from typing import Any


class TestEnvError(RuntimeError):
    def __init__(
        self,
        kind: str,
        message: str,
        *,
        hint: str = "",
        detail: dict[str, Any] | None = None,
        next_actions: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.hint = hint
        self.detail = dict(detail or {})
        self.next_actions = list(next_actions or [])

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "message": self.message,
            "hint": self.hint,
            "detail": self.detail,
            "next_actions": self.next_actions,
        }
